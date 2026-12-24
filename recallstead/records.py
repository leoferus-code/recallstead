"""The records database: everything that is not a note but must not be lost.

It holds the review tray, decisions, bookmarks, marks, trusted sources and
the activity list. The activity list never holds words from notes.
"""

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .errors import Problem
from .files import TEMP_PREFIX, TEMP_SUFFIX, sync_folder

VERSION = 1

SCHEMA = """
-- What the core last knew about each note. state: active, archived, missing.
CREATE TABLE notes (
    id TEXT PRIMARY KEY, path TEXT NOT NULL, hash TEXT NOT NULL,
    stat TEXT NOT NULL, state TEXT NOT NULL);
-- "Keep from assistant". kind: note, label, collection, source.
CREATE TABLE marks (kind TEXT, value TEXT, shown TEXT, PRIMARY KEY (kind, value));
-- Which note an accepted item became. Hashes only, no words.
CREATE TABLE source_items (
    source TEXT, source_id TEXT, note_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
    text_hash TEXT NOT NULL, title_hash TEXT NOT NULL, empty INTEGER NOT NULL,
    gone INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (source, source_id));
CREATE INDEX source_items_note ON source_items (note_id);
-- Rejected content. item is a hash of the source's own id for it.
CREATE TABLE rejections (
    source TEXT, item TEXT, fingerprint TEXT, empty INTEGER NOT NULL,
    PRIMARY KEY (source, item, fingerprint));
-- status: waiting, later, held, accepting, accepted, rejected, replaced.
CREATE TABLE tray (
    id TEXT PRIMARY KEY, received TEXT NOT NULL, source TEXT NOT NULL,
    source_id TEXT NOT NULL, fingerprint TEXT NOT NULL, empty INTEGER NOT NULL,
    kind TEXT NOT NULL, status TEXT NOT NULL, prior_status TEXT,
    item TEXT NOT NULL, files TEXT NOT NULL, reason TEXT NOT NULL,
    note_id TEXT, new_id TEXT, earlier_tray_id TEXT, answer TEXT,
    activity_id INTEGER);
CREATE INDEX tray_item ON tray (source, source_id);
CREATE TABLE trusted (source TEXT PRIMARY KEY);
CREATE TABLE bookmarks (source TEXT PRIMARY KEY, value TEXT NOT NULL, saved TEXT NOT NULL);
CREATE TABLE activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, action TEXT NOT NULL,
    detail TEXT NOT NULL, steps TEXT, undone TEXT);
-- Confirmed deletions that still have to finish, in case of a crash.
CREATE TABLE deleting (note_id TEXT PRIMARY KEY);
"""


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Records:
    def __init__(self, path):
        path = Path(path)
        if path.is_symlink() or not path.is_file():
            raise Problem(
                f"The records file is missing: {path}\n"
                "It holds your privacy marks and decisions, so nothing was opened. "
                "Restore it from a backup. Your notes are still readable in the notes folder."
            )
        self.db = sqlite3.connect(path, isolation_level=None, timeout=10)
        self.db.row_factory = sqlite3.Row
        try:
            # Overwrite deleted rows, so deleted words do not linger in the file.
            self.db.execute("PRAGMA secure_delete = ON")
            self.db.execute("PRAGMA synchronous = FULL")
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
        except sqlite3.DatabaseError as error:
            self.db.close()
            raise Problem(
                f"The records file is damaged: {path} ({error}).\n"
                "Restore it from a backup. Your notes are still readable in the notes folder."
            )
        if version != VERSION:
            self.db.close()
            raise Problem(
                f"The records file has version {version}, and this program knows version {VERSION}. "
                "Use the matching Recallstead version."
            )

    @staticmethod
    def create(path):
        """Make an empty records file. It appears complete or not at all."""
        path = Path(path)
        temp = path.parent / f"{TEMP_PREFIX}records{TEMP_SUFFIX}"
        temp.unlink(missing_ok=True)
        os.close(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        db = sqlite3.connect(temp)
        db.executescript(f"BEGIN; {SCHEMA} PRAGMA user_version = {VERSION}; COMMIT;")
        db.close()
        os.replace(temp, path)
        sync_folder(path.parent)

    def close(self):
        self.db.close()

    @contextmanager
    def change(self):
        """A group of changes that all happen or all do not. May be nested."""
        if self.db.in_transaction:
            yield
            return
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self._commit()

    def _commit(self):
        self.db.execute("COMMIT")

    def run(self, sql, *values):
        return self.db.execute(sql, values)

    def one(self, sql, *values):
        return self.db.execute(sql, values).fetchone()

    def all(self, sql, *values):
        return self.db.execute(sql, values).fetchall()

    # The activity list. `detail` must never hold words from a note.

    def log(self, action, detail="", steps=None):
        """Add a line. `steps` is a list when the action can be undone."""
        steps = None if steps is None else json.dumps(steps)
        return self.run(
            "INSERT INTO activity (at, action, detail, steps) VALUES (?, ?, ?, ?)", now(), action, detail, steps
        ).lastrowid

    def add_steps(self, activity_id, new):
        """Add steps to a line, all in one go: the list can be long."""
        row = self.one("SELECT steps FROM activity WHERE id = ?", activity_id)
        if row and new:
            steps = json.loads(row["steps"] or "[]") + new
            self.run("UPDATE activity SET steps = ? WHERE id = ?", json.dumps(steps), activity_id)

    def forget_old_activity(self, days):
        """Drop old lines, and decided tray items that can no longer be undone."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self.change():
            self.run(
                "DELETE FROM activity WHERE at < ? AND id NOT IN "
                "(SELECT activity_id FROM tray WHERE status = 'accepting')",
                cutoff,
            )
            self.run(
                "DELETE FROM tray WHERE status IN ('accepted', 'rejected', 'replaced') "
                "AND (activity_id IS NULL OR activity_id NOT IN (SELECT id FROM activity))"
            )
