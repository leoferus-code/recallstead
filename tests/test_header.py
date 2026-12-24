import unittest

from recallstead.header import Header, Unclear, day_of, join, split

PAPER = """---
format: 1
id: n-7f3a
title: Kiln test results
added: 2030-03-04
labels: [pottery]
keep_from_assistant: false
---
The blue glaze cracked at the top shelf.
"""


class HeaderTest(unittest.TestCase):
    def test_reads_the_example(self):
        header, text = split(PAPER)
        self.assertEqual(header.text("id"), "n-7f3a")
        self.assertEqual(header.list("labels"), ["pottery"])
        self.assertFalse(header.flag("keep_from_assistant"))
        self.assertEqual(text, "The blue glaze cracked at the top shelf.\n")
        self.assertEqual(join(header, text), PAPER)

    def test_unknown_lines_survive_a_change(self):
        odd = ["# a comment", "aliases:", "  - one", "- two", "nested: {a: [1, 2]}", "weird line \t", "", "note: |", "  id: not-mine", "kleur: 'blauw'"]
        header, _ = split("---\nid: n-1\ntitle: Old\n" + "\n".join(odd) + "\n---\nx")
        header.set("title", "New")
        header.set("due", "2030-05-01")
        self.assertEqual(header.lines, ["id: n-1", "title: New", *odd, "due: 2030-05-01"])
        self.assertEqual(header.text("id"), "n-1")

    def test_every_text_survives_writing_and_reading(self):
        for value in ["plain", "a: b", "# no", "yes", "null", "~", "2030", "1.5", "- x", "[a]", "it's", 'say "hi"', "back\\slash", "tab\there",
                      "line\nbreak", "\u2028", "\x85", "é", "e\u0301", "陶器", "🏺", " spaces ", "x #y", "a,b", "2030-03-04", "2030-99-99", "&x", "%", "@", "`", "end:", "!t", "\x00", ""]:
            header = Header()
            header.set("title", value)
            header.set("labels", [value, "other"])
            again, _ = split(join(Header(["id: n-1", *header.lines]), ""))
            self.assertEqual(again.text("title"), value)
            if value.strip() == value and value:
                self.assertEqual(again.list("labels"), [value, "other"])

    def test_list_forms(self):
        for lines in (["labels: [a, 'b, c', \"d\"]"], ["labels:", "  - a", "  - 'b, c'", "- d"], ["labels: [a, 'b, c']", "labels: d"]):
            self.assertEqual(Header(lines).list("labels"), ["a", "b, c", "d"])
        self.assertEqual(Header(["labels: a, b"]).list("labels"), ["a", "b"])
        for bad in ("[a", "[a b", "{a: b}", "[a] b", "[[a]]", "*x"):
            with self.assertRaises(Unclear, msg=bad):
                Header([f"labels: {bad}"]).list("labels")

    def test_unclear_flag_counts_as_marked(self):
        for value in ("true", "True", "yes", '"true"', "maybe", "", "[", "|"):
            self.assertTrue(Header([f"keep_from_assistant: {value}"]).flag("keep_from_assistant"), value)
        for value in ("false", "no", "Off", '"false"', "false # for now"):
            self.assertFalse(Header([f"keep_from_assistant: {value}"]).flag("keep_from_assistant"), value)
        self.assertTrue(Header(["keep_from_assistant: false", "keep_from_assistant: true"]).flag("keep_from_assistant"))

    def test_dashes_that_are_not_a_header(self):
        for text in ("---\nJust a poem\nwith lines\n---\nmore", "---\nid: n-1\nno end", "---", "", "--- \n---\nx", "a\n---\nid: x\n---\n"):
            header, words = split(text)
            self.assertIsNone(header, text)
            self.assertEqual(words, text)

    def test_windows_line_ends_and_mark_at_start(self):
        text = "---\r\nid: n-1\r\ntitle: A\r\n---\r\nwords\r\n"
        header, words = split("\ufeff" + text)
        self.assertEqual((header.text("title"), words), ("A", "words\r\n"))
        self.assertEqual(join(header, words), text)
        header.set("title", "B")
        self.assertEqual(join(header, words), text.replace("A", "B"))

    def test_dates(self):
        self.assertEqual(day_of("2030-03-02T10:00:00Z"), "2030-03-02")
        self.assertEqual(day_of("2030-03-02T23:59:59.5+05:30"), "2030-03-02")
        for bad in ("2030-02-30", "2030-3-2", "March", "2030-03-02x", "2030-03-02T99:00", "２０３０-03-02", None, 5):
            self.assertIsNone(day_of(bad))
