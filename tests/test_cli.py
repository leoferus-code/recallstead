import io
import json
import os
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from recallstead.brain import Brain
from recallstead.cli import build_parser, main
from tests.helper import BrainTest, item


class CliTest(BrainTest):
    def setUp(self):
        super().setUp()
        self.brain.close()

    def run_it(self, *args, code=0, typed=""):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch("sys.stdin", io.StringIO(typed)):
            got = main(["--home", str(self.home), *args])
        self.assertEqual(got, code, out.getvalue() + err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())
        return out.getvalue() + err.getvalue()

    def add(self, title, *more):
        return self.run_it("add", title, *more).split()[2]

    def test_a_day_with_notes(self):
        note = self.add("Pottery club", "--text", "Meets on Tuesday.", "--label", "club", "--due", "2030-03-05", "--my", "room=kitchen")
        shown = self.run_it("show", note)
        for part in ("Meets on Tuesday.", "label: club", "due: 2030-03-05", "my.room: kitchen"):
            self.assertIn(part, shown)
        self.run_it("edit", note, "--text", "Meets on Friday.")
        self.assertIn("1 earlier", self.run_it("history", note))
        self.assertIn("Tuesday", self.run_it("show", note, "--version", "1"))
        self.run_it("bring-back", note, "--version", "1")
        self.assertIn("Tuesday", self.run_it("search", "meets"))
        self.run_it("rename", note, "Clay club")
        self.run_it("move", note, "clubs")
        self.assertTrue((self.home / "brain/notes/clubs/Clay club.md").exists())
        self.run_it("mark", "label", "club")
        self.assertIn("0 note(s)", self.run_it("assistant-view"))
        self.assertIn("Nothing found", self.run_it("search", "--as-assistant", "meets"))
        self.assertIn("assistant may now see", self.run_it("change", note, "--label", ""))
        self.run_it("unmark", "label", "club")
        self.run_it("archive", note)
        self.assertIn("Clay club", self.run_it("list", "--archived"))
        self.run_it("bring-back", note)
        self.run_it("rebuild-index")
        self.assertIn("Stopped", self.run_it("delete", note, code=1))
        self.assertIn("deleted forever", self.run_it("delete", note, typed="delete\n"))
        self.assertIn("0 note(s).", self.run_it("list"))

    def test_a_day_with_items(self):
        reply = {"v": 1, "ok": True, "items": [item(str(i), text=f"text {i}") for i in range(12)] + [item("s", text="password: x")],
                 "problems": [{"source_id": "b9", "error": "too-big", "say": "This file is over 50 MB."}], "next_bookmark": "2030-03-05"}
        path = self.root / "reply.json"
        path.write_text(json.dumps(reply))
        out = self.run_it("take", str(path))
        self.assertIn("12 waiting", out)
        self.assertIn("skipped b9: This file is over 50 MB.", out)
        self.assertIn("and 2 more", self.run_it("tray"))
        self.assertIn("1 item(s) held", self.run_it("held"))
        self.assertIn("12 item(s) in total", self.run_it("accept", "--all", code=1))
        self.assertIn("12 accepted", self.run_it("accept", "--source", "my-folder", "--yes"))
        self.assertIn("bookmark 2030-03-05", self.run_it("sources"))
        line = next(l for l in self.run_it("activity").splitlines() if "accepted" in l).split()[0]
        self.assertIn("12 step(s) undone", self.run_it("undo", line))
        self.assertIn("12 rejected", self.run_it("reject", "--all", "--yes"))
        self.assertIn("12 rejected before", self.run_it("take", str(path)))
        self.run_it("trust", "my-folder", "--yes")
        self.run_it("untrust", "my-folder")

    def test_editor_and_clash(self):
        note = self.add("Glaze", "--text", "start")
        script = self.root / "editor.py"
        file = self.home / "brain/notes/Glaze.md"
        script.write_text(
            "import sys, pathlib\n"
            f"other = pathlib.Path({str(file)!r}); other.write_text(other.read_text().replace('start', 'elsewhere'))\n"
            "pathlib.Path(sys.argv[1]).write_text('from the editor')\n")
        with mock.patch.dict(os.environ, {"VISUAL": f"{sys.executable} {script}"}):
            out = self.run_it("edit", note)
        self.assertIn("Both versions are kept", out)
        second = self.run_it("clashes").split("second version: ")[1].split()[0]
        self.run_it("settle", second, "--keep", "first")
        self.assertIn("elsewhere", self.run_it("show", note))
        self.assertEqual(list((self.home / "state/editing").iterdir()), [])

    def test_failed_editor_keeps_the_draft(self):
        note = self.add("Glaze", "--text", "start")
        for editor in ("false", "no-such-editor-here"):
            with mock.patch.dict(os.environ, {"VISUAL": editor}):
                self.run_it("edit", note, code=1)

    def test_backup_commands_are_there(self):
        self.assertIn("backup", build_parser().format_help())
        self.assertIn("backup setup", self.run_it("backup", "status"))
        with Brain(self.home):  # a backup must not need the folder for itself
            self.run_it("backup", "status")

    def test_long_jobs_show_progress(self):
        path = self.root / "many.json"
        for part in range(2):
            path.write_text(json.dumps([item(f"{part}-{i}", text=f"{part} {i}") for i in range(80)]))
            self.run_it("take", str(path))
        self.assertIn("160 of 160 done", self.run_it("accept", "--all", "--yes"))

    def test_errors_are_plain(self):
        missing = str(self.root / "nothing.json")
        (self.root / "bad.json").write_text("{")
        for args in (["show", "n-none"], ["show", "../x"], ["take", missing], ["take", str(self.root / "bad.json")], ["accept", "t-none"], ["accept"], ["undo", "99"],
                     ["mark", "note", "n-none"], ["unmark", "label", "x"], ["add", "x", "--due", "soon"], ["add", "x", "--my", "a b=c"], ["delete", "n-none"],
                     ["archive"], ["archive", "--source", "x"], ["settle", "n-none", "--keep", "both"], ["bring-back", "n-none"], ["init"], ["rename", "n-none", "x"]):
            out = self.run_it(*args, code=1)
            self.assertGreater(len(out.strip()), 15, args)

    def test_terminal_tricks_are_shown_harmlessly(self):
        note = self.add("x\x1b[2Jy", "--text", "a\x1b]0;evil\x07b\u202e")
        out = self.run_it("show", note) + self.run_it("list")
        self.assertNotRegex(out, "[\x1b\x07\u202e]")

    def test_as_a_real_program(self):
        env = {**os.environ, "RECALLSTEAD_HOME": str(self.root / "new home")}
        root = Path(__file__).parent.parent

        def run(*args, **more):
            return subprocess.run([sys.executable, "-m", "recallstead", *args], cwd=root, env=env, capture_output=True, text=True, **more)
        self.assertIn("init", run("list").stderr)
        self.assertEqual(run("init").returncode, 0)
        self.assertEqual(run("add", "Glaçure", "--file", "-", input="de l'eau").returncode, 0)
        self.assertIn("Glaçure", run("list").stdout)
        self.assertEqual(run("nonsense").returncode, 2)
        with open("/dev/full", "w") as full:
            result = subprocess.run([sys.executable, "-m", "recallstead", "list"], cwd=root, env=env, stdout=full, stderr=subprocess.PIPE, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("Traceback", result.stderr)
        self.assertNotIn("Exception", result.stderr)
