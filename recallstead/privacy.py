"""The "keep from assistant" mark. This is the only place that decides it.

Any module or assistant request must get notes from notes_for_assistant().
There is no other supported way, and it has no option to include more.
"""

import re
import unicodedata
from dataclasses import dataclass, field

from .errors import Problem

KINDS = ("note", "label", "collection", "source")
FLAG = "keep_from_assistant"

# A mark with a typing slip, such as a missing space, still counts as a mark.
_LOOKS_LIKE_FLAG = re.compile(r"\W*keep[\W_]*from[\W_]*assistant\b", re.IGNORECASE)
_CLEAR_FLAG = re.compile(r"""["']?keep_from_assistant["']?[ \t]*:([ \t]|\r?$)""")


@dataclass(frozen=True)
class SharedNote:
    """What a module or assistant may see of a note. No path, no history."""

    id: str
    title: str
    text: str
    facts: dict = field(repr=False)


def same(value):
    """Labels that look alike count as the same: Pottery, pottery."""
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


class Privacy:
    def __init__(self, records):
        self.records = records

    def add(self, kind, value):
        self.records.run(
            "INSERT OR IGNORE INTO marks VALUES (?, ?, ?)", kind, self._key(kind, value), value
        )

    def remove(self, kind, value):
        return self.records.run(
            "DELETE FROM marks WHERE kind = ? AND value = ?", kind, self._key(kind, value)
        ).rowcount > 0

    def has(self, kind, value):
        return self.records.one(
            "SELECT 1 FROM marks WHERE kind = ? AND value = ?", kind, self._key(kind, value)
        ) is not None

    def listed(self):
        return [(row["kind"], row["shown"]) for row in self.records.all("SELECT * FROM marks ORDER BY kind, value")]

    @staticmethod
    def _key(kind, value):
        if kind not in KINDS:
            raise Problem(f"A mark goes on a note, label, collection or source, not on {kind!r}.")
        key = value if kind == "note" else same(value)
        if not key:
            raise Problem(f"Say which {kind} to mark.")
        return key

    def reasons(self, note_id, header):
        """Why this note is kept from the assistant. Empty if it is not."""
        found = []
        if self.has("note", note_id):
            found.append("this note is marked")
        elif header.flag(FLAG) or any(
            _LOOKS_LIKE_FLAG.match(line) and not _CLEAR_FLAG.match(line) for line in header.lines
        ):
            found.append("its header says so")
        # If we cannot read a field that a mark could match, keep the note private.
        unclear = header.unclear(("labels", "collection", "source"))
        found += [f"its {key} line cannot be understood" for key in unclear]
        if "labels" not in unclear:
            found += [f"label {label!r} is marked" for label in header.list("labels") if self._marked("label", label)]
        collection = header.words("collection")
        if self._marked("collection", collection):
            found.append(f"collection {collection!r} is marked")
        # The header can be edited by hand, so also ask the records.
        sources = {row["source"] for row in self.records.all("SELECT source FROM source_items WHERE note_id = ?", note_id)}
        sources.add(header.words("source"))
        found += [f"source {source!r} is marked" for source in sorted(s for s in sources if self._marked("source", s))]
        return found

    def _marked(self, kind, value):
        return bool(value and same(value)) and self.has(kind, value)


def notes_for_assistant(notes, ids=None):
    """The one door for modules and the assistant.

    Returns SharedNote objects, for all notes or only for `ids`. It never
    returns marked, archived or missing notes, files that cannot be read
    safely, or anything from history or the review tray. It looks at the
    files first, so edits made a moment ago in other programs count.
    """
    notes.scan()
    wanted = None if ids is None else set(ids)
    shared = []
    for note in notes.active():
        if wanted is not None and note.id not in wanted:
            continue
        if notes.privacy.reasons(note.id, note.header):
            continue
        shared.append(SharedNote(note.id, note.title, note.text, note.facts()))
    return shared
