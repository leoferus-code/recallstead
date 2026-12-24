"""Shared pieces for the tests. All names and dates are invented."""

import itertools
import os
import shutil
import sys
import tempfile
import time
import traceback
import unittest
from pathlib import Path

from recallstead.brain import Brain, create
from recallstead.records import Records

SOURCE = "my-folder"
# The core waits for the disk after every write. A memory disk makes that fast.
FAST = "/dev/shm" if os.access("/dev/shm", os.W_OK) else None


def item(source_id="a1", text="The blue glaze cracked at the top shelf.", title="Kiln test results", **more):
    return {
        "format": 1, "source": SOURCE, "source_id": source_id, "title": title, "status": "present",
        "content_type": "text/markdown", "text": text, "created": "2030-03-02T10:00:00Z", "modified": None, "labels": ["pottery"], **more,
    }


class BrainTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="recallstead-test-", dir=FAST))
        self.addCleanup(shutil.rmtree, self.root)
        self.home = self.root / "home"
        create(self.home)
        self.open()
        self.addCleanup(lambda: self.brain.close())

    def open(self):
        self.brain = Brain(self.home, wait=0)
        self.notes, self.intake = self.brain.notes, self.brain.intake
        self.folder = self.home / "brain" / "notes"

    def reopen(self):
        self.brain.close()
        self.open()

    def file(self, note_id):
        return self.folder / self.notes.get(note_id).path

    def shared_ids(self):
        return {note.id for note in self.brain.notes_for_assistant()}

    def take(self, *items, **more):
        return self.intake.take(SOURCE, list(items), **more)

    def tray_ids(self, held=False):
        return [row["id"] for row in self.intake.tray(held)]

    def accept_one(self, **more):
        done, left = self.intake.accept(self.tray_ids(), **more)
        self.assertEqual(left, [])
        row = self.brain.records.one("SELECT * FROM tray WHERE id = ?", done[0])
        return row["new_id"] or row["note_id"]

    def last_activity(self):
        return self.brain.records.one("SELECT max(id) FROM activity WHERE steps IS NOT NULL")[0]

    def crash_everywhere(self, action, check):
        """Run action(brain) in a child that dies at the first disk step, then
        the second, and so on until it survives. After each death, open the
        folder again and run check(brain).
        """
        self.brain.close()
        start = self.root / "start"
        shutil.copytree(self.home, start)
        for step in itertools.count():
            shutil.rmtree(self.home)
            shutil.copytree(start, self.home)
            child = os.fork()
            if child == 0:
                _die_at(step, self.home, action)
            code = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
            self.assertIn(code, (0, 77), f"the child failed at step {step}")
            self.open()
            with self.subTest(step=step):
                self.assertEqual([p for p in self.home.rglob(".recallstead-*")], [])
                check(self.brain)
            self.brain.close()
            if code == 0:
                self.assertGreater(step, 3)
                self.open()
                return


def _die_at(step, home, action):
    """In the child: count disk steps and stop dead before number `step`."""
    left = [step]

    def dying(real):
        def wrapper(*args, **kwargs):
            if left[0] == 0:
                os._exit(77)
            left[0] -= 1
            return real(*args, **kwargs)
        return wrapper

    code = 1
    try:
        brain = Brain(home, wait=0)
        for name in ("replace", "rename", "link", "unlink", "mkdir", "rmdir"):
            setattr(os, name, dying(getattr(os, name)))
        os.fsync = lambda fd: None  # a dead process keeps its writes; this only saves time
        real_commit = Records._commit
        Records._commit = lambda self: dying(real_commit)(self)
        action(brain)
        code = 0
    except BaseException:
        traceback.print_exc()
        sys.stderr.flush()
    finally:
        os._exit(code)


def wait_for_new_time(path):
    """Give a file an old date, as if it was written long ago."""
    old = time.time() - 1000
    os.utime(path, (old, old))
