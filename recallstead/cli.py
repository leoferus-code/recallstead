"""The command line. It only talks to the owner; the work is in the core."""

import argparse
import json
import os
import shlex
import sqlite3
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

from . import __version__, files
from .brain import Brain, create
from .errors import Problem
from .header import day_of, split
from .notes import MY_FIELD, one_line
from .privacy import KINDS

SAMPLE = 10


def clean(text):
    """Notes can hold hidden control characters that would confuse a terminal."""
    text = str(text).encode("utf-8", "replace").decode("utf-8")
    return "".join(c if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf") or c in "\u200c\u200d" else "\ufffd" for c in text.replace("\r\n", "\n"))


def say(text=""):
    print(clean(text))


def tell(text):
    print(clean(text), file=sys.stderr)


def show_progress(count, total):
    """For long jobs. The core calls it after each group."""
    if total is None or total > 100:
        tell(f"{count} done so far" if total is None else f"{count} of {total} done")


def confirm(question, word, yes):
    """Ask before something big. Without a person to answer, the answer is no."""
    if yes:
        return
    say(f"{question} Type {word} to go on, or press Enter to stop.")
    try:
        answer = input("> ")
    except EOFError:
        answer = ""
    if answer.strip().lower() != word:
        raise Problem("Stopped. Nothing was changed.")


def read_words(args):
    if args.text is not None:
        return args.text
    if args.file:
        try:
            data = sys.stdin.buffer.read() if args.file == "-" else Path(args.file).read_bytes()
            return data.decode("utf-8").removeprefix("\ufeff")
        except UnicodeDecodeError:
            raise Problem(f"{args.file} is not UTF-8 text. Save it as UTF-8 and try again.")
    return None


def fields_from(args):
    """Header fields from the options that were given."""
    fields = {}
    for name in ("collection", "due", "created", "type"):
        value = getattr(args, name, None)
        if value is not None:
            if name in ("due", "created") and value and not day_of(value):
                raise Problem(f"The {name} date {value!r} is not a date. Write it as year-month-day, such as 2030-03-05.")
            fields[name] = one_line(value) or None
    if args.label is not None:
        fields["labels"] = list(dict.fromkeys(filter(None, (one_line(part) for label in args.label for part in label.split(","))))) or None
    for pair in args.my or []:
        name, equals, value = pair.partition("=")
        if not equals or not MY_FIELD.fullmatch(f"my.{name}"):
            raise Problem(f"{pair!r} is not understood. Write your own field as --my room=kitchen, with a one-word name.")
        fields[f"my.{name}"] = one_line(value) or None
    return fields


# ---- Commands -------------------------------------------------------------


def do_init(args):
    home = create(args.home, args.start_new_records)
    say(f"Your Recallstead is ready in {home}\nYour notes are in {home / 'brain' / 'notes'}. Back up the brain folder.")


def do_add(brain, args):
    text = read_words(args)
    note = brain.notes.create(args.title, text or "", fields_from(args), private=args.keep_from_assistant)
    brain.records.log("added a note", note.id)
    say(f"Saved note {note.id} as notes/{note.path}")


def do_list(brain, args):
    rows = brain.notes.rows(archived=args.archived)
    for row in rows:
        try:
            note = brain.notes.get(row["id"])
        except Problem as error:
            say(f"{row['id']}  {row['path']}  ({error})")
            continue
        extra = ["its file was deleted"] if row["state"] == "missing" else []
        if brain.privacy.reasons(note.id, note.header):
            extra.append("kept from assistant")
        say(f"{note.id}  {note.title}" + (f"  ({', '.join(extra)})" if extra else ""))
    say(f"{len(rows)} note(s) in the archive list." if args.archived else f"{len(rows)} note(s).")


def do_show(brain, args):
    if args.version is not None:
        brain.notes.get(args.id)
        say(split(brain.notes.read_version(args.id, args.version).decode("utf-8"))[1])
        return
    note = brain.notes.get(args.id)
    say(f"{note.title}\nid: {note.id}\nfile: notes/{note.path}\nstate: {'its file was deleted' if note.state == 'missing' else note.state}")
    for name, value in note.facts().items():
        if name not in ("title", "text") and value:
            say(f"{name}: {', '.join(value) if isinstance(value, list) else value}")
    for reason in brain.privacy.reasons(note.id, note.header):
        say(f"kept from assistant: {reason}")
    if brain.records.one("SELECT 1 FROM source_items WHERE note_id = ? AND gone = 1", note.id):
        say("no longer at the source")
    say()
    say(note.text)


def do_edit(args):
    """The folder is not locked while the owner's editor is open."""
    text = read_words(args)
    with opened(args) as brain:
        base = brain.notes.get(args.id)
        if base.state != "active":
            raise Problem(f"Note {base.id} is in the archive list. Bring it back first: recallstead bring-back {base.id}")
        folder = brain.state / "editing"
        files.make_folder(folder)
    draft = None
    if text is None:
        handle, draft = tempfile.mkstemp(prefix="note-", suffix=".md", dir=folder)
        with os.fdopen(handle, "wb") as out:
            out.write(base.text.encode("utf-8"))
        editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "nano"
        try:
            code = subprocess.call([*shlex.split(editor), draft])
        except OSError as error:
            os.unlink(draft)
            raise Problem(f"The editor {editor!r} did not start: {error.strerror}. Set EDITOR to a program you have, or use --text or --file.")
        if code != 0:
            raise Problem(f"The editor ended with an error, so nothing was saved. Your words are still in {draft}")
        try:
            text = Path(draft).read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            raise Problem(f"The edited file could not be read as UTF-8 text, so nothing was saved. Look at {draft}")
    try:
        with opened(args) as brain:
            note, second = brain.notes.edit(base, text)
            brain.records.log("edited a note", note.id)
    except BaseException:
        if draft:
            tell(f"Your words are still in {draft}")
        raise
    if draft:
        os.unlink(draft)
    if second:
        say(f"Note {note.id} was changed somewhere else while you edited it. Both versions are kept.\nYours is note {second.id}. Choose with: recallstead settle {second.id} --keep first, second or both")
    else:
        say(f"Saved. Earlier versions: recallstead history {note.id}")


def do_change(brain, args):
    fields = fields_from(args)
    if not fields:
        raise Problem("Say what to change, such as --label pottery or --due 2030-03-05. An empty value removes the field.")
    before = brain.notes.get(args.id)
    was_kept = brain.privacy.reasons(before.id, before.header)
    note = brain.notes.change(args.id, fields)
    brain.records.log("changed note details", note.id)
    say(f"Saved the details of note {note.id}.")
    if was_kept and not brain.privacy.reasons(note.id, note.header):
        say("Take care: the assistant may now see this note. To prevent that: recallstead mark note " + note.id)


def do_rename(brain, args):
    note = brain.notes.rename(args.id, args.title)
    brain.records.log("renamed a note", note.id)
    say(f"Note {note.id} is now {note.title!r}, in notes/{note.path}")


def do_move(brain, args):
    note = brain.notes.move(args.id, args.folder)
    brain.records.log("moved a note", note.id)
    say(f"Note {note.id} is now in notes/{note.path}")


def do_history(brain, args):
    note = brain.notes.get(args.id)
    versions = brain.notes.versions(note.id)
    for path in versions:
        number, stamp = path.stem.split("-")
        say(f"{int(number)}  replaced {stamp[:4]}-{stamp[4:6]}-{stamp[6:8]} {stamp[9:11]}:{stamp[11:13]} UTC")
    say(f"{len(versions)} earlier version(s). See one with: recallstead show {note.id} --version NUMBER")


def do_bring_back(brain, args):
    if args.version is not None:
        brain.notes.bring_back_words(args.id, args.version)
        say(f"Note {args.id} has the words of version {args.version} again. The words it had are now in its history.")
    else:
        note = brain.notes.bring_back(args.id)
        say(f"Note {args.id} is back, in notes/{note.path}")
    brain.records.log("brought back a note", args.id)


def chosen_notes(brain, args):
    if bool(args.ids) == bool(args.source):
        raise Problem("Give one or more note ids, or --source NAME for all notes from one source.")
    if not args.source:
        return args.ids
    ids = brain.intake.notes_from(args.source)
    if not ids:
        raise Problem(f"No notes came from a source named {args.source!r}. 'recallstead sources' lists them.")
    return ids


def do_archive(brain, args):
    ids = chosen_notes(brain, args)
    if args.source:
        ids = [i for i in ids if brain.notes.get(i).state == "active"]
        if not ids:
            raise Problem(f"All notes from {args.source} are already in the archive list.")
        confirm(f"{len(ids)} note(s) from {args.source} will go to the archive.", "archive", args.yes)
    done = brain.archive(ids, show_progress)
    say(f"{len(done)} note(s) archived. They are hidden, not gone. See them with: recallstead list --archived")


def do_delete(brain, args):
    plan = brain.notes.plan_delete(chosen_notes(brain, args))
    say(f"This will be deleted forever, for {len(plan)} note(s):")
    for note, lines in plan:
        say(f"\n{note.id}  {note.title}")
        for line in lines:
            say(f"  - {line}")
    say("\nThis cannot be undone. Backups you made earlier still hold these notes.")
    confirm("Delete all of this?", "delete", args.yes)
    brain.delete_forever(plan, show_progress)
    say(f"{len(plan)} note(s) deleted forever.")


def do_clashes(brain, args):
    pairs = brain.notes.clashes()
    for first, second in pairs:
        say(f"Note {first} has a second version: {second.id}  {second.title}")
    say(f"{len(pairs)} to settle." + (" Use: recallstead settle SECOND-ID --keep first, second or both" if pairs else ""))


def do_settle(brain, args):
    brain.notes.settle(args.id, args.keep)
    brain.records.log("settled a clash", args.id)
    say("Settled. " + ("Both notes stay." if args.keep == "both" else "The version you did not keep is not deleted: look in history and the archive list."))


def do_mark(brain, args):
    if args.kind == "note":
        brain.notes.set_mark(args.value)
    else:
        brain.privacy.add(args.kind, args.value)
    brain.records.log("marked as kept from assistant", f"{args.kind} {args.value}")
    say(f"The {args.kind} {args.value} is now kept from the assistant. This cannot call back anything that was already sent to one.")


def do_unmark(brain, args):
    if args.kind == "note":
        brain.notes.clear_mark(args.value)
        note = brain.notes.get(args.value)
        left = brain.privacy.reasons(note.id, note.header)
        if left:
            say(f"The mark on the note is removed, but it is still kept from the assistant: {'; '.join(left)}.")
        else:
            say(f"The assistant may now see note {note.id}.")
    elif brain.privacy.remove(args.kind, args.value):
        say(f"The mark on {args.kind} {args.value} is removed. Notes with their own mark keep it.")
    else:
        raise Problem(f"The {args.kind} {args.value!r} has no mark. 'recallstead marks' lists them.")
    brain.records.log("removed a mark", f"{args.kind} {args.value}")


def do_marks(brain, args):
    marks = brain.privacy.listed()
    for kind, value in marks:
        say(f"{kind}: {value}")
    say(f"{len(marks)} mark(s).")


def do_assistant_view(brain, args):
    notes = brain.notes_for_assistant()
    for note in notes:
        say(f"{note.id}  {note.title}")
    say(f"The assistant may see {len(notes)} note(s).")


def do_check(brain, args):
    for path, why in brain.notes.problems:
        say(f"{os.fsencode(path).decode('utf-8', 'replace')}: {why}")
    say(f"{len(brain.notes.problems)} file(s) in the notes folder need a look." if brain.notes.problems else "All files in the notes folder are fine.")


def do_take(brain, args):
    try:
        data = json.loads(sys.stdin.buffer.read() if args.file == "-" else Path(args.file).read_bytes())
    except (ValueError, RecursionError) as error:
        raise Problem(f"{args.file} is not valid JSON: {error}. Nothing was taken.")
    reply = data if isinstance(data, dict) and "items" in data else {"items": data if isinstance(data, list) else [data]}
    if reply.get("ok") is False:
        raise Problem("The connector says this pull did not work, so nothing was taken. Run it again.")
    items = reply["items"]
    source = args.source
    if not source:
        named = {item.get("source") for item in items if isinstance(item, dict)} if isinstance(items, list) else set()
        if len(named) != 1:
            raise Problem("The file does not name exactly one source. Add --source NAME.")
        source = named.pop()
    problems = reply.get("problems") or []
    say_report(brain.intake.take(source, items, reply.get("next_bookmark"), problems if isinstance(problems, list) else [], args.files))


def say_report(report):
    """What happened to a batch of items."""
    words = {
        "waiting": "waiting in the review tray", "held": "held, because they may contain a password or code",
        "saved": "saved, because you trust this source", "known": "already known", "rejected before": "rejected before, so skipped",
        "gone": "no longer at the source; your copies stay",
    }
    for key, text in words.items():
        if report[key]:
            say(f"{report[key]} {text}")
    for source_id, why in report["problems"]:
        say(f"skipped {source_id}: {why}")
    if not any(report.values()):
        say("There was nothing new.")


def show_items(brain, rows, everything):
    for row in rows if everything else rows[:SAMPLE]:
        item = json.loads(row["item"])
        about = [row["source"], {"new": "new", "update": f"update of {row['note_id']}", "moved": "moved?"}[row["kind"]]]
        if json.loads(row["files"]):
            about.append(f"{len(json.loads(row['files']))} file(s)")
        if row["status"] == "later":
            about.append("later")
        say(f"{row['id']}  {one_line(item['title']) or 'Untitled'}  ({', '.join(about)})")
        for line in (row["reason"], brain.intake.question(row)):
            if line:
                say(f"    {line}")
    if len(rows) > SAMPLE and not everything:
        say(f"... and {len(rows) - SAMPLE} more. Add --all to see them.")


def do_tray(brain, args, held=False):
    if args.id:
        row = next((r for r in brain.intake.tray(held) if r["id"] == args.id), None)
        if not row:
            raise Problem(f"{args.id!r} is not in this list. 'recallstead tray' and 'recallstead held' show what waits.")
        item = json.loads(row["item"])
        show_items(brain, [row], True)
        for key in ("created", "modified", "link", "source_id"):
            if item.get(key):
                say(f"{key}: {item[key]}")
        for kept in json.loads(row["files"]):
            say(f"file: {kept['name']}  ({kept['bytes']} bytes)")
        say()
        say(item["text"])
        return
    rows = brain.intake.tray(held, args.source)
    say(f"{len(rows)} item(s) {'held' if held else 'waiting'}.")
    show_items(brain, rows, args.all)


def do_held(brain, args):
    do_tray(brain, args, held=True)


def chosen_items(brain, args, verb):
    if bool(args.ids) == bool(args.source or args.all):
        raise Problem(f"Give one or more item ids, or --source NAME, or --all. For example: recallstead {verb} t-1a2b3c4d")
    if args.ids:
        return args.ids
    rows = brain.intake.tray(source=args.source)
    if not rows:
        raise Problem("Nothing is waiting there. Held items are never part of a whole batch; name them one by one.")
    say(f"{len(rows)} item(s) in total. Held items are not included.")
    show_items(brain, rows, False)
    confirm(f"{verb.capitalize()} all {len(rows)}?", verb, args.yes)
    return [row["id"] for row in rows]


def undo_hint(brain):
    number = brain.records.one("SELECT max(id) FROM activity WHERE steps IS NOT NULL")[0]
    return f"To undo: recallstead undo {number}"


def do_accept(brain, args):
    moved = True if args.moved else False if args.separate else None
    done, left = brain.intake.accept(chosen_items(brain, args, "accept"), args.keep, moved, show_progress)
    for tray_id in done:
        row = brain.intake._row(tray_id)
        say(f"{tray_id} accepted as note {row['new_id'] or row['note_id']}")
    for tray_id, why in left:
        say(f"{tray_id} still waits: {why}")
    say(f"{len(done)} accepted." + (f" {undo_hint(brain)}" if done else ""))
    return 1 if left else 0


def do_reject(brain, args):
    done = brain.intake.reject(chosen_items(brain, args, "reject"))
    say(f"{len(done)} rejected. The same content will not come back. A copy is kept, so this can be undone, until it drops off the activity list. {undo_hint(brain)}\nTo remove the copy now: recallstead erase ID")


def do_later(brain, args):
    done = brain.intake.later(chosen_items(brain, args, "later"))
    say(f"{len(done)} set aside for later. They stay in the tray.")


def do_trust(brain, args):
    confirm(f"New items from {args.source} will become notes without asking you. The password check still runs.", "trust", args.yes)
    say(f"{args.source} is now trusted." if brain.intake.trust(args.source) else f"{args.source} was already trusted.")


def do_untrust(brain, args):
    say(f"{args.source} goes to the review tray again." if brain.intake.trust(args.source, False) else f"{args.source} was not trusted.")


def do_sources(brain, args):
    names = [row[0] for row in brain.records.all(
        "SELECT source FROM source_items UNION SELECT source FROM bookmarks UNION SELECT source FROM tray UNION SELECT source FROM trusted ORDER BY 1")]
    for name in names:
        facts = [f"{len(brain.intake.notes_from(name))} note(s)"]
        if brain.intake.trusted(name):
            facts.append("trusted")
        if brain.privacy.has("source", name):
            facts.append("kept from assistant")
        if brain.intake.bookmark(name) is not None:
            bookmark = brain.intake.bookmark(name)  # some connectors keep a long list in it
            facts.append(f"bookmark {bookmark[:40]}{'...' if len(bookmark) > 40 else ''}")
        say(f"{name}: {', '.join(facts)}")
    say(f"{len(names)} source(s).")


def do_activity(brain, args):
    for row in reversed(brain.records.all("SELECT * FROM activity ORDER BY id DESC LIMIT ?", args.limit)):
        steps = json.loads(row["steps"]) if row["steps"] else []
        count = f" {len(steps)} item(s)" if steps and steps[0]["did"] != "trust" else ""
        state = "  [undone]" if row["undone"] else "  [can be undone]" if steps else ""
        say(f"{row['id']}  {row['at'][:16].replace('T', ' ')}  {row['action']}{count}  {row['detail']}{state}")


def do_undo(brain, args):
    count, problems = brain.undo(args.line, show_progress)
    say(f"{count} step(s) undone.")
    for problem in problems:
        say(f"Not undone: {problem}")
    return 1 if problems else 0


def do_search(brain, args):
    find = brain.search_for_assistant if args.as_assistant else brain.search
    hits = find(" ".join(args.words), args.limit)
    for hit in hits:
        title = brain.notes.get(hit.note_id).title
        say(f"{hit.note_id}  {title}  (score {hit.score:.3g})")
        say("    " + hit.passage.replace("\n", "\n    "))
    say(f"{len(hits)} found." if hits else "Nothing found. Every word must be in the note. Try fewer or other words.")


def do_rebuild_index(brain, args):
    brain.drop_index()
    brain.search("rebuild")
    brain.search_for_assistant("rebuild")
    say("The search index was built again from your notes.")


# ---- Reading the command line ---------------------------------------------


def build_parser():
    parser = argparse.ArgumentParser(prog="recallstead", description="A personal memory made of plain files.")
    parser.add_argument("--home", default=os.environ.get("RECALLSTEAD_HOME") or "~/recallstead",
                        help="the folder that holds brain and state (default: RECALLSTEAD_HOME, or ~/recallstead)")
    parser.add_argument("--version", action="version", version=f"recallstead {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def command(name, run, text):
        sub = commands.add_parser(name, help=text, description=text)
        sub.set_defaults(run=run)
        return sub

    def words(sub):
        group = sub.add_mutually_exclusive_group()
        group.add_argument("--text", help="the words of the note")
        group.add_argument("--file", help="read the words from this file; - reads what you type or pipe in")

    def details(sub):
        sub.add_argument("--label", action="append", help="a label; repeat for more")
        sub.add_argument("--collection")
        sub.add_argument("--due", help="makes it a reminder, such as 2030-03-05")
        sub.add_argument("--created", help="when it was first written, if you know")
        sub.add_argument("--type")
        sub.add_argument("--my", action="append", metavar="NAME=VALUE", help="a field of your own, such as room=kitchen")

    def yes(sub):
        sub.add_argument("--yes", action="store_true", help="do not ask")

    def limit(sub, default):
        sub.add_argument("--limit", type=positive, default=default)

    sub = command("init", do_init, "make a new, empty Recallstead")
    sub.add_argument("--start-new-records", action="store_true", help="only if the records file is lost and you have no backup")

    sub = command("add", do_add, "write a new note")
    sub.add_argument("title")
    words(sub)
    details(sub)
    sub.add_argument("--keep-from-assistant", action="store_true")

    sub = command("list", do_list, "list your notes")
    sub.add_argument("--archived", action="store_true", help="list archived notes and notes whose file was deleted")

    sub = command("show", do_show, "show one note")
    sub.add_argument("id")
    sub.add_argument("--version", type=positive, help="an earlier version, by number")

    sub = command("edit", do_edit, "change the words of a note, in your editor or with --text or --file")
    sub.add_argument("id")
    words(sub)

    sub = command("change", do_change, "change labels, dates and other details")
    sub.add_argument("id")
    details(sub)

    sub = command("rename", do_rename, "give a note another title")
    sub.add_argument("id")
    sub.add_argument("title")

    sub = command("move", do_move, "put a note in another folder inside notes")
    sub.add_argument("id")
    sub.add_argument("folder", help="such as pottery/tests, or . for the top")

    command("history", do_history, "list the earlier versions of a note").add_argument("id")

    sub = command("bring-back", do_bring_back, "bring back an archived or deleted file, or an earlier version")
    sub.add_argument("id")
    sub.add_argument("--version", type=positive, help="use the words of this earlier version")

    for name, run, text in (("archive", do_archive, "hide notes without deleting them"), ("delete", do_delete, "delete notes forever, after showing what will go")):
        sub = command(name, run, text)
        sub.add_argument("ids", nargs="*", metavar="ID")
        sub.add_argument("--source", help="all notes from this source")
        yes(sub)

    command("clashes", do_clashes, "list notes that were changed in two places")
    sub = command("settle", do_settle, "choose between two versions")
    sub.add_argument("id", help="the id of the second version")
    sub.add_argument("--keep", choices=("first", "second", "both"), required=True)

    for name, run, text in (("mark", do_mark, "keep something from the assistant and all modules"), ("unmark", do_unmark, "remove such a mark")):
        sub = command(name, run, text)
        sub.add_argument("kind", choices=KINDS)
        sub.add_argument("value", help="a note id, or the name of the label, collection or source")
    command("marks", do_marks, "list the marks")
    command("assistant-view", do_assistant_view, "list exactly the notes an assistant may see")
    command("check", do_check, "look at the notes folder and list files with a problem")

    sub = command("take", do_take, "take in items from a JSON file")
    sub.add_argument("file", help="an item, a list of items, or a pull reply; - reads from a pipe")
    sub.add_argument("--source", help="the name of the source, if the file does not tell")
    sub.add_argument("--files", help="the folder that attachment paths start from")

    for name, run, text in (("tray", do_tray, "list or show what waits for you"), ("held", do_held, "list or show items that may contain a password or code")):
        sub = command(name, run, text)
        sub.add_argument("id", nargs="?", help="show this item")
        sub.add_argument("--source")
        sub.add_argument("--all", action="store_true", help="show the whole list")

    for name, run, text in (("accept", do_accept, "turn waiting items into notes"), ("reject", do_reject, "say no to waiting items"), ("later", do_later, "decide another time")):
        sub = command(name, run, text)
        sub.add_argument("ids", nargs="*", metavar="ID")
        sub.add_argument("--source", help="everything waiting from this source")
        sub.add_argument("--all", action="store_true", help="everything waiting")
        yes(sub)
        if name == "accept":
            sub.add_argument("--keep", choices=("mine", "new", "both"), help="if you edited the note and the source changed too")
            group = sub.add_mutually_exclusive_group()
            group.add_argument("--moved", action="store_true", help="yes, it is the same item in a new place")
            group.add_argument("--separate", action="store_true", help="no, make a separate note")

    sub = command("trust", do_trust, "let a source skip the review tray")
    sub.add_argument("source")
    yes(sub)
    command("untrust", do_untrust, "send a source to the review tray again").add_argument("source")
    command("sources", do_sources, "list sources, their notes and bookmarks")

    limit(command("activity", do_activity, "list what happened, newest last"), 30)
    command("undo", do_undo, "undo a line of the activity list").add_argument("line", type=positive)

    sub = command("search", do_search, "find notes by words")
    sub.add_argument("words", nargs="+")
    limit(sub, 10)
    sub.add_argument("--as-assistant", action="store_true", help="show only what an assistant would find")
    command("rebuild-index", do_rebuild_index, "throw the search index away and build it again")
    add_commands(command)
    return parser


def add_commands(command):
    from . import backup_cli, cli_modules, web_cli  # they use the helpers above

    cli_modules.add_commands(command)
    backup_cli.add_commands(command)
    web_cli.add_commands(command)


def positive(text):
    number = int(text)
    if not 1 <= number <= 1_000_000_000:
        raise ValueError
    return number


positive.__name__ = "whole number"  # argparse shows this in its message


def drop_output():
    """Stop Python from trying again to print what could not be printed."""
    try:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    except (OSError, ValueError):
        pass


def show_notices(brain):
    for line in brain.notes.notices:
        tell(f"Note: {line}")
    brain.notes.notices.clear()


def opened(args):
    """Open the brain, and pass on what the core wants the owner to know."""
    brain = Brain(args.home)
    show_notices(brain)
    if brain.notes.problems and args.command != "check":
        tell(f"Note: {len(brain.notes.problems)} file(s) in the notes folder need a look. Run: recallstead check")
    return brain


def main(argv=None):
    os.umask(0o077)  # nothing we make is for other users of this computer
    args = build_parser().parse_args(argv)
    try:
        if args.run in (do_init, do_edit) or getattr(args, "without_brain", False):
            return args.run(args) or 0
        with opened(args) as brain:
            code = args.run(brain, args) or 0
            show_notices(brain)
        sys.stdout.flush()  # so a failure to print is reported below
        return code
    except Problem as error:
        tell(error)
    except BrokenPipeError:
        drop_output()
    except KeyboardInterrupt:
        tell("Stopped.")
    except sqlite3.Error as error:
        tell(f"A database file could not be used: {error}. Nothing was half-saved. Check that the disk is not full or read-only, then try again.")
    except OSError as error:
        if error.filename is None:
            drop_output()
        tell(f"A file could not be used: {error.filename or 'a file being written'}: {error.strerror}. Check that it exists, that you may use it, and that the disk is not full.")
    return 1
