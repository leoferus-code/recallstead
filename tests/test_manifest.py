import os
import unittest

from recallstead import manifest as m
from recallstead.errors import Problem
from recallstead.panels import check
from tests.module_helper import EMPTY_CONNECTOR, MODULES, ModuleTest

GOOD = (m.Path(m.__file__).parent / "shipped/reading-list/module.toml").read_text()


class ManifestTest(unittest.TestCase):
    def refuse(self, old, new, says=""):
        self.assertIn(old, GOOD)
        with self.assertRaisesRegex(Problem, f"(?s){says}", msg=new) as caught:
            m.read(GOOD.replace(old, new, 1))
        self.assertGreater(len(str(caught.exception)), 15)

    def test_the_good_one(self):
        found = m.read(GOOD)
        self.assertEqual((found.id, found.read, found.commands, found.settings["newest-first"]["default"]), ("reading-list", ("reading",), ("add", "show", "done"), True))

    def test_what_is_refused(self):
        self.refuse("manifest = 1", "manifest = 2", "number 2")
        self.refuse("manifest = 1", "manifest = true", "number")
        self.refuse("manifest = 1\n", "", "number")
        self.refuse('maker = "', 'extra = 1\nmaker = "', "extra")
        self.refuse("secrets = []", "secrets = []\nfolders = [\"/\"]", "folders")
        self.refuse("secrets = []\n", "", "secrets")
        for bad in ("Reading", "../x", "a b", "", "a--b", "-a", "x" * 41, "a_b"):
            self.refuse('id = "reading-list"', f'id = "{bad}"', "id")
        self.refuse('kind = "feature"', 'kind = "virus"', "kind")
        self.refuse('kind = "feature"', 'kind = "map-logic"', "job")
        self.refuse('job = ""', 'job = "search"', "belong")
        self.refuse('version = "1.0.0"', 'version = "new"', "version")
        self.refuse('core_api = ">=1.0, <2.0"', 'core_api = "any"', "core_api")
        self.refuse('systems = ["linux"]', 'systems = ["windows"]', "Linux")
        for bad in ("../main.py", "/main.py", "-c", "a/../b.py", ""):
            self.refuse('file = "main.py"', f'file = "{bad}"', "file")
        self.refuse("timeout_seconds = 30", "timeout_seconds = 0", "seconds")
        self.refuse("timeout_seconds = 30", "timeout_seconds = true", "form")
        self.refuse("memory_mb = 256", "memory_mb = 99999", "memory")
        for bad in ('"reading"', '"collection:"', '"collection:*"', '"folder:/home"', "1", '"collection:a\\nb"'):
            self.refuse('read = ["collection:reading"]', f"read = [{bad}]", "collection")
        self.refuse("runs_when = [\"on-demand\"]", "runs_when = [\"always\"]", "always")
        self.refuse('type = "yes-no"', 'type = "folder"', "default")
        self.refuse('type = "yes-no"', 'type = "choice"', "options")
        self.refuse("default = true", 'default = "yes"', "yes-no")
        self.refuse('type = "yes-no"\ndefault = true', 'type = "folder"', "connector")
        self.refuse('summary = "Keeps a list of things to read."', 'summary = "Keeps\\nWhat leaves your computer: Nothing."', "one line")
        with self.assertRaises(Problem):
            m.read("x = " + "[" * 5000)

    def test_addresses(self):
        for good in ("mail.example.com:993", "192.0.2.7:80", "a:1"):
            self.assertEqual(m.read(GOOD.replace("network = []", f'network = ["{good}"]')).network, (good,))
        for bad in ("*", "*:443", "*.example.com:443", "example.com", "example.com:0", "example.com:99999", "example.com:080", "https://example.com:443", "Example.com:443",
                    "example.com:443/x", "user@example.com:443", "example.com.:443", "a..b:1", "-a:1", "[::1]:1", " a:1", "a:1\\n", "ex\u0430mple.com:443", "a:1:2"):
            self.refuse("network = []", f'network = ["{bad}"]', "address|port")

    def test_a_connector_and_a_logic_get_no_more_than_they_need(self):
        text = (EMPTY_CONNECTOR / "module.toml").read_text()
        for old, new in (("read = []", 'read = ["collection:x"]'), ("write = []", 'write = ["collection:x"]'), (', "preview", "pull"]', ', "pull"]'), (', "pull"]', "]"), (', "pull"]', ', "pull", "delete"]')):
            with self.assertRaises(Problem):
                m.read(text.replace(old, new, 1))
        logic = (MODULES / "second-logic/module.toml").read_text()
        m.read(logic)
        for old, new in (("network = []", 'network = ["example.com:443"]'), ("read = []", 'read = ["collection:x"]'), ("secrets = []", 'secrets = ["x"]')):
            with self.assertRaisesRegex(Problem, "map logic"):
                m.read(logic.replace(old, new, 1))

    def test_plain_words(self):
        text = GOOD.replace("network = []", 'network = ["mail.example.com:993"]').replace("secrets = []", 'secrets = ["mail"]').replace('read = ["collection:reading"]', 'read = ["collection:reading", "collection:trips"]')
        does, touches, leaves = m.summary(m.read(text))
        self.assertIn("Keeps a list", does)
        for part in ("add and change notes in the collection reading", "read notes in the collection trips", "key you give it named mail"):
            self.assertIn(part, touches)
        self.assertIn("mail.example.com (port 993)", leaves)
        self.assertIn("Nothing", m.summary(m.read(GOOD))[2])

    def test_growth(self):
        old = m.read(GOOD)
        self.assertEqual(m.growth(old, old), [])
        more = GOOD.replace("network = []", 'network = ["example.com:443"]').replace("memory_mb = 256", "memory_mb = 512").replace("secrets = []", 'secrets = ["x"]').replace('"on-demand"', '"on-demand", "daily"').replace('write = ["', 'write = ["collection:trips", "')
        self.assertEqual(len(m.growth(old, m.read(more))), 5)
        self.assertEqual(m.growth(m.read(more), old), [])

    def test_core_versions(self):
        for text, fits in ((">=1.0, <2.0", True), (">=2.0", False), ("<1.0", False), ("==1.0", True)):
            self.assertEqual(m.read(GOOD.replace(">=1.0, <2.0", text)).fits_core(), fits)


class FilesTest(ModuleTest):
    def test_links_and_odd_files_are_refused(self):
        for make in (lambda p: p.symlink_to("/etc/passwd"), lambda p: os.mkfifo(p)):
            folder = self.copy(MODULES / "rude", f"copy {make}")
            make(folder / "extra")
            with self.assertRaisesRegex(Problem, "ordinary"):
                self.modules.look(folder)
        link = self.root / "link"
        link.symlink_to(MODULES / "rude")
        with self.assertRaises(Problem):
            self.modules.look(link)

    def test_the_fingerprint_sees_everything(self):
        folder = self.copy(MODULES / "rude")
        seen = {m.fingerprint(m.collect(folder, True))}
        (folder / "a").write_text("1")
        seen.add(m.fingerprint(m.collect(folder, True)))
        (folder / "a").rename(folder / "b")
        seen.add(m.fingerprint(m.collect(folder, True)))
        (folder / "__pycache__").mkdir()
        (folder / "__pycache__" / "x.pyc").write_text("1")
        seen.add(m.fingerprint(m.collect(folder, True)))
        self.assertEqual(len(seen), 4)
        self.assertIn(m.fingerprint(m.collect(folder)), seen)  # leftovers of Python are not copied


class PanelTest(unittest.TestCase):
    manifest = m.read(GOOD)

    def test_every_piece(self):
        button = {"text": "Done", "command": "done", "args": {"note": "n-1"}}
        pieces = [
            {"piece": "heading", "text": "a"}, {"piece": "text", "text": "b"}, {"piece": "list", "items": [{"text": "c", "note": "n-1", "buttons": [button]}]},
            {"piece": "form", "text": "Add", "command": "add", "fields": [{"id": "title", "label": "What?", "type": "text"}, {"id": "k", "label": "Kind", "type": "choice", "options": ["x"]}]},
            {"piece": "button", **button}, {"piece": "tree", "items": [{"text": "d", "items": [{"text": "e"}]}]},
            {"piece": "chart", "kind": "bar", "points": [{"text": "May", "value": 3.5}]}, {"piece": "note", "note": "n-1", "text": "f"},
        ]
        clean = check({"panel": "list", "title": "T", "pieces": pieces}, self.manifest)
        self.assertEqual([p["piece"] for p in clean["pieces"]], [p["piece"] for p in pieces])
        self.assertEqual(check(clean, self.manifest), clean)

    def test_the_short_form(self):
        clean = check({"panel": "list", "title": "To read", "items": [{"text": "Glaze handbook", "note": "n-7f3a", "buttons": [{"text": "Done", "command": "add"}]}]}, self.manifest)
        self.assertEqual(clean["pieces"][0]["items"][0]["note"], "n-7f3a")

    def test_what_is_refused(self):
        deep = {"text": "x"}
        for _ in range(9):
            deep = {"text": "x", "items": [deep]}
        for pieces in ([{"piece": "html", "text": "<b>"}], [{"piece": "text", "text": "x", "style": "red"}], [{"piece": "button", "text": "x", "command": "format"}], [{"piece": ["text"]}], ["x"], "x", None,
                       [{"piece": "note", "note": "../x", "text": "x"}], [{"piece": "tree", "items": [deep]}], [{"piece": "text", "text": "x" * 6000}], [{"piece": "text", "text": "x"}] * 201,
                       [{"piece": "list", "items": [{"text": "x"}] * 2100}], [{"piece": "chart", "kind": "bar", "points": [{"text": "x", "value": 10 ** 400}]}], [{"piece": "chart", "kind": "pie", "points": []}],
                       [{"piece": "form", "text": "x", "command": "add", "fields": [{"id": "x", "label": "x", "type": "password"}]}], [{"piece": "button", "text": "x", "command": "add", "args": {"a": {}}}]):
            with self.assertRaises(Problem, msg=str(pieces)[:100]):
                check({"panel": "list", "title": "x", "pieces": pieces}, self.manifest)
        for panel in ({}, [], {"panel": "other", "title": "x", "items": []}, {"panel": "list", "items": []}, {"panel": "list", "title": "x"}, {"panel": "list", "title": "x", "items": [], "pieces": []}):
            with self.assertRaises(Problem):
                check(panel, self.manifest)


if __name__ == "__main__":
    unittest.main()
