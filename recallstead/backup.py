"""Backups: encrypted copies of the brain folder, made with the program restic.

A backup counts only after it was compared with the brain and marked good.
Anything else, such as a run that was cut off, is never listed or restored.
It does not open the brain, so it also works while another program has it open.

What it keeps on this computer, next to brain/ and never in a backup:
backup-settings/settings.json (the place and the recovery phrase) and
backup-settings/status.json (what went well and what did not).
"""

import contextlib
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import sqlite3
import stat
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from . import __version__, files
from .brain import Brain
from .errors import Problem
from .records import now

REPOSITORY = "recallstead-backup"  # the folder made inside the owner's backup place
GOOD, UNCHECKED = "recallstead-good", "recallstead-unchecked"
KEEP = {"daily": 7, "weekly": 4, "monthly": 6}
PLAIN_AREAS = ("notes", "originals", "pages")  # what the notes export holds
WORK = "state/backup-work"
RESTORING = f"{files.TEMP_PREFIX}restore{files.TEMP_SUFFIX}"
TRIES = 5
PARTS = 30           # each backup reads back one of this many parts, in turn
PRACTICE_DAYS = 90   # how long a practice restore counts
LATE_DAYS = 3        # when to worry that no backup was made

# Written for Recallstead. 256 words, so each random word adds 8 bits. No two
# start with the same four letters, so a smudged word can still be read.
WORDS = """
acorn actor adult agent alarm album almond amber anchor angle ankle apple apron arch arrow atlas
autumn badge baker balcony bamboo banana barrel basket beach beard bell bench berry bicycle bird blanket
blossom boat bonnet book bottle bowl branch bread brick bridge broom brush bucket butter cabbage cabin
cactus camel candle canoe carpet carrot castle cedar cellar chain chalk cheese cherry chimney circle city
clay clock cloud clover coal coconut coffee comb copper coral cotton cousin cradle crane crayon cricket
crown cup curtain cushion daisy dance desk diamond dinner doctor dolphin donkey door dragon drawer drum
duck eagle earth echo elbow elephant engine evening fabric falcon farmer feather fence fiddle field finger
flag flower flute forest fork fountain fox frost fruit garden garlic gate ghost ginger giraffe glass
glove goat gold grape grass guitar hammer harbor hat hazel heart helmet hill honey horse hotel
island ivory jacket jelly jewel jungle kettle key king kitchen kite ladder lake lamp lantern laurel
leaf lemon letter lily lion lizard lobster magnet maple marble market meadow melon mirror monkey moon
morning mountain mouse muffin museum mushroom napkin needle nest north nurse oak oasis ocean olive onion
orange orchard ostrich oven owl paint palace panda paper parrot peach peanut pebble pencil pepper piano
pillow pilot pine planet plum pocket potato pumpkin puzzle quilt rabbit radio rain ribbon rice river
robin rocket rope saddle salad salt sand scarf school shadow shell silver spoon table thunder tiger
tomato tower train tulip turtle umbrella valley velvet violin wagon walnut water whale window winter zebra
""".split()
PHRASE_WORDS = 12

HELP = (  # what restic says, and what the owner should read
    ("wrong password|no key found", "The recovery phrase does not fit this backup. Check each word and the order. If they are right, this is another backup, or its key file is damaged."),
    ("no space left|disk quota exceeded", "The disk is full. Make room, or use a larger disk."),
    ("already locked", "Another program is working on this backup. Try again later."),
    ("unable to open config|repository does not exist", "There is no backup in that folder."),
    ("read-only file system|permission denied|operation not permitted", "The disk or folder may not be used. Check that it is not read-only and that it belongs to you."),
    ("ciphertext|hash mismatch|invalid data|unexpected eof|does not match|not found in index|unable to load|load\\(<|errors were found|repository contains errors|no such file",
     "The backup is damaged. To look at all of it, run: recallstead backup check"),
)


class Damaged(Problem):
    """The backup cannot be trusted any more."""


# ---- Our own two files ----------------------------------------------------


def _home(home):
    return Path(home).expanduser().resolve()


def _own_file(home, name):
    path = _home(home) / "backup-settings" / name
    try:
        value = json.loads(files.read_file(path)[0])
        if isinstance(value, dict):
            return value
    except FileNotFoundError:
        return {}
    except ValueError:
        pass
    raise Problem(f"This file cannot be read any more: {path}. Move it away and set up the backup again. The backup itself is not touched.")


def _write_own(home, name, value):
    folder = _home(home) / "backup-settings"
    files.make_folder(folder)
    files.tighten(folder)
    files.write_atomic(folder / name, (json.dumps(value, indent=2) + "\n").encode())


def _status(home):
    try:
        return _own_file(home, "status.json")
    except Problem:
        return {}  # only dates; the next backup writes them again


def _note(home, **changes):
    _write_own(home, "status.json", {**_status(home), **changes})


def _settings(home):
    settings = _own_file(home, "settings.json")
    if not settings:
        raise Problem("There is no backup place yet. Choose a folder on another disk: recallstead backup setup FOLDER")
    try:
        keep = {name: settings["keep"][name] for name in KEEP}
        if not all(isinstance(settings[name], str) for name in ("place", "phrase")) or not _keep_is_fine(keep):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise Problem(f"The settings file cannot be used: {_home(home) / 'backup-settings/settings.json'}. Move it away and set up the backup again. The backup itself is not touched.")
    return settings


def _keep_is_fine(keep):
    return all(type(count) is int and 0 <= count <= 10000 for count in keep.values()) and any(keep.values())


@contextlib.contextmanager
def _alone(home, wait=5):
    """One backup job at a time for this brain."""
    folder = _home(home) / "backup-settings"
    files.make_folder(folder)
    with _locked(folder / "lock", wait) as got:
        if not got:
            raise Problem("Another backup job is still running. Wait for it to finish, then try again.")
        yield


@contextlib.contextmanager
def _locked(path, wait):
    """Hold a lock file. Gives False if someone else keeps it for `wait` seconds."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        deadline, got = time.monotonic() + wait, False
        while not got:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                got = True
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.05)
        yield got
    finally:
        os.close(fd)


# ---- restic ---------------------------------------------------------------


def find_restic():
    named = os.environ.get("RECALLSTEAD_RESTIC")
    found = shutil.which(named or "restic")
    if not found:
        raise Problem(
            f"RECALLSTEAD_RESTIC names a program that cannot be run: {named}" if named else
            "Backups need the free program restic. Install it with your system's package manager, or set RECALLSTEAD_RESTIC to where it is.")
    return os.path.abspath(found)


def _restic(repository, phrase, *args, cwd=None, allowed=(0,)):
    """Run restic. The phrase goes through a pipe, so no other user can see it."""
    env = {name: value for name, value in os.environ.items() if not name.startswith("RESTIC_")}
    if cwd:
        env["PWD"] = str(cwd)  # restic trusts this over the real folder
    reader, writer = os.pipe()
    try:
        with os.fdopen(writer, "wb") as pipe:
            pipe.write(phrase.encode() + b"\n")
        with subprocess.Popen(
                [find_restic(), "--no-cache", "--repo", str(repository), "--password-file", f"/dev/fd/{reader}", *args],
                cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, pass_fds=[reader], umask=0o077) as child:
            errors = []
            listener = threading.Thread(target=_listen, args=(child, errors))
            listener.start()
            output = child.stdout.read()
            listener.join()
    finally:
        os.close(reader)
    done = subprocess.CompletedProcess(args, child.returncode, output, b"".join(errors))
    if done.returncode not in allowed:
        if args[0] != "init" and not _still_there(repository):
            raise Problem(f"The backup disk is gone: {repository}. Connect it, then try again.")
        raise _explain(done, args[0])
    return done


def _listen(child, errors):
    """Collect what restic complains about. It looks for a missing file for many
    minutes, in case it comes back. On a plain disk it will not, so stop then."""
    for line in child.stderr:
        errors.append(line)
        if b"retrying" in line and b"no such file" in line:
            child.send_signal(signal.SIGINT)


def _explain(done, action):
    said = (done.stderr or done.stdout).decode("utf-8", "replace").strip()
    for pattern, words in HELP:
        if re.search(pattern, said, re.IGNORECASE):
            kind = Damaged if words.startswith("The backup is damaged") else Problem
            return kind(words)
    last = said.splitlines()[-1] if said else f"it ended with code {done.returncode}"
    return Problem(f"The backup program could not finish ({action}): {last[:300]}")


def _backups(repository, phrase):
    """Every backup of ours, good or not, oldest first."""
    found = json.loads(_restic(repository, phrase, "snapshots", "--json", "--no-lock").stdout or b"[]") or []
    ours = [one for one in found if {GOOD, UNCHECKED} & set(one.get("tags") or [])]
    return sorted(ours, key=lambda one: _moment(one["time"]))


def _moment(text):
    """Read a time as restic or records.now() writes it."""
    text = re.sub(r"\.\d+", "", text).replace("Z", "+00:00")
    return datetime.fromisoformat(text)


def _good(repository, phrase):
    return [one for one in _backups(repository, phrase) if GOOD in one["tags"]]


# ---- The backup place -----------------------------------------------------


def _repository(place):
    """The backup folder inside a place. The folder itself may be named too."""
    place = Path(place).expanduser().absolute()
    return place if place.name == REPOSITORY and (place / "config").exists() else place / REPOSITORY


def _connected(repository):
    if not (repository / "config").is_file():
        raise Problem(f"The backup was not found at {repository}. Connect the backup disk, then try again.")
    return repository


def _disks(path):
    """The real disks under a folder, as far as Linux tells. Two parts of one disk count as one."""
    number = os.stat(path).st_dev
    if not os.path.exists(f"/sys/dev/block/{os.major(number)}:{os.minor(number)}"):
        # Some file systems have a number of their own. Their mount line names the device.
        with contextlib.suppress(OSError):
            for line in Path("/proc/self/mountinfo").read_text(errors="replace").splitlines():
                left, _, right = line.partition(" - ")
                if left.split()[2] == f"{os.major(number)}:{os.minor(number)}" and right.split()[1].startswith("/dev/"):
                    number = os.stat(right.split()[1]).st_rdev
                    break
    start = Path(f"/sys/dev/block/{os.major(number)}:{os.minor(number)}")
    if not start.exists():
        return {str(number)}
    found, todo = set(), [start.resolve()]
    while todo:
        device = todo.pop()
        if (device / "partition").exists():
            device = device.parent
        below = [link.resolve() for link in device.glob("slaves/*")]  # an encrypted or joined disk
        todo += below
        if not below:
            found.add(str(device))
    return found


def look_at_place(home, place):
    """Check a folder before using it. Returns repository, exists, same_disk."""
    home, folder = _home(home), Path(place).expanduser().absolute()
    if not (home / "brain").is_dir():
        raise Problem(f"There is no Recallstead in {home}, so there is nothing to back up yet.")
    if not folder.is_dir():
        raise Problem(f"The folder {folder} does not exist. Connect the disk, or make the folder first.")
    repository = _repository(folder)
    if repository.resolve().is_relative_to(home):
        raise Problem("The backup cannot be inside the Recallstead folder. Choose a folder on another disk.")
    exists = (repository / "config").exists()
    if not exists and repository.exists():
        raise Problem(f"{repository} is already there, but it is not a backup. Choose another folder, or move it away.")
    return {"repository": repository, "exists": exists, "same_disk": bool(_disks(folder) & _disks(home / "brain"))}


def new_phrase():
    """Twelve random words: 96 random bits. See docs/BACKUP.md."""
    return " ".join(secrets.choice(WORDS) for _ in range(PHRASE_WORDS))


def tidy_phrase(phrase):
    return " ".join(phrase.lower().split())


def set_up(home, place, phrase, replace=False):
    """Make a new backup at `place`, or go on with one that is there.

    Going on needs the phrase of that backup. Nothing is remembered until all
    of it worked. Returns what look_at_place() returns.
    """
    seen, phrase = look_at_place(home, place), tidy_phrase(phrase)
    if not phrase:
        raise Problem("The recovery phrase is empty.")
    repository = seen["repository"]
    with _alone(home):
        earlier_settings = _own_file(home, "settings.json")
        if earlier_settings and not replace:
            raise Problem("A backup place is already set up. 'recallstead backup status' shows it. To change it, add --new-place.")
        if seen["exists"]:
            earlier = _good(repository, phrase)  # also proves that the phrase fits
        else:
            earlier = []
            fresh = repository.with_name(f"{files.TEMP_PREFIX}{secrets.token_hex(8)}{files.TEMP_SUFFIX}")
            try:
                _restic(fresh, phrase, "init")
                os.rename(fresh, repository)
            except BaseException:
                shutil.rmtree(fresh, ignore_errors=True)
                raise
        _write_own(home, "settings.json", {"place": str(repository), "phrase": phrase, "keep": earlier_settings.get("keep", KEEP)})
        last = {"at": _utc(earlier[-1]["time"]), "id": earlier[-1]["id"]} if earlier else None
        _write_own(home, "status.json", {"set_up": now(), "last_good": last, "scheduled": _status(home).get("scheduled")})
    return seen


def _utc(text):
    return _moment(text).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def set_keep(home, daily, weekly, monthly):
    keep = {"daily": daily, "weekly": weekly, "monthly": monthly}
    if not _keep_is_fine(keep):
        raise Problem("Keep at least one backup. Use whole numbers from 0 to 10000.")
    with _alone(home):
        _write_own(home, "settings.json", {**_settings(home), "keep": keep})
    return keep


def remember_schedule(home, kind):
    if _own_file(home, "settings.json"):
        _note(home, scheduled=kind)


# ---- Listing and comparing files ------------------------------------------


def _is_live_records(path):
    """The database in use, and the side files SQLite puts next to it."""
    return re.fullmatch(r"records/[^/]*\.sqlite(-journal|-wal|-shm)?", path) is not None


def _look(folder, inner=""):
    """Yield (path, stat) for everything in `folder` except folders. Links are not followed."""
    try:
        entries = sorted(os.scandir(os.path.join(folder, inner)), key=lambda entry: entry.name)
    except FileNotFoundError:
        return  # removed a moment ago; the second look will show it
    for entry in entries:
        path = inner + entry.name
        if files.is_temp(entry.name):
            continue  # half-written by a program that is still busy, or that crashed
        try:
            if entry.is_dir(follow_symlinks=False):
                yield from _look(folder, path + "/")
            else:
                yield path, entry.stat(follow_symlinks=False)
        except FileNotFoundError:
            pass


def _stamps(folder):
    return {path: (info.st_mode, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns) for path, info in _look(folder)}


def _describe(path, copy_to=None):
    """[kind, size, hash or target], or None if it just vanished. May copy the same bytes."""
    try:
        if os.path.islink(path):
            return ["link", 0, os.readlink(path)]
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    total, size = hashlib.sha256(), 0
    with os.fdopen(fd, "rb") as source, contextlib.ExitStack() as stack:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            return None
        target = None
        if copy_to:
            files.make_folder(Path(copy_to).parent)
            target = stack.enter_context(os.fdopen(os.open(copy_to, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"))
        while block := source.read(1 << 20):
            total.update(block)
            size += len(block)
            if target:
                target.write(block)
    return ["file", size, total.hexdigest()]


def _describe_all(folder, paths):
    """Describe many files. One that cannot be read stops everything, by name."""
    found, unreadable = {}, []
    for path in paths:
        try:
            told = _describe(os.path.join(folder, path))
        except PermissionError:
            unreadable.append(path)
            continue
        if told:
            found[path] = told
    if unreadable:
        raise Problem(f"{len(unreadable)} file(s) in the brain folder cannot be read, such as {_some(unreadable)}. No backup was made. Check who owns them.")
    return found


def _some(paths):
    shown = ", ".join(ascii(path) if not path.isprintable() else path for path in sorted(paths)[:3])
    return shown + (f" and {len(paths) - 3} more" if len(paths) > 3 else "")


def _must_match(folder, listed):
    """Compare a restored folder with the list that was stored in the backup."""
    found = _describe_all(folder, [path for path, _ in _look(folder)])
    wrong = [path for path in found.keys() | listed.keys() if found.get(path) != listed.get(path)]
    if wrong:
        raise Damaged(f"{len(wrong)} file(s) are not as they were backed up: {_some(wrong)}. Do not trust this backup. Try an earlier one, and run: recallstead backup check")
    for path in listed:
        if path.startswith("records/") and path.endswith(".sqlite"):
            _check_records(Path(folder) / path)


def _check_records(path):
    try:
        with contextlib.closing(sqlite3.connect(path)) as db:
            fine = [row[0] for row in db.execute("PRAGMA integrity_check")] == ["ok"]
    except sqlite3.DatabaseError:
        fine = False
    if not fine:
        raise Problem("The records file is damaged, so this copy of it was not used. Earlier backups are not touched. You can restore one into a new folder.")


def _make_private(folder):
    """Only for the owner. A file that could be run can still be run."""
    os.chmod(folder, 0o700)
    for root, folders, names in os.walk(folder):
        for group, least in ((folders, 0o700), (names, 0o600)):
            for name in group:
                path = os.path.join(root, name)
                if not os.path.islink(path):
                    os.chmod(path, os.stat(path).st_mode & 0o700 | least)


def _wipe(folder):
    """Remove a folder of ours, also when it holds folders we may not write in."""
    if folder.is_dir() and not folder.is_symlink():
        _make_private(folder)
    files.remove_folder(folder)


# ---- Making a backup ------------------------------------------------------


def back_up(home, scheduled=False):
    """Make a full backup, check it, and let old ones go.

    Returns {"at", "id", "files", "bytes", "left_out", "problem"}. It returns
    only if the backup is good; "problem" is then None, or says that old
    backups could not be cleaned up. Anything else raises, and is remembered
    for status().
    """
    home = _home(home)
    settings = _settings(home)
    with _alone(home):
        before = _status(home)
        _note(home, last_try={"at": now(), "ok": None}, **({"scheduled": "used"} if scheduled and not before.get("scheduled") else {}))
        try:
            repository, phrase = _connected(Path(settings["place"])), settings["phrase"]
            if any((repository / "locks").glob("*")):
                _restic(repository, phrase, "unlock")  # only removes locks of programs that are gone
            if before.get("damage"):
                _read_back(repository, phrase, "100%")  # do not add to a damaged backup
                _note(home, damage=None, last_check=now())
            if (before.get("last_try") or {"ok": True})["ok"] is not True:
                with contextlib.suppress(Problem):
                    _clean_up(repository, phrase, _backups(repository, phrase))  # give back the room a failed try took
            part = before.get("part", 0) % PARTS + 1
            made = _make(home, repository, phrase, f"{part}/{PARTS}")
            _restic(repository, phrase, "tag", "--set", GOOD, made["id"])
            known = _backups(repository, phrase)
            marked = [one for one in known if GOOD in one["tags"] and made["id"] in (one["id"], one.get("original"))]
            if not marked:
                raise Damaged("The new backup could not be found again right after it was made. It does not count.")
        except BaseException as error:
            why = str(error) if isinstance(error, (Problem, OSError, sqlite3.Error)) else "It was stopped before it was done."
            with contextlib.suppress(OSError):
                _note(home, last_try={"at": now(), "ok": False, "problem": why}, **({"damage": now()} if isinstance(error, Damaged) else {}))
            raise
        finally:
            with contextlib.suppress(OSError):
                _wipe(home / WORK)
        made |= {"id": marked[0]["id"], "at": _utc(marked[0]["time"]), "problem": None}
        good = {key: made[key] for key in ("id", "at", "files", "bytes", "left_out")}
        _note(home, last_good=good, last_try={"at": now(), "ok": True}, part=part, untidy=None)
        try:
            _clean_up(repository, phrase, known, settings["keep"])
        except Problem as error:
            made["problem"] = f"The new backup is good, but old ones could not be cleaned up. {error}"
            _note(home, untidy=made["problem"])
    return made


def _make(home, repository, phrase, part):
    """Let restic save the brain, and prove that nothing moved meanwhile.

    If something did change, it is done again; that is quick, because restic
    already has the rest. Files that keep changing are copied first and the
    copy is saved. From the third try on, other Recallstead programs are kept
    out, if they let us.
    """
    if (home / "brain").is_symlink() or not (home / "brain" / "records" / "records.sqlite").is_file():
        raise Problem(f"The brain folder or its records file is missing in {home}. No backup was made. Restore the last good one into a new folder.")
    restless = set()
    files.make_folder(home / "state")
    for attempt in range(TRIES):
        quiet = _locked(home / "state" / "lock", 10) if attempt >= 2 else contextlib.nullcontext()
        with quiet:
            made, changed = _try(home, repository, phrase, part, restless)
        if made:
            return made
        restless |= changed
    raise Problem("The brain folder kept changing, so no whole backup could be made. Earlier backups are not touched. Try again at a quieter moment.")


def _try(home, repository, phrase, part, restless):
    """One attempt. Returns (what was made, or None; the paths that changed)."""
    brain, work = home / "brain", home / WORK
    _wipe(work)
    copies = work / "copy"
    files.make_folder(copies)
    with _records_copied(brain, copies) as records_changed:
        try:
            before = _stamps(brain)
        except PermissionError as error:
            raise Problem(f"A folder cannot be read: {error.filename}. No backup was made. Check who owns it.")
        time.sleep(0.02)  # longer than a clock tick, so a later change always shows
        special = [path for path, seen in before.items() if not (stat.S_ISREG(seen[0]) or stat.S_ISLNK(seen[0]))]
        copied = [path for path in restless & before.keys() if stat.S_ISREG(before[path][0])]
        listed = _describe_all(brain, [path for path in before if path not in copied and path not in special and not _is_live_records(path)])
        live = set(listed)
        for path in copied:
            told = _describe(brain / path, copies / path)
            if told:
                listed[path] = told
        for path, _ in list(_look(copies)):
            if _is_live_records(path):
                listed[path] = _describe(copies / path)
        about = {"format": 1, "program": __version__, "made": now(), "files": listed, "copied": sorted(listed.keys() - live)}
        files.write_atomic(work / "list.json", json.dumps(about).encode())

        skip = [f"{_exactly(brain)}/**/{files.TEMP_PREFIX}*{files.TEMP_SUFFIX}"]
        skip += [_exactly(brain / path) for path in before if path in special or path in copied or _is_live_records(path)]
        skip += [f"{_exactly(brain)}/records/*.sqlite-{end}" for end in ("journal", "wal", "shm")]
        done = _restic(
            repository, phrase, "backup", "--json", "--quiet", "--host", "recallstead", "--tag", UNCHECKED,
            *(f"--exclude={pattern}" for pattern in skip), "brain", WORK, cwd=home, allowed=(0, 3))
        after = _stamps(brain)
        changed = {path for path in before.keys() | after.keys() if before.get(path) != after.get(path) and not _is_live_records(path)}
        if records_changed() or changed - set(copied):
            return None, changed
    if done.returncode != 0:
        raise _explain(done, "backup")
    made = json.loads(done.stdout.splitlines()[-1])["snapshot_id"]
    _read_back(repository, phrase, part)
    _must_hold(repository, phrase, made, listed, live)
    return {"id": made, "files": len(listed), "bytes": sum(told[1] for told in listed.values()), "left_out": special}, set()


@contextlib.contextmanager
def _records_copied(brain, copies):
    """Copy each records database through SQLite. Gives a way to ask if it changed since."""
    with contextlib.ExitStack() as stack:
        watched = []
        for path in sorted((brain / "records").glob("*.sqlite")):
            target = copies / "records" / path.name
            files.make_folder(target.parent)
            os.close(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            try:
                live = stack.enter_context(contextlib.closing(sqlite3.connect(path, timeout=10, isolation_level=None)))
                watched.append((live, live.execute("PRAGMA data_version").fetchone()))
                with contextlib.closing(sqlite3.connect(target)) as copy:
                    live.backup(copy)
                    copy.execute("PRAGMA journal_mode = DELETE")  # one file, whatever the live one uses
            except sqlite3.DatabaseError as error:
                if isinstance(error, sqlite3.OperationalError):
                    raise Problem(f"The records file could not be copied: {error}. No backup was made. Earlier backups are not touched.")
                raise Problem("The records file is damaged. No backup was made. Earlier backups are not touched; restore one into a new folder.")
            _check_records(target)
        yield lambda: any(live.execute("PRAGMA data_version").fetchone() != version for live, version in watched)


def _exactly(path):
    """A restic pattern that fits only this path, whatever signs are in its name."""
    return re.sub(r"([\\*?\[\]])", r"\\\1", str(path))


def _must_hold(repository, phrase, made, listed, live):
    """Compare names and sizes in the backup with our own list."""
    def plain(path):  # restic cannot write every odd name in JSON
        return re.sub(r"[^ -~]+", "?", path)

    wanted = sorted((plain(f"/brain/{path}" if path in live else f"/{WORK}/copy/{path}"), told[1]) for path, told in listed.items())
    held = []
    for line in _restic(repository, phrase, "ls", "--json", "--no-lock", made).stdout.splitlines():
        node = json.loads(line)
        if node.get("struct_type") == "node" and node["type"] != "dir" and node["path"] != f"/{WORK}/list.json":
            held.append((plain(node["path"]), node.get("size", 0) if node["type"] == "file" else 0))
    if sorted(held) != wanted:
        raise Problem("The new backup does not hold exactly what is in the brain folder, so it does not count. Earlier backups are not touched. Try again.")


def _read_back(repository, phrase, part):
    """Let restic check how the backup hangs together, and read part of it in full."""
    try:
        _restic(repository, phrase, "check", "--no-lock", f"--read-data-subset={part}")
    except Damaged:
        raise Damaged(f"The backup at {repository} is damaged. Set up a new one in another folder with: recallstead backup setup FOLDER --new-place. Keep the damaged one; parts of it may still be good.")


def _still_there(repository):
    return (repository / "config").is_file()


def _clean_up(repository, phrase, known, keep=None):
    """Forget tries that never became good, then good ones by age. Never other people's."""
    failed = [one["id"] for one in known if GOOD not in one["tags"]]
    if failed:
        _restic(repository, phrase, "forget", "--prune", *failed)
    if keep:
        _restic(repository, phrase, "forget", "--prune", "--tag", GOOD, "--group-by", "",
                *(f"--keep-{name}={count}" for name, count in keep.items() if count))


def check(home):
    """Read the whole backup and look for damage. Returns the time, or raises."""
    settings = _settings(home)
    with _alone(home):
        try:
            _read_back(_connected(Path(settings["place"])), settings["phrase"], "100%")
        except Damaged:
            _note(home, damage=now())
            raise
        _note(home, last_check=now(), damage=None)
    return _status(home)["last_check"]


# ---- Getting things back --------------------------------------------------


def _source(home, place, phrase):
    if place is None:
        settings = _settings(home)
        place, phrase = settings["place"], settings["phrase"]
    return _connected(_repository(place)), tidy_phrase(phrase or "")


def backups(home, place=None, phrase=None):
    """The good backups, oldest first, as [{"id", "at"}]. A place needs its phrase."""
    return [{"id": one["short_id"], "at": _utc(one["time"])} for one in _good(*_source(home, place, phrase))]


def restore(home, folder, which=None, place=None, phrase=None):
    """Put a whole backup into an empty or new folder, compare it, and open it.

    Without `place`, the backup of `home` is used. Returns {"folder", "at",
    "files", "notes", "problems"}; "problems" are notes files that need a look.
    """
    repository, phrase = _source(home, place, phrase)
    return _restore(home, repository, phrase, folder, which)


def _restore(home, repository, phrase, folder, which=None):
    folder = _empty_folder(home, folder)
    if folder.is_relative_to(repository.resolve()):
        raise Problem("That folder is inside the backup itself. Choose another one.")
    known = _good(repository, phrase)
    if which:
        known = [one for one in known if len(which) >= 4 and one["id"].startswith(which)]
        if len(known) > 1:
            raise Problem(f"More than one backup starts with {which}. Give more of its number.")
    if not known:
        raise Problem(f"There is no good backup {which}. 'recallstead backup list' shows them." if which else "There is no good backup there yet.")
    chosen = known[-1]
    work = folder / RESTORING
    files.make_folder(work)
    files.tighten(folder)
    try:
        try:
            _restic(repository, phrase, "restore", chosen["id"], "--no-lock", "--target", str(work))
        except Problem as error:
            raise type(error)(f"{error} Nothing was restored." + (" You can try an earlier one. docs/BACKUP.md tells how to save what is left of a damaged backup." if isinstance(error, Damaged) else ""))
        _make_private(work)
        bag, brain = work / WORK, work / "brain"
        try:
            about = json.loads((bag / "list.json").read_bytes())
            listed, copied, form = about["files"], about["copied"], about["format"]
        except (OSError, ValueError, KeyError, TypeError):
            raise Damaged("The backup has no list of its files, so it cannot be checked. Nothing was restored. Try an earlier one.")
        if form != 1:
            raise Problem("This backup was made by a newer Recallstead. Use that version to restore it.")
        for path in copied:
            files.make_folder((brain / path).parent)
            os.rename(bag / "copy" / path, brain / path)
        _must_match(brain, listed)
        os.sync()
        os.rename(brain, folder / "brain")  # last, so half a restore never looks like a whole one
    finally:
        _wipe(work)
    files.sync_folder(folder)
    return {"folder": folder, "at": _utc(chosen["time"]), "files": len(listed), **_open_restored(folder)}


def _open_restored(folder):
    """Open it as the program does, and build the index again."""
    try:
        with Brain(folder) as brain:
            brain.drop_index()
            brain.search("rebuild")
            brain.search_for_assistant("rebuild")
            count = brain.records.one("SELECT count(*) FROM notes WHERE state != 'missing'")[0]
            return {"notes": count, "problems": [path for path, _ in brain.notes.problems]}
    except (Problem, OSError, sqlite3.Error) as error:
        raise Problem(f"All files are back in {folder} and match the backup, but the program could not open them: {error}")


def _empty_folder(home, folder):
    folder = Path(folder).expanduser().absolute()
    if folder.is_symlink():
        raise Problem(f"{folder} is a link. Name the real folder.")
    folder = folder.resolve()
    if folder.is_relative_to(_home(home) / "brain"):
        raise Problem("That folder is inside your brain folder. Choose one outside it.")
    if folder.exists():
        if not folder.is_dir() or any(name != RESTORING for name in os.listdir(folder)):
            raise Problem(f"{folder} is not empty. Nothing in it was changed. Name an empty folder, or a new one.")
        _wipe(folder / RESTORING)  # left by an earlier try that was cut off
    return folder


def practice(home, folder=None):
    """Restore the newest backup beside the real one, and remember that it worked.

    Without `folder` the copy is removed again. Returns what restore() returns.
    """
    home, settings = _home(home), _settings(home)
    with _alone(home):
        repository = _connected(Path(settings["place"]))
        if folder:
            _empty_folder(home, folder)
        else:
            _wipe(home / WORK)
        try:
            done = _restore(home, repository, settings["phrase"], folder or home / WORK / "practice")
            _note(home, last_practice=now(), practice_problem=None)
        except Problem as error:
            _note(home, practice_problem=str(error), **({"damage": now()} if isinstance(error, Damaged) else {}))
            raise
        finally:
            if not folder:
                _wipe(home / WORK)
    return done


def export_notes(home, folder):
    """Copy notes, originals and pages as plain files. Needs no backup place.

    Returns {"folder", "files", "left_out"}; links and special files are left out.
    """
    home = _home(home)
    brain = home / "brain"
    if not (brain / "notes").is_dir():
        raise Problem(f"There are no notes in {home}.")
    folder = _empty_folder(home, folder)
    work = folder / RESTORING
    files.make_folder(folder)
    try:
        for attempt in range(TRIES):
            quiet = _locked(home / "state" / "lock", 10) if attempt >= 2 and (home / "state").is_dir() else contextlib.nullcontext()
            with quiet:
                _wipe(work)
                before = {area: _stamps(brain / area) for area in PLAIN_AREAS}
                time.sleep(0.02)
                count, left_out = 0, []
                for area, stamps in before.items():
                    files.make_folder(work / area)
                    for path, seen in stamps.items():
                        if stat.S_ISREG(seen[0]):
                            count += bool(_describe(brain / area / path, work / area / path))
                        else:
                            left_out.append(f"{area}/{path}")
                if before == {area: _stamps(brain / area) for area in PLAIN_AREAS}:
                    break
        else:
            raise Problem("The notes kept changing, so the export was stopped. Try again at a quieter moment.")
        for area in PLAIN_AREAS:
            os.rename(work / area, folder / area)
    finally:
        _wipe(work)
    return {"folder": folder, "files": count, "left_out": left_out}


# ---- Status ---------------------------------------------------------------


def status(home):
    """What a console can show. Quick: it does not start restic.

    Returns {"set_up", "place", "place_found", "running", "last_good",
    "last_practice", "last_check", "next_step", "problems"}. Times are UTC
    text or None, next_step is a sentence or None, problems is a list.
    """
    told = {"set_up": False, "place": None, "place_found": False, "running": False, "last_good": None,
            "last_practice": None, "last_check": None, "next_step": None, "problems": []}
    say = told["problems"].append
    try:
        settings = _settings(home)
    except Problem as error:
        told["next_step"] = "Choose a folder on another disk and run: recallstead backup setup FOLDER"
        if (_home(home) / "backup-settings" / "settings.json").exists():
            say(str(error))
        return told
    known = _status(home)
    with _locked(_home(home) / "backup-settings" / "lock", 0) as free:
        told["running"] = not free
    told |= {"set_up": True, "place": settings["place"], "place_found": _still_there(Path(settings["place"])),
             "last_good": (known.get("last_good") or {}).get("at"), "last_practice": known.get("last_practice"), "last_check": known.get("last_check")}
    if not told["place_found"]:
        say("The backup disk is not connected.")
    tried = known.get("last_try") or {"ok": True}
    if tried["ok"] is False:
        say(f"The last backup did not work. {tried.get('problem', '')}".strip())
    elif tried["ok"] is None and not told["running"]:
        say("The last backup was cut off before it was done. It does not count.")
    age = _days_since(told["last_good"] or known.get("set_up"))
    if age is not None and age > LATE_DAYS:
        say(f"The last good backup is {age} days old." if told["last_good"] else f"There is still no good backup, {age} days after setting up.")
    if known.get("damage"):
        say("Damage was found in the backup. Do not rely on it.")
    elif known.get("practice_problem"):
        say(f"The last practice restore did not work. {known['practice_problem']}")
    if known.get("untidy"):
        say(known["untidy"])
    left_out = (known.get("last_good") or {}).get("left_out")
    if left_out:
        say(f"Not in the backup, because these are not ordinary files: {_some(left_out)}.")

    if not told["place_found"]:
        told["next_step"] = f"Connect the backup disk. The backup belongs at {settings['place']}"
    elif known.get("damage"):
        told["next_step"] = "Set up a new backup in another folder: recallstead backup setup FOLDER --new-place"
    elif not told["last_good"] or tried["ok"] is not True or (age or 0) > LATE_DAYS:
        told["next_step"] = "Make a backup: recallstead backup now" if not told["running"] else None
    elif (days := _days_since(told["last_practice"])) is None or days > PRACTICE_DAYS:
        told["next_step"] = "Practice getting your things back: recallstead backup practice"
    elif not known.get("scheduled"):
        told["next_step"] = "Let it run every day: recallstead backup schedule"
    return told


def _days_since(text):
    return max(0, (datetime.now(timezone.utc) - _moment(text)).days) if text else None
