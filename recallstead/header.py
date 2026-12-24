"""The note header: a small, strict part of YAML.

What is understood, one field per line, starting at the left edge:

    key: plain words
    key: "quoted words"        with JSON escapes
    key: 'quoted words'        with '' for one quote
    key: [one, "two, three"]
    key: true / false
    key:                       followed by lines "- item" (lists only)

Everything else is kept line by line, exactly as it is, and has no meaning
here. If a field that Recallstead uses is written in a way it cannot
understand, the field is "unclear". Privacy checks treat unclear as private.
"""

import json
import re
from datetime import date

FIELDS_WITH_LISTS = ("labels", "links_to")

_KEY = re.compile(r"""(?:"([^\W\d][\w.-]*)"|'([^\W\d][\w.-]*)'|([^\W\d][\w.-]*))[ \t]*:(?:[ \t]+(.*)|)""")
_DOUBLE = re.compile(r'"((?:[^"\\]|\\.)*)"')
_SINGLE = re.compile(r"'((?:[^']|'')*)'")
_PLAIN_OK = re.compile(r"[^\W\d_](?:[\w .()/+-]*[\w)+])?")
_WORDS_WITH_MEANING = {"true", "false", "yes", "no", "on", "off", "null", "y", "n"}
_DATE = re.compile(
    r"([0-9]{4}-[0-9]{2}-[0-9]{2})"
    r"(?:[Tt ](?:[01][0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9](?:\.[0-9]+)?)?(?:[Zz]|[+-][0-9]{2}:?[0-9]{2})?)?"
)


class Unclear(ValueError):
    pass


def day_of(value):
    """The day in an ISO date or time, as written there. None if it is not one."""
    match = _DATE.fullmatch(value) if isinstance(value, str) else None
    if not match:
        return None
    try:
        date.fromisoformat(match[1])
    except ValueError:
        return None
    return match[1]


def _scalar(raw):
    """Read one value. Returns text, or None for an empty value."""
    raw = raw.strip()
    if not raw or raw.startswith("#"):
        return None
    if raw[0] in "\"'":
        match = (_DOUBLE if raw[0] == '"' else _SINGLE).match(raw)
        rest = raw[match.end():] if match else "x"
        if rest.strip() and not re.match(r"\s+#", rest):
            raise Unclear(raw)
        if raw[0] == "'":
            return match[1].replace("''", "'")
        try:
            value = json.loads(match[0], strict=False)
            value.encode()  # half of a surrogate pair cannot be saved
            return value
        except ValueError:
            raise Unclear(raw)
    if raw[0] in "[]{}&*!|>%@`,":
        raise Unclear(raw)
    value = re.split(r"\s#", raw, maxsplit=1)[0].strip()
    return None if value in ("null", "~") else value


def _inline_list(raw):
    items, rest = [], raw.strip()[1:]
    while True:
        rest = rest.lstrip()
        if rest.startswith("]"):
            tail = rest[1:]
            if tail.strip() and not re.match(r"\s+#", tail):
                raise Unclear(raw)
            return items
        match = (_DOUBLE.match(rest) or _SINGLE.match(rest)) if rest[:1] in ('"', "'") else re.match(r"[^,\[\]{}]+", rest)
        if not match:
            raise Unclear(raw)
        items.append(_scalar(match[0]))
        rest = rest[match.end():].lstrip()
        if rest.startswith(","):
            rest = rest[1:]
        elif not rest.startswith("]"):
            raise Unclear(raw)


def _write_text(value):
    plain = _PLAIN_OK.fullmatch(value) and value.lower() not in _WORDS_WITH_MEANING
    if plain or day_of(value):
        return value
    # JSON quoting is valid YAML. The extra escapes are line breaks to some editors.
    quoted = json.dumps(value, ensure_ascii=False)
    for char in "\x7f\x85\u2028\u2029\ufeff":
        quoted = quoted.replace(char, f"\\u{ord(char):04x}")
    return quoted


def _write(value):
    if value is True or value is False:
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_write_text(item) for item in value) + "]"
    return _write_text(value)


class Header:
    """Header lines, plus reading and setting of single fields."""

    def __init__(self, lines=(), newline="\n"):
        self.lines = list(lines)
        self.newline = newline

    def _entries(self, wanted=None):
        """Yield (key, raw value, first line, line after last)."""
        index = 0
        while index < len(self.lines):
            match = _KEY.fullmatch(self.lines[index].rstrip("\r"))
            if not match:
                index += 1
                continue
            end = index + 1
            while end < len(self.lines) and re.match(r"[ \t]+\S|-(?:[ \t]|\r?$)", self.lines[end]):
                end += 1
            key = match[1] or match[2] or match[3]
            if wanted is None or key == wanted:
                yield key, match[4] or "", index, end
            index = end

    def keys(self):
        return list(dict.fromkeys(entry[0] for entry in self._entries()))

    def text(self, key):
        """The value as text, None if absent. Raises Unclear."""
        found = list(self._entries(key))
        if not found:
            return None
        if len(found) > 1 or found[0][3] - found[0][2] > 1:
            raise Unclear(key)
        return _scalar(found[0][1])

    def words(self, key, default=None):
        """Like text(), but an unclear value counts as missing."""
        try:
            value = self.text(key)
        except Unclear:
            return default
        return default if value is None else value

    def list(self, key):
        """The values of a list field. Raises Unclear."""
        items = []
        for _, raw, start, end in self._entries(key):
            if end - start > 1:
                if raw.strip() and not raw.strip().startswith("#"):
                    raise Unclear(key)
                for line in self.lines[start + 1:end]:
                    line = line.strip()
                    if line.startswith("#"):
                        continue
                    if not re.match(r"-(\s|$)", line):
                        raise Unclear(key)
                    items.append(_scalar(line[1:]))
            elif raw.strip().startswith("["):
                items += _inline_list(raw)
            else:
                value = _scalar(raw)
                items += value.split(",") if value else []
        items = [item.strip() for item in items if item]
        return list(dict.fromkeys(item for item in items if item))

    def flag(self, key):
        """True or False. Anything that is present but unclear is True."""
        if not list(self._entries(key)):
            return False
        try:
            value = self.text(key)
        except Unclear:
            return True
        return value is None or value.lower() not in ("false", "no", "off", "0", "n")

    def unclear(self, keys):
        """Which of these fields are present but cannot be understood."""
        bad = []
        for key in keys:
            try:
                self.list(key) if key in FIELDS_WITH_LISTS else self.text(key)
            except Unclear:
                bad.append(key)
        return bad

    def has(self, key):
        return any(True for _ in self._entries(key))

    def set(self, key, value):
        """Set one field, or remove it with None. Other lines stay as they are."""
        found = [(start, end) for _, _, start, end in self._entries(key)]
        for start, end in reversed(found):
            del self.lines[start:end]
        if value is None:
            return
        line = f"{key}: {_write(value)}" + ("\r" if self.newline == "\r\n" else "")
        self.lines.insert(found[0][0] if found else len(self.lines), line)

    def copy(self):
        return Header(self.lines, self.newline)


def split(text):
    """Split a file into (Header, words). The header is None if there is none."""
    text = text.removeprefix("\ufeff")
    first, _, rest = text.partition("\n")
    if first.rstrip() != "---":
        return None, text
    lines = rest.split("\n")
    end = next((i for i, line in enumerate(lines) if line.rstrip() == "---"), None)
    if end is None:
        return None, text
    header = Header(lines[:end], "\r\n" if first.endswith("\r") else "\n")
    if not _looks_like_header(header):
        return None, text
    return header, "\n".join(lines[end + 1:])


def _looks_like_header(header):
    # Two lines of dashes can also be decoration around ordinary words.
    keys = header.keys()
    if "id" in keys or "format" in keys:
        return True
    covered = set()
    for _, _, start, end in header._entries():
        covered.update(range(start, end))
    loose = [line for i, line in enumerate(header.lines) if i not in covered]
    return bool(keys) and all(not line.strip() or line.startswith("#") for line in loose)


def join(header, words):
    """The opposite of split()."""
    newline = header.newline
    return f"---{newline}" + "".join(line + "\n" for line in header.lines) + f"---{newline}" + words
