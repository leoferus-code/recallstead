from recallstead.errors import Problem
from tests.helper import SOURCE, BrainTest, item


class PrivacyTest(BrainTest):
    def swap(self, note_id, old, new):
        path = self.file(note_id)
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, new))

    def test_each_kind_of_mark(self):
        plain = self.notes.create("Plain", "x")
        note = self.notes.create("Note", "x")
        self.notes.create("Label", "x", {"labels": ["Family  Matters"]})
        self.notes.create("Collection", "x", {"collection": "diary"})
        self.take(item())
        self.accept_one()
        self.assertEqual(len(self.shared_ids()), 5)
        self.notes.set_mark(note.id)
        self.brain.privacy.add("label", "family matters")  # looks alike, counts as the same
        self.brain.privacy.add("collection", "Diary")
        self.brain.privacy.add("source", SOURCE)
        self.assertEqual(self.shared_ids(), {plain.id})
        self.assertEqual(len(self.brain.search("x")), 4)  # the owner still finds them
        self.assertEqual([h.note_id for h in self.brain.search_for_assistant("x")], [plain.id])
        self.reopen()
        self.assertEqual(self.shared_ids(), {plain.id})

    def test_dropped_mark_is_put_back(self):
        note = self.notes.create("Diary", "x", private=True)
        for new in ("", "keep_from_assistant: false\n", "keep_from_assistant: [\n"):
            self.swap(note.id, "keep_from_assistant: true\n", new)
            self.assertEqual(self.shared_ids(), set())
            self.assertIn("keep_from_assistant: true\n", self.file(note.id).read_text())
        self.notes.clear_mark(note.id)
        self.assertEqual(self.shared_ids(), {note.id})
        self.assertNotIn("keep_from", self.file(note.id).read_text())

    def test_dropping_a_marked_label_elsewhere_does_not_help(self):
        self.brain.privacy.add("label", "diary")
        note = self.notes.create("A", "x", {"labels": ["diary"]})
        self.swap(note.id, "labels: [diary]\n", "")
        self.assertEqual(self.shared_ids(), set())
        self.brain.privacy.remove("label", "diary")
        self.assertEqual(self.shared_ids(), set())  # now it has its own mark

    def test_source_mark_survives_a_changed_source_line(self):
        self.take(item())
        note_id = self.accept_one()
        self.brain.privacy.add("source", SOURCE)
        self.swap(note_id, f"source: {SOURCE}\n", "source: other\n")
        self.assertEqual(self.shared_ids(), set())

    def test_mark_added_elsewhere_counts(self):
        note = self.notes.create("A", "x")
        self.swap(note.id, "title: A\n", "title: A\nkeep_from_assistant: true\n")
        self.assertEqual(self.shared_ids(), set())
        self.swap(note.id, "keep_from_assistant: true\n", "")
        self.assertEqual(self.shared_ids(), set())

    def test_slips_and_unclear_lines_are_private(self):
        for line in ("keep_from_assistant:true", "Keep_From_Assistant: true", "keep-from-assistant: yes", "  keep_from_assistant: true",
                     "labels: {a: b}", "labels: [a", "collection: |", "source: *x"):
            note = self.notes.create("A", "x")
            self.swap(note.id, "title: A\n", f"title: A\n{line}\n")
            self.assertNotIn(note.id, self.shared_ids(), line)

    def test_shared_notes_hold_no_path_or_header(self):
        self.notes.create("A", "x", {"my.room": "kitchen"})
        shared = self.brain.notes_for_assistant()[0]
        self.assertEqual(set(vars(shared)), {"id", "title", "text", "facts"})
        self.assertEqual(shared.facts["my.room"], "kitchen")

    def test_history_tray_and_archive_are_never_shared(self):
        note = self.notes.create("A", "ancientword")
        self.notes.edit(note, "present")
        gone = self.notes.create("B", "archivedword")
        self.notes.archive(gone.id)
        self.take(item(text="waitingword"))
        for word in ("ancientword", "archivedword", "waitingword"):
            self.assertEqual(self.brain.search_for_assistant(word), [])
        self.assertEqual([n.text for n in self.brain.notes_for_assistant([note.id, gone.id, "n-none"])], ["present"])

    def test_marked_notes_do_not_change_the_assistants_scores(self):
        self.notes.create("A", "glaze and clay")
        for i in range(4):
            self.notes.create(f"N{i}", "other")
        before = self.brain.search_for_assistant("glaze")[0].score
        for i in range(5):
            self.notes.create(f"P{i}", "glaze glaze", private=True)
        self.assertEqual(self.brain.search_for_assistant("glaze")[0].score, before)
        self.assertNotIn(b"glaze glaze", (self.home / "state/index-assistant.sqlite").read_bytes())

    def test_empty_mark_is_refused(self):
        for kind, value in (("label", " "), ("note", ""), ("room", "x")):
            with self.assertRaises(Problem):
                self.brain.privacy.add(kind, value)
