"""One open Recallstead: the brain folder, its records, notes and index."""

import fcntl
import json
import os
import time
from pathlib import Path

from . import files
from .box import empty_folder
from .connectors import Connectors
from .errors import Problem
from .intake import Intake
from .mindmap import MindMap
from .modules import Modules
from .notes import Notes, digest, grouped
from .privacy import Privacy, notes_for_assistant
from .records import Records, now
from .search import Index

FOLDERS = ("notes", "originals", "pages", "choices", "records", "records/waiting", "history")
SETTINGS = {"format": 1, "keep_activity_days": 90}


def create(home, new_records=False):
    """Make the brain and state folders inside `home`."""
    home = Path(home).expanduser().absolute()
    brain = home / "brain"
    records = brain / "records" / "records.sqlite"
    if records.exists():
        raise Problem(f"There is already a Recallstead in {home}. Nothing was changed.")
    in_use = any((brain / name).is_dir() and any((brain / name).iterdir()) for name in ("notes", "originals", "history"))
    if in_use and not new_records:
        raise Problem(
            f"{brain} already holds notes, but no records file. If you have a backup, restore records/ from it.\n"
            "Starting with new records keeps the notes, but forgets marks on labels, collections and sources, "
            "and everything you rejected. To do that anyway, add --start-new-records."
        )
    for name in FOLDERS:
        files.make_folder(brain / name)
    files.make_folder(home / "state")
    for folder in (brain, home / "state"):
        files.tighten(folder)
    settings = brain / "choices" / "settings.json"
    if not settings.exists():
        files.write_atomic(settings, (json.dumps(SETTINGS, indent=2) + "\n").encode(), replace=False)
    # Last, so a half-made brain is never taken for a finished one.
    Records.create(records)
    return home


class Brain:
    """Open a brain folder. Only one program at a time can have it open."""

    def __init__(self, home, wait=10):
        self.home = Path(home).expanduser().absolute()
        self.folder, self.state = self.home / "brain", self.home / "state"
        self.records = self._lock = None
        if not self.folder.is_dir():
            raise Problem(f"There is no Recallstead in {self.home}. Make one with: recallstead --home {self.home} init")
        files.make_folder(self.state)  # it is not in backups
        self._take_lock(wait)
        try:
            self._open()
        except BaseException:
            self.close()
            raise

    def _open(self):
        for folder in (self.folder, self.state):
            files.tighten(folder)
        self.records = Records(self.folder / "records" / "records.sqlite")
        for name in FOLDERS:
            folder = self.folder / name
            if folder.is_symlink():
                raise Problem(f"{folder} is a link. Recallstead does not follow links. Put the real folder there.")
            if name == "notes" and not folder.is_dir() and self.records.one("SELECT 1 FROM notes"):
                raise Problem(f"The notes folder is missing: {folder}. Put it back, or restore it from a backup.")
            files.make_folder(folder)  # backups often skip empty folders
        self.privacy = Privacy(self.records)
        self.notes = Notes(self.folder, self.records, self.privacy)
        self.intake = Intake(self.folder, self.records, self.notes)
        self.modules = Modules(self)
        self.connectors = Connectors(self)
        self.map = MindMap(self)
        self._owner_index = Index(self.state / "index-owner.sqlite")
        self._assistant_index = Index(self.state / "index-assistant.sqlite")
        # Finish what a crash interrupted, in this order.
        if self.records.one("SELECT 1 FROM deleting"):
            self.drop_index()
            self.modules.forget_panels()
            self.notes.finish_deletions()
        self.notes.scan()
        self.intake.recover()
        self._clear_leftovers()
        self.records.forget_old_activity(self._setting("keep_activity_days"))
        self.intake._sweep()

    def _take_lock(self, wait):
        self._lock = os.open(self.state / "lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    os.close(self._lock)
                    self._lock = None
                    raise Problem("Another Recallstead program is using this folder. Wait for it to finish, then try again.")
                time.sleep(0.05)

    def _clear_leftovers(self):
        """Remove temporary files that a crash left behind."""
        for area in ("originals", "choices", "records", "history"):
            for path in (self.folder / area).rglob(f"{files.TEMP_PREFIX}*{files.TEMP_SUFFIX}"):
                path.unlink()
        for pattern in ("work-*", "trial-*"):  # of modules; nothing can be running while we hold the lock
            for path in self.state.glob(pattern):
                empty_folder(path)
        self.modules.tidy()

    def _setting(self, name):
        path = self.folder / "choices" / "settings.json"
        try:
            value = json.loads(files.read_file(path)[0])[name]
            if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 36500:
                return value
        except FileNotFoundError:
            return SETTINGS[name]
        except (KeyError, TypeError):
            return SETTINGS[name]
        except ValueError:
            pass
        raise Problem(f"The settings file cannot be used: {path}. {name} must be a whole number of days, 1 or more, in valid JSON.")

    def close(self):
        if self.records:
            self.records.close()
            self.records = None
        for index in (getattr(self, "_owner_index", None), getattr(self, "_assistant_index", None)):
            if index:
                index.close()
        if self._lock is not None:
            os.close(self._lock)
            self._lock = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    # ---- Search ----------------------------------------------------------

    def search(self, query, limit=10):
        """For the owner. Includes marked notes, not archived ones."""
        self.notes.scan()

        def loader(note):
            return lambda: (note.title, note.facts()["label"], note.text)

        self._owner_index.sync({note.id: (note.version, loader(note)) for note in self.notes.active()})
        return self._owner_index.search(query, limit)

    def search_for_assistant(self, query, limit=10):
        """The same search over only the notes the assistant may see."""

        def entry(note):
            content = (note.title, note.facts["label"], note.text)
            return digest(json.dumps(content).encode()), lambda: content

        self._assistant_index.sync({note.id: entry(note) for note in self.notes_for_assistant()})
        return self._assistant_index.search(query, limit)

    def notes_for_assistant(self, ids=None):
        return notes_for_assistant(self.notes, ids)

    def drop_index(self):
        self._owner_index.drop()
        self._assistant_index.drop()

    # ---- Actions that touch several parts --------------------------------

    # Each takes progress(count, total), called now and then, for long jobs.

    def delete_forever(self, plan, progress=None):
        self.drop_index()  # a deleted row can leave traces in an index file
        self.modules.forget_panels()  # they can hold words from the note
        self.notes.delete_forever(plan, progress)
        self.intake._sweep()

    def archive(self, note_ids, progress=None):
        ids = list(dict.fromkeys(note_ids))
        for note_id in ids:
            self.notes.need_active(note_id)  # say so before anything changes
        activity, done, failed = None, 0, {}
        for group in grouped(ids):
            with self.records.change():
                # Listed first, so also after a crash there is a line to undo.
                activity = activity or self.records.log("archived", steps=[])
                self.records.add_steps(activity, [{"did": "archived", "note": note_id} for note_id in group])
            changes = []
            for note_id in group:
                try:
                    changes.append(self.notes.plan_archive(note_id))
                except Problem as error:
                    failed[note_id] = error
            failed.update(self.notes.save_changes(changes))
            done += len(group)
            if progress:
                progress(done, len(ids))
        if failed:
            self._drop_steps(activity, lambda step: step["note"] in failed)
            raise Problem(f"{len(ids) - len(failed)} note(s) archived. Not archived: " + " ".join(str(error) for error in failed.values()))
        return ids

    def _drop_steps(self, activity_id, unwanted):
        steps = json.loads(self.records.one("SELECT steps FROM activity WHERE id = ?", activity_id)["steps"])
        left = [step for step in steps if not unwanted(step)]
        if left:
            self.records.run("UPDATE activity SET steps = ? WHERE id = ?", json.dumps(left), activity_id)
        else:
            self.records.run("DELETE FROM activity WHERE id = ?", activity_id)

    def undo(self, activity_id, progress=None):
        """Undo a line of the activity list. Returns (count undone, problems)."""
        row = self.records.one("SELECT * FROM activity WHERE id = ?", activity_id)
        if not row:
            raise Problem(f"There is no line {activity_id} in the activity list. 'recallstead activity' shows it.")
        if row["steps"] is None:
            raise Problem(f"Line {activity_id} ({row['action']}) is not something that can be undone.")
        if row["undone"]:
            raise Problem(f"Line {activity_id} was already undone.")
        # Each step gets a number, to tell apart steps that look the same.
        left = dict(enumerate(json.loads(row["steps"])))
        total, seen, count, problems = len(left), 0, 0, []
        self.notes.scan()

        def note_of(entry):
            step = entry[1]
            return [key for key in (step.get("note"), step.get("created"), step.get("changed")) if key]

        for group in grouped(reversed(list(left.items())), keys=note_of):
            ready = []
            for number, step in group:
                try:
                    ready.append((number, step, *self._plan_undo(step)))
                except Problem as error:
                    problems.append(str(error))
            changes = [change for _, _, change, _ in ready if change]
            failed = self.notes.write(changes)
            problems += [str(error) for error in failed.values()]
            ready = [entry for entry in ready if not entry[2] or entry[2].id not in failed]
            with self.records.change():
                self.notes.record([change for change in changes if change.id not in failed])
                for number, _, _, finish in ready:
                    finish()
                    del left[number]
                if ready:
                    self.records.run(
                        "UPDATE activity SET steps = ?, undone = ? WHERE id = ?", json.dumps(list(left.values())), None if left else now(), activity_id
                    )
            self.notes.finish_deletions()
            self.intake.forget_originals([step for _, step, _, _ in ready])
            count += len(ready)
            seen += len(group)
            if progress:
                progress(seen, total)
        if count:
            self.records.log("undid", f"line {activity_id}: {count} step(s)")
        return count, problems

    def _plan_undo(self, step):
        if step["did"] != "archived":
            return self.intake.plan_undo(step)
        active = self.notes.get(step["note"]).state == "active"
        return (None if active else self.notes.plan_bring_back(step["note"])), lambda: None
