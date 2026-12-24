import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from recallstead.cli import main
from recallstead.errors import Problem
from tests.helper import item
from tests.module_helper import EMPTY_CONNECTOR, MODULES, ModuleTest, needs_box
from tests.test_map import MAP


class CliModulesTest(ModuleTest):
    def setUp(self):
        super().setUp()
        self.brain.close()

    def run_it(self, *args, code=0, typed=""):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch("sys.stdin", io.StringIO(typed)):
            got = main(["--home", str(self.home), *map(str, args)])
        said = out.getvalue() + err.getvalue()
        self.assertEqual(got, code, said)
        self.assertNotIn("Traceback", err.getvalue())
        return said

    def test_a_day_with_a_module(self):
        self.assertIn("Comes with Recallstead", self.run_it("module", "list"))
        said = self.run_it("module", "add", "reading-list", code=1)
        for part in ("What it does", "What it can read and change", "What leaves your computer: Nothing", "Stopped"):
            self.assertIn(part, said)
        self.assertIn("was added", self.run_it("module", "add", "reading-list", typed="add\n"))
        self.run_it("module", "run", "reading-list", "add", "title=Glaze handbook")
        self.assertIn("Glaze handbook", self.run_it("module", "run", "reading-list", "show"))
        self.assertIn('"piece": "list"', self.run_it("module", "panel", "reading-list", "list"))
        self.run_it("module", "set", "reading-list", "newest-first=no")
        self.assertIn("now no", self.run_it("module", "show", "reading-list"))
        self.run_it("module", "off", "reading-list")
        self.assertIn("switched off", self.run_it("module", "run", "reading-list", "show", code=1))
        self.run_it("module", "on", "reading-list")
        self.assertIn("removed", self.run_it("module", "remove", "reading-list", "--yes"))

    def test_a_day_with_a_folder(self):
        place = self.root / "files"
        place.mkdir()
        (place / "kiln.md").write_text("# Kiln test\nThe glaze cracked.")
        (place / "picture.png").write_bytes(b"x")
        self.assertIn("source add NAME folder folder=FOLDER", self.run_it("module", "add", "folder", "--yes"))
        self.assertIn("1 file(s)", self.run_it("source", "add", "my-files", "folder", f"folder={place}"))
        self.assertIn("Nothing was saved", self.run_it("source", "preview", "my-files"))
        said = self.run_it("source", "pull", "my-files")
        self.assertIn("1 waiting", said)
        self.assertIn("skipped picture.png", said)
        self.assertIn("nothing new", self.run_it("source", "pull", "my-files"))
        self.assertIn("folder=", self.run_it("source", "list"))
        self.assertIn("my-files: 0 note(s), bookmark", self.run_it("sources"))
        self.run_it("source", "check", "my-files")
        self.run_it("source", "set", "my-files", f"folder={place}")
        self.run_it("source", "remove", "my-files")

    def test_a_day_with_a_map(self):
        self.run_it("add", "Kiln", "--label", "pottery", "--created", "2020-01-01")
        note = self.run_it("list").split()[0]
        path = self.root / "map.toml"
        path.write_text(MAP)
        self.assertIn("no map yet", self.run_it("map", "show"))
        self.assertIn("goes to Pottery", self.run_it("map", "try", path))
        self.run_it("map", "apply", path)
        self.assertIn("Pottery [g1]  1 note(s)", self.run_it("map", "show"))
        self.assertIn("1 note(s) fit", self.run_it("map", "show", "g1"))
        self.assertIn("Nothing here yet", self.run_it("map", "show", "g1", "f1"))
        self.assertIn("Your rule: must fit: label is pottery", self.run_it("map", "why", note, "g1"))
        path.write_text(MAP.replace("within_days", "around"))
        self.assertIn("line 14", self.run_it("map", "apply", path, code=1))
        self.assertEqual(self.run_it("map", "text"), MAP)
        self.run_it("map", "undo")

    def test_keys(self):
        folder = self.copy(MODULES / "rude")
        self.edit(folder, "secrets = []", 'secrets = ["mail"]')
        self.open()
        with mock.patch("recallstead.modules.Modules.trial", return_value=[]), mock.patch("recallstead.modules.Modules._boxed", return_value=True):
            self.add(folder)
        self.brain.close()
        self.assertIn("needs the key mail", self.run_it("module", "list"))
        self.assertNotIn("hunter2", self.run_it("key", "set", "rude", "mail", typed="hunter2\n"))
        self.assertIn("rude: mail", self.run_it("key", "list"))
        self.run_it("key", "set", "rude", "other", typed="x\n", code=1)
        self.run_it("key", "remove", "rude", "mail")
        self.run_it("key", "remove", "rude", "mail", code=1)

    @needs_box
    def test_testing_a_connector(self):
        said = self.run_it("module", "test", EMPTY_CONNECTOR)
        self.assertEqual((said.count("passed"), said.count("FAILED")), (6, 0))
        folder = self.copy(EMPTY_CONNECTOR)
        self.edit(folder, '"number": 5', '"number": 2', "main.py")
        self.assertIn("FAILED", self.run_it("module", "test", folder, code=1))
        self.assertIn("works on this computer", self.run_it("module", "box"))

    def test_errors_are_plain(self):
        for args in (["module", "add", self.root / "nothing"], ["module", "run", "x", "y"], ["module", "remove", "x", "--yes"], ["module", "set", "x", "a=b"], ["module", "use", "map-logic"], ["module", "show", "x"],
                     ["source", "pull", "x"], ["source", "add", "a", "x"], ["source", "set", "x", "a=b"], ["source", "remove", "x"], ["map", "apply", self.root / "nothing"], ["map", "undo"], ["map", "show", "x"],
                     ["map", "why", "n-none", "g"], ["key", "set", "x", "y"], ["erase", "t-none", "--yes"]):
            said = self.run_it(*args, code=1)
            self.assertGreater(len(said.strip()), 15, args)


class EraseTest(ModuleTest):
    def words_on_disk(self, words):
        self.brain.close()
        found = [p for p in self.home.rglob("*") if p.is_file() and words.encode() in p.read_bytes()]
        self.open()
        return found

    def test_held_waiting_and_rejected(self):
        folder = self.root / "out"
        folder.mkdir()
        (folder / "f.txt").write_text("password: opensesame7 in a file")
        self.take(item("a", text="password: opensesame7"), item("b", text="opensesame7 once more"), item("c", text="opensesame7 with file", attachments=[{"name": "f.txt", "file": "f.txt"}]),
                  item("d", text="something else"), files_root=folder)
        held, waiting = self.tray_ids(held=True), self.tray_ids()
        self.assertEqual((len(held), len(waiting)), (2, 2))
        self.intake.reject([held[0], waiting[1]])
        line = self.last_activity()
        self.assertTrue(self.words_on_disk("opensesame7"))
        erased = [held[0], held[1], waiting[0]]
        self.assertEqual(self.intake.erase(erased), erased)
        self.assertEqual(self.words_on_disk("opensesame7"), [])
        self.assertEqual([r["id"] for r in self.intake.erasable()], [waiting[1]])
        self.assertEqual(self.brain.undo(line), (1, []))  # the other one of that line can still come back
        self.assertEqual(self.tray_ids(), [waiting[1]])
        report = self.take(item("a", text="password: opensesame7"), item("b", text="opensesame7 once more"))
        self.assertEqual((report["rejected before"], report["held"], report["waiting"]), (2, 0, 0))

    def test_what_cannot_be_erased(self):
        self.take(item("a"))
        accepted = self.tray_ids()[0]
        self.accept_one()
        self.take(item("b", text="other"))
        waiting = self.tray_ids()[0]
        for ids in ([accepted], [waiting, "t-none"]):
            with self.assertRaisesRegex(Problem, "Nothing was erased"):
                self.intake.erase(ids)
        self.assertEqual(self.tray_ids(), [waiting])

    def test_erasing_an_item_another_one_replaced(self):
        self.take(item("a"))
        self.take(item("b"))
        first, second = self.tray_ids()
        self.intake.accept([second], moved=True)
        self.assertEqual([r["id"] for r in self.intake.erasable()], [first])
        self.intake.erase([first])
        count, problems = self.brain.undo(self.last_activity())
        self.assertEqual((count, problems, self.tray_ids()), (1, [], [second]))

    def test_crashes_while_erasing(self):
        folder = self.root / "out"
        folder.mkdir()
        for name in "fgh":
            (folder / name).write_text("password: opensesame7")
        self.take(item("a", attachments=[{"name": name, "file": name} for name in "fgh"]), files_root=folder)
        tray_id = self.tray_ids(held=True)[0]

        def check(brain):
            gone = not brain.intake.tray(held=True)
            self.assertEqual(gone, not list(brain.intake.waiting.iterdir()))
        self.crash_everywhere(lambda brain: brain.intake.erase([tray_id]), check)

    def test_on_the_command_line(self):
        self.take(item("a", text="password: opensesame7"))
        tray_id = self.tray_ids(held=True)[0]
        self.brain.close()
        run = CliModulesTest.run_it
        self.assertIn("Undo is then not possible", run(self, "erase", tray_id, code=1))
        self.assertIn("recallstead erase", run(self, "reject", tray_id))
        self.assertIn(tray_id, run(self, "rejected"))
        self.assertIn("cannot be undone", run(self, "erase", tray_id, typed="erase\n"))
        self.assertIn("0 rejected", run(self, "rejected"))


if __name__ == "__main__":
    unittest.main()
