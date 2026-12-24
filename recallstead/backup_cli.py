"""The command line for backups, and the daily schedule.

add_commands() hangs `recallstead backup ...` on the main command line. These
commands take only `args`: they must not open the brain themselves.
"""

import hashlib
import os
import secrets
import shlex
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import backup, files
from .cli import confirm, say, tell
from .errors import Problem


def ask(question):
    say(question)
    try:
        return input("> ")
    except EOFError:
        raise Problem("Stopped, because there was no answer. Nothing was changed.")


def size(count):
    for unit in ("bytes", "KB", "MB", "GB"):
        if count < 1000:
            return f"{count:.0f} {unit}"
        count /= 1000
    return f"{count:.1f} TB"


def when(text):
    """A stored UTC time, in the owner's own time zone."""
    if not text:
        return "never"
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")


# ---- Commands -------------------------------------------------------------


def do_setup(args):
    already = backup.status(args.home)
    if already["set_up"] and not args.new_place:
        raise Problem(f"The backup is already set up at {already['place']}. To use another folder, add --new-place.")
    backup.find_restic()
    seen = backup.look_at_place(args.home, args.folder)
    if seen["same_disk"]:
        say("Take care: this folder is on the same disk as your notes. If that disk breaks, both are lost.")
        confirm("Use it anyway?", "same", args.yes)
    if seen["exists"]:
        say(f"There is a backup at {seen['repository']} already. You can go on with it, if it belongs to this Recallstead.")
        phrase = typed_phrase()
    else:
        phrase = shown_phrase()
    backup.set_up(args.home, args.folder, phrase, replace=args.new_place)
    say(f"The backup place is ready: {seen['repository']}")
    if already["set_up"]:
        say(f"The earlier backup was not removed. It is at {already['place']} and still needs its own phrase.")
    say("Make the first backup now: recallstead backup now")


def shown_phrase():
    phrase = backup.new_phrase()
    words = phrase.split()
    say("This is your recovery phrase. Write it on paper, with the numbers. It is shown only now.\n"
        "Without it, nobody can open the backup if this computer is lost. Not even you.\n")
    for start in range(0, len(words), 4):
        say("   ".join(f"{number + 1:2}. {words[number]:<9}" for number in range(start, start + 4)))
    ask("\nPress Enter when it is on paper.")
    if sys.stdout.isatty():
        print("\x1b[H\x1b[2J\x1b[3J", end="", flush=True)  # wipe it from the screen
    for number in sorted(secrets.SystemRandom().sample(range(len(words)), 3)):
        for left in (2, 1, 0):
            if ask(f"Type word {number + 1} from your paper.").strip().lower() == words[number]:
                break
            if not left:
                raise Problem("That is not the word. Nothing was set up. Start again, and you get a new phrase.")
            say("That is not the word. Look at the paper again.")
    return phrase


def typed_phrase():
    phrase = backup.tidy_phrase(ask("Type the recovery phrase of that backup, all words in order."))
    odd = [word for word in phrase.split() if word not in backup.WORDS]
    if odd or len(phrase.split()) != backup.PHRASE_WORDS:
        tell(f"Note: a phrase has {backup.PHRASE_WORDS} words from a fixed list." + (f" Not on the list: {', '.join(odd)}." if odd else f" You typed {len(phrase.split())}."))
    return phrase


def do_now(args):
    say("Making a backup. The first one can take a while.")
    made = backup.back_up(args.home, args.scheduled)
    say(f"The backup is good: {made['files']} file(s), {size(made['bytes'])}.")
    if made["left_out"]:
        tell(f"Note: {len(made['left_out'])} item(s) were left out, because they are not ordinary files.")
    if made["problem"]:
        tell(f"Note: {made['problem']}")
        return 1


def do_status(args):
    told = backup.status(args.home)
    if told["set_up"]:
        say(f"backup place: {told['place']}\nlast good backup: {when(told['last_good'])}\nlast practice restore that worked: {when(told['last_practice'])}\n"
            f"last time all of it was read: {when(told['last_check'])}")
        if told["running"]:
            say("A backup job is running now.")
    for problem in told["problems"]:
        say(f"Problem: {problem}")
    say(f"Next step: {told['next_step']}" if told["next_step"] else "Nothing to do." if not told["running"] else "Wait for it to finish.")
    return 1 if told["problems"] else 0


def from_place(args):
    return {"place": args.place, "phrase": typed_phrase()} if args.place else {}


def do_list(args):
    found = backup.backups(args.home, **from_place(args))
    for one in found:
        say(f"{one['id']}  {when(one['at'])}")
    say(f"{len(found)} good backup(s).")


def do_check(args):
    say("Reading the whole backup. This can take a while.")
    backup.check(args.home)
    say("No damage was found.")


def tell_restored(done):
    say(f"The backup of {when(done['at'])} was restored: {done['files']} file(s), all the same as when they were backed up.\n"
        f"The program opened it, with {done['notes']} note(s), and built the search index again.")
    if done["problems"]:
        tell(f"Note: {len(done['problems'])} file(s) in the notes folder need a look, as before the backup.")


def do_practice(args):
    say("Restoring the newest backup into a separate folder.")
    done = backup.practice(args.home, args.folder)
    tell_restored(done)
    say(f"The practice worked. The copy is in {done['folder']}. It is not encrypted; delete it when you are done." if args.folder else "The practice worked. The copy was removed again.")


def do_restore(args):
    done = backup.restore(args.home, args.folder, args.which, **from_place(args))
    tell_restored(done)
    home = shlex.quote(str(done["folder"]))
    say(f"Use it with: recallstead --home {home} list\n"
        "Not in a backup: passwords, keys, paired devices and the daily schedule. Sign in and pair again, then run:\n"
        f"recallstead --home {home} backup setup FOLDER")


def do_export(args):
    done = backup.export_notes(args.home, args.folder)
    say(f"{done['files']} file(s) copied to {done['folder']}. They are plain files, not encrypted.\n"
        "This is not a full backup: marks, decisions, settings and history are not in it.")
    if done["left_out"]:
        tell(f"Note: {len(done['left_out'])} item(s) were left out, because they are links or not ordinary files.")


def do_keep(args):
    backup.set_keep(args.home, args.daily, args.weekly, args.monthly)
    say(f"From the next backup on: {args.daily} daily, {args.weekly} weekly and {args.monthly} monthly.")


def do_schedule(args):
    if args.remove:
        gone = remove_schedule(args.home)
        say(f"The daily backup was removed from: {', '.join(gone)}." if gone else "No daily backup was found for this folder.")
        return
    kind = args.kind or ("systemd" if has_systemd() else "cron")
    plan = schedule_plan(args.home, kind, args.at)
    if kind == "cron":
        say(f"This line runs a backup every day at {args.at}, if the computer is on. To add it yourself, run 'crontab -e':\n")
        print(plan)
    else:
        say(f"These two files run a backup every day at {args.at}. If the computer was off, it runs soon after the next start.")
        for path, text in plan.items():
            say(f"\n{path}\n")
            print(text)
        print(f"systemctl --user daemon-reload\nsystemctl --user enable --now {list(plan)[1].name}")
    if args.add:
        if not backup.status(args.home)["set_up"]:
            raise Problem("Set up the backup first: recallstead backup setup FOLDER. Nothing was added.")
        add_schedule(args.home, kind, plan)
        say("\nAdded. To remove it again: recallstead backup schedule --remove")
    else:
        say("\nNothing was changed. Let Recallstead add this for you: recallstead backup schedule --add")


# ---- The daily schedule ---------------------------------------------------


def schedule_name(home):
    home = str(Path(home).expanduser().resolve())
    return "recallstead-backup-" + hashlib.sha256(os.fsencode(home)).hexdigest()[:8]


def schedule_plan(home, kind, at):
    """The exact cron line, or {path: text} for the systemd files."""
    hour, minute = at.split(":")
    home, program = str(Path(home).expanduser().resolve()), str(Path(__file__).resolve().parent.parent)
    restic, name = backup.find_restic(), schedule_name(home)
    command = [sys.executable, "-m", "recallstead", "--home", home, "backup", "now", "--scheduled"]
    if any(not text.isprintable() for text in (program, restic, *command)):
        raise Problem("A folder name holds a line break or another hidden sign, so it cannot be used in a schedule. Rename the folder.")
    if kind == "cron":
        line = f"cd {shlex.quote(program)} && RECALLSTEAD_RESTIC={shlex.quote(restic)} {shlex.join(command)} >/dev/null"
        return f"{int(minute)} {int(hour)} * * * {line.replace('%', chr(92) + '%')} # {name}"

    def quoted(text):
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"'

    folder = Path(os.environ.get("XDG_CONFIG_HOME") or "~/.config").expanduser() / "systemd" / "user"
    return {
        folder / f"{name}.service": (
            "[Unit]\nDescription=Recallstead daily backup\n\n[Service]\nType=oneshot\n"
            f"WorkingDirectory={program.replace('%', '%%')}\nEnvironment={quoted('RECALLSTEAD_RESTIC=' + restic)}\n"
            f"ExecStart={' '.join(quoted(word).replace('$', '$$') for word in command)}\n"),
        folder / f"{name}.timer": (
            "[Unit]\nDescription=Recallstead daily backup\n\n"
            f"[Timer]\nOnCalendar=*-*-* {hour}:{minute}:00\nPersistent=true\n\n[Install]\nWantedBy=timers.target\n"),
    }


def run(*command, typed=None):
    env = {**os.environ, "LC_ALL": "C"}
    try:
        return subprocess.run(command, input=typed, env=env, capture_output=True, encoding="utf-8", errors="surrogateescape")
    except OSError as error:
        raise Problem(f"{command[0]} could not be started: {error.strerror}. Choose the other kind with --kind cron or --kind systemd.")


def must(done):
    if done.returncode != 0:
        raise Problem(f"{done.args[0]} did not work: {(done.stderr or done.stdout).strip()[:300]}")
    return done.stdout


def has_systemd():
    return bool(shutil.which("systemctl")) and run("systemctl", "--user", "show-environment").returncode == 0


def cron_lines():
    done = run("crontab", "-l")
    if done.returncode != 0 and "no crontab" in done.stderr:
        return []
    return must(done).splitlines()  # any other failure stops here, so your lines are never lost


def not_ours(lines, name):
    return [line for line in lines if not line.endswith(f"# {name}")]


def add_schedule(home, kind, plan):
    remove_schedule(home)  # so there is never more than one
    if kind == "cron":
        must(run("crontab", "-", typed="\n".join([*cron_lines(), plan]) + "\n"))
    else:
        for path, text in plan.items():
            files.make_folder(path.parent)
            files.write_atomic(path, text.encode("utf-8", "surrogateescape"))
        must(run("systemctl", "--user", "daemon-reload"))
        must(run("systemctl", "--user", "enable", "--now", list(plan)[1].name))
    backup.remember_schedule(home, kind)


def remove_schedule(home):
    """Remove the daily backup of this folder, wherever it is. Returns where it was."""
    name, gone = schedule_name(home), []
    folder = Path(os.environ.get("XDG_CONFIG_HOME") or "~/.config").expanduser() / "systemd" / "user"
    units = [folder / f"{name}.timer", folder / f"{name}.service"]
    if any(path.exists() for path in units):
        run("systemctl", "--user", "disable", "--now", units[0].name)
        for path in units:
            files.remove_file(path)
        run("systemctl", "--user", "daemon-reload")
        gone.append("systemd")
    if shutil.which("crontab"):
        lines = cron_lines()
        left = not_ours(lines, name)
        if left != lines:
            must(run("crontab", "-", typed="".join(line + "\n" for line in left)))
            gone.append("cron")
    backup.remember_schedule(home, None)
    return gone


# ---- Reading the command line ---------------------------------------------


def clock(text):
    return datetime.strptime(text, "%H:%M").strftime("%H:%M")


clock.__name__ = "time such as 13:00"  # argparse shows this in its message


def add_commands(main_command):
    top = main_command("backup", None, "encrypted backups, restore and export")
    group = top.add_subparsers(dest="backup_command", required=True, metavar="COMMAND")

    def command(name, act, text):
        sub = group.add_parser(name, help=text, description=text)
        sub.set_defaults(run=act, without_brain=True)
        return sub

    def other_place(sub):
        sub.add_argument("--from", dest="place", metavar="FOLDER", help="a backup place that is not set up here; asks for its recovery phrase")

    sub = command("setup", do_setup, "choose a folder on another disk and get a recovery phrase")
    sub.add_argument("folder", help="a folder that exists, on another disk")
    sub.add_argument("--new-place", action="store_true", help="use this folder instead of the one that was set up earlier")
    sub.add_argument("--yes", action="store_true", help="do not ask about the same disk")

    sub = command("now", do_now, "make a backup")
    sub.add_argument("--scheduled", action="store_true", help="used by the daily schedule")
    command("status", do_status, "show the last good backup, problems and the next step")
    other_place(command("list", do_list, "list the good backups"))
    command("check", do_check, "read the whole backup and look for damage")

    sub = command("practice", do_practice, "restore the newest backup into a separate folder and compare it")
    sub.add_argument("folder", nargs="?", help="an empty or new folder, to keep the copy and look at it")

    sub = command("restore", do_restore, "restore everything into an empty or new folder")
    sub.add_argument("folder")
    sub.add_argument("--which", metavar="NUMBER", help="a number from 'backup list' (default: the newest)")
    other_place(sub)

    command("export", do_export, "copy only notes, originals and pages, as plain files").add_argument("folder")

    sub = command("keep", do_keep, "say how many backups to keep")
    for name, count in backup.KEEP.items():
        sub.add_argument(f"--{name}", type=int, default=count, metavar="NUMBER", help=f"default: {count}")

    sub = command("schedule", do_schedule, "show how to run a backup every day, or add or remove it")
    sub.add_argument("--at", type=clock, default="13:00", help="the time of day (default: 13:00)")
    sub.add_argument("--kind", choices=("systemd", "cron"), help="default: systemd if it works here, or else cron")
    choice = sub.add_mutually_exclusive_group()
    choice.add_argument("--add", action="store_true", help="add it now")
    choice.add_argument("--remove", action="store_true", help="remove it now")
