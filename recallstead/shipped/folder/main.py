"""Folder connector: text, Markdown, PDF and saved email from one folder.

The bookmark is a list of every file seen, with a short sign that changes
when the file does. A date alone would miss files that were copied in with
an old date.
"""

import codecs
import email
import email.policy
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import PurePosixPath

TEXT = {".txt": "text/plain", ".text": "text/plain", ".md": "text/markdown", ".markdown": "text/markdown"}
TEXT_LIMIT, FILE_LIMIT, FILES_LIMIT = 5_000_000, 50_000_000, 20_000
BATCH, BATCH_TEXT, BATCH_FILES, BATCH_SECONDS = 100, 6_000_000, 150_000_000, 60
SKIPPED, NEEDS_TOOL = "-", "?"  # put after a sign in the bookmark


class Skip(Exception):
    """(error code, reason, mark for the bookmark)"""


class Busy(Exception):
    """The file is changing right now. Try it again next time."""


def sha(data):
    return hashlib.sha256(data).hexdigest()


def clean(text):
    return str(text).encode("utf-8", "replace").decode("utf-8")


def look(root):
    """Return ({path: sign}, [problems], [folders that could not be opened])."""
    found, problems, closed, todo = {}, [], [], [""]
    while todo:
        inside = todo.pop()
        try:
            entries = list(os.scandir(os.path.join(root, inside)))
        except OSError as error:
            if not inside:
                raise
            closed.append(inside)
            problems.append({"source_id": clean(inside), "error": "unavailable", "say": f"This folder cannot be opened: {error.strerror}."})
            continue
        for entry in entries:
            path = inside + entry.name
            if entry.name.startswith("."):
                continue
            if entry.is_dir(follow_symlinks=False):
                todo.append(path + "/")
                continue
            info = entry.stat(follow_symlinks=False)
            sign = sha(f"{info.st_size}:{info.st_mtime_ns}:{info.st_ctime_ns}".encode())[:12]
            if clean(path) != path:
                problems.append({"source_id": clean(path), "error": "bad-request", "say": "Its name is not UTF-8 text. Rename the file."})
            else:
                found[path] = sign
            if len(found) > FILES_LIMIT:
                raise ValueError(f"This folder holds more than {FILES_LIMIT} files. Pick a smaller folder.")
    return found, problems, closed


def read(root, path):
    """The bytes of a file and its date, or Skip."""
    name = os.path.join(root, path)
    try:
        if stat.S_ISLNK(os.lstat(name).st_mode):
            raise Skip("not-allowed", "It is a link. Links are not followed.", SKIPPED)
        with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as handle:
            before = os.fstat(handle.fileno())
            if not stat.S_ISREG(before.st_mode):
                raise Skip("bad-request", "It is not an ordinary file.", SKIPPED)
            if before.st_size > FILE_LIMIT:
                raise Skip("too-big", "This file is over 50 MB.", SKIPPED)
            data = handle.read(FILE_LIMIT + 1)
            after = os.fstat(handle.fileno())
    except FileNotFoundError:
        raise Busy
    except OSError as error:
        raise Skip("unavailable", f"It cannot be read: {error.strerror}.", SKIPPED)
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or len(data) != after.st_size:
        raise Busy
    return data, datetime.fromtimestamp(after.st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def as_words(data):
    try:
        if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            return data.decode("utf-16")
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise Skip("bad-request", "It is not UTF-8 text. Save it as UTF-8.", SKIPPED)
    if "\0" in text:
        raise Skip("bad-request", "It is not text, whatever its name says.", SKIPPED)
    return text


def pdf_words(copy):
    if not shutil.which("pdftotext"):
        raise Skip("unavailable", "The program pdftotext is not on this computer, so PDF files cannot be read.", NEEDS_TOOL)
    out = copy + ".words"
    try:
        done = subprocess.run(["pdftotext", "-q", "-enc", "UTF-8", copy, out], stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        if done.returncode:
            raise Skip("bad-request", "pdftotext could not read this PDF. It may be locked or damaged.", SKIPPED)
        with open(out, "rb") as handle:
            return handle.read(TEXT_LIMIT + 1).decode("utf-8", "replace").replace("\f", "\n").strip("\n")
    except subprocess.TimeoutExpired:
        raise Skip("too-slow", "This PDF took too long to read.", SKIPPED)
    except FileNotFoundError:
        raise Skip("bad-request", "pdftotext gave no words for this PDF.", SKIPPED)
    finally:
        if os.path.exists(out):
            os.unlink(out)


class _Words(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self.hidden = [], 0

    def handle_starttag(self, tag, attrs):
        self.hidden += tag in ("script", "style")
        if tag in ("p", "br", "div", "tr", "li", "h1", "h2", "h3"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        self.hidden -= tag in ("script", "style") and self.hidden > 0

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def mail(data):
    """(title, words, sent date or None, extra) of a saved email."""
    try:
        message = email.message_from_bytes(data, policy=email.policy.default)
        if not any(message[name] for name in ("from", "to", "subject", "date", "message-id", "received")):
            raise Skip("bad-request", "It is not a saved email.", SKIPPED)
        body = message.get_body(("plain", "html"))
        try:
            words = body.get_content() if body else ""
        except (LookupError, UnicodeError):
            words = (body.get_payload(decode=True) or b"").decode("utf-8", "replace")
        if body and body.get_content_type() == "text/html":
            parser = _Words()
            parser.feed(words)
            words = "\n".join(filter(None, (" ".join(line.split()) for line in "".join(parser.parts).splitlines())))
        sent = getattr(message["date"], "datetime", None)
        extra = {key: clean(message[name]) for key, name in (("from", "from"), ("to", "to"), ("cc", "cc"), ("message_id", "message-id")) if message[name]}
        inside = [clean(part.get_filename() or "file without a name") for part in message.iter_attachments()]
        if inside:
            extra["files_inside"] = inside[:200]
        return clean(message["subject"] or ""), clean(words), sent.isoformat() if sent else None, extra
    except Skip:
        raise
    except Exception:  # the email reader of Python fails in many ways on broken mail
        raise Skip("bad-request", "This email is damaged and cannot be read.", SKIPPED)


def make_item(source, root, path, number):
    """Turn one file into an item, or raise Skip or Busy."""
    kind = PurePosixPath(path).suffix.lower()
    if kind not in TEXT and kind not in (".pdf", ".eml") and not os.path.islink(os.path.join(root, path)):
        raise Skip("bad-request", "This kind of file is not supported.", SKIPPED)
    data, modified = read(root, path)
    title, created, extra, files = PurePosixPath(path).stem, None, {}, []
    if kind in TEXT:
        text = as_words(data)
        heading = next((line[2:].strip("# ").strip() for line in text[:5000].splitlines()[:20] if line.startswith("# ")), "")
        title = heading[:200] or title
    else:
        os.makedirs("out", exist_ok=True)
        copy = f"out/{number}{kind}"
        with open(copy, "wb") as handle:
            handle.write(data)
        try:
            if kind == ".pdf":
                text = pdf_words(copy)
                if not text.strip():
                    extra["note"] = "No words were found in this PDF. It may hold only pictures."
            else:
                subject, text, created, extra = mail(data)
                title = subject or title
        except Skip:
            os.unlink(copy)
            raise
        files.append({"name": PurePosixPath(path).name, "type": "application/pdf" if kind == ".pdf" else "message/rfc822", "bytes": len(data), "file": copy})
    if len(text.encode()) > TEXT_LIMIT:
        raise Skip("too-big", "This file has over 5 MB of text.", SKIPPED)
    parts = [sha(text.encode()), [[each["name"], sha(data)] for each in files]]
    return {
        "format": 1, "source": source, "source_id": path, "title": title, "status": "present", "created": created, "modified": modified,
        "content_type": TEXT.get(kind) or files[0]["type"], "text": text, "attachments": files, "link": path, "labels": [], "extra": extra,
        "fingerprint": "sha256:" + sha(json.dumps(parts, separators=(",", ":")).encode()),
    }


def problem(path, error):
    return {"source_id": path, "error": error.args[0], "say": error.args[1]}


def pull(request, root):
    old = json.loads(request["bookmark"]) if request.get("bookmark") else {"seen": {}}
    seen = old["seen"]
    now, problems, closed = look(root)
    if seen and not now and not closed:
        raise ValueError("The folder is empty now, but it was not before. Is the disk connected? Nothing was changed.")
    has_tool = bool(shutil.which("pdftotext"))

    def is_new(path):
        sign = seen.get(path, "")
        return sign.rstrip(SKIPPED + NEEDS_TOOL) != now[path] or (sign.endswith(NEEDS_TOOL) and has_tool)

    # These cannot be put in the bookmark, so they are listed once in each pull.
    items, problems = [], [] if old.get("busy") else problems[:BATCH]
    todo = sorted(path for path in now if is_new(path))
    lost = sorted(path for path in seen if path not in now and not any(path.startswith(folder) for folder in closed))
    words = size = 0
    stop, more = time.monotonic() + BATCH_SECONDS, False
    for number, path in enumerate(todo + lost):
        if len(items) >= BATCH or len(problems) >= 2 * BATCH or words > BATCH_TEXT or size > BATCH_FILES or time.monotonic() > stop:
            more = True
            break
        if path not in now:
            if not seen.pop(path).endswith((SKIPPED, NEEDS_TOOL)):
                items.append({"format": 1, "source": request["source"], "source_id": path, "title": PurePosixPath(path).name, "status": "gone", "content_type": "text/plain"})
            continue
        try:
            item = make_item(request["source"], root, path, number)
        except Busy:
            continue
        except Skip as error:
            problems.append(problem(path, error))
            seen[path] = now[path] + error.args[2]
            continue
        items.append(item)
        seen[path] = now[path]
        words += len(item["text"].encode())
        size += sum(each["bytes"] for each in item["attachments"])
    mark = {"seen": seen, **({"busy": True} if more else {})}
    return {"items": items, "problems": problems, "next_bookmark": json.dumps(mark, ensure_ascii=False, separators=(",", ":")), "more": more}


def preview(request, root):
    items, problems = [], []
    now, _, _ = look(root)
    for number, path in enumerate(sorted(now)):
        if len(items) == 10 or len(problems) == 50:
            break
        try:
            items.append(make_item(request["source"], root, path, number))
        except Busy:
            continue
        except Skip as error:
            problems.append(problem(path, error))
    return {"items": items, "problems": problems}


def check(root):
    now, problems, _ = look(root)
    kinds = [PurePosixPath(path).suffix.lower() for path in now]
    pdfs, can = kinds.count(".pdf"), sum(kind in TEXT or kind in (".pdf", ".eml") for kind in kinds)
    say = f"This folder holds {can} file(s) of a kind I can read, and {len(kinds) - can + len(problems)} other(s)."
    if pdfs and not shutil.which("pdftotext"):
        say += f" But {pdfs} of them are PDF files, and the program pdftotext is not on this computer, so those will be skipped."
    return {"say": say}


def main():
    request = json.loads(sys.stdin.readline())
    try:
        if request["do"] == "describe":
            answer = {"reads": "Text, Markdown, PDF and saved email files in one folder.", "leaves": "Nothing."}
        else:
            root = request["settings"]["folder"]
            answer = check(root) if request["do"] == "check" else preview(request, root) if request["do"] == "preview" else pull(request, root)
        reply = {"ok": True, **answer}
    except OSError as error:
        reply = {"ok": False, "error": "unavailable", "say": f"The folder cannot be read: {error.strerror}."}
    except ValueError as error:
        reply = {"ok": False, "error": "unavailable", "say": str(error)}
    print(json.dumps({"v": 1, "id": request["id"], **reply}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
