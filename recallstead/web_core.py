"""What all parts of the console share: the open home folder, jobs, and checked requests."""

import json
import re
import secrets
import sqlite3
import threading
import time
import traceback
from collections import deque
from contextlib import contextmanager
from pathlib import Path

from . import files
from .brain import Brain
from .errors import Problem

BIGGEST = 1_000_000_000  # of any number the page may send
WAIT = 20          # seconds a request waits for its turn
MANY = 50          # changes to more notes than this run as a job
ACTIONS = {}       # name: function(console, args)


def action(name, needs_brain=True):
    """Offer a function to the page. It gets (console, args), and the open brain if it needs one."""
    def offer(function):
        def run(console, args):
            if not needs_brain:
                return function(console, args)
            with console.brain() as brain:
                return function(console, args, brain)
        assert name not in ACTIONS
        ACTIONS[name] = run
        return function
    return offer


class Args:
    """What the page sent. Everything is checked for its kind and size when it is read."""

    def __init__(self, data):
        self._data = data

    def _get(self, name, kind, default):
        value = self._data.get(name)
        if value is None and default is not ...:
            return default
        if not isinstance(value, kind) or isinstance(value, bool) != (kind is bool):
            raise Problem(f"The page sent a request that is not understood ({name}). Reload the page.")
        return value

    def text(self, name, default=..., limit=1000):
        value = self._get(name, str, default)
        if value and len(value) > limit:
            raise Problem(f"This is too long. The limit is {limit} characters.")
        return value

    def number(self, name, default=...):
        value = self._get(name, int, default)
        if value is not None and not 0 <= value <= BIGGEST:
            raise Problem("A number in the request is out of range. Reload the page.")
        return value

    def yes(self, name, default=...):
        return self._get(name, bool, default)

    def table(self, name, default=...):
        return self._get(name, dict, default)

    def texts(self, name, default=..., count=10_000, limit=1000):
        values = self._get(name, list, default)
        if values and (len(values) > count or not all(isinstance(value, str) and len(value) <= limit for value in values)):
            raise Problem(f"The page sent a request that is not understood ({name}). Reload the page.")
        return values


# ---- Words for the page ---------------------------------------------------

# The engine's messages name commands. In the page there are buttons instead.
_COMMAND = re.compile(
    r"recallstead (?:--home|init|list|show|edit|tray|held|check|clashes|bring-back|history|activity|settle|mark|module|source|map|backup|undo|erase)\b| --[a-z]")
_INSTEAD = (
    (r"Bring it back first(?: with|:) '?recallstead bring-back [^\s',]+'?, or reject this item\.", "Bring it back first, or leave this item out."),
    (r"Bring it back first: recallstead bring-back \S+", "Bring it back first."),
    (r"Run 'recallstead check', then try again\.", "Try again in a moment."),
    (r"To look at all of it, run: recallstead backup check", "To look at all of it, use 'Check the whole backup' in Settings, Backup."),
    (r"Try an earlier one, and run: recallstead backup check", "Try an earlier one, and use 'Check the whole backup' in Settings, Backup."),
    (r"Set up a new one in another folder with: recallstead backup setup FOLDER --new-place\.", "Set up a new one with 'Use another place' in Settings, Backup."),
    (r"Choose a folder on another disk: recallstead backup setup FOLDER", "Set it up in Settings, Backup."),
    (r"Choose which one does the job: recallstead module use ID", "Choose which one does the job."),
    (r"First choose another: recallstead module use map-logic", "First choose another one for the job."),
)


def for_page(message):
    """A message of the engine without the names of commands."""
    text = str(message)
    for pattern, words in _INSTEAD:
        text = re.sub(pattern, words, text)
    kept = [part for part in re.split(r"(?<=[.!?])\s+", text) if not _COMMAND.search(part)]
    return " ".join(kept) if kept else re.sub(r":? *'?recallstead .*", ".", text)


# ---- Long jobs ------------------------------------------------------------


class Job:
    """One long piece of work. The page asks how it goes, so a reload loses nothing."""

    def __init__(self, kind, title, total=None, about=None):
        self.kind, self.title, self.total, self.about = kind, title, total, about
        self.done, self.state, self.say, self.lines, self.undo = 0, "running", "", [], []
        self.number = secrets.randbelow(BIGGEST) + 1  # not 1, 2, 3: an open page may still know a job of an earlier console
        self.stopping, self.can_stop = False, False
        self._started, self._ended = time.monotonic(), None

    def at(self, done, _=None):
        self.done = done

    def told(self):
        return {
            "number": self.number, "kind": self.kind, "title": self.title, "about": self.about, "done": self.done, "total": self.total, "state": self.state,
            "say": self.say, "lines": self.lines[:200], "more_lines": max(0, len(self.lines) - 200), "undo": self.undo,
            "seconds": int((self._ended or time.monotonic()) - self._started), "can_stop": self.can_stop and not self.stopping,
        }


class Console:
    def __init__(self, home):
        self.home = Path(home).expanduser().absolute()
        self.job = None
        self.memory = {}       # of unfinished steps, such as a phrase that still has to be typed back
        self._thread = None
        self._turn, self._guard = threading.Lock(), threading.Lock()
        self._notices, self._told_box = deque(maxlen=50), False
        self._answers = (None, None)   # the map's last answers, so that not every tap starts the logic
        self._counts = None

    def has_brain(self):
        return (self.home / "brain" / "records" / "records.sqlite").is_file()

    @contextmanager
    def brain(self):
        """Open the brain for one request. The engine allows one at a time, so requests take turns."""
        if not self._turn.acquire(timeout=WAIT):
            raise Problem(self._busy())
        try:
            if not self.has_brain():
                raise Problem(f"There are no notes at {self.home} yet. Go through the setup first.")
            with Brain(self.home) as brain:
                brain.map._cached = self._answers
                try:
                    yield brain
                finally:
                    self._answers = brain.map._cached
                    self._collect(brain)
        finally:
            self._turn.release()

    def _busy(self):
        doing = f" It is busy with: {self.job.title}." if self.running() else ""
        return f"Recallstead is busy.{doing} Nothing was changed. Wait a moment and try again."

    def _collect(self, brain):
        for line in brain.notes.notices:
            if line.startswith("The closed box"):  # said at every run; once is enough here
                if self._told_box:
                    continue
                self._told_box = True
            self._notices.append(for_page(line))
        brain.notes.notices.clear()
        try:
            rows = dict(map(tuple, brain.records.all("SELECT status, count(*) FROM tray WHERE status IN ('waiting', 'held') GROUP BY status")))
        except sqlite3.Error:
            return
        self._counts = sum(rows.values())

    def news(self):
        """Goes with every answer: what is running, what waits, and what the engine wants to say."""
        notices = []
        while self._notices:
            notices.append(self._notices.popleft())
        return {"job": self.job.told() if self.job else None, "waiting": self._counts, "notices": notices}

    # ---- Jobs ------------------------------------------------------------

    def running(self):
        return self.job is not None and self.job.state == "running"

    def start(self, job, work):
        """Run work(job) in the background. Only one job at a time."""
        with self._guard:
            if self.running():
                raise Problem(f"Something is still running: {self.job.title}. Wait until it is done, then try again.")
            self.job = job
            self._thread = threading.Thread(target=self._work, args=(job, work), daemon=True)
            self._thread.start()
        return job.told()

    @staticmethod
    def _work(job, work):
        try:
            job.say = work(job) or "Done."
            state = "stopped" if job.stopping else "done"
        except Problem as error:
            job.say, state = for_page(error), "failed"
        except (OSError, sqlite3.Error) as error:
            job.say, state = f"A file could not be used: {error}. Check that the disk is connected and not full.", "failed"
        except BaseException:
            traceback.print_exc()
            job.say, state = "Something went wrong inside the console. The terminal shows the details.", "failed"
        job._ended = time.monotonic()
        job.state = state

    def finish(self, seconds=60):
        """Before the console closes: let a running step end."""
        if self.running():
            self.job.stopping = True
            self._thread.join(seconds)

    # ---- What the page remembers for the owner ---------------------------

    @property
    def _file(self):
        return self.home / "state" / "console.json"

    def remembered(self):
        try:
            value = json.loads(files.read_file(self._file, 100_000)[0])
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError, Problem):
            return {}

    def remember(self, **changes):
        files.make_folder(self._file.parent)
        files.write_atomic(self._file, (json.dumps({**self.remembered(), **changes}, indent=2) + "\n").encode())


@action("job", needs_brain=False)
def job(console, args):
    return None  # every answer tells about the job


@action("job-stop", needs_brain=False)
def job_stop(console, args):
    if console.running() and console.job.can_stop:
        console.job.stopping = True


@action("job-close", needs_brain=False)
def job_close(console, args):
    if console.job and not console.running() and console.job.number == args.number("number"):
        console.job = None
