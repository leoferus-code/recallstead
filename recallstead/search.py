"""Word search with SQLite FTS5.

The index lives in the state folder and can always be thrown away: it is
rebuilt from the notes. The owner and the assistant have separate index
files, so marked notes cannot even influence the assistant's scores.
"""

import os
import sqlite3
import unicodedata
from dataclasses import dataclass
from pathlib import Path

PASSAGE = 800  # characters, for text without blank lines

SCHEMA = """
CREATE TABLE indexed (id INTEGER PRIMARY KEY, note_id TEXT UNIQUE NOT NULL, key TEXT NOT NULL);
CREATE VIRTUAL TABLE whole USING fts5(title, labels, words, tokenize = "unicode61 remove_diacritics 2");
CREATE TABLE passages (id INTEGER PRIMARY KEY, note INTEGER NOT NULL, exact TEXT NOT NULL);
CREATE INDEX passages_note ON passages (note);
CREATE VIRTUAL TABLE parts USING fts5(words, tokenize = "unicode61 remove_diacritics 2");
PRAGMA user_version = 1;
"""


@dataclass(frozen=True)
class Hit:
    note_id: str
    passage: str   # an exact piece of the note
    score: float   # higher is better; only useful to compare within one search


def passages(text):
    """Cut text into paragraphs, and long paragraphs into pieces."""
    start = position = 0
    pieces = []
    for line in text.splitlines(keepends=True) + [""]:
        if not line.strip():
            pieces.append((start, position))
            start = position + len(line)
        position += len(line)
    for start, end in pieces:
        while start < end:
            stop = min(end, start + PASSAGE)
            if stop < end:
                space = max(text.rfind(" ", start, stop), text.rfind("\n", start, stop))
                stop = space if space > start else stop
            if text[start:stop].strip():
                yield text[start:stop].strip()
            start = stop


def _terms(query):
    """Turn whatever was typed into quoted words, so nothing is a command."""
    query = unicodedata.normalize("NFC", query.encode("utf-8", "replace").decode("utf-8")).replace("\0", " ")
    words = [word for word in query.split() if any(char.isalnum() for char in word)]
    return ['"' + word.replace('"', '""') + '"' for word in words[:50]]


class Index:
    def __init__(self, path):
        self.path = Path(path)
        self.db = None

    def _open(self):
        if self.db:
            return
        if not self.path.is_file():
            os.close(os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600))
        self.db = sqlite3.connect(self.path, isolation_level=None)
        if self.db.execute("PRAGMA user_version").fetchone()[0] != 1:
            if self.db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:
                raise sqlite3.DatabaseError("unknown index version")
            self.db.executescript(f"BEGIN; {SCHEMA} COMMIT;")

    def close(self):
        if self.db:
            self.db.close()
        self.db = None

    def drop(self):
        """Delete the index files. The next search builds them again."""
        self.close()
        for ending in ("", "-journal"):
            try:
                os.unlink(f"{self.path}{ending}")
            except FileNotFoundError:
                pass

    def sync(self, wanted):
        """Make the index hold exactly these notes.

        `wanted` maps a note id to (key, load). The key changes when the note
        does; load() returns (title, labels, text).
        """
        try:
            self._open()
            self._sync(wanted)
        except sqlite3.DatabaseError:
            self.drop()  # damaged; it only holds copies
            self._open()
            self._sync(wanted)

    def _sync(self, wanted):
        db = self.db
        db.execute("BEGIN IMMEDIATE")
        try:
            have = {note_id: (number, key) for number, note_id, key in db.execute("SELECT id, note_id, key FROM indexed")}
            for note_id, (number, key) in have.items():
                if note_id not in wanted or wanted[note_id][0] != key:
                    db.execute("DELETE FROM whole WHERE rowid = ?", (number,))
                    db.execute("DELETE FROM parts WHERE rowid IN (SELECT id FROM passages WHERE note = ?)", (number,))
                    db.execute("DELETE FROM passages WHERE note = ?", (number,))
                    db.execute("DELETE FROM indexed WHERE id = ?", (number,))
            for note_id, (key, load) in wanted.items():
                if note_id in have and have[note_id][1] == key:
                    continue
                title, labels, text = load()
                number = db.execute("INSERT INTO indexed (note_id, key) VALUES (?, ?)", (note_id, key)).lastrowid
                row = (number, _nfc(title), _nfc("\n".join(labels)), _nfc(text))
                db.execute("INSERT INTO whole (rowid, title, labels, words) VALUES (?, ?, ?, ?)", row)
                for exact in passages(text):
                    part = db.execute("INSERT INTO passages (note, exact) VALUES (?, ?)", (number, exact)).lastrowid
                    db.execute("INSERT INTO parts (rowid, words) VALUES (?, ?)", (part, _nfc(exact)))
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise

    def search(self, query, limit=10):
        """Notes that contain every word, best first, each with one passage."""
        terms = _terms(query)
        if not terms or limit < 1:
            return []
        self._open()
        rows = self.db.execute(
            "SELECT i.id, i.note_id, bm25(whole, 4.0, 2.0, 1.0) AS rank FROM whole JOIN indexed i ON i.id = whole.rowid "
            "WHERE whole MATCH ? ORDER BY rank, i.note_id LIMIT ?",
            (" ".join(terms), limit),
        ).fetchall()
        hits = []
        for number, note_id, rank in rows:
            best = self.db.execute(
                "SELECT p.exact FROM parts JOIN passages p ON p.id = parts.rowid WHERE parts MATCH ? AND p.note = ? "
                "ORDER BY bm25(parts), p.id LIMIT 1",
                (" OR ".join(terms), number),
            ).fetchone() or self.db.execute("SELECT exact FROM passages WHERE note = ? ORDER BY id LIMIT 1", (number,)).fetchone()
            hits.append(Hit(note_id, best[0] if best else "", -rank))
        return hits


def _nfc(text):
    # Accents can be stored in two ways that look the same.
    return unicodedata.normalize("NFC", text)
