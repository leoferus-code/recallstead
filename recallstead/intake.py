"""Intake: from an item handed over by a connector to a note.

take() applies the numbered steps of the design in order and puts items in
the review tray. Only the owner's accept(), or a source the owner trusts,
turns an item into a note.
"""

import hashlib
import json
import secrets
from pathlib import Path

from . import files
from .errors import ChangedMeanwhile, Problem
from .header import day_of
from .notes import GROUP_BYTES, digest, grouped, one_line
from .privacy import same
from .records import now
from .secret_check import looks_secret

TEXT_LIMIT = 5_000_000
FILE_LIMIT = 50_000_000
BATCH_LIMIT = 100
OPEN = "('waiting', 'later', 'held')"
MODULE_SOURCE = "module:"  # suggestions of modules come from sources named like this


class BadItem(Exception):
    """This one item cannot be taken. The others can."""

    def __init__(self, error, say):
        super().__init__(say)
        self.error = error


def fingerprint(text, attachments=()):
    """The fingerprint of an item. `attachments` holds (name, bytes) pairs.

    It is the SHA-256 of this JSON, written without spaces and with non-ASCII
    escaped: [SHA-256 of the text, [[name, SHA-256 of the file], ...sorted]].
    """
    return _fingerprint(digest(text.encode("utf-8")), [(name, digest(data)) for name, data in attachments])


def _fingerprint(text_hash, named_hashes):
    parts = [text_hash, sorted([name, file_hash] for name, file_hash in named_hashes)]
    return "sha256:" + hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()


def item_key(source_id):
    """Rejections keep this instead of the id itself, which can be a file name."""
    return digest(source_id.encode("utf-8"))


class Intake:
    def __init__(self, brain, records, notes):
        self.waiting = brain / "records" / "waiting"
        self.originals = brain / "originals"
        self.records = records
        self.notes = notes

    # ---- Taking items in -------------------------------------------------

    def take(self, source, items, bookmark=None, problems=(), files_root=None, progress=None):
        """Take one batch from one source. Returns counts and problems.

        If this raises, nothing of the batch was kept and the bookmark was not
        moved, so the same batch can be sent again.
        """
        if not isinstance(source, str) or not source.strip() or not source.isprintable() or len(source) > 200:
            raise Problem("A source needs a short, plain name, such as my-folder.")
        if not isinstance(items, list):
            raise Problem("The items must be a list. Nothing was taken.")
        if len(items) > BATCH_LIMIT:
            raise Problem(f"The batch has {len(items)} items. The limit is {BATCH_LIMIT}. Send it in smaller parts. Nothing was taken.")
        if bookmark is not None and not isinstance(bookmark, str):
            raise Problem("The bookmark must be text. Nothing was taken.")
        report = {"known": 0, "rejected before": 0, "gone": 0, "waiting": 0, "held": 0, "saved": 0, "problems": []}
        for problem in problems:
            problem = problem if isinstance(problem, dict) else {}
            report["problems"].append((str(problem.get("source_id", "?")), str(problem.get("say") or problem.get("error") or "No reason was given.")))
        new, writes = [], []
        with self.records.change():
            for item in items:
                try:
                    outcome, tray_id = self._take_one(source, item, files_root, writes)
                except BadItem as error:
                    name = item.get("source_id") if isinstance(item, dict) else None
                    report["problems"].append((str(name or "?"), str(error)))
                    continue
                if sum(len(write.data) for write in writes) > GROUP_BYTES:
                    files.write_together(writes)
                    writes.clear()
                report[outcome] += 1
                if outcome == "waiting":
                    new.append(tray_id)
            files.write_together(writes)  # before the records say they are there
            # Same transaction as the items: the bookmark can never be ahead of them.
            if bookmark is not None:
                self.records.run("INSERT OR REPLACE INTO bookmarks VALUES (?, ?, ?)", source, bookmark, now())
            counts = ", ".join(f"{count} {name}" for name, count in report.items() if name != "problems" and count)
            self.records.log("took items", f"{source}: {counts or 'nothing new'}, {len(report['problems'])} skipped")
            for source_id, say in report["problems"]:
                self.records.log("skipped", f"{source}: {source_id[:200]}: {say[:200]}")
        self._sweep()
        if self.trusted(source):
            safe = [i for i in new if not self._row(i)["reason"] and self._row(i)["kind"] != "moved"]
            done, left = self.accept(safe, progress=progress) if safe else ([], [])
            report["saved"] = len(done)
            report["waiting"] -= len(done)
        return report

    def _take_one(self, source, item, files_root, writes):
        item = _checked(item, source)
        sid = item["source_id"]
        run, one = self.records.run, self.records.one
        known = one("SELECT * FROM source_items WHERE source = ? AND source_id = ?", source, sid)
        waiting = one(f"SELECT * FROM tray WHERE source = ? AND source_id = ? AND status IN {OPEN}", source, sid)

        # Step 5 comes first: a "gone" item has no words, so steps 1 and 3
        # would read it as unchanged, or as an update to an empty note.
        if item["status"] == "gone":
            if known:
                run("UPDATE source_items SET gone = 1 WHERE source = ? AND source_id = ?", source, sid)
            if waiting and "no longer at the source" not in waiting["reason"]:
                reason = f"{waiting['reason']} It is no longer at the source.".strip()
                run("UPDATE tray SET reason = ? WHERE id = ?", reason, waiting["id"])
            return "gone", None

        contents = _attachments(item, files_root)
        print_ = _fingerprint(digest(item["text"].encode()), [(a["name"], digest(data)) for a, data in contents])
        empty = not item["text"].strip() and not contents
        if known and known["gone"]:
            run("UPDATE source_items SET gone = 0 WHERE source = ? AND source_id = ?", source, sid)

        # Step 1: already known.
        if (known and known["fingerprint"] == print_) or (waiting and waiting["fingerprint"] == print_):
            return "known", None
        # Step 2: rejected before. Under another id only if there is content
        # to compare: two empty items can still have different titles.
        if one("SELECT 1 FROM rejections WHERE source = ? AND item = ? AND fingerprint = ?", source, item_key(sid), print_):
            return "rejected before", None
        if not known and not empty and one("SELECT 1 FROM rejections WHERE source = ? AND fingerprint = ?", source, print_):
            return "rejected before", None

        kind, note_id, earlier = "new", None, None
        if known:  # Step 3: an update.
            kind, note_id = "update", known["note_id"]
        elif not empty and not waiting:  # Step 4: moved?
            twin = one("SELECT * FROM source_items WHERE source = ? AND fingerprint = ?", source, print_)
            tray_twin = one(f"SELECT * FROM tray WHERE source = ? AND fingerprint = ? AND status IN {OPEN}", source, print_)
            if twin:
                kind, note_id = "moved", twin["note_id"]
            elif tray_twin:
                kind, earlier = "moved", tray_twin["id"]

        reasons = item.pop("warnings")
        given = item.pop("fingerprint")
        if given is not None and given != print_:
            reasons.append("The connector's fingerprint does not match the content.")
        try:
            secret = _find_secret(item, contents)
        except RecursionError:
            raise BadItem("bad-item", "The extra details of this item are nested too deeply.")
        if secret:
            reasons.insert(0, f"It looks like it contains {secret}.")

        tray_id = "t-" + secrets.token_hex(4)
        kept = []
        if contents:
            used = set()
            for attachment, data in contents:
                name = _free_name(attachment["name"], used)
                writes.append(files.Write(tray_id, 0, self.waiting / tray_id / name, data))
                kept.append({"name": attachment["name"], "type": attachment["type"], "file": name, "bytes": len(data)})
        if waiting:  # a newer version of something not decided yet
            run("DELETE FROM tray WHERE id = ?", waiting["id"])
        run(
            "INSERT INTO tray (id, received, source, source_id, fingerprint, empty, kind, status, item, files, reason, "
            "note_id, earlier_tray_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            tray_id, now(), source, sid, print_, empty, kind, "held" if secret else "waiting",
            json.dumps(item), json.dumps(kept), " ".join(reasons), note_id, earlier,
        )
        return ("held" if secret else "waiting"), tray_id

    def _sweep(self):
        """Remove waiting files that no tray item owns."""
        owned = {row[0] for row in self.records.all("SELECT id FROM tray")}
        stray = [path for path in self.waiting.iterdir() if path.name not in owned]
        for path in stray:
            files.remove_folder(path, sync=False) if path.is_dir() else path.unlink()
        if stray:
            files.sync_folder(self.waiting)

    # ---- Looking at the tray ---------------------------------------------

    def _row(self, tray_id):
        return self.records.one("SELECT * FROM tray WHERE id = ?", tray_id)

    def tray(self, held=False, source=None):
        """Items that wait for the owner. Held items are a separate list."""
        rows = self.records.all(
            "SELECT * FROM tray WHERE status IN (?, ?) ORDER BY received, rowid", *(("held", "held") if held else ("waiting", "later"))
        )
        return [row for row in rows if source is None or row["source"] == source]

    def question(self, row):
        """What the owner must answer before this item can be accepted, or None."""
        if row["kind"] == "moved":
            earlier = f"note {row['note_id']}" if row["note_id"] else f"waiting item {row['earlier_tray_id']}"
            return f"It is the same as {earlier}, under a new name. Was this moved? Accept with --moved or --separate."
        if row["kind"] == "update" and self._owner_edited(row["source"], row["source_id"], row["note_id"]):
            return f"You edited note {row['note_id']}, and the source changed too. Accept with --keep mine, new or both."
        return None

    def _owner_edited(self, source, source_id, note_id):
        known = self.records.one("SELECT text_hash FROM source_items WHERE source = ? AND source_id = ?", source, source_id)
        return known is None or digest(self.notes.get(note_id).text.encode()) != known["text_hash"]

    def _open(self, tray_id):
        row = self._row(tray_id)
        if not row or row["status"] not in ("waiting", "later", "held"):
            raise Problem(f"There is no waiting item {tray_id!r}. 'recallstead tray' and 'recallstead held' show what waits.")
        return row

    # ---- Decisions -------------------------------------------------------

    def accept(self, tray_ids, keep=None, moved=None, progress=None):
        """Turn items into notes. Returns (done ids, [(id, why not)]).

        Items go in groups. For each group the decisions are written down
        first, then the files, then the result. If the program stops, whole
        groups are done or not, and the one in between is finished when the
        folder is opened again. progress(count, total) is called after each.
        """
        self.recover()  # if an earlier call in this program was broken off
        rows = [self._open(tray_id) for tray_id in dict.fromkeys(tray_ids)]
        self.notes.scan()

        def keys(row):
            # Items about the same note, or about each other, go one after another.
            about = [row["id"]]
            if row["kind"] == "update" or moved:
                about += [row["note_id"], row["earlier_tray_id"]]
            return [key for key in about if key]

        activity, done, left, seen = None, [], [], 0
        for group in grouped(rows, _weight, keys):
            started = []
            with self.records.change():
                activity = activity or self.records.log("accepted", steps=[])
                for row in group:
                    try:
                        self._start_accept(row, keep, moved, activity)
                        started.append(row["id"])
                    except Problem as error:
                        left.append((row["id"], str(error)))
            failed = self._finish_accept(started)
            left += [(tray_id, str(error)) for tray_id, error in failed.items()]
            done += [tray_id for tray_id in started if tray_id not in failed]
            seen += len(group)
            if progress:
                progress(seen, len(rows))
        if activity and not done:
            self.records.run("DELETE FROM activity WHERE id = ?", activity)
        return done, left

    def _start_accept(self, row, keep, moved, activity):
        """Decide what will happen and write it down, before any file changes."""
        row = self._open(row["id"])
        question = self.question(row)
        if row["kind"] == "moved":
            if moved is None:
                raise Problem(question)
            earlier = self._row(row["earlier_tray_id"]) if row["earlier_tray_id"] else None
            still_waits = earlier is not None and earlier["status"] in ("waiting", "later", "held")
            how = "separate" if not moved else "moved" if row["note_id"] else "replaces" if still_waits else "separate"
        elif row["kind"] == "update":
            if question and keep is None:
                raise Problem(question)
            how = (keep or "new") if question else "new"
        else:
            how = "create"
        before = None
        if how in ("moved", "new"):
            note = self.notes.get(row["note_id"])
            if note.state != "active":
                raise Problem(f"Note {note.id} is in the archive list. Bring it back first with 'recallstead bring-back {note.id}', or reject this item.")
            before = note.version
        new_id = self.notes.new_id() if how in ("create", "separate", "replaces", "both") else None
        with self.records.change():
            self.records.run(
                "UPDATE tray SET status = 'accepting', prior_status = status, answer = ?, new_id = ?, activity_id = ? WHERE id = ?",
                json.dumps({"how": how, "before": before}), new_id, activity, row["id"],
            )

    def _finish_accept(self, tray_ids):
        """Carry out a group of decisions. After a crash it is run again, safely.

        Returns {tray id: error} for items that went back to the tray.
        """
        ready, failed, originals = [], {}, []
        for tray_id in tray_ids:
            row = self._row(tray_id)
            item, answer = json.loads(row["item"]), json.loads(row["answer"])
            try:
                change, after = self._plan_accept(row, item, answer)
            except Problem as error:
                failed[tray_id] = error
                continue
            if row["new_id"] or answer["how"] == "new":
                originals += self._original(row, item, row["new_id"] or row["note_id"])
            ready.append((row, item, answer, change, after))
        changes = [entry[3] for entry in ready if entry[3]]
        broken = self.notes.write(changes, originals)

        steps = {}
        with self.records.change():
            self.notes.record([change for change in changes if change.id not in broken])
            for row, item, answer, change, after in ready:
                if change and change.id in broken:
                    failed[row["id"]] = broken[change.id]
                else:
                    steps.setdefault(row["activity_id"], []).append(self._settle_accept(row, item, answer, after))
            for activity, new in steps.items():
                self.records.add_steps(activity, new)
            for tray_id in failed:
                # The note changed in between. Let the owner decide again.
                row = self._row(tray_id)
                files.remove_folder(self.originals / (row["new_id"] or row["note_id"]) / tray_id)
                self.records.run("UPDATE tray SET status = prior_status, answer = NULL, new_id = NULL WHERE id = ?", tray_id)
        return failed

    def _plan_accept(self, row, item, answer):
        """Returns (what to write, or None if nothing or already done; the version it leads to)."""
        how, before = answer["how"], answer["before"]
        if row["new_id"]:
            if self.notes.exists(row["new_id"]):
                return None, self.notes.get(row["new_id"]).version
            change = self._create(row, item)
            return change, change.version
        if how == "mine":
            return None, None
        note, text = self.notes.get(row["note_id"]), item["text"]
        if how == "moved":
            text, fields = note.text, {"source_item": row["source_id"]}
        else:
            known = self._source_row(row["source"], row["source_id"])
            fields = {"updated": day_of(item.get("modified"))} if item.get("modified") else {}
            if known and digest(note.title.encode()) == known["title_hash"]:
                fields["title"] = _title(item)  # the owner did not rename it
        if note.version != before:
            if note.text == text and all(note.header.words(key) == value for key, value in fields.items()):
                return None, note.version  # done before a crash
            raise ChangedMeanwhile(f"Note {note.id} was changed while the item was being accepted. Look at both and accept again.")
        change = self.notes.plan_replace(note, text, fields)
        return change, change.version

    def _settle_accept(self, row, item, answer, after):
        """The records of one accepted item. Returns the step that undo needs."""
        how, before, source, sid = answer["how"], answer["before"], row["source"], row["source_id"]
        old, replaced = self._source_row(source, sid), None
        if how == "moved":
            old = self.records.one("SELECT * FROM source_items WHERE source = ? AND note_id = ? AND fingerprint = ?", source, row["note_id"], row["fingerprint"])
            if old:
                self.records.run("DELETE FROM source_items WHERE source = ? AND source_id = ?", source, old["source_id"])
        if how == "replaces":
            earlier = self._row(row["earlier_tray_id"])
            replaced = [earlier["id"], earlier["status"]]
            self.records.run("UPDATE tray SET status = 'replaced', activity_id = ? WHERE id = ?", row["activity_id"], earlier["id"])
        linked = row["note_id"] if how in ("mine", "new", "both", "moved") else row["new_id"]
        text_hash = old["text_hash"] if old and how in ("mine", "both", "moved") else digest(item["text"].encode())
        title_hash = old["title_hash"] if old and how in ("mine", "both", "moved") else digest(_title(item).encode())
        self.records.run(
            "INSERT OR REPLACE INTO source_items VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
            source, sid, linked, row["fingerprint"], text_hash, title_hash, row["empty"],
        )
        self.records.run("UPDATE tray SET status = 'accepted' WHERE id = ?", row["id"])
        return {
            "did": "accepted", "tray": row["id"], "created": row["new_id"], "changed": row["note_id"] if before else None,
            "before": before, "after": after, "source_before": dict(old) if old else None, "replaced": replaced,
        }

    def _source_row(self, source, source_id):
        return self.records.one("SELECT * FROM source_items WHERE source = ? AND source_id = ?", source, source_id)

    def _create(self, row, item):
        fields = {
            "created": day_of(item.get("created")), "updated": day_of(item.get("modified")),
            "source": row["source"], "source_item": row["source_id"],
            "type": item["content_type"], "labels": item["labels"],
        }
        if row["source"].startswith(MODULE_SOURCE):  # checked against what the module may change
            fields["collection"] = item.get("collection")
        return self.notes.plan_create(_title(item), item["text"], fields, row["new_id"])

    def _original(self, row, item, note_id):
        """What arrived, exactly, in a folder of its own for each arrival."""
        folder, kept = self.originals / note_id / row["id"], json.loads(row["files"])
        writes = [files.Write(note_id, 0, folder / "files" / one["file"], files.read_file(self.waiting / row["id"] / one["file"])[0]) for one in kept]
        record = json.dumps({**item, "fingerprint": row["fingerprint"], "attachments": kept}, ensure_ascii=False, indent=2)
        return [*writes, files.Write(note_id, 0, folder / "item.json", record.encode("utf-8"))]

    def reject(self, tray_ids):
        """Say no. The same content from this source stays away."""
        rows = [self._open(tray_id) for tray_id in dict.fromkeys(tray_ids)]
        with self.records.change():
            activity, steps = self.records.log("rejected", steps=[]), []
            for row in rows:
                key = item_key(row["source_id"])
                added = self.records.run(
                    "INSERT OR IGNORE INTO rejections VALUES (?, ?, ?, ?)", row["source"], key, row["fingerprint"], row["empty"]
                ).rowcount
                self.records.run(
                    "UPDATE tray SET status = 'rejected', prior_status = status, activity_id = ? WHERE id = ?", activity, row["id"]
                )
                steps.append({"did": "rejected", "tray": row["id"], "added": added})
            self.records.add_steps(activity, steps)
        return [row["id"] for row in rows]

    def erasable(self):
        """Decided items whose words are still kept, so the decision can be undone."""
        return self.records.all("SELECT * FROM tray WHERE status IN ('rejected', 'replaced') ORDER BY received, rowid")

    def erase(self, tray_ids):
        """Remove the words and files of items at once. This cannot be undone.

        For items that wait, are held, or were rejected. Only a hash stays, so
        the same content does not come back.
        """
        rows = [self._row(tray_id) for tray_id in dict.fromkeys(tray_ids)]
        for tray_id, row in zip(dict.fromkeys(tray_ids), rows):
            if not row or row["status"] not in ("waiting", "later", "held", "rejected", "replaced"):
                raise Problem(f"There is no waiting, held or rejected item {tray_id!r}. Nothing was erased. If it became a note, delete the note.")
        with self.records.change():
            for row in rows:
                if row["status"] != "replaced":  # that one was moved, not refused
                    self.records.run(
                        "INSERT OR IGNORE INTO rejections VALUES (?, ?, ?, ?)", row["source"], item_key(row["source_id"]), row["fingerprint"], row["empty"]
                    )
                self.records.run("DELETE FROM tray WHERE id = ?", row["id"])
                for line in self.records.all("SELECT id, steps FROM activity WHERE steps LIKE ?", f'%"{row["id"]}"%'):
                    steps = [step for step in json.loads(line["steps"]) if step.get("tray") != row["id"]]
                    self.records.run("UPDATE activity SET steps = ? WHERE id = ?", json.dumps(steps) if steps else None, line["id"])
            self.records.log("erased", " ".join(row["id"] for row in rows))
        self._sweep()  # the files; after a crash, opening does this again
        return [row["id"] for row in rows]

    def later(self, tray_ids):
        rows = [self._open(tray_id) for tray_id in dict.fromkeys(tray_ids)]
        for row in rows:
            if row["status"] == "held":
                raise Problem(f"Item {row['id']} is on the held list and already stays there until you accept or reject it. Nothing was changed.")
        with self.records.change():
            activity = self.records.log("set aside for later", steps=[])
            for row in rows:
                self.records.run("UPDATE tray SET status = 'later' WHERE id = ?", row["id"])
            self.records.add_steps(activity, [{"did": "later", "tray": row["id"], "prior": row["status"]} for row in rows])
        return [row["id"] for row in rows]

    def trusted(self, source):
        return self.records.one("SELECT 1 FROM trusted WHERE source = ?", source) is not None

    def trust(self, source, yes=True):
        """Let a source skip the tray. The password check still runs."""
        if yes and source.startswith(MODULE_SOURCE):
            raise Problem("Suggestions from a module always wait for your answer, so this source cannot be trusted.")
        if self.trusted(source) == yes:
            return False
        with self.records.change():
            self._set_trust(source, yes)
            self.records.log("trusted a source" if yes else "stopped trusting a source", source, steps=[{"did": "trust", "source": source, "yes": yes}])
        return True

    def _set_trust(self, source, yes):
        self.records.run("INSERT OR IGNORE INTO trusted VALUES (?)" if yes else "DELETE FROM trusted WHERE source = ?", source)

    def bookmark(self, source):
        row = self.records.one("SELECT value FROM bookmarks WHERE source = ?", source)
        return row["value"] if row else None

    def notes_from(self, source):
        """Ids of all notes that came from a source."""
        return [row[0] for row in self.records.all("SELECT DISTINCT note_id FROM source_items WHERE source = ? ORDER BY note_id", source)]

    def recover(self):
        """Finish what a crash interrupted."""
        for group in grouped(self.records.all("SELECT * FROM tray WHERE status = 'accepting'"), _weight):
            self._finish_accept([row["id"] for row in group])  # what fails is back in the tray
        self._sweep()

    # ---- Undo ------------------------------------------------------------

    def plan_undo(self, step):
        """Work out how to undo one step. Raises Problem if it no longer can.

        Returns (change, finish): a note to write first, or None, and a
        function for the records, to call in the transaction that also notes
        the step as undone. So a step is undone and noted, or can be repeated.
        """
        if step["did"] == "trust":
            return None, lambda: self._set_trust(step["source"], not step["yes"])
        row = self._row(step["tray"])
        if not row:
            raise Problem(f"Item {step['tray']} no longer exists, so its decision cannot be undone.")
        newer = self.records.one(
            f"SELECT id FROM tray WHERE source = ? AND source_id = ? AND id != ? AND status IN {OPEN}", row["source"], row["source_id"], row["id"]
        )
        if newer:
            raise Problem(f"A newer version of item {row['id']} is waiting as {newer['id']}. Decide on that one instead.")
        if step["did"] == "accepted":
            return self._plan_undo_accept(row, step), lambda: self._undo_accept(row, step)
        if step["did"] == "rejected":
            return None, lambda: self._undo_reject(row, step)
        return None, lambda: self.records.run("UPDATE tray SET status = ? WHERE id = ? AND status = 'later'", step["prior"], row["id"])

    def _undo_reject(self, row, step):
        if step["added"]:
            self.records.run(
                "DELETE FROM rejections WHERE source = ? AND item = ? AND fingerprint = ?",
                row["source"], item_key(row["source_id"]), row["fingerprint"],
            )
        self._reopen(row["id"], row["prior_status"])

    def _reopen(self, tray_id, status):
        self.records.run(
            "UPDATE tray SET status = ?, prior_status = NULL, answer = NULL, new_id = NULL, activity_id = NULL WHERE id = ?", status, tray_id
        )

    def _plan_undo_accept(self, row, step):
        current = self._source_row(row["source"], row["source_id"])
        if not current or current["fingerprint"] != row["fingerprint"]:
            raise Problem(f"Something newer was accepted after item {row['id']}. Undo that first.")
        if step["created"]:
            if self.notes.exists(step["created"]) and self.notes.get(step["created"]).version != step["after"]:
                raise Problem(f"Note {step['created']} was changed since it was accepted, so it was left as it is. Archive or delete it yourself if you want it gone.")
        elif step["before"] and step["before"] != step["after"] and self.notes.version(step["changed"]) != step["before"]:
            return self.notes.plan_restore(step["changed"], step["after"], step["before"])
        return None

    def _undo_accept(self, row, step):
        self.records.run("DELETE FROM source_items WHERE source = ? AND source_id = ?", row["source"], row["source_id"])
        old = step["source_before"]
        if old:
            self.records.run("INSERT OR REPLACE INTO source_items VALUES (?, ?, ?, ?, ?, ?, ?, ?)", *old.values())
        if step["replaced"]:
            self._reopen(*step["replaced"])
        self._reopen(row["id"], row["prior_status"])
        if step["created"]:
            self.records.run("INSERT OR IGNORE INTO deleting VALUES (?)", step["created"])

    def forget_originals(self, steps):
        """Remove the originals of undone updates. The tray has them again."""
        folders = [self.originals / step["changed"] / step["tray"] for step in steps if step.get("changed")]
        for folder in folders:
            files.remove_folder(folder, sync=False)
        files.sync_folders({folder.parent for folder in folders if folder.parent.is_dir()})


# ---- Checking one item ---------------------------------------------------


def _checked(item, source):
    """Check the shape of an item and return a clean copy, or raise BadItem."""
    if not isinstance(item, dict):
        raise BadItem("bad-item", "This item is not in the item format.")
    try:
        json.dumps(item, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, TypeError, RecursionError):
        raise BadItem("bad-item", "This item contains broken characters or numbers that cannot be saved.")
    missing = [key for key in ("format", "source", "source_id", "title", "status", "content_type") if item.get(key) is None]
    if missing:
        raise BadItem("bad-item", f"This item has no {', '.join(missing)}.")
    if item["format"] != 1 or isinstance(item["format"], bool):
        raise BadItem("bad-item", "This item has a format this program does not know.")
    for key in ("source", "source_id", "title", "status", "content_type", "text", "created", "modified", "fingerprint", "link"):
        if item.get(key) is not None and not isinstance(item[key], str):
            raise BadItem("bad-item", f"The {key} of this item must be text.")
    if item["source"] != source:
        raise BadItem("bad-item", "This item names another source than the one it came from.")
    if not item["source_id"].strip() or len(item["source_id"]) > 2000:
        raise BadItem("bad-item", "This item has an empty or far too long source_id.")
    if item["status"] not in ("present", "moved", "gone"):
        raise BadItem("bad-item", "The status of this item must be present, moved or gone.")
    text = item.get("text") or ""
    if len(text.encode()) > TEXT_LIMIT or len(json.dumps(item.get("extra"))) > TEXT_LIMIT or len(item["title"]) > 10_000:
        raise BadItem("too-big", "This item has over 5 MB of text.")
    labels = item.get("labels") or []
    if not isinstance(labels, list) or not all(isinstance(label, str) for label in labels):
        raise BadItem("bad-item", "The labels of this item must be a list of words.")
    warnings = []
    clean = {**item, "text": text, "labels": list(dict.fromkeys(filter(None, map(one_line, labels)))), "fingerprint": item.get("fingerprint")}
    for key in ("created", "modified"):
        if item.get(key) and not day_of(item[key]):
            warnings.append(f"Its {key} date cannot be read, so it was left out.")
            clean[key] = None
    return {**clean, "warnings": warnings}


def _attachments(item, files_root):
    """Read the files of an item. Returns [(attachment, bytes)]."""
    listed = item.get("attachments") or []
    if not isinstance(listed, list) or not all(
        isinstance(a, dict) and isinstance(a.get("name"), str) and isinstance(a.get("file"), str) and isinstance(a.get("type", ""), str) for a in listed
    ):
        raise BadItem("bad-item", "The attachments of this item are not in the item format.")
    if listed and files_root is None:
        raise BadItem("no-files", "This item has files, but the folder they are in was not given.")
    found = []
    for attachment in listed:
        size = attachment.get("bytes")
        if isinstance(size, int) and size > FILE_LIMIT:
            raise BadItem("too-big", "A file of this item is over 50 MB.")
        try:
            data = files.read_beneath(files_root, attachment["file"], FILE_LIMIT)
        except files.NotAPlainFile as error:
            raise BadItem("bad-file", f"A file of this item was refused. {error}")
        except (OSError, ValueError):
            raise BadItem("bad-file", "A file of this item is missing, is a link, or cannot be read.")
        if size is not None and size != len(data):
            raise BadItem("bad-file", "A file of this item does not have the size it should have. It may be cut short.")
        found.append(({"name": attachment["name"], "type": attachment.get("type", "")}, data))
    return found


def _free_name(name, used):
    """A safe and unused file name for an attachment."""
    name = files.safe_name(name.replace("\\", "/").rpartition("/")[2], "file")
    stem, dot, extension = name.rpartition(".")
    if not dot:
        stem, extension = name, ""
    number = 1
    candidate = name
    # Some disks see "A.txt" and "a.txt" as one name.
    while same(candidate) in used:
        number += 1
        candidate = f"{stem} {number}{dot}{extension}"
    used.add(same(candidate))
    return candidate


def _find_secret(item, contents):
    words = [item["title"], item["text"], item["source_id"], item.get("link") or "", *item["labels"], *_strings(item.get("extra"))]
    for attachment, data in contents:
        words.append(attachment["name"])
        if b"\0" not in data[:8000]:  # looks like text, whatever its name says
            words.append(data.decode("utf-8", errors="replace"))
        elif data[:2] in (b"\xff\xfe", b"\xfe\xff"):
            words.append(data.decode("utf-16", errors="replace"))
    for text in words:
        found = looks_secret(text)
        if found:
            return found
    return None


def _strings(value):
    """All words inside `extra`. A key and its value are read together."""
    if isinstance(value, dict):
        for key, inner in value.items():
            if isinstance(inner, (dict, list)):
                yield from _strings(inner)
            else:
                yield f"{key}: {inner}"
    elif isinstance(value, list):
        for inner in value:
            yield from _strings(inner)
    elif value is not None:
        yield str(value)


def _weight(row):
    """About how many bytes an item needs in memory while it is saved."""
    return 4 * len(row["item"]) + sum(kept["bytes"] for kept in json.loads(row["files"]))


def _title(item):
    return one_line(item["title"]) or "Untitled"
