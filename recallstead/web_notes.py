"""What the page can do with notes: home, search, read, write, earlier versions, marks, deletion."""

import dataclasses
import hashlib
import json
import os
from datetime import datetime

from .errors import Problem
from .header import day_of, split
from .notes import NOTE_LIMIT, one_line
from .privacy import KINDS
from .web_backup import backup_since, backup_told
from .web_core import MANY, Job, action, for_page
from .web_markdown import pieces

PAGE = 50
WORDS_LIMIT = 5_000_000


def rows_told(brain, rows):
    """The short lines of a list of notes."""
    found = []
    for row in rows:
        told = {"id": row["id"], "title": row["path"], "kept": False, "state": row["state"], "day": None}
        try:
            note = brain.notes.get(row["id"])
            facts = note.facts()
            told.update(title=note.title, kept=bool(brain.privacy.reasons(note.id, note.header)), day=facts.get("updated") or facts.get("created") or facts.get("added"))
        except Problem as error:
            told["problem"] = for_page(error)
        found.append(told)
    return found


def by_id(brain, ids):
    return rows_told(brain, [brain.notes._row(note_id) for note_id in ids])


def newest(brain, count):
    """The notes whose files changed last."""
    def moment(row):
        try:
            return os.lstat(brain.notes.folder / row["path"]).st_mtime
        except (OSError, ValueError):
            return 0
    return sorted(brain.notes.rows(), key=moment, reverse=True)[:count]


@action("home")
def home(console, args, brain):
    sources = brain.records.all("SELECT source, count(*) AS count FROM tray WHERE status = 'waiting' GROUP BY source ORDER BY source")
    problems = [{"path": os.fsencode(path).decode("utf-8", "replace"), "why": for_page(why)} for path, why in brain.notes.problems]
    return {
        "sources": [dict(row) for row in sources], "held": len(brain.intake.tray(held=True)),
        "clashes": [{"id": second.id, "title": second.title} for _, second in brain.notes.clashes()],
        "problems": problems[:PAGE], "more_problems": max(0, len(problems) - PAGE),
        "last": rows_told(brain, newest(brain, 5)), "backup": backup_told(console.home),
    }


@action("notes")
def notes(console, args, brain):
    rows, start = brain.notes.rows(archived=args.yes("archived", False)), args.number("start", 0)
    return {"total": len(rows), "notes": rows_told(brain, rows[start:start + PAGE])}


@action("search")
def search(console, args, brain):
    hits = brain.search(args.text("words"), args.number("limit", 20))
    told = by_id(brain, [hit.note_id for hit in hits])
    return {"hits": [{**note, "passage": hit.passage} for note, hit in zip(told, hits)]}


@action("titles")
def titles(console, args, brain):
    """Notes to choose from: found by words, or the newest."""
    words = args.text("words", "")
    if words.strip():
        return {"notes": by_id(brain, [hit.note_id for hit in brain.search(words, 10)])}
    return {"notes": rows_told(brain, newest(brain, 10))}


# ---- One note -------------------------------------------------------------


@action("note")
def note(console, args, brain):
    note = brain.notes.get(args.text("id"))
    facts = note.facts()
    versions = []
    for path in brain.notes.versions(note.id):
        number, stamp = path.stem.split("-")
        versions.append({"number": int(number), "until": f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:11]}:{stamp[11:13]}:{stamp[13:]}"})
    second = [{"id": other.id, "title": other.title} for first, other in brain.notes.clashes() if first == note.id]
    return {
        "id": note.id, "title": note.title, "text": note.text, "pieces": pieces(note.text), "state": note.state, "path": note.path,
        "labels": facts["label"], "collection": facts.get("collection", ""), "source": facts.get("source", ""), "due": facts.get("due", ""),
        "facts": {key: value for key, value in facts.items() if key not in ("title", "text", "label", "collection", "source", "due", "type") and value},
        "kept": brain.privacy.reasons(note.id, note.header), "own_mark": brain.privacy.has("note", note.id), "versions": versions[::-1],
        "gone": brain.records.one("SELECT 1 FROM source_items WHERE note_id = ? AND gone = 1", note.id) is not None,
        "clash_with": note.header.words("clash_with"), "second": second,
    }


@action("note-map")
def note_map(console, args, brain):
    """Where a note is on the map, and why."""
    note_id = args.text("id")
    brain.notes.get(note_id)
    map_, answers = brain.map.answers()
    groups = [group for group in map_["groups"] if any(group[part] for part in ("all", "any", "none"))]
    if not groups:
        return {"groups": 0}
    if note_id not in answers:
        return {"groups": len(groups), "off": brain.map.why(note_id, groups[0]["id"])["reason"]}
    found = {"in": [], "not-sure": [], "out": []}
    for group in groups:
        answer = answers[note_id][group["id"]][0]
        found[answer].append({"id": group["id"], "name": group["name"]} if answer == "out" else {"id": group["id"], **brain.map.why(note_id, group["id"])})
    return {"groups": len(groups), "off": None, "in": found["in"], "unsure": found["not-sure"], "out": found["out"]}


@action("note-new")
def note_new(console, args, brain):
    title, text = one_line(args.text("title", "", 10_000)), args.text("text", "", WORDS_LIMIT)
    if not title and not text.strip():
        raise Problem("There is nothing to save yet. Write a few words first.")
    if not title:  # a quick note: its first line is the title
        lines = text.strip().splitlines()
        first = one_line(lines[0])
        title = first if len(first) <= 80 else first[:80].rsplit(" ", 1)[0] + " ..."
        text = "" if len(lines) == 1 and title == first else text
    note = brain.notes.create(title, text)
    brain.records.log("added a note", note.id)
    return {"id": note.id, "title": note.title}


@action("note-save")
def note_save(console, args, brain):
    """Save changed words and details. `before` is what the owner started from."""
    note = current = brain.notes.get(args.text("id"))
    if note.state != "active":
        raise Problem("This note is in the archive. Bring it back first.")
    details = args.table("details", {})
    fields = {}
    for name in ("collection", "due"):
        if isinstance(details.get(name), str):
            fields[name] = one_line(details[name][:1000]) or None
    if fields.get("due") and not day_of(fields["due"]):
        raise Problem("The date is not complete. Fill in day, month and year. Nothing was saved.")
    if isinstance(details.get("labels"), list):
        fields["labels"] = list(dict.fromkeys(filter(None, (one_line(str(label)[:200]) for label in details["labels"][:200])))) or None
    title = one_line(str(details["title"])[:10_000]) if "title" in details else None
    if title == "":
        raise Problem("A title needs at least one letter or number. Nothing was saved.")

    text = args.text("text", None, WORDS_LIMIT)
    if text is not None:
        before = args.text("before", limit=NOTE_LIMIT)
        if "\r\n" in before:  # the page always sends plain line ends
            text = text.replace("\r\n", "\n").replace("\n", "\r\n")
        note, second = brain.notes.edit(dataclasses.replace(current, text=before), text)
        brain.records.log("edited a note", note.id)
        if second:
            return {"clash": second.id}
    was_kept = brain.privacy.reasons(note.id, note.header)
    if fields:
        note = brain.notes.change(note.id, fields)
        brain.records.log("changed note details", note.id)
    if title and title != note.title:
        note = brain.notes.rename(note.id, title)
        brain.records.log("renamed a note", note.id)
    return {"clash": None, "now_shared": bool(was_kept) and not brain.privacy.reasons(note.id, note.header)}


@action("note-version")
def note_version(console, args, brain):
    note = brain.notes.get(args.text("id"))
    text = split(brain.notes.read_version(note.id, args.number("number")).decode("utf-8"))[1]
    return {"title": note.title, "state": note.state, "pieces": pieces(text)}


@action("note-use-version")
def note_use_version(console, args, brain):
    note = brain.notes.get(args.text("id"))
    brain.notes.bring_back_words(note.id, args.number("number"))
    brain.records.log("brought back a note", note.id)


@action("note-archive")
def note_archive(console, args, brain):
    brain.archive([args.text("id")])
    return {"undo": last_line(brain)}


@action("note-back")
def note_back(console, args, brain):
    note = brain.notes.bring_back(args.text("id"))
    brain.records.log("brought back a note", note.id)


def last_line(brain):
    """The newest line of the activity list that can be undone."""
    return [brain.records.one("SELECT max(id) FROM activity WHERE steps IS NOT NULL")[0]]


# ---- Clashes --------------------------------------------------------------


@action("clash")
def clash(console, args, brain):
    second = brain.notes.get(args.text("id"))
    first_id = second.header.words("clash_with")
    if not first_id or second.state != "active":
        raise Problem("This is settled already. There is nothing to choose any more.")
    first = brain.notes.get(first_id)
    return {"first": {"id": first.id, "title": first.title, "state": first.state, "pieces": pieces(first.text)},
            "second": {"id": second.id, "title": second.title, "pieces": pieces(second.text)}}


@action("settle")
def settle(console, args, brain):
    keep = args.text("keep")
    if keep not in ("first", "second", "both"):
        raise Problem("Choose which version to keep.")
    second = brain.notes.get(args.text("id"))
    brain.notes.settle(second.id, keep)
    brain.records.log("settled a clash", second.id)
    return {"first": second.header.words("clash_with")}


# ---- Deleting forever -----------------------------------------------------


def _plan(args, brain):
    ids = args.texts("ids", None, count=1000)
    if ids is None:
        ids = brain.intake.notes_from(args.text("source"))
    if not ids:
        raise Problem("There are no notes to delete here.")
    plan = brain.notes.plan_delete(ids)
    seal = hashlib.sha256(json.dumps([[note.id, note.version, lines] for note, lines in plan]).encode()).hexdigest()
    return plan, seal


def _in_backup(console, plan):
    """What a backup still holds of these notes. Notes only know the day they came in."""
    told = backup_since(console.home, "")
    if told["at"]:
        last = datetime.fromisoformat(told["at"].replace("Z", "+00:00")).astimezone().date().isoformat()
        first = min(day_of(note.header.words("added")) or "" for note, _ in plan)
        told.update(at=told["at"] if first <= last else None, sure=first < last)
    return told


@action("delete-look")
def delete_look(console, args, brain):
    plan, seal = _plan(args, brain)
    return {"count": len(plan), "seal": seal, "notes": [{"id": note.id, "title": note.title, "lines": lines} for note, lines in plan[:PAGE]], "backup": _in_backup(console, plan)}


@action("delete-now", needs_brain=False)
def delete_now(console, args):
    def delete(brain, progress=None):
        plan, seal = _plan(args, brain)
        if seal != args.text("seal"):
            raise Problem("Something changed after you saw the list. Nothing was deleted. Look at the new list first.")
        brain.delete_forever(plan, progress)
        return len(plan)

    count = args.number("count")
    if count <= MANY:
        with console.brain() as brain:
            return {"count": delete(brain)}

    def work(job):
        with console.brain() as brain:
            told = _in_backup(console, _plan(args, brain)[0])
            say = f"{delete(brain, job.at)} notes are deleted forever."
        return say + (f" Your last backup {'still holds' if told['sure'] else 'may still hold'} them." if told["at"] else "")
    return {"job": console.start(Job("delete", "Deleting notes", count), work)}


@action("archive-source", needs_brain=False)
def archive_source(console, args):
    source = args.text("source")

    def archive(brain, progress=None):
        active = {row["id"] for row in brain.notes.rows()}
        ids = [note_id for note_id in brain.intake.notes_from(source) if note_id in active]
        if not ids:
            raise Problem("All notes from there are in the archive already.")
        return len(brain.archive(ids, progress)), last_line(brain)

    with console.brain() as brain:
        total = len(brain.intake.notes_from(source))
        if total <= MANY:
            count, undo = archive(brain)
            return {"count": count, "undo": undo}

    def work(job):
        with console.brain() as brain:
            count, job.undo = archive(brain, job.at)
        return f"{count} notes are in the archive."
    return {"job": console.start(Job("archive", "Putting notes in the archive", total), work)}


# ---- The mark -------------------------------------------------------------


@action("marks")
def marks(console, args, brain):
    found = []
    for kind, value in brain.privacy.listed():
        told = {"kind": kind, "value": value, "title": value}
        if kind == "note":
            row = brain.notes._row(value)
            told["title"] = rows_told(brain, [row])[0]["title"] if row else value
        found.append(told)
    return {"marks": found, "shared": len(brain.notes_for_assistant()), "notes": len(brain.notes.rows())}


@action("mark")
def mark(console, args, brain):
    kind, value, on = args.text("kind"), args.text("value"), args.yes("on")
    if kind not in KINDS or not value.strip():
        raise Problem("Say what to mark: a note, a label, a collection or a source.")
    if kind == "note":
        brain.notes.set_mark(value) if on else brain.notes.clear_mark(value)
        note = brain.notes.get(value)
        left = brain.privacy.reasons(note.id, note.header)
    elif on:
        brain.privacy.add(kind, value)
        left = []
    else:
        brain.privacy.remove(kind, value)
        left = []
    brain.records.log("marked as kept from assistant" if on else "removed a mark", f"{kind} {value}")
    return {"kept": left}
