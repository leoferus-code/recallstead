from tests.helper import BrainTest


class SearchTest(BrainTest):
    def ids(self, query):
        return [hit.note_id for hit in self.brain.search(query)]

    def test_exact_passage_and_score(self):
        text = "First paragraph.\n\nThe  BLUE glaze\ncracked.\n\nLast one."
        note = self.notes.create("Kiln", text)
        self.notes.create("Fair", "volcano")
        hit = self.brain.search("glaze blue")[0]
        self.assertEqual((hit.note_id, hit.passage), (note.id, "The  BLUE glaze\ncracked."))
        self.assertIn(hit.passage, text)
        self.assertGreater(hit.score, 0)

    def test_words_in_different_paragraphs_and_in_the_title(self):
        note = self.notes.create("Kiln", "one\n\ntwo", {"labels": ["pottery"]})
        for query in ("one two", "kiln", "kiln two", "pottery"):
            self.assertEqual(self.ids(query), [note.id], query)

    def test_odd_search_text(self):
        note = self.notes.create("Kiln", "C++ and it's a \"test\" near OR NOT")
        for query in ("", " ", '"', "'", "*", "(", "a AND", "NOT", "title:x", "x OR", "NEAR(a b)", "^", "-", "\0", "\ud800", "%", "a" * 10000, "a " * 5000, "'; DROP TABLE indexed; --", "{x} : y"):
            self.brain.search(query)
        for query in ("it's", '"test"', "NOT", "c++", "near OR"):
            self.assertEqual(self.ids(query), [note.id], query)
        self.assertEqual(self.brain.search("test", limit=0), [])

    def test_unicode(self):
        note = self.notes.create("Glaçure bleue", "e\u0301maille 陶器 Ελλάδα")
        for query in ("glacure", "émaille", "e\u0301maille", "emaille", "陶器", "ελλάδα"):
            self.assertEqual(self.ids(query), [note.id], query)
        self.assertIn("e\u0301maille", self.brain.search("émaille")[0].passage)

    def test_index_follows_changes_and_can_be_rebuilt(self):
        note = self.notes.create("Kiln", "before")
        self.assertEqual(self.ids("before"), [note.id])
        self.notes.edit(note, "after")
        self.assertEqual((self.ids("before"), self.ids("after")), ([], [note.id]))
        self.brain.close()
        (self.home / "state/index-owner.sqlite").unlink()
        self.open()
        self.assertEqual(self.ids("after"), [note.id])
        self.brain.close()
        (self.home / "state/index-owner.sqlite").write_bytes(b"garbage" * 1000)
        self.open()
        self.assertEqual(self.ids("after"), [note.id])

    def test_long_text_without_breaks(self):
        note = self.notes.create("Long", "x" * 300_000 + " needle " + "y " * 100_000)
        hit = self.brain.search("needle")[0]
        self.assertEqual(hit.note_id, note.id)
        self.assertLess(len(hit.passage), 1000)
        self.assertIn("needle", hit.passage)
