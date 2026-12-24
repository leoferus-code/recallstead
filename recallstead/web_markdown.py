"""A small Markdown reader. It makes pieces, never page code.

pieces(text) returns a list such as [{"k": "p", "c": ["Words and ", {"k": "b", "c": ["more"]}]}].
The page draws only the kinds it knows and puts all words in as plain text,
so nothing in a note can run or load anything. HTML in a note stays words.
"""

import re

LONG = 300_000   # longer notes are shown as they are
LINE = 20_000    # and so are longer paragraphs
DEEP = 5

_INLINE = re.compile(
    r"\\(?P<plain>[!-/:-@\[-`{-~])"
    r"|`(?P<code>[^`\n]{1,2000})`"
    r"|\[\[(?P<note>[A-Za-z0-9][A-Za-z0-9_-]{0,63})(?:\|(?P<called>[^\[\]\n]{0,300}))?\]\]"
    r"|!\[(?P<picture>[^\[\]\n]{0,300})\]\([^()\n]{0,2000}\)"
    r"|\[(?P<words>[^\[\]\n]{1,500})\]\(<?(?P<to>[^\s()<>]{1,2000})>?(?:[ \t]+\"[^\"\n]{0,300}\")?\)"
    r"|(?P<bare>https?://[^\s<>\"'()\[\]]{1,2000})"
    r"|(?P<two>\*\*|__)(?=\S)(?P<bold>.{1,1000}?)(?<=\S)(?P=two)"
    r"|\*(?=[^\s*])(?P<star>[^*\n]{1,1000}?)(?<=\S)\*"
    r"|(?<!\w)_(?=[^\s_])(?P<low>[^_\n]{1,1000}?)(?<=\S)_(?!\w)",
    re.DOTALL)
_ITEM = re.compile(r"([ \t]*)([-*+]|\d{1,9}[.)])[ \t]+(.*)")
_HEAD = re.compile(r"(#{1,6})[ \t]+(.*)")
_RULE = re.compile(r"[ \t]{0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*")
_FENCE = re.compile(r"[ \t]*(`{3,}|~{3,})[^`]*")


def pieces(text):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if len(text) > LONG:
        return [{"k": "code", "text": text}]
    return _blocks(text.split("\n"), 0)


def _blocks(lines, depth):
    found, words, at = [], [], 0

    def paragraph():
        if words:
            found.append({"k": "p", "c": inline("\n".join(words))})
            words.clear()

    while at < len(lines):
        line = lines[at]
        if not line.strip():
            paragraph()
        elif fence := _FENCE.fullmatch(line):
            paragraph()
            end = next((i for i in range(at + 1, len(lines)) if lines[i].strip().startswith(fence[1]) and not lines[i].strip(" \t`~")), len(lines))
            found.append({"k": "code", "text": "\n".join(lines[at + 1:end])})
            at = end
        elif head := _HEAD.fullmatch(line):
            paragraph()
            found.append({"k": "h", "n": len(head[1]), "c": inline(head[2].rstrip("# \t") or head[2])})
        elif _RULE.fullmatch(line):
            paragraph()
            found.append({"k": "line"})
        elif line.lstrip().startswith(">") and depth < DEEP:
            paragraph()
            end = at
            while end < len(lines) and lines[end].lstrip().startswith(">"):
                end += 1
            found.append({"k": "quote", "c": _blocks([re.sub(r"^[ \t]*> ?", "", inner) for inner in lines[at:end]], depth + 1)})
            at = end - 1
        elif line.lstrip().startswith("|") and line.rstrip().endswith("|"):
            paragraph()  # a table: keep its columns as they were typed
            end = at
            while end < len(lines) and lines[end].lstrip().startswith("|"):
                end += 1
            found.append({"k": "code", "text": "\n".join(lines[at:end])})
            at = end - 1
        elif depth < DEEP and (item := _ITEM.fullmatch(line)) and (not words or item[2] in "-*+" or item[2][:-1] == "1"):
            paragraph()
            block, at = _list(lines, at, depth)
            found.append(block)
            continue
        else:
            words.append(line)
        at += 1
    paragraph()
    return found


def _list(lines, at, depth):
    """Read list items from line `at` on. Returns (the list, the line after it)."""
    first = _ITEM.fullmatch(lines[at])
    edge, numbered, items = len(first[1].expandtabs(4)), first[2][-1] in ".)", []
    while at < len(lines):
        item = _ITEM.fullmatch(lines[at])
        if not item or len(item[1].expandtabs(4)) > edge + 1 or len(item[1].expandtabs(4)) < edge or (item[2][-1] in ".)") != numbered:
            break
        words = re.sub(r"^\[([ xX])\] ", lambda box: "\u2610 " if box[1] == " " else "\u2611 ", item[3])
        inner, at = [words], at + 1
        while at < len(lines):  # what is further to the right belongs to this item
            line = lines[at]
            step = len(line.expandtabs(4)) - len(line.expandtabs(4).lstrip())
            if line.strip() and step <= edge + 1:
                break
            if not line.strip() and not (at + 1 < len(lines) and lines[at + 1].startswith((" " * (edge + 2), "\t"))):
                break
            inner.append(line.expandtabs(4)[min(step, edge + (3 if numbered else 2)):])
            at += 1
        items.append(_blocks(inner, depth + 1))
        if at < len(lines) and not lines[at].strip() and at + 1 < len(lines) and _ITEM.fullmatch(lines[at + 1]):
            at += 1  # one empty line between two items
    start = int(first[2][:-1]) if numbered else 0
    return {"k": "list", "numbered": numbered, "start": start, "c": items}, at


def inline(text, depth=0):
    """The pieces inside one paragraph: text, and small tables for the rest."""
    if len(text) > LINE or depth > 3:
        return [text]
    found, at = [], 0
    for match in _INLINE.finditer(text):
        found.append(text[at:match.start()])
        at, got = match.end(), match.groupdict()
        if got["plain"]:
            found.append(got["plain"])
        elif got["code"]:
            found.append({"k": "code", "c": [got["code"]]})
        elif got["note"]:
            found.append({"k": "note", "to": got["note"], "c": [got["called"] or got["note"]]})
        elif got["picture"] is not None:
            found.append(f"[Picture: {got['picture'] or 'without a name'}]")
        elif got["to"]:
            inner = inline(got["words"], depth + 1)
            if re.match(r"https?://", got["to"], re.IGNORECASE):
                found.append({"k": "link", "to": got["to"], "c": inner})
            else:
                found += [*inner, f" ({got['to']})"]
        elif got["bare"]:
            address = got["bare"].rstrip(".,;:!?")
            at -= len(got["bare"]) - len(address)
            found.append({"k": "link", "to": address, "c": [address]})
        elif got["bold"]:
            found.append({"k": "b", "c": inline(got["bold"], depth + 1)})
        else:
            found.append({"k": "i", "c": inline(got["star"] or got["low"], depth + 1)})
    found.append(text[at:])
    joined = []
    for piece in filter(None, found):
        if isinstance(piece, str) and joined and isinstance(joined[-1], str):
            joined[-1] += piece
        else:
            joined.append(piece)
    return joined
