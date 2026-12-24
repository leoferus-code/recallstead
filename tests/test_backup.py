"""Backups, tested with the real restic. All names and dates are invented.

Opening an encrypted backup is slow on purpose, about half a second each time.
So one brain with one backup is made for all tests, and each test gets a copy.
restic measures the computer when it makes a backup place, to decide how slow.
busy_processor() makes the computer look weak then, which saves a minute here.
"""

import argparse
import contextlib
import io
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from recallstead import backup, backup_cli
from recallstead.brain import Brain, create
from recallstead.errors import Problem
from tests.helper import FAST, SOURCE, item

PHRASE = "acorn actor adult agent alarm album almond amber anchor angle ankle apple"
ODD_NAMES = [b"star*[a]?.md", b"back\\slash.md", b"line\nbreak.md", b"not utf8 \xff\xfe.txt", b" space .md", "gla\u00e7ure \U0001f3fa.md".encode(), b"-rf", b".hidden", b"$HOME %n.md", b"x" * 250]

try:
    backup.find_restic()
except Problem as missing:
    raise unittest.SkipTest(str(missing))


def setUpModule():
    global shared
    shared = Path(tempfile.mkdtemp(prefix="recallstead-test-", dir=FAST))
    unittest.addModuleCleanup(shutil.rmtree, shared)
    home, place = shared / "home", shared / "disk"
    place.mkdir()
    create(home)
    with Brain(home) as brain:
        brain.notes.create("Glaze", "Blue.", {"labels": ["pottery"]})
        brain.notes.create("Secret glaze", "Green.", private=True)
        brain.privacy.add("label", "money")
        brain.intake.take(SOURCE, [item("no", text="Unwanted advert"), item("yes", text="Wanted"), item("wait", text="Still waiting")], "2030-03-05")
        rows = {json.loads(row["item"])["source_id"]: row["id"] for row in brain.intake.tray()}
        brain.intake.reject([rows["no"]])
        brain.intake.accept([rows["yes"]])
    folder = home / "brain" / "originals" / "odd"
    folder.mkdir()
    for number, name in enumerate(ODD_NAMES):
        Path(os.fsdecode(os.fsencode(folder) + b"/" + name)).write_text(f"odd {number}")
    (folder / "starZa1.md").write_text("must not be mixed up with star*[a]?.md")
    (folder / "elsewhere").symlink_to("/no/such/place")
    (folder / "open to all.txt").write_text("x")
    (folder / "open to all.txt").chmod(0o666)
    (home / "brain/pages/empty.md").write_text("")
    with busy_processor():
        backup.set_up(home, place, PHRASE)
    backup.back_up(home)


@contextlib.contextmanager
def busy_processor():
    """Share one processor with programs that do nothing but count."""
    allowed = os.sched_getaffinity(0)
    os.sched_setaffinity(0, {min(allowed)})
    counting = [subprocess.Popen([sys.executable, "-c", "while True: pass"]) for _ in range(8)]
    try:
        yield
    finally:
        os.sched_setaffinity(0, allowed)
        for program in counting:
            program.kill()
            program.wait()


def alongside(*jobs):
    """Run jobs at the same time, each in a process of its own. True for each that worked."""
    children = []
    for job in jobs:
        child = os.fork()
        if child == 0:
            code = 1
            try:
                job()
                code = 0
            except BaseException:
                import traceback
                traceback.print_exc()
                sys.stderr.flush()
            finally:
                os._exit(code)
        children.append(child)
    return [os.waitpid(child, 0)[1] == 0 for child in children]


class BackupTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="recallstead-test-", dir=FAST))
        self.addCleanup(backup._wipe, self.root)
        self.use(self.root)

    def use(self, root):
        root.mkdir(exist_ok=True)
        self.home, self.disk = root / "home", root / "disk"
        shutil.copytree(shared / "home", self.home, symlinks=True)
        shutil.copytree(shared / "disk", self.disk)
        self.brain, self.repository = self.home / "brain", self.disk / backup.REPOSITORY
        path = self.home / "backup-settings/settings.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "place": str(self.repository)}))

    def good(self):
        return backup.backups(self.home)

    def problems(self):
        return " ".join(backup.status(self.home)["problems"])

    def fails(self, words, act, *args, **more):
        with self.assertRaisesRegex(Problem, words):
            act(*args, **more)

    def packs(self):
        return sorted((path for path in (self.repository / "data").rglob("*") if path.is_file()), key=lambda path: path.stat().st_size)


class RestoreTest(BackupTest):
    def test_everything_comes_back(self):
        done = backup.restore(self.home, self.root / "new")
        new = self.root / "new"
        self.assertEqual(done["notes"], 3)
        self.assertEqual({path.name for path in new.iterdir()}, {"brain", "state"})
        for path, _ in backup._look(self.brain):
            if not backup._is_live_records(path):
                self.assertEqual(backup._describe(self.brain / path), backup._describe(new / "brain" / path), path)
        for path in [new, *new.rglob("*")]:
            if not path.is_symlink():
                self.assertEqual(stat.S_IMODE(path.stat().st_mode) & 0o077, 0, path)
        for path in new.rglob("*"):
            if path.is_file():
                self.assertNotIn(PHRASE.encode(), path.read_bytes())
        with Brain(new) as brain:
            self.assertEqual(brain.intake.take(SOURCE, [item("no", text="Unwanted advert")])["rejected before"], 1)
            self.assertEqual(len(brain.intake.tray()), 1)
            self.assertEqual(brain.intake.bookmark(SOURCE), "2030-03-05")
            self.assertTrue(brain.privacy.has("label", "money"))
            self.assertNotIn("Secret glaze", [note.title for note in brain.notes_for_assistant()])
            self.assertEqual(len(brain.search("green")), 1)
            self.assertEqual(brain.search_for_assistant("green"), [])

    def test_only_into_an_empty_folder(self):
        full = self.root / "full"
        full.mkdir()
        (full / "mine.txt").write_text("mine")
        self.fails("not empty", backup.restore, self.home, full)
        self.fails("not empty", backup.practice, self.home, full)
        self.fails("not empty", backup.export_notes, self.home, full)
        self.assertEqual([path.name for path in full.iterdir()], ["mine.txt"])
        (self.root / "link").symlink_to(self.root)
        self.fails("link", backup.restore, self.home, self.root / "link")
        self.fails("inside your brain", backup.restore, self.home, self.brain / "notes" / "new")
        self.fails("inside the backup", backup.restore, self.home, self.repository / "new")
        (self.root / "empty" / backup.RESTORING / "left by a crash").mkdir(parents=True)
        self.fails("no good backup 0000", backup.restore, self.home, self.root / "empty", which="0000")
        backup.restore(self.home, self.root / "empty")

    def test_on_another_computer(self):
        shutil.rmtree(self.home)
        wrong = PHRASE.replace("apple", "apron")
        self.fails("phrase does not fit", backup.restore, self.home, self.root / "new", place=self.disk, phrase=wrong)
        self.assertFalse((self.root / "new").exists() and os.listdir(self.root / "new"))
        backup.restore(self.home, self.home, place=self.disk, phrase=PHRASE.upper().replace(" ", "  "))
        self.fails("phrase does not fit", backup.set_up, self.home, self.disk, wrong)
        self.assertFalse(backup.status(self.home)["set_up"])
        backup.set_up(self.home, self.disk, PHRASE)
        self.assertEqual(backup.status(self.home)["last_good"], self.good()[-1]["at"])

    def test_practice(self):
        self.assertIn("Practice", backup.status(self.home)["next_step"])
        backup.practice(self.home)
        self.assertFalse((self.home / backup.WORK).exists())
        told = backup.status(self.home)
        self.assertIsNotNone(told["last_practice"])
        self.assertIn("schedule", told["next_step"])
        with mock.patch.object(backup, "_describe", side_effect=lambda path, *more: ["file", 0, "other"]):
            self.fails("not as they were backed up", backup.practice, self.home, self.root / "copy")
        self.assertEqual(os.listdir(self.root / "copy"), [])
        self.assertIn("Damage", self.problems())
        self.assertEqual(backup.status(self.home)["last_practice"], told["last_practice"])

    def test_export(self):
        os.mkfifo(self.brain / "notes" / "pipe")
        done = backup.export_notes(self.home, self.root / "plain")
        self.assertEqual({path.name for path in done["folder"].iterdir()}, set(backup.PLAIN_AREAS))
        self.assertEqual((done["folder"] / "notes/Glaze.md").read_bytes(), (self.brain / "notes/Glaze.md").read_bytes())
        self.assertEqual(sorted(done["left_out"]), ["notes/pipe", "originals/odd/elsewhere"])
        self.assertEqual(len(os.listdir(done["folder"] / "originals/odd")), len(ODD_NAMES) + 2)


class MakingTest(BackupTest):
    def test_writes_during_a_backup(self):
        """A program adds notes, an editor saves the same file, all the time."""
        stop = threading.Event()

        def busy():
            count = 0
            while not stop.wait(0.05):
                count += 1
                (self.brain / "notes/open in editor.md").write_text(f"version {count}")
                with contextlib.suppress(Problem), Brain(self.home, wait=0) as brain:
                    brain.notes.create(f"Busy {count}", "x")

        writer = threading.Thread(target=busy)
        writer.start()
        try:
            made = backup.back_up(self.home)
        finally:
            stop.set()
            writer.join()
        self.assertGreater(made["files"], 20)
        done = backup.restore(self.home, self.root / "new")
        with Brain(self.root / "new") as brain:
            self.assertEqual(brain.notes.notices, [])
            self.assertEqual(brain.records.one("SELECT count(*) FROM notes WHERE state = 'missing'")[0], 0)
        self.assertGreaterEqual(done["notes"], 3)

    def test_the_brain_may_be_open(self):
        with Brain(self.home) as brain:
            brain.records.run("PRAGMA journal_mode = WAL")
            brain.privacy.add("label", "only in the side file")
            backup.back_up(self.home)
        backup.restore(self.home, self.root / "new")
        self.assertIn("only in the side file", sqlite3.connect(self.root / "new/brain/records/records.sqlite").execute("SELECT group_concat(shown) FROM marks").fetchone()[0])

    def test_cut_off_at_every_step(self):
        """The program dies just before each start of restic, or restic itself is killed too."""
        first = self.good()

        def cut_off(step, kill):
            self.use(self.root / f"{step}-{kill}")
            (self.brain / "notes/new.md").write_text("new")
            left, real = [step], backup._restic
            killed = self.root / f"{step}-{kill}/restic"
            killed.write_text(f'#!/bin/sh\nexec timeout -s KILL {kill} "{backup.find_restic()}" "$@"\n')
            killed.chmod(0o755)

            def dying(*args, **more):
                if left[0] == 0:
                    if kill:
                        with mock.patch.object(backup, "find_restic", lambda: str(killed)):
                            real(*args, **more)
                    os._exit(77)
                left[0] -= 1
                return real(*args, **more)

            child = os.fork()
            if child == 0:
                with contextlib.suppress(Problem), mock.patch.object(backup, "_restic", dying):
                    backup.back_up(self.home)
                os._exit(77)
            os.waitpid(child, 0)
            told, good = backup.status(self.home), self.good()
            assert first[0] in good, good
            marked = len(good) == 2
            assert not marked or step >= (3 if kill else 4), (step, good)  # restic may just finish its mark
            if not marked:
                assert told["problems"] and told["last_good"] == first[0]["at"], told
            backup.restore(self.home, self.root / f"{step}-{kill}/new")
            assert (self.root / f"{step}-{kill}/new/brain/notes/new.md").exists() == marked
            backup.back_up(self.home)
            assert backup.status(self.home)["problems"] == []
            backup.check(self.home)
            assert not [one for one in backup._backups(self.repository, PHRASE) if backup.GOOD not in one["tags"]]

        # backup, check, ls, tag, look again, forget
        points = [(step, 0) for step in range(6)] + [(step, kill) for step in (0, 3, 5) for kill in (0.05, 0.1)]
        self.assertEqual(alongside(*(lambda point=point: cut_off(*point) for point in points)), [True] * len(points))

    def test_what_stops_a_backup(self):
        before = self.good()
        records = self.brain / "records/records.sqlite"
        whole = records.read_bytes()
        records.write_bytes(whole[:5000] + b"\xff" * 3000 + whole[8000:])
        self.fails("records file is damaged", backup.back_up, self.home)
        records.unlink()
        self.fails("missing", backup.back_up, self.home)
        records.write_bytes(whole)
        if os.geteuid() != 0:
            (self.brain / "notes/Glaze.md").chmod(0)
            self.fails("cannot be read, such as notes/Glaze.md", backup.back_up, self.home)
            (self.brain / "notes/Glaze.md").chmod(0o600)
        self.assertIn("cannot be read" if os.geteuid() else "missing", self.problems())
        self.assertIn("backup now", backup.status(self.home)["next_step"])
        with mock.patch.object(backup, "_exactly", lambda path: "/nothing" if str(path).endswith("sqlite") else str(path)):
            self.fails("does not hold exactly", backup.back_up, self.home)
        self.assertEqual(self.good(), before)

    def test_missing_disk(self):
        self.disk.rename(self.root / "unplugged")
        self.disk.mkdir()  # an empty mount point
        for act in (backup.back_up, backup.practice, backup.check, backup.backups):
            self.fails("Connect the backup disk", act, self.home)
        self.fails("disk is gone", backup._good, self.repository, PHRASE)  # as when it is pulled out in the middle
        self.assertEqual(os.listdir(self.disk), [])
        self.assertIn("not connected", self.problems())
        self.assertFalse(backup.status(self.home)["place_found"])

    def test_full_disk(self):
        """In a user namespace we may mount a tiny disk of our own."""
        if subprocess.run(["unshare", "-Urm", "true"], capture_output=True).returncode:
            self.skipTest("this system does not let us make a tiny disk")
        code = """if True:
            import os, sys
            from recallstead import backup
            from recallstead.errors import Problem
            home, disk, new = sys.argv[1:]
            backup.set_up(home, disk, sys.stdin.read(), replace=True)
            backup.back_up(home)
            good = backup.backups(home)
            big = home + "/brain/originals/big"
            open(big, "wb").write(os.urandom(6_000_000))
            try:
                backup.back_up(home)
                sys.exit("it fitted")
            except Problem as error:
                assert "disk is full" in str(error), error
            assert "disk is full" in " ".join(backup.status(home)["problems"])
            assert backup.backups(home) == good
            os.unlink(big)
            backup.back_up(home)
            backup.restore(home, new)
        """
        tiny = self.root / "tiny"
        tiny.mkdir()
        done = subprocess.run(["unshare", "-Urm", "sh", "-c", 'mount -t tmpfs -o size=4m none "$3" && exec "$0" -c "$1" "$2" "$3" "$4"', sys.executable, code, self.home, tiny, self.root / "new"],
                              input=PHRASE, text=True, capture_output=True, cwd=Path(__file__).parent.parent)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_damage(self):
        path = self.packs()[-1]
        data = bytearray(path.read_bytes())
        data[len(data) // 3] ^= 1
        path.chmod(0o600)
        path.write_bytes(data)
        self.fails("is damaged", backup.check, self.home)
        self.assertIn("Damage", self.problems())
        self.assertIn("--new-place", backup.status(self.home)["next_step"])
        self.fails("is damaged", backup.back_up, self.home)
        self.fails("Nothing was restored", backup.restore, self.home, self.root / "new")
        self.assertEqual(os.listdir(self.root / "new"), [])
        path.unlink()
        backup._note(self.home, damage=None)
        self.fails("damaged", backup.back_up, self.home)  # noticed without being told

    def test_what_is_kept(self):
        with mock.patch.object(backup, "_restic") as restic:
            backup._clean_up("place", "phrase", [], backup._settings(self.home)["keep"])
        self.assertEqual(restic.call_args.args[-3:], ("--keep-daily=7", "--keep-weekly=4", "--keep-monthly=6"))
        for day in range(1, 4):  # two on each of three days
            for hour in (10, 11):
                backup._restic(self.repository, PHRASE, "backup", "--tag", backup.GOOD, "--time", f"2030-03-0{day} {hour}:00:00", __file__)
        backup._restic(self.repository, PHRASE, "backup", "--tag", "someone-else", "--time", "2030-01-01 10:00:00", __file__)
        self.fails("at least one", backup.set_keep, self.home, 0, 0, 0)
        backup.set_keep(self.home, 2, 0, 0)
        backup._clean_up(self.repository, PHRASE, [], backup._settings(self.home)["keep"])
        self.assertEqual([one["at"][:10] for one in self.good()], ["2030-03-02", "2030-03-03"])
        self.assertIn(b"someone-else", backup._restic(self.repository, PHRASE, "snapshots", "--json").stdout)


class PlaceTest(BackupTest):
    def test_places(self):
        self.fails("does not exist", backup.look_at_place, self.home, self.root / "nowhere")
        self.fails("inside the Recallstead", backup.look_at_place, self.home, self.brain)
        self.fails("already set up", backup.set_up, self.home, self.disk, PHRASE)
        self.assertTrue(backup.look_at_place(self.home, self.root)["same_disk"])
        other = tempfile.mkdtemp(prefix="recallstead-test-", dir=Path.home())
        self.addCleanup(shutil.rmtree, other)
        if os.stat(other).st_dev != os.stat(self.home).st_dev:
            self.assertFalse(backup.look_at_place(self.home, other)["same_disk"])

    def test_words(self):
        self.assertEqual((len(backup.WORDS), len({word[:4] for word in backup.WORDS})), (256, 256))
        self.assertEqual(len(backup.new_phrase().split()), 12)
        self.assertNotEqual(backup.new_phrase(), backup.new_phrase())

    def test_nothing_private_is_open_to_others(self):
        for path in [self.home / "backup-settings", *(self.home / "backup-settings").iterdir()]:
            self.assertEqual(path.stat().st_mode & 0o077, 0, path)
        with mock.patch.object(subprocess, "Popen", side_effect=subprocess.Popen) as run:
            self.good()
        self.assertNotIn("acorn", str(run.call_args))

    def test_one_job_at_a_time(self):
        with backup._alone(self.home):
            self.assertTrue(backup.status(self.home)["running"])
            with self.assertRaisesRegex(Problem, "still running"), backup._alone(self.home, wait=0):
                pass

    def test_late(self):
        backup._note(self.home, last_good={"at": "2020-01-01T10:00:00Z"})
        self.assertIn("days old", self.problems())
        backup._note(self.home, last_good={"at": "2099-01-01T10:00:00Z"})  # a clock that was wrong
        self.assertEqual(self.problems(), "")
        (self.home / "backup-settings/settings.json").write_text("{")
        self.assertIn("cannot be read", self.problems())


class CommandTest(BackupTest):
    def run_it(self, *words, typed=(), code=0):
        parser = argparse.ArgumentParser()
        parser.add_argument("--home")
        commands = parser.add_subparsers()
        backup_cli.add_commands(lambda name, run, text: commands.add_parser(name))
        args = parser.parse_args(["--home", str(self.home), "backup", *map(str, words)])
        out, answers = io.StringIO(), iter(typed)

        def answer(_):
            value = next(answers, None)
            if value is None:
                raise EOFError
            return value(out.getvalue()) if callable(value) else value

        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), mock.patch("builtins.input", answer):
            try:
                got = args.run(args) or 0
            except Problem as error:
                print(error)
                got = 1
        self.assertEqual(got, code, out.getvalue())
        return out.getvalue()

    def test_a_first_day(self):
        def asked(text):
            words = dict(zip(*[iter(text.split("Not even you.")[1].split("Press")[0].split())] * 2))
            return words[text.rsplit("Type word ", 1)[1].split()[0] + "."]

        shutil.rmtree(self.home / "backup-settings")
        self.assertIn("setup FOLDER", self.run_it("status"))
        other = self.root / "other"
        other.mkdir()
        self.assertIn("Stopped", self.run_it("setup", other, typed=["no"], code=1))
        self.assertIn("same disk", self.run_it("setup", other, typed=["same", "", "x", "x", "x"], code=1))
        self.assertEqual(os.listdir(other), [])
        self.assertIn("Next step: Choose", self.run_it("status"))
        self.run_it("setup", other, typed=["same", "", "x", asked, asked, asked])
        self.assertIn("is good", self.run_it("now"))
        self.assertIn("1 good", self.run_it("list"))
        self.assertIn("practice worked", self.run_it("practice"))
        self.assertIn("No damage", self.run_it("check"))
        self.assertIn("schedule", self.run_it("status"))
        self.assertIn("already set up", self.run_it("setup", self.disk, code=1))
        self.run_it("setup", self.disk, "--new-place", "--yes", typed=[PHRASE])
        wrong = self.run_it("restore", self.root / "new", "--from", other / backup.REPOSITORY, typed=["acorn oops"], code=1)
        self.assertRegex(wrong, "(?s)Not on the list: oops.*does not fit")
        self.assertIn("3 note(s)", self.run_it("restore", self.root / "new", "--which", self.good()[-1]["id"]))
        self.assertIn("plain files", self.run_it("export", self.root / "plain"))
        self.assertIn("2 daily", self.run_it("keep", "--daily", "2"))
        self.run_it("setup", self.disk, "--new-place", "--yes", typed=[PHRASE])
        self.assertEqual(backup._settings(self.home)["keep"]["daily"], 2)

    def test_schedule(self):
        """With stand-ins for crontab and systemctl, so nothing real is touched."""
        tools = self.root / "tools"
        tools.mkdir()
        table = self.root / "crontab.txt"
        (tools / "crontab").write_text(f'#!/bin/sh\nif [ "$1" = -l ]; then cat {table} 2>/dev/null || {{ echo no crontab for you >&2; exit 1; }}; else cat > {table}; fi\n')
        (tools / "systemctl").write_text(f'#!/bin/sh\necho "$@" >> {self.root}/calls\n')
        for tool in tools.iterdir():
            tool.chmod(0o755)
        shutil.move(self.home, self.root / "my 100% $home")
        self.home = self.root / "my 100% $home"
        units = self.root / "config/systemd/user"
        real = backup.find_restic()
        with mock.patch.dict(os.environ, {"PATH": f"{tools}:{os.environ['PATH']}", "XDG_CONFIG_HOME": str(self.root / "config"), "RECALLSTEAD_RESTIC": real}):
            shown = self.run_it("schedule", "--kind", "cron", "--at", "7:05")
            self.assertFalse(table.exists())
            self.assertFalse(units.exists())
            line = next(line for line in shown.splitlines() if line.startswith("5 7 * * * "))
            table.write_text("0 1 * * * my own line\n")
            self.run_it("schedule", "--kind", "cron", "--at", "7:05", "--add")
            self.run_it("schedule", "--kind", "cron", "--at", "7:05", "--add")
            self.assertEqual(table.read_text(), f"0 1 * * * my own line\n{line}\n")
            self.assertNotIn("schedule", backup.status(self.home)["next_step"])
            self.run_it("schedule", "--add", "--at", "21:30")
            self.assertEqual(table.read_text(), "0 1 * * * my own line\n")
            self.assertEqual(len(list(units.iterdir())), 2)
            self.assertIn("enable --now recallstead-backup-", (self.root / "calls").read_text())
            if shutil.which("systemd-analyze"):
                done = subprocess.run(["systemd-analyze", "verify", "--user", *units.glob("*.timer")], capture_output=True, text=True)
                self.assertNotIn("recallstead", done.stderr)
            self.assertIn("systemd", self.run_it("schedule", "--remove"))
            self.assertEqual(list(units.iterdir()), [])
            self.assertIn("No daily backup", self.run_it("schedule", "--remove"))
            (tools / "crontab").write_text("#!/bin/sh\necho broken >&2; exit 1\n")
            self.assertIn("broken", self.run_it("schedule", "--kind", "cron", "--add", code=1))
        # The line itself, as cron would give it to the shell, with a stand-in for the program.
        ready = line.split(" * * * ")[1].replace("\\%", "%").replace("-m recallstead", "-c 'import os, sys; print(sys.argv[1:], os.environ[\"RECALLSTEAD_RESTIC\"], file=sys.stderr)'")
        said = subprocess.run(["sh", "-c", ready], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"}).stderr
        self.assertEqual(said.strip(), f"{['--home', str(self.home), 'backup', 'now', '--scheduled']} {real}")
