"""What the page can do with the review tray, the held list, the activity list and undo."""

import json

from .errors import Problem
from .notes import one_line
from .web_backup import backup_since
from .web_core import BIGGEST, MANY, Job, action
from .web_notes import last_line

PAGE = 20
START = 600     # characters of an item shown before "Show all"
CHUNK = 500     # items accepted in one go; other requests get a turn in between
WORDS = {
    "waiting": "waiting for you in Review", "held": "held apart, because they may contain a password or code",
    "saved": "saved, because you trust this place", "known": "already known", "rejected before": "left out before, so skipped",
    "gone": "no longer there; your copies stay",
}


def _item(brain, row, whole=False):
    item = json.loads(row["item"])
    text = item["text"]
    told = {
        "id": row["id"], "title": one_line(item["title"]) or "Untitled", "source": row["source"], "place": item.get("link") or row["source_id"],
        "day": (item.get("created") or item.get("modified") or "")[:10], "later": row["status"] == "later", "held": row["status"] == "held", "kind": row["kind"],
        "reason": row["reason"], "text": text if whole else text[:START], "cut": not whole and len(text) > START,
        "files": [{"name": kept["name"], "bytes": kept["bytes"]} for kept in json.loads(row["files"])], "ask": None, "mine": None,
    }
    if row["kind"] == "moved":
        told["ask"] = "moved"
        if not row["note_id"]:
            earlier = brain.intake._row(row["earlier_tray_id"])
            told["same_as"] = one_line(json.loads(earlier["item"])["title"]) if earlier else None
    if row["note_id"]:
        try:
            note = brain.notes.get(row["note_id"])
        except Problem:
            return told
        told["mine"] = {"id": note.id, "title": note.title, "state": note.state, "text": note.text if whole else note.text[:START], "cut": not whole and len(note.text) > START}
        if row["kind"] == "update" and brain.intake.question(row):
            told["ask"] = "both changed"
    return told


@action("tray")
def tray(console, args, brain):
    source, start = args.text("source", None), args.number("start", 0)
    everything = brain.intake.tray()
    sources = {}
    for row in everything:
        sources[row["source"]] = sources.get(row["source"], 0) + 1
    rows = sorted((row for row in everything if source is None or row["source"] == source), key=lambda row: row["status"] == "later")
    return {
        "sources": [{"source": name, "count": count} for name, count in sources.items()], "total": len(rows),
        "items": [_item(brain, row) for row in rows[start:start + PAGE]],
        "held": len(brain.intake.tray(held=True)), "left_out": len(brain.intake.erasable()),
    }


@action("held")
def held(console, args, brain):
    return {"items": [_item(brain, row) for row in brain.intake.tray(held=True)]}


@action("left-out")
def left_out(console, args, brain):
    rows = brain.intake.erasable()[::-1]
    return {"total": len(rows), "items": [{"id": row["id"], "title": one_line(json.loads(row["item"])["title"]) or "Untitled", "source": row["source"]} for row in rows[:200]]}


@action("item")
def item(console, args, brain):
    row = brain.intake._row(args.text("id"))
    if not row or row["status"] not in ("waiting", "later", "held"):
        raise Problem("This item does not wait any more. Go back to Review.")
    return _item(brain, row, whole=True)


@action("decide")
def decide(console, args, brain):
    """Keep, set aside or leave out the named items."""
    ids, what = args.texts("ids", count=1000), args.text("do")
    if not ids:
        raise Problem("There is nothing to decide on.")
    if what == "keep":
        done, left = brain.intake.accept(ids, args.text("keep", None), args.yes("moved", None))
        if left and not done:
            raise Problem(left[0][1])
        rows = [brain.intake._row(tray_id) for tray_id in done]
        return {"undo": last_line(brain), "notes": [row["new_id"] or row["note_id"] for row in rows]}
    if what not in ("later", "leave"):
        raise Problem("The page sent a request that is not understood (do). Reload the page.")
    brain.intake.later(ids) if what == "later" else brain.intake.reject(ids)
    return {"undo": last_line(brain), "notes": []}


@action("decide-all", needs_brain=False)
def decide_all(console, args):
    """Keep or leave out everything that waits, or all of it from one source. Held items are never included."""
    source, what = args.text("source", None), args.text("do")
    with console.brain() as brain:
        ids = [row["id"] for row in brain.intake.tray(source=source)]
        if not ids:
            raise Problem("Nothing waits there any more.")
        if what == "leave":
            brain.intake.reject(ids)
            return {"undo": last_line(brain), "count": len(ids)}
    if what != "keep":
        raise Problem("The page sent a request that is not understood (do). Reload the page.")
    job = Job("keep", "Keeping items", len(ids), source)
    job.can_stop = True

    def work(job):
        kept = left = 0
        for start in range(0, len(ids), CHUNK):
            if job.stopping:
                break
            with console.brain() as brain:
                still = {row["id"] for row in brain.intake.tray(source=source)}
                part = [tray_id for tray_id in ids[start:start + CHUNK] if tray_id in still]  # you may have decided on some meanwhile
                done, not_done = brain.intake.accept(part, progress=lambda seen, _: job.at(start + seen)) if part else ([], [])
                if done:
                    job.undo += last_line(brain)
            kept, left, job.done = kept + len(done), left + len(not_done), min(len(ids), start + CHUNK)
        say = f"{kept} {'item is a note' if kept == 1 else 'items are notes'} now."
        if left:
            say += f" {left} still {'waits' if left == 1 else 'wait'}, because {'it needs' if left == 1 else 'they need'} an answer from you."
        return say + (" You stopped it. The rest still waits." if job.stopping else "")

    return {"job": console.start(job, work)}


def _in_backup(console, brain, ids):
    rows = [row for row in map(brain.intake._row, ids) if row]
    return backup_since(console.home, min((row["received"] for row in rows), default="9"))


@action("erase-look")
def erase_look(console, args, brain):
    """Does a backup still hold these items? Asked right before the owner confirms."""
    return _in_backup(console, brain, args.texts("ids", count=1000))


@action("erase")
def erase(console, args, brain):
    ids = args.texts("ids", count=1000)
    told = _in_backup(console, brain, ids)
    return {**told, "count": len(brain.intake.erase(ids))}


# ---- Activity and undo ----------------------------------------------------


@action("activity")
def activity(console, args, brain):
    before = args.number("before", BIGGEST)
    rows = brain.records.all("SELECT * FROM activity WHERE id < ? ORDER BY id DESC LIMIT 51", before)
    lines = []
    for row in rows[:50]:
        steps = json.loads(row["steps"]) if row["steps"] else []
        lines.append({
            "id": row["id"], "at": row["at"], "action": row["action"], "detail": row["detail"],
            "count": len(steps) if steps and steps[0]["did"] != "trust" else 0, "state": "undone" if row["undone"] else "open" if steps else "",
        })
    return {"lines": lines, "more": len(rows) > 50}


@action("undo", needs_brain=False)
def undo(console, args):
    """Undo lines of the activity list. A long one runs as a job."""
    lines = args._get("lines", list, ...)
    if not lines or len(lines) > 1000 or not all(type(line) is int and 0 < line <= BIGGEST for line in lines):
        raise Problem("The page sent a request that is not understood (lines). Reload the page.")
    with console.brain() as brain:
        total = 0
        for line in lines:
            row = brain.records.one("SELECT steps FROM activity WHERE id = ?", line)
            total += len(json.loads(row["steps"])) if row and row["steps"] else 0
        if len(lines) == 1 and total <= MANY:
            count, problems = brain.undo(lines[0])
            if problems and not count:
                raise Problem(" ".join(problems[:3]))
            return {"count": count, "problems": problems[:20]}

    def work(job):
        count = seen = 0
        for line in sorted(lines, reverse=True):
            with console.brain() as brain:
                done, problems = brain.undo(line, lambda now, _: job.at(seen + now))
            count, seen = count + done, seen + done + len(problems)
            job.lines += problems
        return f"{count} {'step was' if count == 1 else 'steps were'} undone."

    return {"job": console.start(Job("undo", "Undoing", total), work)}
