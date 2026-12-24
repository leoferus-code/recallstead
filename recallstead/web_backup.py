"""What the page can do about places on the disk: starting, folders to pick, backup and restore.

Only here, and where a module or import folder is picked, does the page name a
place on the disk. Each goes to the engine function that checks such places.
"""

import os
import secrets
import shlex
import sys
from datetime import datetime
from pathlib import Path

from . import backup, backup_cli
from .brain import create
from .errors import Problem
from .web_core import Job, action, for_page

STEPS = ("note", "import", "backup", "practice")
NEXT = {"Choose": "setup", "Connect": "connect", "Set": "new place", "Make": "now", "Practice": "practice", "Let": "schedule"}  # by the first word of next_step
TRIES = 3


def folder_from(args, name="folder"):
    """A folder the owner picked or typed. The engine checks it before it is used."""
    text = args.text(name, limit=4000).strip()
    if not text or not text.isprintable() or not text.startswith(("/", "~")):
        raise Problem("Pick a folder, or type its whole path. It starts with / or with ~/ for your own folder.")
    try:
        return Path(text).expanduser()
    except RuntimeError:
        raise Problem("There is no such user folder. Type the whole path, starting with /.")


def command(home, *words):
    """The line that starts this program for this folder, also if it was never installed."""
    program = shlex.quote(str(Path(__file__).resolve().parent.parent))
    return f"cd {program} && {shlex.join([sys.executable, '-m', 'recallstead', '--home', str(home), *words])}"


def backup_told(home):
    told = backup.status(home)
    return {**told, "problems": [for_page(say) for say in told["problems"]], "next_step": NEXT.get((told["next_step"] or "").split(" ")[0])}


def backup_since(home, moment):
    """The last good backup, if it is not older than `moment`. Then it still holds what was here at that moment.

    Backup places that were used before the present one are not known here.
    """
    told = backup.status(home)
    return {"set_up": told["set_up"], "running": told["running"], "at": told["last_good"] if told["last_good"] and told["last_good"] >= moment else None}


# ---- The start ------------------------------------------------------------


@action("state", needs_brain=False)
def state(console, args):
    """How far the setup is. Asked when the page opens."""
    told = {"ready": console.has_brain(), "home": str(console.home), "start": command(console.home, "console"), "setup": None}
    if not told["ready"]:
        return told
    with console.brain() as brain:
        done = {
            "note": brain.records.one("SELECT 1 FROM notes") is not None,
            "import": bool(brain.connectors.sources()) or brain.records.one("SELECT 1 FROM source_items") is not None,
        }
    status, known = backup.status(console.home), console.remembered()
    done |= {"backup": status["last_good"] is not None, "practice": status["last_practice"] is not None}
    skipped = [step for step in STEPS if step in known.get("skipped", []) and not done[step]]
    if not done["backup"] and "backup" in skipped and "practice" not in skipped:
        skipped.append("practice")  # there is nothing to practise with
    told["setup"] = {"done": [step for step in STEPS if done[step]], "skipped": skipped,
                     "next": next((step for step in STEPS if not done[step] and step not in skipped), None), "closed": known.get("setup_closed") is True or all(done.values())}
    return told


@action("setup-skip", needs_brain=False)
def setup_skip(console, args):
    if not console.has_brain():
        raise Problem("Choose a place for your notes first.")
    step, known = args.text("step"), console.remembered()
    if step == "all":
        console.remember(setup_closed=True)
    elif step == "none":
        console.remember(setup_closed=False, skipped=[])
    elif step in STEPS:
        console.remember(skipped=sorted({*filter(STEPS.__contains__, known.get("skipped", [])), step}))


@action("start-here", needs_brain=False)
def start_here(console, args):
    """Make a new Recallstead, or go on with one that is in the folder already."""
    if console.has_brain():
        raise Problem(f"You already have a Recallstead in {console.home}. Reload the page.")
    folder = folder_from(args)
    before, console.home = console.home, folder.absolute()
    found = console.has_brain()
    try:
        if not found:
            create(console.home)
        with console.brain():
            pass
    except BaseException:
        console.home = before
        raise
    return {"home": str(console.home), "found": found, "moved": console.home != before}


# ---- Picking a folder -----------------------------------------------------


@action("folders", needs_brain=False)
def folders(console, args):
    """Folders to pick from. The page sends back the number of one it was shown, never a path."""
    seen, number = console.memory.setdefault("folders", []), args.number("open", None)
    if number is None:
        user = Path.home()
        starts = [("Your own folder", user), *((str(path), path) for root in ("/media/" + user.name, "/run/media/" + user.name, "/mnt") for path in _inside(root))]
        here, shown = None, starts
    elif number < len(seen):
        here = seen[number]
        shown = [(path.name, path) for path in _inside(here, tell=True)]
    else:
        raise Problem("This list is from an earlier visit. Close it and open it again.")

    if len(seen) > 50_000:  # only between two lists, so that the numbers of one list stay right
        seen.clear()

    def give(path):
        seen.append(path)
        return len(seen) - 1

    return {"here": str(here) if here else None, "up": give(here.parent) if here and here != here.parent else None,
            "folders": [{"number": give(path), "name": name} for name, path in shown[:500]], "more": max(0, len(shown) - 500)}


def _inside(folder, tell=False):
    """The visible folders in a folder. Links are left out."""
    try:
        with os.scandir(folder) as entries:
            found = [Path(entry.path) for entry in entries if not entry.name.startswith(".") and entry.name.isprintable() and entry.is_dir(follow_symlinks=False)]
    except OSError as error:
        if tell:
            raise Problem(f"This folder cannot be opened: {error.strerror}. Pick another one.")
        return []
    return sorted(found, key=lambda path: path.name.casefold())


# ---- Backup ---------------------------------------------------------------


@action("backup", needs_brain=False)
def backup_status(console, args):
    told = backup_told(console.home)
    try:
        backup.find_restic()
        told["missing"] = None
    except Problem as error:
        told["missing"] = str(error)
    return told


@action("backup-place", needs_brain=False)
def backup_place(console, args):
    """Look at a folder before it is used for backups."""
    backup.find_restic()
    seen = backup.look_at_place(console.home, folder_from(args))
    console.memory["backup"] = {"folder": folder_from(args), "exists": seen["exists"], "phrase": None}
    return {"repository": str(seen["repository"]), "exists": seen["exists"], "same_disk": seen["same_disk"]}


def _new_backup(console):
    if not console.memory.get("backup"):
        raise Problem("Choose the folder for the backup first.")
    return console.memory["backup"]


@action("backup-phrase", needs_brain=False)
def backup_phrase(console, args):
    """Make a new phrase. This is the only answer that ever holds it."""
    new = _new_backup(console)
    if new["exists"]:
        raise Problem("This backup has a phrase already. Type that one.")
    phrase = backup.new_phrase()
    new.update(phrase=phrase, asked=sorted(secrets.SystemRandom().sample(range(1, backup.PHRASE_WORDS + 1), 3)), left=TRIES)
    return {"words": phrase.split(), "asked": new["asked"]}


@action("backup-finish", needs_brain=False)
def backup_finish(console, args):
    """Set the backup up, after the owner proved to have the phrase."""
    new = _new_backup(console)
    if new["exists"]:
        phrase = args.text("phrase")
    else:
        if not new["phrase"]:
            raise Problem("Ask for a recovery phrase first.")
        words, typed = new["phrase"].split(), args.texts("words", count=3)
        wrong = [number for number, word in zip(new["asked"], typed) if word.strip().lower() != words[number - 1]]
        if wrong or len(typed) != 3:
            new["left"] -= 1
            if not new["left"]:
                new["phrase"] = None
                raise Problem("Those are not the words. That phrase is thrown away and nothing was set up. Go back and write down a new one.")
            raise Problem(f"Word {' and word '.join(map(str, wrong)) or 'by word'}: this is not what you were shown. Look at your paper again.")
        phrase = new["phrase"]
    backup.set_up(console.home, new["folder"], phrase, replace=backup.status(console.home)["set_up"])
    console.memory.pop("backup")


def size(count):
    return backup_cli.size(count)


@action("backup-now", needs_brain=False)
def backup_now(console, args):
    def work(job):
        made = backup.back_up(console.home)
        if made["left_out"]:
            job.lines.append(f"{len(made['left_out'])} item(s) were left out, because they are not ordinary files.")
        if made["problem"]:
            job.lines.append(for_page(made["problem"]))
        return f"The backup is good. It holds {made['files']} files, {size(made['bytes'])}."
    return {"job": console.start(Job("backup", "Making a backup"), work)}


@action("practice", needs_brain=False)
def practice(console, args):
    def work(job):
        done = backup.practice(console.home)
        return f"The practice worked. {done['files']} files came back exactly as they were, with {done['notes']} {'note' if done['notes'] == 1 else 'notes'}. The practice copy is removed again."
    return {"job": console.start(Job("practice", "Practising a restore"), work)}


@action("backup-check", needs_brain=False)
def backup_check(console, args):
    def work(job):
        backup.check(console.home)
        return "The whole backup was read. No damage was found."
    return {"job": console.start(Job("check", "Checking the whole backup"), work)}


@action("export", needs_brain=False)
def export(console, args):
    folder = folder_from(args)

    def work(job):
        done = backup.export_notes(console.home, folder)
        if done["left_out"]:
            job.lines.append(f"{len(done['left_out'])} item(s) were left out, because they are links or not ordinary files.")
        return f"{done['files']} files are in {done['folder']} now. They are plain files and not locked."
    return {"job": console.start(Job("export", "Copying your notes"), work)}


@action("backups", needs_brain=False)
def backups(console, args):
    place = folder_from(args, "place") if args.text("place", None, 4000) else None
    return {"backups": backup.backups(console.home, place, args.text("phrase", None))[::-1]}


@action("restore", needs_brain=False)
def restore(console, args):
    """Bring a backup back into a new folder. Without a Recallstead here, that folder is then used."""
    place = folder_from(args, "place") if args.text("place", None, 4000) else None
    folder, which, phrase = folder_from(args), args.text("which", None), args.text("phrase", None)
    fresh = not console.has_brain()

    def work(job):
        done = backup.restore(console.home, folder, which, place, phrase)
        if fresh:
            console.home = Path(done["folder"])
        if done["problems"]:
            job.lines.append(f"{len(done['problems'])} file(s) in the notes folder need a look, as before the backup.")
        if not fresh:
            job.lines.append(f"To use these notes, stop the console and start it with: {command(done['folder'], 'console')}")
        when = datetime.fromisoformat(done["at"].replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M")
        return f"The backup of {when} is back in {done['folder']}, with {done['notes']} {'note' if done['notes'] == 1 else 'notes'}. Every file is as it was."
    return {"job": console.start(Job("restore", "Bringing your notes back", about="fresh" if fresh else None), work)}


@action("schedule", needs_brain=False)
def schedule(console, args):
    """The text of the daily schedule. Adding it stays a command, because it changes the computer outside Recallstead."""
    kind, at = "systemd" if backup_cli.has_systemd() else "cron", "13:00"
    plan = backup_cli.schedule_plan(console.home, kind, at)
    return {
        "at": at, "kind": kind, "files": [{"name": "Your crontab", "text": plan}] if kind == "cron" else [{"name": str(path), "text": text} for path, text in plan.items()],
        "command": command(console.home, "backup", "schedule", "--add", "--at", at),
    }
