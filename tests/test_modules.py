"""The life of a module, what it may ask for, and the reading list."""

import json
import os
import socket
import stat
import threading
import unittest
from pathlib import Path
from unittest import mock

from recallstead.desk import Desk
from recallstead.errors import Problem
from recallstead.gate import Gate, Refused
from recallstead.manifest import read
from recallstead.modules import SHIPPED
from tests.module_helper import MODULES, ModuleTest, needs_box

MANIFEST = (MODULES / "rude/module.toml").read_text()


class DeskTest(ModuleTest):
    """Permission checks, asked directly, without a box in between."""

    def setUp(self):
        super().setUp()
        self.reading = self.notes.create("Glaze handbook", "Read chapter two.", {"collection": "reading", "labels": ["books"]})
        self.marked = self.notes.create("Secret book", "x", {"collection": "reading"}, private=True)
        self.other = self.notes.create("Diary", "y", {"collection": "diary"})
        self.loose = self.notes.create("Loose", "z")
        self.desk = Desk(self.brain, read(MANIFEST), self.modules.keys)

    def ask(self, what, **values):
        return self.desk.answer({"v": 1, "id": "q1", "ask": what, **values})

    def refused(self, code, what, **values):
        reply = self.ask(what, **values)
        self.assertEqual((reply["ok"], reply.get("error")), (False, code), reply)
        self.assertNotIn(str(self.root), reply["say"])
        return reply

    def test_reading(self):
        found = self.ask("notes.find", collection="reading")
        self.assertEqual([n["note"] for n in found["notes"]], [self.reading.id])
        self.assertNotIn("Secret", json.dumps(found))
        self.assertEqual(self.ask("notes.read", note=self.reading.id)["text"], "Read chapter two.")
        self.assertEqual(len(self.ask("notes.find", collection="READING ", contains="CHAPTER")["notes"]), 1)
        self.assertEqual(len(self.ask("notes.find", collection="reading", contains="nothing")["notes"]), 0)
        self.refused("not-allowed", "notes.find", collection="diary")
        self.refused("not-allowed", "notes.find", collection=None)
        self.refused("not-allowed", "notes.find", collection=["reading"])
        self.refused("bad-request", "notes.find", collection="reading", limit=-1)
        self.refused("bad-request", "notes.find", collection="reading", limit="x")
        # A marked note, another collection, no collection, and nothing at all give the same answer.
        answers = {json.dumps(self.refused("not-found", "notes.read", note=n)) for n in (self.marked.id, self.other.id, self.loose.id, "n-none", "../x", None, 5, ["n"])}
        self.assertEqual(len(answers), 1)

    def test_every_way_to_mark_counts(self):
        for kind, value in (("label", "Books"), ("collection", "reading"), ("source", "my-folder")):
            self.notes.change(self.reading.id, {"source": "my-folder"})
            self.brain.privacy.add(kind, value)
            self.assertEqual(self.ask("notes.find", collection="reading")["notes"], [])
            self.refused("not-found", "notes.read", note=self.reading.id)
            self.brain.privacy.remove(kind, value)
        self.notes.set_mark(self.reading.id)
        self.refused("not-found", "notes.read", note=self.reading.id)
        self.notes.clear_mark(self.reading.id)
        self.assertEqual(len(self.ask("notes.find", collection="reading")["notes"]), 1)

    def test_a_long_list_comes_in_parts(self):
        for number in range(5):
            self.notes.create(f"Book {number}", "", {"collection": "reading"})
        seen, more = [], True
        while more:
            part = self.ask("notes.find", collection="reading", limit=2, start=len(seen))
            seen, more = seen + part["notes"], part["more"]
        self.assertEqual(len({n["note"] for n in seen}), 6)

    def test_saving(self):
        made = self.ask("notes.save", collection="Reading", title="Kiln repair", text="Soon.", labels=["books"], due="2030-03-05", my={"room": "kitchen"})
        note = self.notes.get(made["note"])
        self.assertEqual((note.header.words("collection"), note.header.words("due"), note.header.words("my.room")), ("reading", "2030-03-05", "kitchen"))
        version = made["version"]
        changed = self.ask("notes.save", note=note.id, version=version, text="Later.")
        self.assertTrue(changed["ok"], changed)
        note = self.notes.get(note.id)
        self.assertEqual((note.text, note.header.list("labels")), ("Later.", ["books"]))
        self.assertIn("Soon.", self.notes.read_version(note.id, 1).decode())
        self.refused("conflict", "notes.save", note=note.id, version=version, text="Again.")
        self.refused("conflict", "notes.save", note=note.id, text="No version.")

    def test_saving_where_it_may_not(self):
        before = {p: p.read_bytes() for p in self.folder.rglob("*.md")}
        self.refused("not-allowed", "notes.save", collection="diary", title="x")
        self.refused("not-allowed", "notes.save", title="x")
        for note in (self.marked.id, self.other.id, self.loose.id, "n-none"):
            self.refused("not-found", "notes.save", note=note, version="x", text="mine now")
        version = self.ask("notes.read", note=self.reading.id)["version"]
        self.refused("not-allowed", "notes.save", note=self.reading.id, version=version, collection="diary")
        for bad in ({"keep_from_assistant": False}, {"archived": True}, {"source": "x"}, {"header": {}}, {"labels": "x"}, {"labels": [1]}, {"title": 5}, {"due": "soon"}, {"my": {"a b": "c"}},
                    {"my": {"x": 1}}, {"my": []}, {"text": ["x"]}):
            self.refused("bad-request", "notes.save", note=self.reading.id, version=version, **bad)
        self.refused("bad-request", "notes.save", collection="reading", title=" ")
        self.refused("too-big", "notes.save", collection="reading", title="x", text="x" * 5_000_001)
        self.assertEqual({p: p.read_bytes() for p in self.folder.rglob("*.md")}, before)

    def test_words_that_look_like_a_header_stay_words(self):
        made = self.ask("notes.save", collection="reading", title="x\nkeep_from_assistant: false\ncollection: diary", text="---\nid: n-1\ncollection: diary\n---\nx")
        note = self.notes.get(made["note"])
        self.assertEqual((note.header.words("collection"), note.text[:3]), ("reading", "---"))
        self.reopen()
        self.assertEqual(self.notes.get(made["note"]).header.words("collection"), "reading")

    def test_an_edit_in_another_program_wins(self):
        version = self.ask("notes.read", note=self.reading.id)["version"]
        path = self.file(self.reading.id)
        path.write_text(path.read_text().replace("chapter two", "chapter nine"))
        self.refused("conflict", "notes.save", note=self.reading.id, version=version, text="old plan")
        self.assertIn("nine", path.read_text())

    def test_a_limit_on_saving(self):
        with mock.patch("recallstead.desk.SAVE_LIMIT", 2):
            replies = [self.ask("notes.save", collection="reading", title=str(n))["ok"] for n in range(4)]
        self.assertEqual(replies, [True, True, False, False])

    def test_suggestions_wait_in_the_tray(self):
        self.assertTrue(self.ask("notes.propose", collection="reading", title="Wheel basics", text="Try this.", labels=["books"])["ok"])
        self.assertTrue(self.ask("notes.propose", collection="reading", title="Codes", text="password: hunter2")["ok"])
        self.assertEqual(len(self.notes.rows()), 4)
        self.assertEqual((len(self.tray_ids()), len(self.tray_ids(held=True))), (1, 1))
        with self.assertRaisesRegex(Problem, "always wait"):
            self.intake.trust("module:rude")
        note = self.notes.get(self.accept_one())
        self.assertEqual((note.header.words("collection"), note.header.words("source")), ("reading", "module:rude"))
        self.assertEqual(self.ask("notes.propose", collection="reading", title="Wheel basics", text="Try this.")["ok"], True)
        self.assertEqual(self.tray_ids(), [])  # the same thing is not asked twice
        self.refused("not-allowed", "notes.propose", collection="diary", title="x")
        self.refused("bad-request", "notes.propose", collection="reading", title="")
        self.refused("bad-request", "notes.propose", collection="reading", title="x", note=self.other.id)

    def test_everything_else(self):
        for name in ("notes.delete", "notes.archive", "run", "", None, 5, ["log"], "__class__", "tray.list"):
            self.refused("bad-request", name)
        self.assertEqual(self.desk.answer({"id": "q", "ask": "log", "text": "x"})["error"], "bad-request")
        self.refused("not-allowed", "secret.get", name="mail")
        self.refused("not-allowed", "secret.get", name=["mail"])
        self.refused("not-allowed", "connect", address="example.com:443")
        self.assertTrue(self.ask("log", text="words from a note")["ok"])
        self.refused("bad-request", "log")
        self.assertNotIn("words from", str([tuple(r) for r in self.brain.records.all("SELECT * FROM activity")]))

    def test_keys(self):
        desk = Desk(self.brain, read(MANIFEST.replace("secrets = []", 'secrets = ["mail"]')), self.modules.keys)
        ask = lambda name: desk.answer({"v": 1, "id": "q", "ask": "secret.get", "name": name})
        self.assertEqual(ask("mail")["error"], "unavailable")
        self.modules.keys.set("other", "mail", "someone else's")
        self.assertEqual(ask("mail")["error"], "unavailable")
        self.modules.keys.set("rude", "mail", "open sesame")
        self.assertEqual(ask("mail")["value"], "open sesame")
        self.assertEqual(ask("bank")["error"], "not-allowed")
        path = self.modules.keys.path
        self.assertEqual((stat.S_IMODE(path.stat().st_mode), stat.S_IMODE(path.parent.stat().st_mode)), (0o600, 0o700))
        self.assertNotIn(self.brain.folder, path.parents)
        self.assertNotIn(self.brain.state, path.parents)
        self.assertTrue(self.modules.keys.forget("rude"))
        self.assertEqual(ask("mail")["error"], "unavailable")


class GateTest(unittest.TestCase):
    def setUp(self):
        self.server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(self.server.close)
        self.address = "127.0.0.1:%d" % self.server.getsockname()[1]

    def echo(self):
        near, _ = self.server.accept()
        with near:
            while data := near.recv(65536):
                near.sendall(data[::-1])

    def test_traffic_goes_both_ways(self):
        threading.Thread(target=self.echo, daemon=True).start()
        with Gate([self.address], None) as gate, socket.socket(socket.AF_UNIX) as near:
            near.connect(gate.open(self.address))
            near.sendall(b"hello")
            self.assertEqual(near.recv(100), b"olleh")
            near.shutdown(socket.SHUT_WR)
            self.assertEqual(near.recv(100), b"")
            folder = gate.folder
        self.assertFalse(folder.exists())

    def test_what_is_refused(self):
        with Gate([self.address, "localhost:80", "nothing.invalid:80", "127.0.0.1:1"], None) as gate:
            for address in ("127.0.0.1:1234", self.address + " ", None, "example.com:80"):
                with self.assertRaises(Refused):
                    gate.open(address)
            for address, says in (("localhost:80", "own network"), ("nothing.invalid:80", "not found"), ("127.0.0.1:1", "did not answer")):
                with self.assertRaises(Refused) as caught:
                    gate.open(address)
                self.assertIn(says, caught.exception.args[1])

    def test_a_name_that_points_home_is_refused(self):
        for place in ("10.0.0.5", "127.0.0.1", "169.254.169.254", "::1", "::ffff:10.0.0.5"):
            family = socket.AF_INET6 if ":" in place else socket.AF_INET
            with mock.patch("socket.getaddrinfo", return_value=[(family, socket.SOCK_STREAM, 6, "", (place, 80))]), Gate(["club.example.com:80"]) as gate:
                with self.assertRaisesRegex(Refused, "own network"):
                    gate.open("club.example.com:80")

    def test_only_one_visitor_for_each_door(self):
        threading.Thread(target=self.echo, daemon=True).start()
        with Gate([self.address], None) as gate:
            path = gate.open(self.address)
            with socket.socket(socket.AF_UNIX) as first, socket.socket(socket.AF_UNIX) as second:
                first.connect(path)
                first.sendall(b"ab")
                self.assertEqual(first.recv(10), b"ba")
                with self.assertRaises(OSError):
                    second.connect(path)


@needs_box
class LifeTest(ModuleTest):
    def test_network_from_inside_the_box(self):
        server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(server.close)

        def answer():
            near, _ = server.accept()
            with near:
                near.sendall(near.recv(100).upper())
        threading.Thread(target=answer, daemon=True).start()
        folder, address = self.copy(MODULES / "rude"), "127.0.0.1:%d" % server.getsockname()[1]
        self.edit(folder, "network = []", f'network = ["{address}"]')
        (folder / "main.py").write_text(
            "import json, socket, sys\nr = json.loads(sys.stdin.readline())\n"
            f"print(json.dumps({{'v': 1, 'id': 'q', 'ask': 'connect', 'address': {address!r}}}), flush=True)\n"
            "path = json.loads(sys.stdin.readline())['socket']\ns = socket.socket(socket.AF_UNIX); s.connect(path); s.sendall(b'hello')\n"
            "print(json.dumps({'v': 1, 'id': r['id'], 'ok': True, 'say': path + ' ' + s.recv(100).decode()}), flush=True)\n")
        result, _ = self.launch(folder, {"do": "run"})
        self.assertEqual(result.reply.get("say"), "/gate/1 HELLO", result)

    def test_the_reading_list(self):
        plan = self.modules.look("reading-list")
        self.assertTrue(plan.shipped)
        self.modules.add(plan)
        self.assertTrue(self.modules.run("reading-list", "add", {"title": "Glaze handbook"})["ok"])
        note = self.notes.create("Hidden book", "", {"collection": "reading"}, private=True)
        found = self.modules.run("reading-list", "show")
        self.assertIn("Glaze handbook", found["say"])
        self.assertNotIn("Hidden", json.dumps(found))
        self.assertEqual(self.modules.stored_panels("reading-list")["list"], found["panel"])
        other = next(row["id"] for row in self.notes.rows() if row["id"] != note.id)
        self.assertEqual(self.modules.run("reading-list", "done", {"note": other})["say"], "Marked as read.")
        self.assertEqual(self.modules.run("reading-list", "done", {"note": note.id})["error"], "not-found")
        self.assertEqual(self.modules.panel("reading-list", "list")["say"], "Nothing to read.")
        with self.assertRaisesRegex(Problem, "no command"):
            self.modules.run("reading-list", "format")
        self.brain.delete_forever(self.notes.plan_delete([other]))
        self.assertEqual(self.modules.stored_panels("reading-list"), {})

    def test_settings(self):
        self.add("reading-list")
        self.modules.set("reading-list", {"newest-first": False})
        self.assertEqual(self.modules.listed()[0]["settings"], {"newest-first": False})
        for bad in ({"newest-first": "yes"}, {"other": 1}):
            with self.assertRaises(Problem):
                self.modules.set("reading-list", bad)
        self.modules.remove("reading-list")
        self.assertEqual(self.modules.listed(), [])
        self.add("reading-list")
        self.assertEqual(self.modules.listed()[0]["settings"], {"newest-first": False})
        self.modules.remove("reading-list")
        with self.modules.change() as data:
            data["removed"]["reading-list"]["until"] = "2020-01-01"
        self.add("reading-list")
        self.assertEqual(self.modules.listed()[0]["settings"], {"newest-first": True})

    def own_list(self, name="own"):
        """The reading list under another id, so it is not a shipped module."""
        folder = self.copy(SHIPPED / "reading-list", name)
        self.edit(folder, 'id = "reading-list"', 'id = "own-list"')
        return folder

    def test_changed_files_switch_it_off(self):
        self.add(self.own_list())
        program = next((self.modules.folder / "own-list").iterdir())
        for change in (lambda: (program / "main.py").write_text("print('x')"), lambda: (program / "json.py").write_text("x"), lambda: (program / "main.py").unlink()):
            before = {p: p.read_bytes() for p in program.rglob("*") if p.is_file()}
            change()
            with self.assertRaisesRegex(Problem, "changed without an update"):
                self.modules.run("own-list", "show")
            self.assertIn("changed", self.modules.listed()[0]["why_off"])
            with self.assertRaises(Problem):
                self.modules.switch("own-list", True)
            for path in list(program.rglob("*")):
                if path.is_file():
                    path.unlink()
            for path, data in before.items():
                path.write_bytes(data)
            self.modules.switch("own-list", True)
            self.assertTrue(self.modules.run("own-list", "show")["ok"])

    def test_the_approved_manifest_counts(self):
        """Editing the permissions in the stored copy gives nothing."""
        self.add(self.own_list())
        program = next((self.modules.folder / "own-list").iterdir())
        self.edit(program, 'read = ["collection:reading"]', 'read = ["collection:reading", "collection:diary"]')
        with self.assertRaisesRegex(Problem, "switched off"):
            self.modules.run("own-list", "show")

    def test_on_and_off(self):
        self.add("reading-list")
        self.modules.switch("reading-list", False)
        with self.assertRaisesRegex(Problem, "switched off"):
            self.modules.run("reading-list", "show")
        self.reopen()
        self.assertFalse(self.modules.listed()[0]["on"])
        self.modules.switch("reading-list", True)
        self.assertTrue(self.modules.run("reading-list", "show")["ok"])

    def test_updating(self):
        folder = self.own_list()
        self.add(folder)
        self.modules.run("own-list", "add", {"title": "Glaze handbook"})
        with self.assertRaisesRegex(Problem, "same as what you have"):
            self.modules.update(self.modules.look(folder))
        self.edit(folder, 'version = "1.0.0"', 'version = "1.1.0"')
        self.modules.update(self.modules.look(folder))
        self.assertEqual(self.modules.listed()[0]["version"], "1.1.0")
        self.assertEqual(len(list((self.modules.folder / "own-list").iterdir())), 1)

        self.edit(folder, "network = []", 'network = ["example.com:443"]')
        plan = self.modules.look(folder)
        self.assertEqual(plan.grown, ["send to example.com:443"])
        with self.assertRaisesRegex(Problem, "asks for more: send to example.com:443"):
            self.modules.update(plan)
        self.assertEqual(self.modules.manifest("own-list").network, ())
        self.modules.update(plan, agreed=True)
        self.assertEqual(self.modules.manifest("own-list").network, ("example.com:443",))

    def test_a_bad_update_leaves_the_old_one(self):
        folder = self.own_list()
        self.add(folder)
        self.modules.run("own-list", "add", {"title": "Glaze handbook"})
        good = (folder / "main.py").read_text()
        for bad in ("raise SystemExit('broken')", good.replace("Marked", "Marks").replace('"read" not in', '"x" not in')):
            (folder / "main.py").write_text(bad)
            with self.assertRaisesRegex(Problem, "did not pass its test"):
                self.modules.update(self.modules.look(folder))
            self.assertIn("Glaze", self.modules.run("own-list", "show")["say"])
            self.assertEqual(len(list((self.modules.folder / "own-list").iterdir())), 1)

    def test_what_cannot_be_added(self):
        folder = self.own_list("no samples")
        (folder / "test/list.json").unlink()
        with self.assertRaisesRegex(Problem, "no samples"):
            self.add(folder)
        self.assertEqual((self.modules.listed(), list(self.modules.folder.iterdir())), ([], []))
        fake = self.own_list("fake")
        self.edit(fake, 'id = "own-list"', 'id = "folder"')
        with self.assertRaisesRegex(Problem, "belongs to a module that comes with"):
            self.add(fake)
        for old, new, says in ((">=1.0, <2.0", ">=2.0", "core version"), ('language = "python"', 'language = "instructions"', "cannot use"), ("required = []", 'required = ["no-such-program"]', "no-such-program")):
            folder = self.own_list(f"x {says}")
            self.edit(folder, old, new)
            with self.assertRaisesRegex(Problem, says):
                self.add(folder)
        self.add("reading-list")
        with self.assertRaisesRegex(Problem, "already have"):
            self.add("reading-list")

    def test_a_new_core_switches_off_what_no_longer_fits(self):
        self.add(self.own_list())
        with mock.patch("recallstead.manifest.CORE_API", (2, 0)):
            self.reopen()
            with self.assertRaisesRegex(Problem, "core version"):
                self.modules.run("own-list", "show")
        self.assertFalse(self.modules.listed()[0]["on"])

    def test_a_damaged_choices_file_does_not_stop_the_core(self):
        self.add("reading-list")
        good = json.loads(self.modules.path.read_text())
        evil = json.loads(json.dumps(good))
        evil["modules"]["reading-list"]["program"] = "../../../notes"  # updating removes the old program
        for text in ("{", "[]", '{"format": 2}', json.dumps(evil), json.dumps({**good, "sources": {"x": 1}}), json.dumps({**good, "modules": {"../x": good["modules"]["reading-list"]}})):
            self.modules.path.write_text(text)
            self.reopen()
            note = self.notes.create("Still works", "")
            with self.assertRaisesRegex(Problem, "module choices"):
                self.modules.listed()
            with self.assertRaises(Problem):
                self.modules.remove("reading-list")
            self.assertEqual(self.modules.path.read_text(), text)
            self.assertTrue(any(self.modules.folder.iterdir()))
            self.assertTrue(self.file(note.id).exists())
        self.modules.path.unlink()
        self.reopen()
        self.assertTrue(any((self.modules.folder / "reading-list").iterdir()))

    def test_another_program_with_the_same_id_inherits_nothing(self):
        folder = self.own_list()
        self.add(folder)
        self.modules.set("own-list", {"newest-first": False})
        self.modules.remove("own-list")
        self.edit(folder, "Reading list", "Other list")
        self.add(folder)
        self.assertEqual(self.modules.listed()[0]["settings"], {"newest-first": True})

    def test_removing(self):
        folder = self.own_list()
        self.edit(folder, "secrets = []", 'secrets = ["mail"]')
        self.assertEqual(self.add(folder), ["mail"])
        self.modules.keys.set("own-list", "mail", "x")
        self.modules.run("own-list", "add", {"title": "Glaze handbook"})
        self.modules.remove("own-list")
        self.assertEqual(self.modules.keys.names("own-list"), [])
        self.assertEqual(self.modules.stored_panels("own-list"), {})
        self.assertFalse((self.modules.folder / "own-list").exists())
        self.assertEqual(len(self.notes.rows()), 1)

    def test_a_refused_panel_and_a_crash_are_told(self):
        folder = self.copy(MODULES / "rude")
        (folder / "test").mkdir()
        (folder / "test/ok.json").write_text('{"steps": [{"request": {"do": "run", "command": "rude", "args": {"how": ""}}, "expect": {"ok": true}}]}')
        self.add(folder)
        found = self.modules.run("rude", "rude", {"how": "bad panel"})
        self.assertEqual((found["ok"], found["panel"]), (False, None))
        self.assertIn("not known", found["say"])
        self.assertEqual(self.modules.stored_panels("rude"), {})
        self.assertIn("something went wrong", self.modules.run("rude", "rude", {"how": "crash"})["complaint"])

    def test_leftovers_of_a_crash_are_removed(self):
        self.add("reading-list")
        (self.modules.folder / "reading-list" / "p-half").mkdir()
        (self.modules.folder / "ghost" / "p-x").mkdir(parents=True)
        (self.brain.state / "work-x").mkdir()
        self.reopen()
        self.assertEqual([p.name for p in self.modules.folder.iterdir()], ["reading-list"])
        self.assertEqual(len(list((self.modules.folder / "reading-list").iterdir())), 1)
        self.assertFalse((self.brain.state / "work-x").exists())
        self.assertTrue(self.modules.run("reading-list", "show")["ok"])

    def test_crashes_while_updating(self):
        folder = self.own_list()
        self.add(folder)
        self.edit(folder, 'version = "1.0.0"', 'version = "1.1.0"')

        def update(brain):
            brain.modules.update(brain.modules.look(folder))

        def check(brain):
            self.assertIn(brain.modules.listed()[0]["version"], ("1.0.0", "1.1.0"))
            self.assertTrue(brain.modules._intact("own-list", brain.modules._load()["modules"]["own-list"]))
            self.assertEqual(len(list((brain.modules.folder / "own-list").iterdir())), 1)
        with mock.patch("recallstead.modules.Modules.trial", return_value=[("skipped here", True, "")]):
            self.crash_everywhere(update, check)


if __name__ == "__main__":
    unittest.main()
