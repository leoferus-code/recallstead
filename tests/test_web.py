"""The web console: its door, and every action the page can ask for. All names and dates are invented."""

import ast
import http.client
import io
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import recallstead
from recallstead import backup, backup_cli, mapfile, web, web_cli, web_open
from recallstead.brain import Brain, create
from recallstead.errors import Problem
from recallstead import web_core
from recallstead.web_core import ACTIONS, Job, for_page
from recallstead.web_map import to_toml
from recallstead.web_markdown import pieces
from tests.helper import FAST, SOURCE, item

PROGRAM = Path(recallstead.__file__).parent


class WebTest(unittest.TestCase):
    ready = True

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="recallstead-test-", dir=FAST))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.home = self.root / "home"
        if self.ready:
            create(self.home)
        self.console = web.Console(self.home)
        self.server = web.Server(self.console, 0)
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(self.stop)
        self.host = f"127.0.0.1:{self.server.port}"
        self.cookie = self.enter()

    def stop(self):
        self.console.finish()
        self.server.shutdown()
        self.server.server_close()

    def send(self, method, path, body=None, headers=None, host=None):
        """One plain request. Gives (status, headers, body)."""
        line = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=60)
        line.putrequest(method, path, skip_host=True)
        for name, value in [("Host", host or self.host), *(headers or {}).items()]:
            line.putheader(name, value)
        if body is not None and "Content-Length" not in (headers or {}):
            line.putheader("Content-Length", str(len(body)))
        line.endheaders(body)
        answer = line.getresponse()
        found = answer.status, dict(answer.getheaders()), answer.read()
        line.close()
        return found

    def enter(self):
        status, headers, _ = self.send("GET", self.server.new_link().split(self.host)[1])
        self.assertEqual(status, 200)
        self.set_cookie = headers["Set-Cookie"]
        return self.set_cookie.split(";")[0]

    def headers(self, **more):
        return {"Cookie": self.cookie, "Origin": f"http://{self.host}", "Content-Type": "application/json", **{name.replace("_", "-"): value for name, value in more.items()}}

    def post(self, name, args=None, **more):
        status, _, body = self.send("POST", f"/api/{name}", json.dumps(args or {}).encode(), self.headers(**more))
        return status, json.loads(body)

    def ask(self, name, /, **args):
        """An action that must work. Gives its data."""
        status, reply = self.post(name, args)
        self.assertEqual((status, reply["ok"]), (200, True), reply)
        self.reply = reply
        return reply["data"]

    def refuse(self, name, words, /, **args):
        status, reply = self.post(name, args)
        self.assertEqual((status, reply["ok"]), (409, False), reply)
        self.assertIn(words, reply["say"])
        self.assertNotRegex(reply["say"], r"recallstead [a-z]|--[a-z]")

    def job(self, name, /, **args):
        """Start a job and wait for its end."""
        self.ask(name, **args)
        for _ in range(1200):
            self.ask("job")
            if self.reply["job"]["state"] != "running":
                return self.reply["job"]
            time.sleep(0.05)
        self.fail("the job does not end")

    def brain(self):
        return Brain(self.home)

    def note(self, title="Kiln test", text="Blue.", **fields):
        with self.brain() as brain:
            return brain.notes.create(title, text, fields).id

    def take(self, *items, **more):
        with self.brain() as brain:
            return brain.intake.take(SOURCE, list(items), **more)

    def tray(self):
        return {each["title"]: each for each in self.ask("tray")["items"]}


class DoorTest(WebTest):
    def test_only_this_computer(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_start_link_works_once(self):
        link = self.server.new_link().split(self.host)[1]
        status, headers, body = self.send("GET", link)
        self.assertEqual(status, 200)
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertIn("SameSite=Strict", headers["Set-Cookie"])
        self.assertNotIn(link.rpartition("/")[2], headers["Set-Cookie"] + body.decode())
        status, headers, _ = self.send("GET", link)
        self.assertEqual(status, 403)
        self.assertNotIn("Set-Cookie", headers)
        self.assertEqual(self.send("GET", link, headers={"Cookie": self.cookie})[0], 200)  # the same browser may come back
        self.assertEqual(self.send("GET", "/start/")[0], 403)
        self.assertEqual(self.send("GET", "/start/" + "a" * 43)[0], 403)

    def test_nothing_without_the_cookie(self):
        for path in ("/", "/app.js", "/page.js", "/nothing"):
            self.assertEqual(self.send("GET", path)[0], 401, path)
        name = self.cookie.partition("=")[0]
        for cookie in ("", "other=1", f"{name}=", f"{name}=wrong", f"{name}=\u00e9", f"x{self.cookie}"):
            status, _, body = self.send("POST", "/api/home", b"{}", self.headers(Cookie=cookie.encode("utf-8")))
            self.assertEqual(status, 401, cookie)
            self.assertNotIn(b'"data"', body)
        self.assertEqual(self.post("home")[0], 200)

    def test_host(self):
        for host in ("evil.example", f"evil.example:{self.server.port}", "127.0.0.1", f"127.0.0.1:{self.server.port + 1}", f"127.0.0.1.evil.example:{self.server.port}", f"[::1]:{self.server.port}"):
            for method, path in (("GET", "/"), ("GET", self.server.new_link().split(self.host)[1]), ("POST", "/api/home")):
                self.assertEqual(self.send(method, path, b"{}" if method == "POST" else None, self.headers(Origin=f"http://{host}"), host=host)[0], 403, host)
        self.assertEqual(self.send("GET", "/", headers={"Cookie": self.cookie}, host=f"localhost:{self.server.port}")[0], 200)
        self.assertEqual(self.send("GET", "/", headers={"Cookie": self.cookie, "host": "evil.example"})[0], 403)  # two of them

    def test_origin(self):
        for origin in ("http://evil.example", "null", "", f"https://{self.host}", f"http://localhost:{self.server.port}", f"http://127.0.0.1:{self.server.port + 1}", f"http://{self.host}/"):
            self.assertEqual(self.post("note-new", {"title": "Planted"}, Origin=origin)[0], 403, origin)
        without = self.headers()
        del without["Origin"]
        self.assertEqual(self.send("POST", "/api/note-new", b'{"title": "Planted"}', without)[0], 403)
        self.assertEqual(self.post("note-new", {"title": "Planted"}, Sec_Fetch_Site="cross-site")[0], 403)
        self.assertEqual(self.ask("notes")["total"], 0)

    def test_a_visit_never_changes_or_tells_anything(self):
        for name in ACTIONS:
            for method in ("GET", "HEAD", "PUT", "DELETE", "OPTIONS", "PATCH"):
                status, headers, body = self.send(method, f"/api/{name}", headers={"Cookie": self.cookie})
                self.assertIn(status, (404, 501), name)
                self.assertNotIn("Access-Control-Allow-Origin", headers)
                self.assertNotIn(b'"data"', body)

    def test_kind_and_size(self):
        self.assertEqual(self.post("home", Content_Type="text/plain")[0], 415)
        self.assertEqual(self.post("home", Content_Type="application/x-www-form-urlencoded")[0], 415)
        self.assertEqual(self.post("home", Content_Length=str(web.BODY_LIMIT + 1))[0], 413)
        for length in ("-1", "x", "9" * 40, "\u0661"):
            self.assertIn(self.send("POST", "/api/home", b"{}", self.headers(Content_Length=length.encode("utf-8")))[0], (411, 413), length)
        self.assertEqual(self.send("POST", "/api/home", None, self.headers(Transfer_Encoding="chunked"))[0], 411)
        self.assertEqual(self.send("POST", "/api/home", None, self.headers())[0], 411)
        for body in (b"", b"[]", b"1", b"{", b"\xff", b'{"a": "\\ud800"}', b"[" * 100_000):
            self.assertEqual(self.send("POST", "/api/home", body, self.headers())[0], 400, body[:20])
        self.assertEqual(self.send("GET", "/" + "a" * 70_000)[0], 414)

    def test_headers_on_every_answer(self):
        answers = [self.send("GET", path, headers={"Cookie": self.cookie}) for path in (*web.FILES, "/nothing", "/start/x")]
        answers += [self.send("GET", "/"), self.send("PUT", "/"), self.send("POST", "/api/home", b"{}", self.headers()), self.send("POST", "/api/home", b"{}")]
        for status, headers, _ in answers:
            self.assertEqual(headers["Cache-Control"], "no-store", status)
            rules = dict(rule.strip().split(" ", 1) for rule in headers["Content-Security-Policy"].split(";"))
            self.assertEqual(rules["default-src"], "'none'")
            self.assertEqual((rules["script-src"], rules["style-src"], rules["connect-src"], rules["img-src"]), ("'self'",) * 4)
            self.assertEqual((rules["frame-ancestors"], rules["base-uri"], rules["form-action"]), ("'none'",) * 3)
            self.assertNotIn("unsafe", headers["Content-Security-Policy"])
            self.assertEqual((headers["X-Content-Type-Options"], headers["Referrer-Policy"]), ("nosniff", "no-referrer"))

    def test_paths_do_not_reach_the_disk(self):
        for path in ("/../web.py", "/..%2fweb.py", "/web.py", "//etc/passwd", "/page.html", "/./app.js", "/app.js?x", "/api/", f"http://{self.host}/app.js"):
            self.assertEqual(self.send("GET", path, headers={"Cookie": self.cookie})[0], 404, path)
        self.note()
        for name in ("note", "note-map", "note-archive", "note-back"):
            self.refuse(name, "There is no note", id="../../records/records")
        self.refuse("note-version", "There is no note", id="../n", number=1)
        self.refuse("delete-look", "There is no note", ids=["../../.."])
        self.refuse("part-look", "does not come with", name="../../tests/modules/rude")

    def test_page_holds_no_code_and_nothing_from_outside(self):
        for path in (PROGRAM / "web").iterdir():
            text = path.read_text()
            self.assertNotIn("\r", text, path.name)
            self.assertNotRegex(text.replace("http://www.w3.org/2000/svg", ""), r"https?://", path.name)
            if path.suffix == ".js":
                self.assertNotRegex(text, r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function|DOMParser|setHTML", path.name)
            elif path.suffix == ".css":
                self.assertNotRegex(text, r"url\(|@import")
        page = (PROGRAM / "web" / "page.html").read_text()
        self.assertNotRegex(page, r"<style|\sstyle=|\son[a-z]+=|<script(?![^>]*\ssrc=)")

    def test_wrong_kinds_are_refused(self):
        note = self.note()
        for args in ({}, {"id": 1}, {"id": None}, {"id": ["a"]}, {"id": True}):
            self.assertEqual(self.post("note", args)[0], 409, args)
        self.refuse("mark", "not understood", kind="note", value=note, on="yes")
        self.refuse("undo", "not understood", lines=[True])
        self.refuse("notes", "out of range", start=-1)

    def test_every_action_the_page_asks_for_exists(self):
        asked = set()
        for path in (PROGRAM / "web").glob("*.js"):
            asked |= set(re.findall(r'\b(?:ask|act|run|refresh|change)\("([a-z-]+)"', path.read_text()))
        self.assertEqual(asked - set(ACTIONS), {"none"} & asked)
        self.assertEqual(set(ACTIONS) - asked, set())


class WordsTest(unittest.TestCase):
    def test_no_message_names_a_command(self):
        """Every message in the engine that names a command must lose it, and still say something."""
        found = 0
        for path in PROGRAM.glob("*.py"):
            if "cli" in path.name or path.name.startswith("web"):
                continue
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.JoinedStr):
                    text = "".join(part.value if isinstance(part, ast.Constant) else "n-1a2b3c4d" for part in node.values)
                elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                    text = node.value
                else:
                    continue
                if re.search(r"recallstead [a-z-]+ |recallstead (list|check|activity)'| --[a-z]", text) and text[0].isupper() and " " in text and "\n    " not in text:
                    found += 1
                    said = for_page(text)
                    self.assertNotRegex(said, r"recallstead [a-z]| --[a-z]", text)
                    self.assertGreater(len(said), 10, text)
        self.assertGreater(found, 15)
        kept = "The folder /x/recallstead is not empty. Name another one."
        self.assertEqual(for_page(kept), kept)

    def test_markdown_is_only_known_pieces(self):
        text = "# Title\n\nPlain **bold *both*** and `code`\n\n- one\n  - inner\n- [x] two\n\n3. three\n\n> quote\n\n```\n<b>\n```\n\n---\n| a | b |\n|---|---|\n"
        self.assertEqual([piece["k"] for piece in pieces(text)], ["h", "p", "list", "list", "quote", "code", "line", "code"])
        self.assertEqual(pieces(text)[2]["c"][0][1]["k"], "list")
        self.assertEqual(pieces("a\\*b\\* 2 * 3 * 4 snake_case_name")[0]["c"], ["a*b* 2 * 3 * 4 snake_case_name"])
        self.assertEqual(pieces("[[n-7f3a|Glaze]]")[0]["c"], [{"k": "note", "to": "n-7f3a", "c": ["Glaze"]}])
        self.assertEqual(pieces("See https://example.com/a.")[0]["c"], ["See ", {"k": "link", "to": "https://example.com/a", "c": ["https://example.com/a"]}, "."])

    def test_markdown_cannot_run_or_load(self):
        for text in ("<script>alert(1)</script>", "<img src=x onerror=alert(1)>", "[a](javascript:alert(1))", "[a](JaVaScRiPt:x)", "[a](data:text/html,x)", "![a](https://evil.example/x.png)", "[a](file:///x)", "<https://evil.example>x"):
            for piece in pieces(text):
                for part in piece["c"]:
                    if isinstance(part, dict):
                        self.assertEqual(part["k"], "link", text)
                        self.assertRegex(part["to"], r"^https?://")
        self.assertEqual(pieces("![a](https://evil.example/x.png)")[0]["c"], ["[Picture: a]"])

    def test_markdown_ends_soon(self):
        started = time.monotonic()
        for text in ("*" * 19_000, "[" * 19_000, "![" * 9000, "`" * 19_001, "**a " * 4000, "_a" * 9000, "> " * 9000, "- " * 9000, "\n".join(" " * i + "- a" for i in range(500)), "# " * 9000, "[a](" * 4000, "x" * 400_000, "|\n" * 20_000, "```\n" * 20_000, "- a\n\n" * 9000):
            pieces(text)
        self.assertLess(time.monotonic() - started, 10)


class NoteTest(WebTest):
    def test_write_read_change(self):
        note = self.ask("note-new", title=" Kiln  test ", text="Blue **glaze**.")["id"]
        told = self.ask("note", id=note)
        self.assertEqual((told["title"], told["pieces"][0]["c"][1]["k"], told["versions"]), ("Kiln test", "b", []))
        self.ask("note-save", id=note, before=told["text"], text="Green glaze.", details={"title": "Kiln test two", "labels": ["pottery", " pottery ", ""], "due": "2030-03-05", "collection": "tests"})
        told = self.ask("note", id=note)
        self.assertEqual((told["title"], told["text"], told["labels"], told["due"], told["collection"]), ("Kiln test two", "Green glaze.", ["pottery"], "2030-03-05", "tests"))
        number = told["versions"][-1]["number"]
        self.assertIn("glaze", json.dumps(self.ask("note-version", id=note, number=number)["pieces"]))
        self.ask("note-use-version", id=note, number=number)
        self.assertEqual(self.ask("note", id=note)["text"], "Blue **glaze**.")
        self.refuse("note-save", "date is not complete", id=note, details={"due": "2030-02-31"})
        self.refuse("note-save", "title needs", id=note, details={"title": "  "})
        self.refuse("note-new", "nothing to save", title=" ", text="\n")

    def test_quick_note(self):
        self.assertEqual(self.ask("note-new", text="Order more tiles")["title"], "Order more tiles")
        long = self.ask("note-new", text="A very long line " * 20 + "\nsecond line")
        self.assertLess(len(long["title"]), 90)
        self.assertIn("second line", self.ask("note", id=long["id"])["text"])

    def test_windows_line_ends_stay(self):
        note = self.note(text="one\r\ntwo\r\n")
        self.ask("note-save", id=note, before="one\r\ntwo\r\n", text="one\ntwo\nthree\n")
        self.assertEqual(self.ask("note", id=note)["text"], "one\r\ntwo\r\nthree\r\n")

    def test_clash_keeps_both(self):
        note = self.note(text="Start.")
        with self.brain() as brain:
            path = brain.notes.folder / brain.notes.get(note).path
        path.write_text(path.read_text().replace("Start.", "Changed elsewhere."))
        second = self.ask("note-save", id=note, before="Start.", text="Mine.")["clash"]
        self.assertEqual(self.ask("home")["clashes"][0]["id"], second)
        told = self.ask("clash", id=second)
        self.assertEqual([told[side]["pieces"][0]["c"] for side in ("first", "second")], [["Changed elsewhere."], ["Mine."]])
        self.assertEqual(self.ask("note", id=note)["second"][0]["id"], second)
        self.refuse("settle", "Choose which", id=second, keep="none")
        self.assertEqual(self.ask("settle", id=second, keep="second")["first"], note)
        self.assertEqual(self.ask("note", id=note)["text"], "Mine.")
        self.refuse("clash", "settled already", id=second)

    def test_archive_and_undo(self):
        note = self.note()
        undo = self.ask("note-archive", id=note)["undo"]
        self.assertEqual((self.ask("notes")["total"], self.ask("notes", archived=True)["total"]), (0, 1))
        self.refuse("note-save", "Bring it back", id=note, before="Blue.", text="x")
        self.ask("undo", lines=undo)
        self.ask("note-archive", id=note)
        self.ask("note-back", id=note)
        self.assertEqual(self.ask("note", id=note)["state"], "active")

    def test_delete_needs_the_list_that_was_shown(self):
        note = self.note()
        look = self.ask("delete-look", ids=[note])
        self.assertIn("the note file", look["notes"][0]["lines"][0])
        self.ask("note-save", id=note, before="Blue.", text="Changed since.")
        self.refuse("delete-now", "Something changed", ids=[note], seal=look["seal"], count=1)
        self.assertEqual(self.ask("note", id=note)["text"], "Changed since.")
        look = self.ask("delete-look", ids=[note])
        self.assertEqual(self.ask("delete-now", ids=[note], seal=look["seal"], count=look["count"])["count"], 1)
        self.refuse("note", "There is no note", id=note)

    def test_marks_and_their_reasons(self):
        note = self.note(labels=["money"])
        self.ask("mark", kind="label", value="money", on=True)
        self.assertIn("label 'money' is marked", self.ask("note", id=note)["kept"])
        self.ask("mark", kind="note", value=note, on=True)
        self.assertEqual({mark["kind"] for mark in self.ask("marks")["marks"]}, {"note", "label"})
        self.assertEqual(self.ask("marks")["shared"], 0)
        self.assertEqual(len(self.ask("mark", kind="note", value=note, on=False)["kept"]), 1)
        self.assertTrue(self.ask("note-save", id=note, details={"labels": []})["now_shared"])
        self.ask("mark", kind="label", value="money", on=False)
        self.refuse("mark", "Say what to mark", kind="file", value="x", on=True)

    def test_search_and_titles(self):
        note = self.note(text="Glaze cracked.\n\nThe top shelf was too hot.")
        hit = self.ask("search", words="shelf")["hits"][0]
        self.assertEqual((hit["id"], hit["passage"]), (note, "The top shelf was too hot."))
        self.assertEqual(self.ask("search", words="nothing here")["hits"], [])
        self.assertEqual([self.ask("titles", words=words)["notes"][0]["id"] for words in ("shelf", "")], [note, note])

    def test_home_lists_files_that_need_a_look(self):
        (self.home / "brain/notes/picture.png").write_text("x")
        told = self.ask("home")
        self.assertEqual(told["problems"][0]["path"], "picture.png")
        self.assertFalse(told["backup"]["set_up"])

    def test_notices_come_with_the_answer_once(self):
        note = self.note()
        with self.brain() as brain:
            path = brain.notes.folder / brain.notes.get(note).path
        path.unlink()
        self.ask("home")
        self.assertIn("is gone", self.reply["notices"][0])
        self.ask("home")
        self.assertEqual(self.reply["notices"], [])


class ReviewTest(WebTest):
    def test_one_by_one_with_undo(self):
        self.take(item("a", title="One", text="1"), item("b", title="Two", text="2"), item("c", title="Three", text="3"))
        tray = self.tray()
        self.assertEqual(self.reply["waiting"], 3)
        kept = self.ask("decide", ids=[tray["One"]["id"]], do="keep")
        self.assertEqual(self.ask("note", id=kept["notes"][0])["title"], "One")
        left = self.ask("decide", ids=[tray["Two"]["id"]], do="leave")
        later = self.ask("decide", ids=[tray["Three"]["id"]], do="later")
        self.assertTrue(self.tray()["Three"]["later"])
        self.assertEqual(self.ask("left-out")["total"], 1)
        for done in (later, left, kept):
            self.ask("undo", lines=done["undo"])
        self.assertEqual(len(self.tray()), 3)
        self.assertEqual(self.ask("notes")["total"], 0)
        self.refuse("decide", "nothing to decide", ids=[], do="keep")

    def test_all_from_one_place(self):
        self.take(*(item(str(number), title=f"Item {number}", text=str(number)) for number in range(70)), item("s", title="Code", text="password: tile-4471-blue"))
        self.assertEqual((self.ask("tray")["total"], len(self.ask("tray", start=20)["items"]), self.ask("tray")["held"]), (70, 20, 1))
        job = self.job("decide-all", do="keep", source=SOURCE)
        self.assertEqual((job["state"], job["done"], job["total"]), ("done", 70, 70), job)
        self.assertEqual((self.ask("notes")["total"], len(self.ask("notes")["notes"])), (70, 50))
        self.assertEqual(self.job("undo", lines=job["undo"])["state"], "done")
        self.assertEqual(self.ask("tray")["total"], 70)
        self.assertEqual(self.ask("decide-all", do="leave")["count"], 70)
        self.assertEqual(self.ask("tray")["held"], 1)
        self.refuse("decide-all", "Nothing waits", do="keep")

    def test_held_apart_and_erased(self):
        self.take(item("s", title="Code", text="password: tile-4471-blue"))
        held = self.ask("held")["items"][0]
        self.assertIn("password", held["reason"])
        self.assertEqual(self.ask("erase", ids=[held["id"]])["count"], 1)
        self.assertEqual(self.ask("held")["items"], [])
        self.assertNotIn(b"4471", (self.home / "brain/records/records.sqlite").read_bytes())

    def test_update_beside_your_words(self):
        self.take(item("a", text="Old."))
        note = self.ask("decide", ids=[self.tray()["Kiln test results"]["id"]], do="keep")["notes"][0]
        self.take(item("a", text="New."))
        waiting = self.tray()["Kiln test results"]
        self.assertEqual((waiting["mine"]["text"], waiting["text"], waiting["ask"]), ("Old.", "New.", None))
        self.ask("note-save", id=note, before="Old.", text="Mine.")
        waiting = self.ask("item", id=waiting["id"])
        self.assertEqual((waiting["mine"]["text"], waiting["ask"]), ("Mine.", "both changed"))
        self.refuse("decide", "You edited", ids=[waiting["id"]], do="keep")
        self.ask("decide", ids=[waiting["id"]], do="keep", keep="mine")
        self.assertEqual(self.ask("note", id=note)["text"], "Mine.")
        self.take(item("b", text="New.", title="Moved here"))
        waiting = self.tray()["Moved here"]
        self.assertEqual(waiting["ask"], "moved")
        self.refuse("decide", "Was this moved?", ids=[waiting["id"]], do="keep")
        self.assertEqual(self.ask("decide", ids=[waiting["id"]], do="keep", moved=True)["notes"], [note])

    def test_activity(self):
        self.take(item("a"))
        self.ask("decide-all", do="leave")
        lines = self.ask("activity")["lines"]
        self.assertEqual((lines[0]["action"], lines[0]["state"], lines[0]["count"]), ("rejected", "open", 1))
        self.assertEqual(len(self.ask("activity", before=lines[0]["id"])["lines"]), len(lines) - 1)
        self.refuse("undo", "There is no line 999", lines=[999])


MAP = {"groups": [
    {"id": "g1", "name": "Pottery", "parent": None, "question": "Which test?", "all": [{"field": "label", "test": "is", "value": "pottery"}], "any": [], "none": [{"field": "label", "test": "is", "value": "finished"}]},
    {"id": "g2", "name": "Recent", "parent": "g1", "all": [{"field": "created", "test": "within_days", "value": "90"}], "any": [], "none": []}],
    "filters": [{"id": "f1", "name": "Mine", "all": [{"field": "my.room", "test": "one_of", "value": ["kitchen", "garden \"big\" \\ \x7f"]}], "any": [], "none": []}], "split_after": 7}


class MapTest(WebTest):
    def test_draft_becomes_the_same_map(self):
        text, _ = to_toml(MAP)
        first = mapfile.read(text)
        self.assertEqual(mapfile.read(to_toml(first)[0]), first)
        self.assertEqual(first["groups"][1]["all"][0]["value"], 90)
        self.assertEqual(first["filters"][0]["all"][0]["value"][1], "garden \"big\" \\ \x7f")
        extra = {"groups": [{"id": "g1", "name": "Near", "all": [{"field": "my.town", "test": "near.distance", "value": "5"}]}], "filters": []}
        self.assertEqual(mapfile.read(to_toml(extra)[0], ("near.distance",))["groups"][0]["all"][0]["test"], "near.distance")

    def test_try_apply_look_undo(self):
        one, two, other = self.note("One", labels=["pottery"]), self.note("Two", labels=["pottery"], created="2030-03-02"), self.note("Other", **{"my.room": "kitchen"})
        self.assertTrue(self.ask("map")["empty"])
        self.assertEqual(self.ask("note-map", id=one), {"groups": 0})
        self.assertEqual(self.ask("map-try", draft=MAP)["count"], 2)
        self.assertTrue(self.ask("map")["empty"])
        self.ask("map-apply", draft=MAP)
        top = self.ask("map")
        self.assertEqual([(group["name"], group["count"]) for group in top["inner"]], [("Pottery", 2)])
        self.assertEqual((top["nowhere"], [step["name"] for step in top["more"]]), (1, ["Mine"]) if top["more"][0]["kind"] == "filter" else (1, ["Recent", "Mine"]))
        self.assertEqual(self.ask("map", list="nowhere")["notes"][0]["id"], other)
        inside = self.ask("map", steps=["g1"])
        self.assertEqual((inside["path"][0]["question"], {note["id"] for note in inside["notes"]}), ("Which test?", {one, two}))
        self.assertIn("no created date", self.ask("map", steps=["g1", "g2"], list="unsure")["notes"][0]["reasons"][0])
        self.assertEqual(self.ask("map-why", note=other, group="g1")["answer"], "out")
        told = self.ask("note-map", id=one)
        self.assertEqual(([group["id"] for group in told["in"]], [group["id"] for group in told["unsure"]]), (["g1"], ["g2"]))
        self.ask("mark", kind="note", value=one, on=True)
        self.assertIn("kept from the assistant", self.ask("note-map", id=one)["off"])
        draft = self.ask("map-draft")
        self.assertEqual((draft["labels"], draft["undo"], draft["remarks"]), (["pottery"], True, False))
        self.ask("map-undo")
        self.assertTrue(self.ask("map")["empty"])
        self.refuse("map", "no group or filter", steps=["g9"])

    def test_suggestions_fit_the_notes(self):
        self.assertEqual(self.ask("map-suggest")["ideas"], [])
        self.take(item("a", title="Kiln test one", labels=["Pottery"]), item("b", title="Kiln test two", labels=["pottery"], text="2"), item("c", title="Kiln test three", labels=[], text="3"))
        self.ask("decide-all", do="keep")
        self.console._thread.join(30)
        self.note("Secret", labels=["money"])
        self.ask("mark", kind="label", value="money", on=True)
        ideas = {idea["name"]: idea for idea in self.ask("map-suggest")["ideas"]}
        self.assertEqual({name: idea["count"] for name, idea in ideas.items()}, {f"From {SOURCE}": 3, "Pottery": 2, "Kiln": 3})
        self.assertTrue(self.ask("map")["empty"])  # looking changes nothing
        groups = [{"id": f"g{number}", "name": idea["name"], "all": [idea["rule"]], "any": [], "none": []} for number, idea in enumerate(ideas.values())]
        self.ask("map-apply", draft={"groups": groups, "filters": []})
        self.assertEqual({group["name"]: group["count"] for group in self.ask("map")["inner"]}, {name: idea["count"] for name, idea in ideas.items()})
        self.assertEqual(self.ask("map-suggest")["ideas"], [])
        self.ask("map-undo")
        self.assertTrue(self.ask("map")["empty"])

    def test_problems_name_the_group(self):
        for change, words in (({"all": [{"field": "label", "test": "is", "value": ""}]}, "Pottery: the test is needs a value"), ({"parent": "g2"}, "Pottery: the group 'g1' is inside itself"), ({"all": [{"field": "nose", "test": "is", "value": "x"}]}, "is not known"),
                              ({"all": [{"field": "label", "test": "is = 1 }\nx", "value": "x"}]}, "not complete"), ({"all": [1]}, "not complete"), ({"name": {"a": 1}}, "not understood")):
            self.refuse("map-apply", words, draft={**MAP, "groups": [{**MAP["groups"][0], **change}, MAP["groups"][1]]})
        self.refuse("map-try", "not understood", draft={"groups": "x"})
        self.assertTrue(self.ask("map")["empty"])


class PartTest(WebTest):
    def test_a_missing_program_is_explained(self):
        with mock.patch("shutil.which", return_value=None):
            lines = " ".join(self.ask("part-look", name="folder")["lines"])
        self.assertIn("PDF files will be skipped for now.", lines)
        self.assertNotIn("It can also use the program", lines)

    def test_life_of_a_part(self):
        self.assertEqual({offer["id"] for offer in self.ask("parts")["offers"]}, {"folder", "reading-list"})
        self.refuse("part-add", "Look at the part first", token="x")
        look = self.ask("part-look", name="reading-list")
        self.assertIn("What leaves your computer: Nothing.", look["lines"])
        self.ask("part-add", token=look["token"])
        self.assertEqual(self.ask("part-panel", id="reading-list", panel="list")["panel"]["title"], "To read")
        found = self.ask("part-run", id="reading-list", command="add", args={"title": "<b>Glaze</b> handbook"})
        self.assertEqual(found["panel"]["pieces"][0]["items"][0]["text"], "<b>Glaze</b> handbook")
        self.refuse("part-run", "no command", id="reading-list", command="rm")
        self.ask("part-set", id="reading-list", values={"newest-first": False})
        self.refuse("part-set", "needs a value", id="reading-list", values={"newest-first": "maybe"})
        self.refuse("part-key", "does not use such a key", id="reading-list", name="password", value="x")
        self.ask("part-switch", id="reading-list", on=False)
        self.assertFalse(self.ask("parts")["parts"][0]["on"])
        self.assertEqual(self.ask("part-remove", id="reading-list")["places"], [])
        self.assertEqual(self.ask("notes")["total"], 1)
        self.ask("box")

    def test_a_part_that_changed_after_the_look(self):
        source = self.root / "mine"
        shutil.copytree(PROGRAM / "shipped/reading-list", source, ignore=shutil.ignore_patterns("__pycache__"))
        text = (source / "module.toml").read_text().replace('id = "reading-list"', 'id = "my-list"').replace('secrets = []', 'secrets = ["password"]')
        (source / "module.toml").write_text(text)
        if self.ask("box")["why_not"]:
            return self.refuse("part-look", "closed box", folder=str(source))
        look = self.ask("part-look", folder=str(source))
        (source / "GUIDE.md").write_text("Something else.")
        self.refuse("part-add", "changed after you looked", token=look["token"])
        self.ask("part-add", token=self.ask("part-look", folder=str(source))["token"])
        self.assertEqual(self.ask("parts")["parts"][0]["keys_missing"], ["password"])
        self.ask("part-key", id="my-list", name="password", value="made-up")
        self.assertEqual(self.ask("parts")["parts"][0]["keys_missing"], [])
        self.assertNotIn("made-up", json.dumps(self.reply))
        (source / "module.toml").write_text(text.replace('version = "1.0.0"', 'version = "1.1.0"').replace("network = []", 'network = ["mail.example.com:993"]'))
        look = self.ask("part-look", folder=str(source))
        self.assertEqual((look["have"], look["grown"]), ("1.0.0", ["send to mail.example.com:993"]))

    def test_other_map_logic(self):
        look_at = Path(__file__).parent / "modules/second-logic"
        if self.ask("box")["why_not"]:
            self.skipTest("the closed box does not work here")
        self.ask("part-add", token=self.ask("part-look", folder=str(look_at))["token"])
        self.assertEqual(self.ask("part-use", id="second-logic")["differ"], 0)
        self.assertTrue(self.ask("parts")["own_logic"])
        self.ask("part-use", id="map-logic")

    def test_bring_in_a_folder(self):
        club = self.root / "Club files"
        club.mkdir()
        for number in range(130):
            (club / f"{number:03}.md").write_text(f"# Test {number}\n\nShelf {number}.")
        (club / "picture.png").write_text("x")
        self.ask("part-add", token=self.ask("part-look", name="folder")["token"])
        self.refuse("place-add", "There is no folder", part="folder", settings={"folder": str(self.root / "nothere")})
        self.refuse("place-add", "Pick a folder", part="folder", settings={"folder": "club"})
        self.refuse("place-add", "Recallstead's own files", part="folder", settings={"folder": str(self.home / "brain")})
        place = self.ask("place-add", part="folder", settings={"folder": str(club)})
        self.assertEqual(place["name"], "Club files")
        self.assertIn("130 file(s)", place["say"])
        look = self.ask("place-preview", name="Club files")
        self.assertEqual((len(look["items"]), look["items"][0]["title"]), (10, "Test 0"))
        self.assertEqual(self.ask("tray")["total"], 0)
        job = self.job("place-pull", name="Club files")
        self.assertEqual((job["state"], job["done"], len(job["lines"])), ("done", 130, 1), job)
        self.assertEqual(self.ask("tray")["total"], 130)
        self.assertIn("nothing new", self.job("place-pull", name="Club files")["say"])
        self.assertIn("own files", self.post("place-set", {"name": "Club files", "settings": {"folder": str(self.home)}})[1]["say"])
        self.assertIn("130", self.ask("place-set", name="Club files", settings={"folder": str(club)})["say"])
        self.ask("place-trust", name="Club files", on=True)
        told = self.ask("places")["places"][0]
        self.assertEqual((told["trusted"], told["waiting"], told["set_up"]), (True, 130, True))
        self.job("decide-all", do="keep")
        self.assertEqual(self.ask("place-add", part="folder", settings={"folder": str(club)})["name"], "Club files 2")
        self.ask("place-remove", name="Club files")
        job = self.job("archive-source", source="Club files")
        self.assertEqual((job["done"], len(job["undo"])), (130, 1), job)
        look = self.ask("delete-look", source="Club files")
        self.assertEqual((look["count"], len(look["notes"])), (130, 50))
        self.assertEqual(self.job("delete-now", source="Club files", seal=look["seal"], count=130)["state"], "done")
        self.assertEqual(self.ask("notes", archived=True)["total"], 0)
        self.refuse("place-pull", "not set up any more", name="Club files")


class JobTest(WebTest):
    def test_one_at_a_time_and_told_after_a_reload(self):
        go = threading.Event()
        self.addCleanup(go.set)
        self.console.start(Job("export", "Copying"), lambda job: go.wait(20) and "All there.")
        self.refuse("export", "Something is still running: Copying", folder=str(self.root / "copy"))
        self.enter()  # another visit still hears of it
        self.ask("home")
        self.assertEqual((self.reply["job"]["state"], self.reply["job"]["title"]), ("running", "Copying"))
        self.ask("job-close", number=self.reply["job"]["number"])
        self.assertTrue(self.console.running())
        go.set()
        while self.console.running():
            time.sleep(0.01)
        self.ask("job")
        self.assertEqual(self.reply["job"]["say"], "All there.")
        self.ask("job-close", number=self.reply["job"]["number"])
        self.assertIsNone(self.reply["job"])

    def test_a_finished_job_can_be_closed(self):
        """By the number the server itself gave, whatever the clock of the computer says."""
        self.note()
        with mock.patch("time.monotonic_ns", return_value=2**62):
            job = self.job("export", folder=str(self.root / "copy"))
        self.assertEqual(self.reply["job"]["state"], "done")
        self.ask("job-close", number=job["number"])
        self.assertIsNone(self.reply["job"])
        for _ in range(200):
            self.assertTrue(0 < Job("x", "x").number <= web_core.BIGGEST)

    def test_numbers_given_out_come_back(self):
        """The highest numbers this console ever hands to the page are also taken from it."""
        note, big = self.note(), web_core.BIGGEST
        with self.brain() as brain:
            brain.records.run("INSERT INTO activity (id, at, action, detail) VALUES (?, '2030-03-05T10:00:00Z', 'imported', '')", big - 10)
        undo = self.ask("note-archive", id=note)["undo"]
        self.assertGreater(undo[0], big - 10)
        self.assertEqual(self.ask("activity")["lines"][0]["id"], undo[0])
        self.assertEqual(self.ask("activity", before=undo[0])["lines"][0]["action"], "imported")
        self.assertEqual(self.ask("undo", lines=undo)["count"], 1)

    def test_stop(self):
        self.take(*(item(str(number), text=str(number)) for number in range(6)))
        with mock.patch("recallstead.web_review.CHUNK", 2), mock.patch.object(Job, "at", lambda job, *_: self.post("job-stop")):
            job = self.job("decide-all", do="keep")
        self.assertEqual((job["state"], self.ask("notes")["total"], self.ask("tray")["total"]), ("stopped", 2, 4), job)

    def test_a_job_that_fails_says_so(self):
        def work(job):
            raise Problem("The disk is gone. Run: recallstead backup check")
        self.console.start(Job("check", "Checking"), work)
        self.console._thread.join(10)
        self.ask("job")
        self.assertEqual((self.reply["job"]["state"], self.reply["job"]["say"]), ("failed", "The disk is gone."))
        with redirect_stderr(io.StringIO()):
            self.console.start(Job("check", "Checking"), lambda job: 1 / 0)
            self.console._thread.join(10)
        self.assertEqual(self.console.job.state, "failed")

    def test_changes_take_turns(self):
        errors = []

        def add(number):
            status, reply = self.post("note-new", {"title": f"Note {number}"})
            if status != 200:
                errors.append(reply)
        threads = [threading.Thread(target=add, args=(number,)) for number in range(12)]
        [thread.start() for thread in threads]
        [thread.join() for thread in threads]
        self.assertEqual((errors, self.ask("notes")["total"]), ([], 12))

    def test_busy_says_so(self):
        with mock.patch("recallstead.web_core.WAIT", 0.05), self.console.brain():
            self.refuse("home", "Recallstead is busy")
        real = Brain.__init__
        with self.brain(), mock.patch.object(Brain, "__init__", lambda self, home: real(self, home, wait=0.05)):
            self.refuse("home", "Another Recallstead program")

    def test_a_fault_inside_does_not_leak(self):
        with mock.patch("recallstead.brain.Brain.search", side_effect=RuntimeError("words of a note")), redirect_stderr(io.StringIO()):
            status, reply = self.post("search", {"words": "x"})
        self.assertEqual(status, 500)
        self.assertNotIn("words of a note", json.dumps(reply))


class FirstStartTest(WebTest):
    ready = False

    def test_from_nothing(self):
        told = self.ask("state")
        self.assertEqual((told["ready"], told["setup"]), (False, None))
        self.refuse("home", "There are no notes")
        self.refuse("setup-skip", "Choose a place", step="note")
        self.refuse("start-here", "Pick a folder", folder="notes")
        (self.root / "file").write_text("x")
        self.assertNotEqual(self.post("start-here", {"folder": str(self.root / "file")})[0], 200)
        self.assertEqual(self.console.home, self.home)
        self.assertEqual(self.ask("start-here", folder=str(self.home)), {"home": str(self.home), "found": False, "moved": False})
        self.refuse("start-here", "already have", folder=str(self.root / "second"))
        self.assertEqual(self.ask("state")["setup"]["next"], "note")
        self.ask("setup-skip", step="note")
        self.assertEqual(self.ask("state")["setup"]["next"], "import")
        self.ask("setup-skip", step="import")
        self.ask("setup-skip", step="backup")  # then there is nothing to practise with
        self.assertEqual((self.ask("state")["setup"]["next"], self.ask("state")["setup"]["closed"]), (None, False))
        self.ask("setup-skip", step="none")
        self.ask("note-new", title="First")
        self.assertEqual(self.ask("state")["setup"]["done"], ["note"])
        self.ask("setup-skip", step="all")
        self.assertTrue(self.ask("state")["setup"]["closed"])

    def test_go_on_with_another_folder(self):
        create(self.root / "other")
        self.assertEqual(self.ask("start-here", folder=str(self.root / "other"))["found"], True)
        self.assertEqual(self.ask("state")["home"], str(self.root / "other"))

    def test_folders_are_picked_by_number(self):
        (self.root / "Papers" / "Inner").mkdir(parents=True)
        (self.root / ".hidden").mkdir()
        (self.root / "link").symlink_to("/etc")
        (self.root / "file").write_text("x")
        with mock.patch.object(Path, "home", return_value=self.root):
            told = self.ask("folders")
        told = self.ask("folders", open=told["folders"][0]["number"])
        self.assertEqual((told["here"], [folder["name"] for folder in told["folders"]]), (str(self.root), ["Papers"]))
        self.assertEqual(self.ask("folders", open=told["folders"][0]["number"])["folders"][0]["name"], "Inner")
        self.refuse("folders", "earlier visit", open=10_000)
        self.refuse("folders", "not understood", open="/etc")


class BackupTest(WebTest):
    def setUp(self):
        try:
            backup.find_restic()
        except Problem as missing:
            self.skipTest(str(missing))
        super().setUp()

    def test_from_place_to_practice_to_restore(self):
        disk = self.root / "disk"
        disk.mkdir()
        self.note()
        self.assertEqual(self.ask("backup")["next_step"], "setup")
        self.refuse("backup-phrase", "Choose the folder", folder="x")
        self.refuse("backup-place", "does not exist", folder=str(self.root / "nothere"))
        self.refuse("backup-place", "cannot be inside", folder=str(self.home / "brain"))
        self.assertFalse(self.ask("backup-place", folder=str(disk))["exists"])
        self.refuse("backup-finish", "Ask for a recovery phrase", words=["a", "b", "c"])
        first = self.ask("backup-phrase")
        self.assertEqual((len(first["words"]), len(set(first["asked"]))), (12, 3))
        for words in ("Look at your paper", "Look at your paper", "thrown away"):
            self.refuse("backup-finish", words, words=["wrong", "wrong", "wrong"])
        self.refuse("backup-finish", "Ask for a recovery phrase", words=[first["words"][number - 1] for number in first["asked"]])
        self.assertFalse(self.ask("backup")["set_up"])
        phrase = self.ask("backup-phrase")
        self.assertNotEqual(phrase["words"], first["words"])
        self.ask("backup-finish", words=[phrase["words"][number - 1].upper() + " " for number in phrase["asked"]])
        self.assertEqual(self.ask("backup")["next_step"], "now")
        job = self.job("backup-now")
        self.assertEqual(job["state"], "done", job)
        self.assertEqual(self.ask("backup")["next_step"], "practice")
        self.assertIn("exactly as they were, with 1 note", self.job("practice")["say"])
        self.assertEqual(self.ask("state")["setup"]["done"], ["note", "backup", "practice"])
        self.assertIn("No damage", self.job("backup-check")["say"])
        self.assertEqual(len(self.ask("backups")["backups"]), 1)
        self.assertEqual(self.job("restore", folder=str(self.home))["state"], "failed")  # not empty
        job = self.job("restore", folder=str(self.root / "back"))
        self.assertEqual(job["state"], "done", job)
        self.assertEqual(self.console.home, self.home)
        # Only backup-phrase ever tells the phrase.
        for name in ("backup", "state", "home", "job", "activity"):
            self.ask(name)
            self.assertNotIn(" ".join(phrase["words"]), json.dumps(self.reply))
            self.assertNotIn("phrase", json.dumps(self.reply["data"]).replace("recovery phrase", ""))

        # A new computer: nothing there but the disk and the paper.
        self.console.home = self.root / "new"
        self.assertFalse(self.ask("state")["ready"])
        job = self.job("restore", folder=str(self.root / "new"), place=str(disk), phrase="wrong " * 12)
        self.assertIn("does not fit", job["say"])
        job = self.job("restore", folder=str(self.root / "new home"), place=str(disk), phrase=" ".join(phrase["words"]))
        self.assertEqual((job["state"], job["about"]), ("done", "fresh"), job)
        self.assertEqual(self.ask("notes")["total"], 1)
        self.assertTrue(self.ask("backup-place", folder=str(disk))["exists"])
        self.ask("backup-finish", phrase=" ".join(phrase["words"]))
        self.assertTrue(self.ask("backup")["last_good"])

    def test_erased_but_still_in_a_backup(self):
        disk = self.root / "disk"
        disk.mkdir()
        self.take(item("old", title="Old code", text="password: tile-4471-blue"), item("no", title="Not wanted", text="x"))
        note = self.note()
        held = self.ask("held")["items"][0]["id"]
        self.assertEqual(self.ask("erase-look", ids=[held]), {"set_up": False, "running": False, "at": None})
        time.sleep(1.1)  # times are kept in whole seconds
        backup.set_up(self.home, disk, "made up")
        self.assertEqual(self.job("backup-now")["state"], "done")
        made = self.ask("backup")["last_good"]
        time.sleep(1.1)
        self.take(item("new", title="New code", text="password: tile-9922-green"))
        ids = {each["title"]: each["id"] for each in self.ask("held")["items"]}
        self.assertEqual(self.ask("erase-look", ids=[ids["Old code"]])["at"], made)
        self.assertIsNone(self.ask("erase-look", ids=[ids["New code"]])["at"])  # it came after the backup
        self.assertEqual(self.ask("erase", ids=[ids["Old code"]])["at"], made)
        self.assertIsNone(self.ask("erase", ids=[ids["New code"]])["at"])
        self.ask("decide", ids=[self.tray()["Not wanted"]["id"]], do="leave")
        self.assertEqual(self.ask("erase-look", ids=[self.ask("left-out")["items"][0]["id"]])["at"], made)
        # A note only knows its day, so on that day the answer is "maybe".
        told = self.ask("delete-look", ids=[note])["backup"]
        self.assertEqual((told["at"], told["sure"]), (made, False))
        for added, at, sure in (("2020-01-01", made, True), ("2099-01-01", None, False)):
            with self.brain() as brain:
                brain.notes.change(note, {"added": added})
            told = self.ask("delete-look", ids=[note])["backup"]
            self.assertEqual((told["at"], told["sure"]), (at, sure), added)

    def test_schedule_is_only_text(self):
        with mock.patch.object(backup_cli, "has_systemd", return_value=False), mock.patch.object(backup_cli, "add_schedule") as add:
            told = self.ask("schedule")
        self.assertIn("backup schedule --add", told["command"])
        self.assertIn("backup now --scheduled", told["files"][0]["text"])
        add.assert_not_called()


class ExportTest(WebTest):
    def test_export(self):
        self.note()
        job = self.job("export", folder=str(self.root / "copy"))
        self.assertEqual(job["state"], "done", job)
        self.assertTrue((self.root / "copy/notes/Kiln test.md").is_file())
        self.assertIn("not empty", self.job("export", folder=str(self.root / "copy"))["say"])

    def test_without_restic(self):
        with mock.patch.dict(os.environ, {"RECALLSTEAD_RESTIC": "/no/such/program"}):
            self.assertIn("cannot be run", self.ask("backup")["missing"])


class FilesTest(unittest.TestCase):
    def test_linux_line_endings(self):
        """Also after a checkout on Windows: a script with other line endings does not run."""
        top = PROGRAM.parent
        rules = (top / ".gitattributes").read_text()
        self.assertIn("* text=auto eol=lf", rules)
        for path in (*top.glob("*.*"), *top.glob("docs/*"), *PROGRAM.rglob("*"), *top.glob("tests/*.py")):
            if path.is_file() and "__pycache__" not in path.parts:
                self.assertNotIn(b"\r", path.read_bytes(), path)


class CommandTest(unittest.TestCase):
    def test_port(self):
        console = web.Console("/no/such/home")
        first = web_cli.server_for(console, None)
        self.addCleanup(first.server_close)
        second = web_cli.server_for(console, None)  # the usual port is taken now
        self.addCleanup(second.server_close)
        self.assertNotEqual(first.port, second.port)
        self.assertNotEqual(first.cookie, second.cookie)
        with self.assertRaisesRegex(Problem, "Another program uses port"):
            web_cli.server_for(console, second.port)
        for bad in ("80", "70000", "x"):
            with self.assertRaises(ValueError):
                web_cli.port(bad)


class OpenTest(WebTest):
    """`recallstead console --open`"""

    def open(self, script):
        """Open with a made-up browser: a Python program that gets only the path of the page."""
        self.seen = []

        def command_for(page):
            self.seen.append((page, stat.S_IMODE(page.stat().st_mode), stat.S_IMODE(page.parent.stat().st_mode)))
            return [sys.executable, "-c", script, str(page)]
        with mock.patch.object(web_open, "command_for", command_for), mock.patch.object(web_open, "PATIENCE", 5), mock.patch.object(Path, "home", return_value=self.root):
            return web_open.open_browser(self.server)

    def test_browser_comes_in(self):
        os.umask(os.umask(0o022))
        self.assertTrue(self.open("import re, sys, urllib.request as u; u.urlopen(re.search('url=([^\"]+)', open(sys.argv[1]).read())[1])"))
        page, file_mode, folder_mode = self.seen[0]
        self.assertEqual((file_mode, folder_mode), (0o600, 0o700))
        self.assertFalse(page.parent.exists())

    def test_browser_does_not_come(self):
        with mock.patch.object(web_open, "command_for", return_value=None), mock.patch.object(Path, "home", return_value=self.root):
            self.assertFalse(web_open.open_browser(self.server))
        with mock.patch.object(web_open, "PATIENCE", 0.2), mock.patch.object(web_open, "command_for", return_value=["/bin/true"]), mock.patch.object(Path, "home", return_value=self.root):
            self.assertFalse(web_open.open_browser(self.server))
        self.assertEqual(self.server._links, set())  # the link that was not used is worth nothing now
        self.assertEqual(list(self.root.glob("recallstead-open-*")), [])

    def test_link_is_never_on_a_command_line(self):
        page = self.root / "open.html"
        page.write_text("x")
        with mock.patch.dict(os.environ, {"DISPLAY": ":0"}), mock.patch.object(web_open, "in_wsl", return_value=False), mock.patch("shutil.which", return_value="/usr/bin/xdg-open"):
            self.assertEqual(web_open.command_for(page), ["/usr/bin/xdg-open", str(page)])
        with mock.patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}), mock.patch.object(web_open, "in_wsl", return_value=False):
            self.assertIsNone(web_open.command_for(page))

    def test_command_prints_the_link_if_it_cannot_open(self):
        out = io.StringIO()
        args = mock.Mock(home=self.home, port=None, open=True)
        with mock.patch.object(web_open, "command_for", return_value=None), mock.patch("sys.stdin", mock.Mock(readline=mock.Mock(side_effect=KeyboardInterrupt))), redirect_stdout(out):
            web_cli.do_console(args)
        self.assertIn("did not open by itself", out.getvalue())
        self.assertIn("http://127.0.0.1:", out.getvalue())


if __name__ == "__main__":
    unittest.main()
