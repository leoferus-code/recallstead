"""The folder connector, the empty example, and the contract test."""

import importlib.util
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from recallstead import box
from recallstead.connectors import contract, pull_batch
from recallstead.errors import Problem
from recallstead.intake import fingerprint
from recallstead.manifest import collect, manifest_of
from recallstead.modules import SHIPPED
from tests.module_helper import EMPTY_CONNECTOR, ModuleTest, needs_box


def load(path):
    spec = importlib.util.spec_from_file_location("a_module", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


folder_module = load(SHIPPED / "folder" / "main.py")


class FolderTest(ModuleTest):
    """Through the box if it works here, and without it if not: this module is a shipped one."""

    def setUp(self):
        super().setUp()
        self.place = self.root / "my files"
        self.place.mkdir()
        self.write("kiln.md", "# Kiln test\n\nThe blue glaze cracked.")
        self.write("trips/plan.txt", "Take the train.")
        with mock.patch("recallstead.modules.Modules.trial", return_value=[]):  # the contract has its own test
            self.add("folder")

    def write(self, name, text):
        path = self.place / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
        return path

    def connect(self, **more):
        self.connectors.add("files", "folder", {"folder": str(self.place), **more})

    def pull(self):
        report, more = self.connectors.pull("files")
        self.assertFalse(more)
        return report

    def test_from_folder_to_notes(self):
        self.connect()
        items, problems = self.connectors.preview("files")
        self.assertEqual(([i["title"] for i in items], problems), (["Kiln test", "plan"], []))
        self.assertEqual((self.tray_ids(), self.intake.bookmark("files")), ([], None))
        before = {p: p.read_bytes() for p in self.place.rglob("*") if p.is_file()}
        self.assertEqual(self.pull()["waiting"], 2)
        done, left = self.intake.accept(self.tray_ids())
        self.assertEqual((len(done), left), (2, []))
        note = next(n for n in self.notes.active() if n.title == "Kiln test")
        self.assertEqual((note.header.words("source"), note.header.words("source_item"), note.header.words("created")), ("files", "kiln.md", None))
        self.assertIn("cracked", note.text)
        self.assertEqual({p: p.read_bytes() for p in self.place.rglob("*") if p.is_file()}, before)

        self.assertFalse(any(self.pull().values()))  # nothing new
        self.write("kiln.md", "# Kiln test\n\nThe red one did not.")
        self.assertEqual(self.pull()["waiting"], 1)
        self.accept_one()
        self.assertIn("red one", self.notes.get(note.id).text)

        os.rename(self.place / "kiln.md", self.place / "oven.md")
        report = self.pull()
        self.assertEqual((report["waiting"], report["gone"]), (1, 1))
        self.assertEqual(self.accept_one(moved=True), note.id)
        self.assertEqual(self.notes.get(note.id).header.words("source_item"), "oven.md")

        (self.place / "oven.md").unlink()
        self.assertEqual(self.pull()["gone"], 1)
        self.assertEqual(self.notes.get(note.id).state, "active")

    def test_an_old_date_does_not_hide_a_file(self):
        self.connect()
        self.pull()
        path = self.write("old.txt", "Copied in from an old disk.")
        os.utime(path, (1, 1))
        self.assertEqual(self.pull()["waiting"], 1)
        info = path.stat()
        path.write_text("Copied in from a new disk .")  # same size, and then the same date
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
        self.assertEqual(self.pull()["waiting"], 1)

    def test_what_cannot_be_read_is_listed(self):
        self.write("picture.jpg", b"\xff\xd8")
        self.write("bad.txt", b"\x80\x81")
        self.write("zero.txt", b"a\0b")
        self.write("fake.eml", "nothing like mail")
        with open(self.place / "huge.txt", "wb") as handle:
            handle.truncate(51_000_000)
        self.write("long.txt", "x" * 5_000_001)
        (self.place / "link.txt").symlink_to("/etc/passwd")
        os.mkfifo(self.place / "pipe.txt")
        self.write(".hidden/x.txt", "x")
        self.write("closed/x.txt", "x")
        os.chmod(self.place / "closed", 0)
        self.addCleanup(os.chmod, self.place / "closed", 0o700)
        (Path(os.fsdecode(os.fsencode(self.place) + b"/\xff.txt"))).write_text("x")
        self.connect()
        report = self.pull()
        listed = dict(report["problems"])
        for name in ("picture.jpg", "bad.txt", "zero.txt", "fake.eml", "huge.txt", "long.txt", "link.txt", "pipe.txt", "closed/", "?.txt"):
            self.assertGreater(len(listed.pop(name)), 10, name)
        self.assertEqual((listed, report["waiting"]), ({}, 2))
        again = self.pull()
        self.assertEqual((sorted(dict(again["problems"])), again["waiting"]), (["?.txt", "closed/"], 0))

    def test_a_closed_folder_does_not_look_deleted(self):
        self.connect()
        self.pull()
        os.chmod(self.place / "trips", 0)
        self.addCleanup(os.chmod, self.place / "trips", 0o700)
        self.assertEqual(self.pull()["gone"], 0)

    def test_an_empty_folder_is_probably_a_missing_disk(self):
        self.connect()
        self.pull()
        for path in [p for p in self.place.rglob("*") if p.is_file()]:
            path.unlink()
        with self.assertRaisesRegex(Problem, "disk"):
            self.connectors.pull("files")

    def test_email(self):
        self.write("a.eml", (
            "From: =?utf-8?q?Ad=C3=A9?= <ada@example.com>\r\nTo: club@example.com\r\nSubject: Open\r\n day\r\nDate: Sat, 02 Mar 2030 23:30:00 -0500\r\nMIME-Version: 1.0\r\n"
            "Content-Type: multipart/mixed; boundary=b\r\n\r\n--b\r\nContent-Type: text/html; charset=utf-8\r\n\r\n<style>x{}</style><p>The open day</p><p>is in March.</p>\r\n"
            "--b\r\nContent-Type: image/png\r\nContent-Disposition: attachment; filename=map.png\r\n\r\nxx\r\n--b--\r\n"))
        self.write("b.eml", "Subject: No date\nContent-Type: text/plain; charset=nonsense\n\nwords")
        self.connect()
        items = {i["source_id"]: i for i in self.connectors.preview("files")[0]}
        mail = items["a.eml"]
        self.assertEqual((mail["title"], mail["text"], mail["created"]), ("Open day", "The open day\nis in March.", "2030-03-02T23:30:00-05:00"))
        self.assertEqual((mail["extra"]["files_inside"], mail["attachments"][0]["name"]), (["map.png"], "a.eml"))
        self.assertIn("Adé", mail["extra"]["from"])
        self.assertEqual((items["b.eml"]["created"], items["b.eml"]["text"]), (None, "words"))
        self.pull()
        note = self.notes.get(self.intake.accept([r["id"] for r in self.intake.tray() if r["source_id"] == "a.eml"])[0] and self.brain.records.one("SELECT new_id FROM tray WHERE source_id = 'a.eml'")[0])
        kept = list((self.home / "brain/originals" / note.id).rglob("*.eml"))
        self.assertEqual([p.read_bytes() for p in kept], [(self.place / "a.eml").read_bytes()])

    def test_a_password_in_a_file_is_held(self):
        self.write("login.txt", "password: hunter2")
        self.connect()
        self.assertEqual(self.pull()["held"], 1)

    def test_many_files_come_in_batches(self):
        for number in range(230):
            self.write(f"many/{number}.txt", f"text {number}")
        self.connect()
        self.assertEqual(self.pull()["waiting"], 232)

    def test_a_stop_between_batches_goes_on_later(self):
        for number in range(150):
            self.write(f"many/{number}.txt", f"text {number}")
        self.connect()
        with mock.patch("recallstead.connectors.BATCHES", 1):
            report, more = self.connectors.pull("files")
        self.assertEqual((report["waiting"], more), (100, True))
        self.assertEqual(self.pull()["waiting"], 52)

    def test_folders_that_would_show_recallstead_itself(self):
        (self.root / "way in").symlink_to(self.home)
        for bad in (self.home, self.home / "brain", self.home.parent, "/", self.root / "way in", self.root / "nothing", self.place / "kiln.md"):
            with self.assertRaises(Problem, msg=str(bad)):
                self.connectors.add("files", "folder", {"folder": str(bad)})
        self.assertEqual(self.connectors.sources(), {})
        self.connect()
        os.rename(self.place, self.root / "moved")
        self.place.symlink_to(self.home)  # swapped after it was approved
        with self.assertRaisesRegex(Problem, "own files"):
            self.connectors.pull("files")

    def test_sources(self):
        with self.assertRaisesRegex(Problem, "which folder"):
            self.connectors.add("files", "folder", {})
        for bad in ("", " x", "module:x", "a\nb"):
            with self.assertRaises(Problem):
                self.connectors.add(bad, "folder", {"folder": str(self.place)})
        self.connect()
        with self.assertRaisesRegex(Problem, "already"):
            self.connect()
        self.pull()
        self.connectors.set("files", {"folder": str(self.place / "trips")})
        self.assertIsNone(self.intake.bookmark("files"))
        self.connectors.remove("files")
        for call in (self.connectors.pull, self.connectors.check, self.connectors.remove):
            with self.assertRaises(Problem):
                call("files")
        self.assertEqual(len(self.tray_ids()), 2)
        self.connect()
        self.assertEqual(self.modules.remove("folder"), ["files"])
        self.assertEqual(self.connectors.sources(), {})
        with mock.patch("recallstead.modules.Modules.trial", return_value=[]):
            self.add("folder")
        self.assertEqual(list(self.connectors.sources()), ["files"])


class PdfTest(unittest.TestCase):
    """With a stand-in for pdftotext, because the real one may not be here."""

    def setUp(self):
        import tempfile
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / "bin").mkdir()
        (self.root / "files").mkdir()
        (self.root / "files/a.pdf").write_bytes(b"%PDF-1.4 made up")
        before = os.getcwd()
        self.addCleanup(os.chdir, before)
        os.chdir(self.root)

    def tool(self, script):
        (self.root / "bin/pdftotext").write_text(f"#!/bin/sh\n{script}\n")
        os.chmod(self.root / "bin/pdftotext", 0o700)

    def pull(self, bookmark=None):
        with mock.patch.dict(os.environ, {"PATH": f"{self.root}/bin:/bin"} if (self.root / "bin/pdftotext").exists() else {"PATH": f"{self.root}/bin"}):
            return folder_module.pull({"source": "files", "bookmark": bookmark}, str(self.root / "files"))

    def test_with_and_without_the_tool(self):
        reply = self.pull()
        self.assertEqual((reply["items"], reply["problems"][0]["source_id"]), ([], "a.pdf"))
        self.assertIn("pdftotext", reply["problems"][0]["say"])
        self.assertEqual(self.pull(reply["next_bookmark"])["problems"], [])
        self.tool('printf "Glaze\\fhandbook" > "$5"')
        reply = self.pull(reply["next_bookmark"])  # it is here now, so the file comes after all
        self.assertEqual((reply["items"][0]["text"], reply["items"][0]["attachments"][0]["name"]), ("Glaze\nhandbook", "a.pdf"))
        self.assertEqual(reply["items"][0]["fingerprint"], fingerprint("Glaze\nhandbook", [("a.pdf", b"%PDF-1.4 made up")]))
        self.assertEqual(self.pull(reply["next_bookmark"])["items"], [])

    def test_trouble_with_the_tool(self):
        for script, says in (("exit 3", "locked or damaged"), ("true", "no words"), ('head -c 6000000 /dev/zero | tr "\\0" x > "$5"', "over 5 MB")):
            self.tool(script)
            reply = self.pull()
            self.assertIn(says, reply["problems"][0]["say"])
        self.tool(': > "$5"')
        self.assertIn("only pictures", self.pull()["items"][0]["extra"]["note"])


@needs_box
class ContractTest(ModuleTest):
    def failures(self, folder):
        results = self.modules.trial(manifest_of(collect(folder)), folder, True)
        return [name for name, ok, _ in results if not ok], results

    def test_good_connectors_pass(self):
        for folder in (SHIPPED / "folder", EMPTY_CONNECTOR):
            failed, results = self.failures(folder)
            self.assertEqual((failed, len(results)), ([], 6), results)
        self.assertEqual(self.tray_ids(), [])  # the real brain was not touched

    def test_each_mistake_is_found(self):
        mistakes = {
            "missing dates": ('"created": entry["date"],', '"created": entry["date"] or "2030-01-01",'),
            "a huge and a bad item": ('raise ValueError("It cannot be read.")', 'entry = {**entry, "words": ""}'),
            "repeats": ('"source_id": entry["id"]', '"source_id": __import__("secrets").token_hex(8)'),
            "preview": ('fetch(settings, 0)[:10]', "SAMPLES[:1] * 11"),
            "describe and check": ('"leaves": "Nothing."', '"leave": ""'),
        }
        for number, (name, (old, new)) in enumerate(mistakes.items()):
            folder = self.copy(EMPTY_CONNECTOR, f"m{number}")
            self.edit(folder, old, new, "main.py")
            failed, results = self.failures(folder)
            self.assertIn(name, failed, results)
        folder = self.copy(EMPTY_CONNECTOR, "stuck")
        self.edit(folder, 'str(batch[-1]["number"] if batch else after)', '"0"', "main.py")
        self.assertIn("repeats", self.failures(folder)[0])

    def test_a_connector_that_never_ends_is_stopped(self):
        folder = self.copy(EMPTY_CONNECTOR)
        self.edit(folder, '"more": len(waiting) > len(batch)', '"more": True', "main.py")
        self.edit(folder, 'str(batch[-1]["number"] if batch else after)', "str(after + 1)", "main.py")
        ready_manifest = manifest_of(collect(folder))
        with mock.patch("recallstead.modules.Modules.trial", return_value=[]):
            self.add(folder)
        self.connectors.add("odd", ready_manifest.id, {})
        with mock.patch("recallstead.connectors.BATCHES", 5):
            _, more = self.connectors.pull("odd")
        self.assertTrue(more)

    def test_bad_replies_store_nothing(self):
        for number, reply in enumerate(('"items": "x"', '"items": [], "problems": 5', '"items": [], "next_bookmark": 7', f'"items": [{", ".join(["{}"] * 101)}]')):
            folder = self.copy(EMPTY_CONNECTOR, f"b{number}")
            (folder / "main.py").write_text(f"import json, sys\nr = json.loads(sys.stdin.readline())\nprint(json.dumps({{'v': 1, 'id': r['id'], 'ok': True, {reply}}}))")
            manifest = manifest_of(collect(folder))
            from recallstead.modules import Ready
            with self.assertRaises(Problem):
                pull_batch(self.brain, Ready(manifest, folder, True, {}), "odd", {}, None)
            self.assertEqual((self.tray_ids(), self.intake.bookmark("odd")), ([], None))

    def test_files_that_are_not_its_own(self):
        """An item cannot name a file outside the work folder."""
        folder = self.copy(EMPTY_CONNECTOR)
        for number, trick in enumerate(("os.symlink('/etc/hostname', 'out/x')", "None")):
            text = f"""import json, os, sys
r = json.loads(sys.stdin.readline())
os.mkdir('out'); {trick}
item = lambda n, f: {{'format': 1, 'source': r['source'], 'source_id': str(n), 'title': 't', 'status': 'present', 'content_type': 'text/plain', 'text': str(n), 'attachments': [{{'name': 'x', 'file': f}}]}}
print(json.dumps({{'v': 1, 'id': r['id'], 'ok': True, 'items': [item(n, f) for n, f in enumerate(['out/x', '/etc/hostname', '../../brain/records/records.sqlite', 'out', '.', ''])]}}))"""
            (folder / "main.py").write_text(text)
            from recallstead.modules import Ready
            report = pull_batch(self.brain, Ready(manifest_of(collect(folder)), folder, True, {}), f"odd{number}", {}, None)[0]
            self.assertEqual((report["waiting"], len(report["problems"])), (0, 6))

    def test_submit(self):
        folder = self.copy(EMPTY_CONNECTOR)
        self.edit(folder, '"preview", "pull"]', '"preview", "submit"]')
        text = (folder / "main.py").read_text().replace('    else:\n        after', '    elif do == "submit":\n        words = str(request["data"])\n        reply = {"items": [{"format": 1, "source": request["source"], "source_id": words[:20], "title": words[:20], "status": "present", "content_type": "text/plain", "text": words}]}\n    else:\n        after')
        (folder / "main.py").write_text(text)
        (folder / "test/contract.json").write_text(json.dumps({"submit": "Buy clay", "expect": {"items": 1, "no_date": "", "too_big": "", "bad_item": ""}}))
        self.add(folder)
        self.connectors.add("phone", "my-connector", {})
        self.assertEqual(self.connectors.submit("phone", "Buy more clay")["waiting"], 1)
        with self.assertRaisesRegex(Problem, "does not offer pull"):
            self.connectors.pull("phone")


if __name__ == "__main__":
    unittest.main()
