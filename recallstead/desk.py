"""The desk: answers what a module asks for while it runs.

Seven things exist and nothing else. What is allowed comes only from the
approved manifest. Notes come only from notes_for_assistant(), so a marked
note does not exist for a module: the answer is the same as for a note that
was never there.
"""

import json

from .errors import ChangedMeanwhile, Problem
from .gate import Refused
from .header import day_of
from .intake import TEXT_LIMIT, fingerprint
from .notes import MY_FIELD, digest, one_line, today
from .privacy import FLAG, same

FIND_LIMIT = 100
SAVE_LIMIT = 200     # notes saved in one run
PROPOSE_LIMIT = 50   # suggestions in one run
LOG_LINES = 200


def version_of(note):
    """Changes when anything a module may see of the note changes."""
    return digest(json.dumps([note.title, note.text, note.facts], sort_keys=True).encode())[:16]


class Desk:
    def __init__(self, brain, manifest, keys=None, gate=None):
        self.brain, self.manifest, self.keys, self.gate = brain, manifest, keys, gate
        self.log = []
        self.saved = 0
        self.proposed = 0
        self._asks = {
            "notes.find": self._find, "notes.read": self._read, "notes.save": self._save, "notes.propose": self._propose,
            "secret.get": self._secret, "connect": self._connect, "log": self._log,
        }

    def answer(self, message):
        name = message.get("ask")
        if message.get("v") != 1:
            code, say = "bad-request", "This message has a version the core does not know."
        elif not isinstance(name, str) or name not in self._asks:
            code, say = "bad-request", "There is no such request."
        else:
            try:
                return {"v": 1, "id": message.get("id"), "ok": True, **self._asks[name](message)}
            except Refused as error:
                code, say = error.args
            except ChangedMeanwhile:
                code, say = "conflict", "This note was changed by someone else in the meantime. Read it again."
            except Problem:
                # The core's own message is for the owner and can name folders.
                code, say = "bad-request", "The core could not do this with the given values."
        return {"v": 1, "id": message.get("id"), "ok": False, "error": code, "say": say}

    # ---- What is allowed -------------------------------------------------

    @staticmethod
    def _listed(name, allowed):
        """The collection as the manifest spells it, or None."""
        return next((each for each in allowed if isinstance(name, str) and same(each) == same(name)), None)

    def _collection(self, message, allowed, verb):
        name = self._listed(message.get("collection"), allowed)
        if name is None:
            raise Refused("not-allowed", f"This module cannot {verb} that collection.")
        return name

    def _note(self, message, allowed):
        """One shared note in an allowed collection. Anything else is 'not found'."""
        wanted = message.get("note")
        found = self.brain.notes_for_assistant([wanted]) if isinstance(wanted, str) else []
        if not found or self._listed(found[0].facts.get("collection"), allowed) is None:
            raise Refused("not-found", "There is no such note for this module.")
        return found[0]

    # ---- Notes -----------------------------------------------------------

    def _find(self, message):
        name = self._collection(message, self.manifest.read, "read")
        limit, start = message.get("limit", 50), message.get("start", 0)
        words = message.get("contains", "")
        if not all(isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in (limit, start)) or not isinstance(words, str):
            raise Refused("bad-request", "limit and start must be whole numbers, and contains must be words.")
        limit = min(limit, FIND_LIMIT)
        found = [
            note for note in self.brain.notes_for_assistant()
            if same(note.facts.get("collection", "")) == same(name) and (not words or same(words) in same(f"{note.title} {note.text}"))
        ]
        found.sort(key=lambda note: note.id)
        keep = ("label", "added", "created", "updated", "due")
        return {
            "notes": [
                {"note": n.id, "title": n.title, "version": version_of(n), "facts": {k: v for k, v in n.facts.items() if k in keep or k.startswith("my.")}}
                for n in found[start:start + limit]
            ],
            "more": len(found) > start + limit,
        }

    def _read(self, message):
        note = self._note(message, self.manifest.read)
        facts = {key: value for key, value in note.facts.items() if key not in ("title", "text")}
        return {"note": note.id, "title": note.title, "text": note.text, "facts": facts, "version": version_of(note)}

    def _fields(self, message):
        """Check the words of a note from a module. Returns (title, text, header fields)."""
        known = {"v", "id", "ask", "note", "version", "collection", "title", "text", "labels", "due", "my"}
        if set(message) - known:
            raise Refused("bad-request", f"Not understood: {', '.join(sorted(set(message) - known))[:200]}.")
        title, text = message.get("title"), message.get("text")
        if any(part is not None and not isinstance(part, str) for part in (title, text)) or len(title or "") > 1000:
            raise Refused("bad-request", "title and text must be words, and the title at most 1000 characters.")
        if len((text or "").encode()) > TEXT_LIMIT:
            raise Refused("too-big", "The text is over 5 MB.")
        fields = {}
        if "labels" in message:
            labels = message["labels"]
            if not isinstance(labels, list) or len(labels) > 100 or not all(isinstance(each, str) and len(each) <= 200 for each in labels):
                raise Refused("bad-request", "labels must be a list of short words.")
            fields["labels"] = list(dict.fromkeys(filter(None, map(one_line, labels)))) or None
        if "due" in message:
            if message["due"] is not None and (not isinstance(message["due"], str) or not day_of(message["due"])):
                raise Refused("bad-request", "due must be a date such as 2030-03-05.")
            fields["due"] = message["due"]
        mine = message.get("my", {})
        if not isinstance(mine, dict) or len(mine) > 50:
            raise Refused("bad-request", "my must be a small set of names and words.")
        for key, value in mine.items():
            if not MY_FIELD.fullmatch(f"my.{key}") or not (value is None or isinstance(value, str) and len(value) <= 1000):
                raise Refused("bad-request", "my holds a name or value that is not allowed.")
            fields[f"my.{key}"] = one_line(value) or None if value else None
        return title, text, fields

    def _save(self, message):
        title, text, fields = self._fields(message)
        if self.saved >= SAVE_LIMIT:
            raise Refused("too-big", f"A module may save {SAVE_LIMIT} notes in one run.")
        notes, records = self.brain.notes, self.brain.records
        if message.get("note") is None:
            name = self._collection(message, self.manifest.write, "change")
            if not one_line(title or ""):
                raise Refused("bad-request", "A new note needs a title.")
            note = notes.create(title, text or "", {"collection": name, **fields})
        else:
            shared = self._note(message, self.manifest.write)
            if "collection" in message and same(str(message["collection"])) != same(shared.facts["collection"]):
                raise Refused("not-allowed", "A module cannot move a note to another collection.")
            if message.get("version") != version_of(shared):
                raise Refused("conflict", "This note is not the version you read. Read it again and send that version.")
            note = notes.get(shared.id)
            if note.text != shared.text or note.header.flag(FLAG):
                raise Refused("conflict", "This note was changed in the meantime. Read it again.")
            if title is not None and one_line(title):
                fields["title"] = one_line(title)
            fields["updated"] = today()
            note = notes.replace_text(note, shared.text if text is None else text, fields)
        self.saved += 1
        records.log("a module saved a note", f"{self.manifest.id}: {note.id}")
        shared = self.brain.notes_for_assistant([note.id])
        # A label can carry a mark. Then the note is saved, but not for the module to see.
        return {"note": note.id, "version": version_of(shared[0]) if shared else None}

    def _propose(self, message):
        """Put a suggestion for a new note in the review tray. It never skips the tray."""
        title, text, fields = self._fields(message)
        name = self._collection(message, self.manifest.write, "change")
        if self.proposed >= PROPOSE_LIMIT:
            raise Refused("too-big", f"A module may make {PROPOSE_LIMIT} suggestions in one run.")
        if not one_line(title or "") or set(fields) - {"labels"} or "note" in message:
            raise Refused("bad-request", "A suggestion has a title, text, labels and collection only.")
        text, source = text or "", f"module:{self.manifest.id}"
        item = {
            "format": 1, "source": source, "source_id": digest(json.dumps([one_line(title), text]).encode())[:32], "title": title, "status": "present",
            "content_type": "text/markdown", "text": text, "labels": fields.get("labels") or [], "collection": name, "fingerprint": fingerprint(text),
        }
        report = self.brain.intake.take(source, [item])
        if report["problems"]:
            raise Refused("bad-request", "The suggestion could not be taken.")
        self.proposed += 1
        return {}  # not whether it was held, known or rejected before: that is the owner's

    # ---- The rest --------------------------------------------------------

    def _secret(self, message):
        name = message.get("name")
        if not isinstance(name, str) or name not in self.manifest.secrets:
            raise Refused("not-allowed", "This module was not given that key.")
        value = self.keys.get(self.manifest.id, name) if self.keys else None
        if value is None:
            raise Refused("unavailable", "The owner has not set this key yet.")
        return {"value": value}

    def _connect(self, message):
        if not isinstance(message.get("address"), str) or message["address"] not in self.manifest.network:
            raise Refused("not-allowed", "This module may not connect to that address.")
        if not self.gate:
            raise Refused("unavailable", "There is no network in a test.")
        return {"socket": self.gate.open(message["address"])}

    def _log(self, message):
        """Kept for the owner outside the activity list, because it can hold words from notes."""
        if not isinstance(message.get("text"), str):
            raise Refused("bad-request", "log needs text.")
        if len(self.log) < LOG_LINES:
            self.log.append(message["text"][:1000])
        return {}
