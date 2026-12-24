"""Notes as plain files: reading, saving, history, archive and deletion.

The order of steps in every save is: old version to history, new file in
place, last known copy, records. A crash between any two steps leaves the
file whole, and the next scan() finishes the bookkeeping.

Many notes are saved in groups. A group goes through the same steps, but all
its notes take each step together, because waiting for the disk is slow.
"""

import hashlib
import os
import re
import secrets
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

from . import files
from .errors import ChangedMeanwhile, Problem
from .header import Header, Unclear, day_of, join, split
from .privacy import FLAG

NOTE_LIMIT = 20_000_000
GROUP = 250
GROUP_BYTES = 50_000_000
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
MY_FIELD = re.compile(r"my\.[^\W\d][\w-]*")
_LINK = re.compile(r"\[\[([A-Za-z0-9][A-Za-z0-9_-]{0,63})(?:\|[^\[\]\n]*)?\]\]")
DATES = ("added", "created", "updated", "due")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def today():
    return date.today().isoformat()


def one_line(text):
    return " ".join(text.split())


@dataclass(frozen=True)
class Note:
    id: str
    path: str      # inside the notes folder
    state: str     # active, archived or missing
    version: str   # hash of the whole file
    header: Header
    text: str

    @property
    def title(self):
        return self.header.words("title") or Path(self.path).stem

    def facts(self):
        """The facts that rules, such as a mind map, may use."""
        header, facts = self.header, {"title": self.title, "text": self.text}
        try:
            facts["label"] = header.list("labels")
        except Unclear:
            facts["label"] = []
        for key in ("collection", "source", "type"):
            if header.words(key):
                facts[key] = header.words(key)
        for key in DATES:
            if day_of(header.words(key)):
                facts[key] = day_of(header.words(key))
        try:
            linked = header.list("links_to")
        except Unclear:
            linked = []
        facts["links_to"] = list(dict.fromkeys(linked + _LINK.findall(self.text)))
        for key in header.keys():
            if MY_FIELD.fullmatch(key) and header.words(key) is not None:
                facts[key] = header.words(key)
        return facts


@dataclass
class Change:
    """A note worked out and ready to be written."""

    id: str
    path: str                 # for a new note: the name to try first
    header: Header
    data: bytes
    old: bytes | None = None  # the file now; None for a new note
    earlier: list = field(default_factory=list)  # versions to keep, oldest first
    say: list = field(default_factory=list)
    info: os.stat_result | None = None
    write: files.Write | None = None

    @property
    def version(self):
        return digest(self.data)


def grouped(things, weigh=lambda thing: 0, keys=lambda thing: ()):
    """Cut a list into groups that are saved together.

    Two things with a key in common never share a group, because the second
    must see what the first one did.
    """
    group, bytes_, used = [], 0, set()
    for thing in things:
        weight, own = weigh(thing), set(keys(thing))
        if group and (len(group) >= GROUP or bytes_ + weight > GROUP_BYTES or used & own):
            yield group
            group, bytes_, used = [], 0, set()
        group.append(thing)
        bytes_ += weight
        used |= own
    if group:
        yield group


@dataclass
class _Found:
    path: str
    data: bytes
    info: os.stat_result
    header: Header | None
    text: str
    id: str | None


class Notes:
    def __init__(self, brain, records, privacy):
        self.folder = brain / "notes"
        self.history = brain / "history"
        self.originals = brain / "originals"
        self.records = records
        self.privacy = privacy
        self.problems = []  # (path, what is wrong), renewed by each scan
        self.notices = []   # things the owner should be told, until shown
        self._given = set()  # ids handed out, perhaps not saved yet

    # ---- Looking at the files -------------------------------------------

    def scan(self):
        """Compare the notes folder with what we knew, and accept what changed."""
        self.problems = []
        rows = {row["id"]: row for row in self.records.all("SELECT * FROM notes")}
        # Two notes can have the same last path; the one that is still there wins.
        by_path = {row["path"]: row for row in sorted(rows.values(), key=lambda r: r["state"] != "missing")}
        seen, found, closed = set(), [], []
        for path, info in self._walk("", closed):
            row = by_path.get(path)
            if row and row["state"] != "missing" and row["stat"] and row["stat"] == _stat_key(info):
                seen.add(row["id"])
                continue
            try:
                found.append(self._look(path))
            except FileNotFoundError:
                pass  # removed while we were looking; the next scan will see
            except (Problem, OSError, UnicodeError) as error:
                self.problems.append((path, _why(error)))
                if row:
                    seen.add(row["id"])  # it is there, so it is not missing

        declared = Counter(item.id for item in found)

        def oldest_first(item):
            row = rows.get(item.id)
            at_home = bool(row) and row["path"] == item.path
            return not at_home, item.info.st_mtime_ns, item.path

        chosen, headers = [], {}
        for item in sorted(found, key=oldest_first):
            here = by_path.get(item.path)
            note_id, copy_of = item.id, None
            if here and here["id"] not in seen and not declared[here["id"]] and note_id not in rows:
                note_id = here["id"]  # the id line was lost or altered; the place tells us
            elif note_id in seen:
                note_id, copy_of = None, note_id
            if note_id is None and copy_of is None:
                note_id = self._lost_header(item, [i for i in rows if i not in seen and not declared[i]])
            note_id = note_id or self.new_id()
            seen.add(note_id)
            chosen.append((item, note_id, copy_of))

        for group in grouped(chosen, weigh=lambda entry: 3 * len(entry[0].data)):
            # Marks are recorded before any file changes. Files that failed
            # are still being written by someone; the next scan looks again.
            with self.records.change():
                changes = [self._accept(item, note_id, rows.get(note_id), copy_of, headers) for item, note_id, copy_of in group]
            self.save_changes(changes)

        with self.records.change():
            for row in rows.values():
                hidden = any(row["path"].startswith(folder) for folder in closed)
                if row["id"] not in seen and row["state"] != "missing" and not hidden:
                    self.records.run("UPDATE notes SET state = 'missing', stat = '' WHERE id = ?", row["id"])
                    self._tell(f"The file of note {row['id']} is gone. The note is in the archive list and can be brought back.")

    def _walk(self, folder, closed):
        """Yield (path, stat) for each Markdown file. Links are never followed."""
        try:
            entries = sorted(os.scandir(self.folder / folder), key=lambda entry: entry.name)
        except OSError as error:
            if not folder:
                raise Problem(f"The notes folder cannot be read: {error.strerror}. Check {self.folder}.")
            self.problems.append((folder, _why(error)))
            closed.append(folder)
            return
        for entry in entries:
            path = folder + entry.name
            if files.is_temp(entry.name):
                os.unlink(entry.path)  # left by a crash; the real file is whole
            elif entry.name.startswith("."):
                continue  # other programs keep their own things in hidden files
            elif entry.is_symlink():
                self.problems.append((path, "It is a link. Links are not followed. Put the real file here instead."))
            elif entry.is_dir():
                yield from self._walk(path + "/", closed)
            elif not entry.name.lower().endswith(".md"):
                self.problems.append((path, "It is not a Markdown (.md) file, so it is not a note. It was left alone."))
            else:
                try:
                    yield path, entry.stat(follow_symlinks=False)
                except FileNotFoundError:
                    pass

    def _look(self, path):
        path.encode()  # a name that is not UTF-8 cannot be recorded
        files.inside(self.folder, path)
        data, info = files.read_file(self.folder / path, NOTE_LIMIT)
        header, text = split(data.decode("utf-8"))
        note_id = None
        if header:
            if header.has("format") and header.words("format") != "1":
                raise Problem("Its header has a format this program does not know. It was left alone and is not shared.")
            note_id = header.words("id")
            if note_id is not None and not _ID.fullmatch(note_id):
                note_id = None
        return _Found(path, data, info, header, text, note_id)

    def _lost_header(self, item, candidates):
        """A file moved and stripped of its header is still the same note."""
        if item.header or not item.text.strip():
            return None
        for note_id in candidates:
            known = self._known(note_id)
            if known and split(known.decode("utf-8"))[1] == item.text:
                return note_id
        return None

    def _accept(self, item, note_id, row, copy_of, headers):
        """Work out how to take in a file that is new, moved, or edited elsewhere.

        `headers` collects the headers of this scan, for copies of new notes.
        """
        known = self._known(note_id) if row else None
        before = split(known.decode("utf-8"))[0] if known else None
        header = item.header.copy() if item.header else Header(newline="\r\n" if "\r\n" in item.text else "\n")
        say = []

        if header.words("id") != note_id:
            header.set("id", note_id)
            if copy_of:
                say.append(f"Two files had the id {copy_of}. The newer one now has the id {note_id}.")
            elif row:
                say.append(f"Note {note_id} had lost its id in another program. The id was put back.")
        for key, value in (("format", 1), ("title", _first_title(item)), ("added", today())):
            if not header.has(key):
                header.set(key, (before.words(key) if before and key != "format" else None) or value)
        header = _in_order(header) if not item.header else header

        with self.records.change():
            if copy_of:
                original = headers.get(copy_of) or split((self._known(copy_of) or b"").decode("utf-8"))[0]
                if original and self.privacy.reasons(copy_of, original):
                    self.privacy.add("note", note_id)
            say += self._put_back_mark(note_id, before, header)
        was_archived = before.flag("archived") if before else bool(row) and row["state"] == "archived"
        if was_archived and not header.flag("archived"):
            header.set("archived", True)
            say.append(f"Note {note_id} had lost its archive line. It was put back.")

        data = join(header, item.text).encode("utf-8") if header.lines != getattr(item.header, "lines", None) else item.data
        headers[note_id] = header
        change = Change(note_id, item.path, header, data, old=item.data, say=say)
        if known and row["hash"] != digest(item.data):
            change.earlier.append(known)
        if data != item.data:
            change.earlier.append(item.data)
        else:
            change.info = item.info
        return change

    def _put_back_mark(self, note_id, before, header):
        """Make sure an edit elsewhere can add protection but not remove it."""
        if self.privacy.has("note", note_id):
            if header.flag(FLAG) and FLAG not in header.unclear([FLAG]):
                return []
        elif header.flag(FLAG):
            self.privacy.add("note", note_id)
            return []
        elif not before or not self.privacy.reasons(note_id, before) or self.privacy.reasons(note_id, header):
            return []
        # Also here: a marked label or collection was edited away.
        self.privacy.add("note", note_id)
        header.set(FLAG, True)
        return [f"Note {note_id} would have lost its 'keep from assistant' mark. The mark was put on the note itself."]

    # ---- Reading ---------------------------------------------------------

    def new_id(self):
        while True:
            note_id = "n-" + secrets.token_hex(4)
            if note_id not in self._given and not self._row(note_id) and not (self.history / note_id).exists():
                self._given.add(note_id)
                return note_id

    def exists(self, note_id):
        return self._row(note_id) is not None

    def version(self, note_id):
        return self._row(note_id)["hash"]

    def _row(self, note_id):
        return self.records.one("SELECT * FROM notes WHERE id = ?", note_id)

    def _known(self, note_id):
        try:
            return files.read_file(self.history / note_id / "known.md")[0]
        except FileNotFoundError:
            return None

    def _note(self, row, data):
        header, text = split(data.decode("utf-8"))
        return Note(row["id"], row["path"], row["state"], row["hash"], header or Header(), text)

    def get(self, note_id):
        """Read one note, whatever its state. For the owner only."""
        row = self._row(note_id)
        if not row:
            raise Problem(f"There is no note with the id {note_id!r}. 'recallstead list' shows the ids.")
        if row["state"] == "missing":
            data = self._known(note_id)
            if data is None:
                raise Problem(f"The file of note {note_id} is gone and no copy is left in history. Look in a backup.")
            return self._note(row, data)
        return self._note(row, self._read_exact(row))

    def _read_exact(self, row):
        """Read a note file, only if it is still the version we know."""
        try:
            data = files.read_file(files.inside(self.folder, row["path"]), NOTE_LIMIT)[0]
        except (OSError, Problem):
            data = None
        if data is None or digest(data) != row["hash"]:
            raise ChangedMeanwhile(f"Note {row['id']} cannot be read or was just changed by another program. Run 'recallstead check', then try again.")
        return data

    def active(self):
        """All notes that are not archived, missing or unreadable."""
        for row in self.records.all("SELECT * FROM notes WHERE state = 'active' ORDER BY path"):
            try:
                yield self._note(row, self._read_exact(row))
            except ChangedMeanwhile:
                continue

    def rows(self, archived=False):
        where = "state != 'active'" if archived else "state = 'active'"
        return self.records.all(f"SELECT * FROM notes WHERE {where} ORDER BY path")

    # ---- Saving ----------------------------------------------------------

    def write(self, changes, more=()):
        """Put a group of changes, and `more` files, on disk. Returns {id: error}.

        record() must follow, in the transaction that belongs to the change.
        """
        writes, taken = list(more), {}
        for change in changes:
            versions = self.versions(change.id)
            number = int(versions[-1].name.split("-")[0]) if versions else 0
            last = files.read_file(versions[-1])[0] if versions else None
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            for data in change.earlier:
                if data != last:
                    number, last = number + 1, data
                    writes.append(files.Write(change.id, 0, self.history / change.id / f"{number:04d}-{stamp}.md", data))
            if change.old is None:
                names = self._free_names(change.path, taken)
                change.write = files.Write(change.id, 1, next(names), change.data, other_names=names)
                writes.append(change.write)
            elif change.data != change.old:
                writes.append(files.Write(change.id, 1, files.inside(self.folder, change.path), change.data, expected=change.old))
            if self._known(change.id) != change.data:
                writes.append(files.Write(change.id, 2, self.history / change.id / "known.md", change.data))
        return files.write_together(writes)

    def _free_names(self, name, taken):
        """Paths for a new note: Name.md, Name 2.md, and so on."""
        while True:
            taken[name] = number = taken.get(name, 0) + 1
            path = files.inside(self.folder, f"{name}.md" if number == 1 else f"{name} {number}.md")
            if not os.path.lexists(path):
                yield path

    def record(self, changes):
        """Note in the records what write() put on disk."""
        for change in changes:
            if change.write:
                change.path = change.write.path.relative_to(self.folder).as_posix()
            self.records.run(
                "INSERT OR REPLACE INTO notes VALUES (?, ?, ?, ?, ?)",
                change.id, change.path, change.version, _stat_key(change.info) if change.info else "",
                "archived" if change.header.flag("archived") else "active",
            )
            for line in change.say:
                self._tell(line)

    def save_changes(self, changes):
        """Write and record a group. Returns {id: error} for what was not saved."""
        failed = self.write(changes)
        with self.records.change():
            self.record([change for change in changes if change.id not in failed])
        return failed

    def _save_one(self, change):
        for error in self.save_changes([change]).values():
            raise error
        return self.get(change.id)

    def create(self, title, text, fields=None, note_id=None, private=False):
        """Save a new note and return it. With a note_id, doing it twice is safe."""
        if note_id and self._row(note_id):
            return self.get(note_id)
        change = self.plan_create(title, text, fields, note_id or self.new_id(), private)
        if change.header.flag(FLAG):
            self.privacy.add("note", change.id)
        return self._save_one(change)

    def plan_create(self, title, text, fields, note_id, private=False):
        header = Header()
        for key, value in {"format": 1, "id": note_id, "title": one_line(title) or "Untitled", "added": today(), **(fields or {})}.items():
            if value not in (None, "", []):
                header.set(key, value)
        if private:
            header.set(FLAG, True)
        return Change(note_id, files.safe_name(header.words("title"), "note"), header, _encode(header, text))

    def edit(self, base, text):
        """Save new words for a note that the owner opened as `base`.

        If the note changed in the meantime, nothing is overwritten: the new
        words become a second note. Returns (note, second note or None).
        """
        self.scan()
        current = self.get(base.id)
        if text in (current.text, base.text):
            return current, None
        if current.state != "active" or current.text != base.text:
            return current, self._second_version(base, text)
        header = current.header.copy()
        header.set("updated", today())
        return self._save(current, header, text), None

    def _second_version(self, base, text):
        note_id = self.new_id()
        header = base.header.copy()
        header.set("id", note_id)
        header.set("title", f"{base.title} (other version)")
        header.set("clash_with", base.id)
        header.set("archived", None)
        if self.privacy.reasons(base.id, base.header) or self.privacy.has("note", base.id):
            self.privacy.add("note", note_id)
            header.set(FLAG, True)
        say = [f"Note {base.id} was changed in two places. The other version is note {note_id}."]
        return self._save_one(Change(note_id, files.safe_name(header.words("title"), "note"), header, _encode(header, text), say=say))

    def clashes(self):
        """Pairs (note id, second version) that wait for the owner's choice."""
        return [(n.header.words("clash_with"), n) for n in self.active() if n.header.words("clash_with")]

    def settle(self, second_id, keep):
        """End a clash. keep: first, second or both. Nothing is deleted."""
        second = self.get(second_id)
        first_id = second.header.words("clash_with")
        if not first_id or second.state != "active":
            raise Problem(f"Note {second_id} is not a second version. 'recallstead clashes' lists them.")
        if keep == "second":
            first = self.need_active(first_id)
            header = first.header.copy()
            header.set("updated", today())
            self._save(first, header, second.text)
        header = second.header.copy()
        header.set("clash_with", None)
        if keep != "both":
            header.set("archived", True)
        self._save(second, header, second.text)

    def change(self, note_id, fields):
        """Set header fields. A value of None removes the field."""
        note = self.need_active(note_id)
        header = note.header.copy()
        for key, value in fields.items():
            header.set(key, value)
        return self._save(note, header, note.text)

    def replace_text(self, note, text, fields):
        return self._save_one(self.plan_replace(note, text, fields))

    def plan_replace(self, note, text, fields):
        header = note.header.copy()
        for key, value in fields.items():
            header.set(key, value)
        return self.plan_save(note, header, text)

    def rename(self, note_id, title):
        """Give a note a new title, and its file a matching name."""
        if not one_line(title):
            raise Problem("A title needs at least one letter or number.")
        note = self.change(note_id, {"title": one_line(title), "updated": today()})
        folder, slash, _ = note.path.rpartition("/")
        return self._move(note, folder + slash, files.safe_name(note.title, "note"))

    def move(self, note_id, folder):
        """Move a note to another folder inside the notes folder."""
        note = self.need_active(note_id)
        folder = "" if folder in ("", ".", "/") else folder.rstrip("/") + "/"
        if folder:
            files.make_folder(files.inside(self.folder, folder[:-1]))
        return self._move(note, folder, Path(note.path).name[:-3])

    def _move(self, note, folder, name):
        number, target = 1, f"{folder}{name}.md"
        while target != note.path and os.path.lexists(files.inside(self.folder, target)):
            number += 1
            target = f"{folder}{name} {number}.md"
        if target != note.path:
            old, new = files.inside(self.folder, note.path), files.inside(self.folder, target)
            os.rename(old, new)
            files.sync_folder(new.parent)
            files.sync_folder(old.parent)
            self.records.run("UPDATE notes SET path = ?, stat = '' WHERE id = ?", target, note.id)
        return self.get(note.id)

    def set_mark(self, note_id):
        # Records first: a crash in between leaves the note protected.
        note = self.get(note_id)
        self.privacy.add("note", note_id)
        if note.state != "missing":
            header = note.header.copy()
            header.set(FLAG, True)
            self._save(note, header, note.text)

    def clear_mark(self, note_id):
        # File first: a crash in between leaves the note protected.
        note = self.get(note_id)
        if note.state == "missing":
            raise Problem(f"The file of note {note_id} is gone. Bring the note back first, then remove the mark.")
        header = note.header.copy()
        header.set(FLAG, None)
        self._save(note, header, note.text)
        self.privacy.remove("note", note_id)

    def need_active(self, note_id):
        note = self.get(note_id)
        if note.state != "active":
            raise Problem(f"Note {note_id} is in the archive list. Bring it back first: recallstead bring-back {note_id}")
        return note

    def _save(self, note, header, text):
        """Replace a note file, after its old version is safe in history."""
        return self._save_one(self.plan_save(note, header, text))

    def plan_save(self, note, header, text):
        old = self._read_exact(self._row(note.id))
        if digest(old) != note.version:
            raise ChangedMeanwhile(f"Note {note.id} was just changed by another program. Nothing was saved. Try again.")
        data = _encode(header, text)
        return Change(note.id, note.path, header, data, old=old, earlier=[old] if data != old else [])

    def _tell(self, line):
        self.notices.append(line)
        self.records.log("noticed", line)

    # ---- History ---------------------------------------------------------

    def versions(self, note_id):
        """Earlier versions, oldest first, as paths."""
        return sorted((self.history / note_id).glob("[0-9]*.md"), key=lambda p: int(p.name.split("-")[0]))

    def read_version(self, note_id, number):
        for path in self.versions(note_id):
            if int(path.name.split("-")[0]) == number:
                return files.read_file(path)[0]
        raise Problem(f"Note {note_id} has no version {number}. 'recallstead history {note_id}' lists them.")

    def bring_back_words(self, note_id, number):
        """Use the words of an earlier version. The header stays as it is now."""
        note = self.need_active(note_id)
        text = split(self.read_version(note_id, number).decode("utf-8"))[1]
        header = note.header.copy()
        header.set("updated", today())
        return self._save(note, header, text)

    def plan_restore(self, note_id, expected, earlier):
        """Put back the whole file whose hash is `earlier`. Used by undo."""
        row = self._row(note_id)
        if not row or row["hash"] != expected or row["state"] == "missing":
            raise Problem(f"Note {note_id} was changed since then, so it was left as it is.")
        for path in reversed(self.versions(note_id)):
            data = files.read_file(path)[0]
            if digest(data) == earlier:
                header, text = split(data.decode("utf-8"))
                return self.plan_save(self.get(note_id), header, text)
        raise Problem(f"The earlier version of note {note_id} is not in history, so it was left as it is.")

    # ---- Archive and deletion --------------------------------------------

    def archive(self, note_id):
        return self._save_one(self.plan_archive(note_id))

    def plan_archive(self, note_id):
        note = self.need_active(note_id)
        return self.plan_replace(note, note.text, {"archived": True})

    def bring_back(self, note_id):
        """Return an archived note, or one whose file was deleted elsewhere."""
        return self._save_one(self.plan_bring_back(note_id))

    def plan_bring_back(self, note_id):
        note = self.get(note_id)
        if note.state == "active":
            raise Problem(f"Note {note_id} is not in the archive list.")
        header = note.header.copy()
        header.set("archived", None)
        if note.state == "archived":
            return self.plan_save(note, header, note.text)
        if self.privacy.has("note", note_id):
            header.set(FLAG, True)
        return Change(note_id, files.safe_name(note.title, "note"), header, _encode(header, note.text))

    def plan_delete(self, note_ids):
        """What deleting forever would remove: a list of (note, lines)."""
        self.scan()
        plan = []
        for note_id in dict.fromkeys(note_ids):
            note = self.get(note_id)
            lines = [f"the note file: notes/{note.path}"] if note.state != "missing" else []
            originals = [p for p in (self.originals / note_id).rglob("*") if p.is_file()]
            waiting = self.records.one("SELECT count(*) FROM tray WHERE note_id = ? OR new_id = ?", note_id, note_id)[0]
            lines += [f"the original: {p.relative_to(self.originals.parent)}" for p in originals]
            lines.append(f"{len(self.versions(note_id))} earlier version(s) and the last known copy, in history")
            if waiting:
                lines.append(f"{waiting} review tray item(s) that belong to it, with their files")
            lines.append("its entries in the search index")
            plan.append((note, lines))
        return plan

    def delete_forever(self, plan, progress=None):
        """Carry out a plan the owner confirmed. It cannot be undone."""
        from .intake import item_key  # intake builds on notes, not the other way round

        for note, _ in plan:
            row = self._row(note.id)
            if not row or row["hash"] != note.version:
                raise Problem(f"Note {note.id} changed after the list was shown. Nothing was deleted. Look at the new list first.")
        with self.records.change():
            for note, _ in plan:
                # Remember a hash of the source item, so the source cannot bring it back.
                known = self.records.all("SELECT source, source_id, fingerprint, empty FROM source_items WHERE note_id = ?", note.id)
                known += self.records.all("SELECT source, source_id, fingerprint, empty FROM tray WHERE note_id = ? OR new_id = ?", note.id, note.id)
                for item in known:
                    self.records.run(
                        "INSERT OR IGNORE INTO rejections VALUES (?, ?, ?, ?)",
                        item["source"], item_key(item["source_id"]), item["fingerprint"], item["empty"],
                    )
                self.records.run("DELETE FROM tray WHERE note_id = ? OR new_id = ?", note.id, note.id)
                self.records.run("INSERT OR IGNORE INTO deleting VALUES (?)", note.id)
            self.records.log("deleted forever", " ".join(note.id for note, _ in plan))
        self.finish_deletions(progress)

    def finish_deletions(self, progress=None):
        """Do the file part of deletions. Safe to repeat after a crash."""
        ids, done = [row[0] for row in self.records.all("SELECT note_id FROM deleting")], 0
        for group in grouped(ids):
            self._finish_deletions(group)
            done += len(group)
            if progress:
                progress(done, len(ids))

    def _finish_deletions(self, ids):
        touched = {self.originals, self.history}
        for note_id in ids:
            row = self._row(note_id)
            if row and row["state"] != "missing":
                try:
                    path = files.inside(self.folder, row["path"])
                    data = files.read_file(path)[0]
                    header = split(data.decode("utf-8"))[0]
                    # Another note may have taken the name since. Check first.
                    if digest(data) == row["hash"] or (header and header.words("id") == note_id):
                        os.unlink(path)
                        touched.add(path.parent)
                except (FileNotFoundError, UnicodeError, Problem):
                    pass
            files.remove_folder(self.originals / note_id, sync=False)
            files.remove_folder(self.history / note_id, sync=False)
        files.sync_folders(touched)
        with self.records.change():
            for note_id in ids:
                self.records.run("DELETE FROM notes WHERE id = ?", note_id)
                self.records.run("DELETE FROM source_items WHERE note_id = ?", note_id)
                self.records.run("DELETE FROM marks WHERE kind = 'note' AND value = ?", note_id)
                self.records.run("DELETE FROM deleting WHERE note_id = ?", note_id)


def _encode(header, text):
    try:
        return join(header, text).encode("utf-8")
    except UnicodeEncodeError:
        raise Problem("The words contain broken characters that cannot be saved. Remove them and try again.")


def _in_order(header):
    """Put the fields of a brand new header in the usual order."""
    order = ["format", "id", "title", "added"]
    header.lines.sort(key=lambda line: order.index(line.split(":")[0]) if line.split(":")[0] in order else 9)
    return header


def _first_title(item):
    for line in item.text[:5000].splitlines()[:20]:
        if line.startswith("# ") and one_line(line[2:].strip("# ")):
            return one_line(line[2:].strip("# "))[:200]
    return one_line(Path(item.path).stem) or "Untitled"


def _stat_key(info):
    """A quick sign that a file is unchanged. Empty when it is too fresh to trust.

    A file changed twice within one clock tick would look the same, so recent
    files are always read again.
    """
    if abs(datetime.now().timestamp() - info.st_ctime) < 2:
        return ""
    return f"{info.st_size}:{info.st_mtime_ns}:{info.st_ctime_ns}:{info.st_ino}"


def _why(error):
    if isinstance(error, UnicodeError):
        return "Its name or words are not UTF-8 text. Save it as UTF-8. It was left alone."
    if isinstance(error, OSError):
        return f"It cannot be read: {error.strerror}."
    return str(error)
