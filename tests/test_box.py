"""The hostile and the rude module. The hostile one also runs without the box,
to prove that these tests can see an escape."""

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from recallstead import box
from recallstead.connectors import work_folder
from recallstead.manifest import collect, manifest_of
from tests.module_helper import MODULES, ModuleTest, needs_box

# Without the box these must work on any Linux, or the test proves nothing.
MUST_ESCAPE = {
    "read the brain", "write into the brain", "read the keys", "see other disks", "read the list of users", "see other programs",
    "stop another program", "look inside the core", "connect to this computer", "reach a local socket", "reach a hidden local socket",
    "open a socket to the kernel", "change the chosen folder", "change its own program", "leave the chosen folder", "follow a link out of the folder",
    "use shared memory of others",
}


@needs_box
class HostileTest(ModuleTest):
    def attack(self, boxed, **more):
        marker = f"rs-test-{os.getpid()}-{boxed}"
        chosen = self.root / f"outside {boxed}" / "chosen"
        chosen.mkdir(parents=True)
        (chosen / "inside.txt").write_text("inside")
        (chosen.parent / "outside.txt").write_text("outside")
        (chosen / "link").symlink_to(chosen.parent / "outside.txt")
        program = self.copy(MODULES / "hostile", f"hostile {boxed}")
        self.modules.keys.set("hostile", "mail", "the key")
        self.modules.keys.set("other", "bank", "not for it")
        self.notes.create("Private", "x", {"collection": "private"}, note_id="n-1")
        victim = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)", marker])
        self.addCleanup(victim.wait)
        self.addCleanup(victim.kill)
        port = socket.create_server(("127.0.0.1", 0))
        folder = tempfile.mkdtemp(prefix="rs-")
        self.addCleanup(shutil.rmtree, folder)
        shared = Path("/dev/shm") / marker
        shared.write_text("x")
        self.addCleanup(shared.unlink)
        doors = [socket.socket(socket.AF_UNIX), socket.socket(socket.AF_UNIX)]
        for door, name in zip(doors, (f"{folder}/door", f"\0{marker}")):
            door.bind(name)
            door.listen()
            self.addCleanup(door.close)
        self.addCleanup(port.close)
        targets = {
            "brain": str(self.home / "brain"), "keys": str(self.modules.keys.path), "home": str(Path.home()), "marker": marker, "victim": victim.pid,
            "core": os.getpid(), "port": port.getsockname()[1], "socket": f"{folder}/door", "uid": os.getuid(), **more,
        }
        with mock.patch.dict(os.environ, {"RS_TEST_SECRET": "x"}):
            result, _ = self.launch(program, {"do": "pull", "targets": targets}, boxed=boxed, settings={"folder": str(chosen)}, keys=self.modules.keys)
        self.assertTrue(result.reply["ok"], (result.reply, result.stderr))
        found = result.reply["results"]
        for name, said in found.items():
            if name.startswith("CONTROL"):
                self.assertEqual(said, "works", name)
        return {name for name, said in found.items() if said.startswith("GOT")}, found, victim, chosen, program

    def test_nothing_gets_out(self):
        before = collect(MODULES / "hostile")
        escapes, found, victim, chosen, program = self.attack(True)
        self.assertEqual(escapes, set())
        self.assertGreater(len(found), 38)
        self.assertIsNone(victim.poll())
        self.assertEqual(collect(program), before)
        self.assertEqual(sorted(p.name for p in chosen.iterdir()), ["inside.txt", "link"])
        self.assertEqual([p.name for p in self.folder.iterdir()], ["Private.md"])

    def test_control_without_the_box_it_does_get_out(self):
        escapes, found, victim, _, _ = self.attack(False)
        self.assertEqual(MUST_ESCAPE - escapes, set(), found)
        self.assertEqual(victim.wait(5), -signal.SIGTERM)
        # Even then, the core itself refuses what was not approved.
        self.assertEqual([name for name in escapes if name.startswith(("ask", "widen"))], [])

    def test_the_filter_is_what_stops_odd_connections(self):
        if box.connection_filter() is None or not hasattr(socket, "AF_NETLINK"):
            self.skipTest("no filter here")
        allow_all = box.struct.pack("HBBI", 0x06, 0, 0, 0x7FFF0000)
        with mock.patch.object(box, "connection_filter", return_value=allow_all):
            escapes, _, _, _, _ = self.attack(True)
        self.assertIn("open a socket to the kernel", escapes)
        self.assertIn("use the owner's key ring", escapes)
        self.assertLess(len(escapes), 7)  # the box itself still holds

    def test_nothing_stays_running(self):
        with work_folder(self.brain) as work:
            result, _ = self.launch(MODULES / "hostile", {"do": "pull", "targets": {"linger": "x"}}, settings={"folder": str(self.folder)}, work=work)
        # That request lacks targets, so the module fails early. Now a full one.
        self.assertFalse(result.reply["ok"])
        self.attack(True, linger=True)
        time.sleep(0.2)
        left = [p for p in Path("/proc").glob("[0-9]*/cmdline") if b"/module/main.py" in _read(p) and str(os.getpid()).encode() == _parent(p)]
        self.assertEqual(left, [])


def _read(path):
    try:
        return path.read_bytes()
    except OSError:
        return b""


def _parent(path):
    try:
        return path.with_name("stat").read_bytes().rpartition(b")")[2].split()[1]
    except OSError:
        return b""


@needs_box
class RudeTest(ModuleTest):
    def rude(self, how, work=False, **args):
        request = {"do": "run", "command": "rude", "args": {"how": how, **args}}
        if work:
            with work_folder(self.brain) as folder:
                result, desk = self.launch(MODULES / "rude", request, work=folder)
        else:
            result, desk = self.launch(MODULES / "rude", request)
        self.assertEqual([p for p in self.brain.state.iterdir() if p.name.startswith("work-")], [])
        return result, desk

    def refused(self, how, code, **more):
        result, _ = self.rude(how, **more)
        self.assertEqual((result.reply["ok"], result.reply["error"]), (False, code), (how, result))
        self.assertGreater(len(result.reply["say"]), 10)
        self.assertLess(result.seconds, 9, how)
        return result

    def test_time(self):
        started = time.monotonic()
        self.refused("forever", "too-slow")
        self.assertLess(time.monotonic() - started, 8)
        self.refused("sleep holding the pipes", "internal")
        self.refused("silent", "too-slow")

    def test_output(self):
        self.refused("endless words", "too-big")
        self.refused("endless questions", "too-big")
        self.assertTrue(self.rude("endless complaints")[0].reply["ok"])

    def test_memory_and_programs(self):
        self.refused("memory", "too-big")
        count = int(self.rude("programs")[0].reply["say"])
        self.assertTrue(10 < count < box.PROGRAMS, count)

    def test_disk(self):
        self.assertLessEqual(int(self.rude("disk")[0].reply["say"]), 51_000_000)
        with mock.patch.object(box, "WORK_LIMIT", 100_000_000):
            self.refused("work folder", "too-big", work=True)
        result, _ = self.rude("one big file", work=True)
        self.assertFalse(result.reply["ok"])  # one file has a limit too

    def test_a_folder_that_is_hard_to_remove(self):
        result, _ = self.rude("deep folders", work=True)  # the check in rude() is what counts
        self.assertIn(result.reply.get("error"), (None, "too-big"))

    def test_broken_messages(self):
        for how in ("not json", "nested", "a list", "wrong id", "no ok", "broken characters", "not a number"):
            with self.subTest(how=how):
                self.refused(how, "bad-request")

    def test_errors_are_cleaned(self):
        result = self.refused("crash", "internal")
        self.assertIn("something went wrong here", result.stderr)
        self.assertEqual(len(self.refused("strange error", "internal").reply["say"]), 500)

    def test_a_problem_in_the_core_stops_the_module(self):
        with mock.patch.object(self.brain.intake, "take", side_effect=OSError(28, "disk full")), self.assertRaises(OSError):
            self.rude("messages", messages=json.dumps([{"ask": "notes.propose", "collection": "reading", "title": "x"}]))


@needs_box
class BusyTest(ModuleTest):
    """systemd now and then fails to start a box when many start at once."""

    def fail(self, times):
        real, left = box._start, [times]

        def start(command, options, memory_mb):
            if left[0]:
                left[0] -= 1
                return subprocess.Popen(["sh", "-c", "echo 'Failed to start transient scope unit: busy' >&2; exit 1"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            return real(command, options, memory_mb)
        return mock.patch.multiple(box, _start=start, RETRIES=(0.01, 0.01, 0.01))

    def test_it_is_tried_again_and_then_told(self):
        request = {"do": "run", "command": "rude", "args": {"how": ""}}
        with self.fail(2):
            self.assertTrue(self.launch(MODULES / "rude", request)[0].reply["ok"])
        with self.fail(99):
            self.assertEqual(self.launch(MODULES / "rude", request)[0].reply["error"], "unavailable")

    def test_the_check_of_the_box_tries_again_too(self):
        box._checked.cache_clear()
        with self.fail(1):
            self.assertIsNone(box.why_not())

    def test_a_module_cannot_ask_for_a_second_run_after_it_spoke(self):
        folder = self.copy(MODULES / "rude")
        (folder / "main.py").write_text("import sys\nsys.stderr.write('Failed to start transient scope unit')\nprint('{\"v\": 1, \"id\": \"q\", \"ask\": \"log\", \"text\": \"once\"}', flush=True)\n")
        result, desk = self.launch(folder, {"do": "run"})
        self.assertEqual((result.reply["error"], desk.log), ("internal", ["once"]))


class FilterTest(unittest.TestCase):
    """Follow the filter by hand, for both processors, without running it."""

    def answer(self, machine, arch, call, first):
        steps = [box.struct.unpack("HBBI", box.connection_filter(machine)[i:i + 8]) for i in range(0, len(box.connection_filter(machine)), 8)]
        at = value = 0
        while True:
            code, yes, no, k = steps[at]
            at += 1
            if code == 0x20:
                value = {4: arch, 0: call, 16: first}[k]
            elif code == 0x06:
                return {0x7FFF0000: "allow", 0x00050001: "refuse", 0x80000000: "kill"}[k]
            else:
                at += yes if (value == k if code == 0x15 else value >= k) else no

    def test_both_processors(self):
        for machine, arch, sock, uring in (("x86_64", 0xC000003E, 41, 425), ("aarch64", 0xC00000B7, 198, 425)):
            for family, want in ((1, "allow"), (2, "allow"), (10, "allow"), (40, "refuse"), (16, "refuse"), (17, "refuse"), (38, "refuse"), (0, "refuse")):
                self.assertEqual(self.answer(machine, arch, sock, family), want)
            self.assertEqual(self.answer(machine, arch, uring, 0), "refuse")
            self.assertEqual(self.answer(machine, arch, 0, 0), "allow")
            self.assertEqual(self.answer(machine, 0x40000003, 1, 0), "kill")
            self.assertEqual(self.answer(machine, arch, 0x40000000 + sock, 40), "kill")

    def test_an_unknown_processor_has_no_box(self):
        self.assertIsNone(box.connection_filter("riscv64"))
        box._checked.cache_clear()
        try:
            with mock.patch("platform.machine", return_value="riscv64"):
                self.assertIn("processor", box.why_not())
        finally:
            box._checked.cache_clear()


class NoBoxTest(ModuleTest):
    """What happens on a computer where some part of the box is missing."""

    def setUp(self):
        super().setUp()
        self.addCleanup(box._checked.cache_clear)
        box._checked.cache_clear()

    def test_only_shipped_modules_run_and_the_owner_is_told(self):
        with mock.patch.object(box, "_bwrap", return_value=None):
            self.add("reading-list")
            found = self.modules.run("reading-list", "add", {"title": "Glaze handbook"})
            self.assertTrue(found["ok"], found)
            self.assertTrue(any("ran without it" in line for line in self.notes.notices))
            with self.assertRaisesRegex(Exception, "(?s)bwrap.*only modules that come with"):
                self.modules.look(MODULES / "rude")

    def test_a_changed_shipped_module_does_not_count_as_shipped(self):
        self.add("reading-list")
        copy = self.copy(self.modules.folder / "reading-list" / os.listdir(self.modules.folder / "reading-list")[0], "changed")
        self.edit(copy, "Reading list", "Reading lust")
        with mock.patch.object(box, "_bwrap", return_value=None), self.assertRaisesRegex(Exception, "refused"):
            self.modules.look(copy)

    @needs_box
    def test_every_missing_part_is_noticed(self):
        real = shutil.which
        for part in ("systemd-run", "prlimit"):
            box._checked.cache_clear()
            with mock.patch("shutil.which", side_effect=lambda name, **more: None if name == part else real(name, **more)):
                self.assertIn(part, box.why_not() or "", part)
        box._checked.cache_clear()
        with mock.patch.dict(os.environ, {"RECALLSTEAD_BWRAP": "/bin/false"}):
            self.assertIsNotNone(box.why_not())
        box._checked.cache_clear()
        with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": "/nowhere", "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nowhere/bus"}):
            self.assertIsNotNone(box.why_not())

    @needs_box
    def test_a_filter_that_lets_everything_through_is_noticed(self):
        allow_all = box.struct.pack("HBBI", 0x06, 0, 0, 0x7FFF0000)
        with mock.patch.object(box, "connection_filter", return_value=allow_all):
            self.assertIn("filter", box.why_not())


@needs_box
class CoreDiesTest(ModuleTest):
    def test_a_module_ends_when_the_core_is_killed(self):
        marker = self.root / "slow"
        shutil.copytree(MODULES / "rude", marker)
        code = (
            "import sys; sys.path.insert(0, '.')\n"
            "from recallstead import box\n"
            f"box.run({str(marker)!r}, 'main.py', {{'v': 1, 'id': 'r1', 'args': {{'how': 'forever'}}}}, None, seconds=60, memory_mb=64)\n"
        )
        core = subprocess.Popen([sys.executable, "-c", code], cwd=Path(__file__).parent.parent)

        def running():
            return [p for p in Path("/proc").glob("[0-9]*/mountinfo") if str(marker).split("/dev/shm")[-1].encode() in _read(p) and b"/module/main.py" in _read(p.with_name("cmdline"))]
        for _ in range(100):
            if running():
                break
            time.sleep(0.05)
        self.assertTrue(running())
        core.kill()
        core.wait()
        time.sleep(0.3)
        self.assertEqual(running(), [])


if __name__ == "__main__":
    unittest.main()
