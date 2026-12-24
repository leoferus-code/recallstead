import os
import stat
import unittest
from unittest import mock

from recallstead.brain import Brain, create
from recallstead.errors import Problem
from tests.helper import BrainTest, wait_for_new_time


class FolderTest(BrainTest):
    def test_layout_and_private_permissions(self):
        self.notes.create("Pottery club", "Meets on Tuesday.")
        self.brain.search("club")
        brain = self.home / "brain"
        self.assertEqual({p.name for p in brain.iterdir()}, {"notes", "originals", "pages", "choices", "records", "history"})
        for path in [brain, self.home / "state", *brain.rglob("*"), *(self.home / "state").rglob("*")]:
            self.assertEqual(stat.S_IMODE(path.stat().st_mode) & 0o077, 0, path)

    def test_opening_repairs_open_permissions(self):
        os.chmod(self.home / "brain", 0o755)
        self.reopen()
        self.assertEqual(stat.S_IMODE((self.home / "brain").stat().st_mode), 0o700)

    def test_missing_records_are_never_replaced_silently(self):
        self.notes.create("A", "a")
        self.brain.close()
        (self.home / "brain/records/records.sqlite").unlink()
        with self.assertRaisesRegex(Problem, "Restore it from a backup"):
            Brain(self.home)
        with self.assertRaisesRegex(Problem, "--start-new-records"):
            create(self.home)
        create(self.home, new_records=True)
        self.open()
        self.assertEqual([n.title for n in self.notes.active()], ["A"])

    def test_damaged_records(self):
        self.brain.close()
        (self.home / "brain/records/records.sqlite").write_bytes(b"not a database, at all" * 100)
        with self.assertRaisesRegex(Problem, "damaged"):
            Brain(self.home)

    def test_restore_without_state_or_empty_folders(self):
        note = self.notes.create("A", "clay")
        self.brain.close()
        import shutil
        shutil.rmtree(self.home / "state")
        (self.home / "brain/pages").rmdir()
        self.open()
        self.assertEqual([h.note_id for h in self.brain.search("clay")], [note.id])

    def test_missing_notes_folder_is_an_error(self):
        self.notes.create("A", "clay")
        self.brain.close()
        os.rename(self.folder, self.root / "elsewhere")
        with self.assertRaisesRegex(Problem, "notes folder is missing"):
            Brain(self.home)

    def test_second_program_waits_then_stops(self):
        with self.assertRaisesRegex(Problem, "Another Recallstead"):
            Brain(self.home, wait=0.1)

    def test_broken_settings(self):
        self.brain.close()
        (self.home / "brain/choices/settings.json").write_text("{oops")
        with self.assertRaisesRegex(Problem, "settings.json"):
            Brain(self.home)
        (self.home / "brain/choices/settings.json").unlink()
        self.open()


class SavingTest(BrainTest):
    def test_edit_keeps_history_and_unknown_lines(self):
        note = self.notes.create("Kiln", "one")
        path = self.file(note.id)
        path.write_text(path.read_text().replace("title: Kiln", "title: Kiln\nshelf height: 3  # cm"))
        self.notes.scan()
        base = self.notes.get(note.id)
        after, second = self.notes.edit(base, "two")
        self.assertIsNone(second)
        self.assertEqual(after.id, note.id)
        self.assertIn("shelf height: 3  # cm\n", path.read_text())
        self.assertIn(b"\none", self.notes.versions(note.id)[-1].read_bytes())
        back = self.notes.bring_back_words(note.id, len(self.notes.versions(note.id)))
        self.assertEqual(back.text, "one")

    def test_clash_keeps_both(self):
        base = self.notes.create("Glaze", "start", private=True)
        path = self.file(base.id)
        path.write_text(path.read_text().replace("start", "from elsewhere"))
        first, second = self.notes.edit(base, "from the console")
        self.assertEqual((first.text, second.text), ("from elsewhere", "from the console"))
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(self.shared_ids(), set())  # the copy is as private as the note
        self.assertEqual([(a, b.id) for a, b in self.notes.clashes()], [(base.id, second.id)])
        self.notes.settle(second.id, "second")
        self.assertEqual(self.notes.get(base.id).text, "from the console")
        self.assertEqual(self.notes.get(second.id).state, "archived")
        self.assertEqual(self.notes.clashes(), [])
        self.assertIn("from elsewhere", self.notes.versions(base.id)[-1].read_text())

    def test_no_clash_when_nothing_was_typed(self):
        base = self.notes.create("Glaze", "start")
        path = self.file(base.id)
        path.write_text(path.read_text().replace("start", "new"))
        note, second = self.notes.edit(base, "start")
        self.assertEqual((note.text, second), ("new", None))

    def test_change_during_the_save_is_not_overwritten(self):
        from recallstead import files
        note = self.notes.create("Glaze", "start")
        path = self.file(note.id)
        real = files.write_together

        def meddle(writes):
            if writes:
                path.write_text(path.read_text().replace("start", "quick outside edit"))
            return real(writes)

        with mock.patch("recallstead.files.write_together", meddle), self.assertRaisesRegex(Problem, "Nothing was saved"):
            self.notes.edit(note, "mine")
        self.assertIn("quick outside edit", path.read_text())

    def test_rename_and_move_keep_the_id(self):
        note = self.notes.create("Kiln", "x")
        self.notes.create("Oven", "y")
        self.assertEqual(self.notes.rename(note.id, "Oven").path, "Oven 2.md")
        moved = self.notes.move(note.id, "pottery/tests")
        self.assertEqual((moved.id, moved.path), (note.id, "pottery/tests/Oven 2.md"))
        self.reopen()
        self.assertEqual(self.notes.get(note.id).path, "pottery/tests/Oven 2.md")

    def test_odd_titles_become_safe_names(self):
        for title in ("../../escape", "/etc/passwd", "..", ".hidden", "a/b\\c", "x" * 400, "陶" * 200, "🏺", "tab\tnew\nline", "nul\0l", "CON", "'; DROP TABLE notes; --", "\u202eevil"):
            note = self.notes.create(title, "x")
            path = self.file(note.id)
            self.assertEqual(path.parent, self.folder)
            self.assertFalse(path.name.startswith("."))
        self.reopen()
        self.assertEqual((self.notes.notices, self.notes.problems), ([], []))
        self.assertEqual(self.notes.get(note.id).title, "\u202eevil")

    def test_paths_cannot_leave_the_folder(self):
        note = self.notes.create("Kiln", "x")
        os.symlink(self.root, self.folder / "link")
        for folder in ("..", "../x", "/tmp", "a/../../b", ".hidden", "link", "link/x", "a//b", "a\nb"):
            with self.assertRaises(Problem, msg=folder):
                self.notes.move(note.id, folder)
        self.assertEqual(self.notes.get(note.id).path, "Kiln.md")

    def test_broken_characters_are_refused(self):
        with self.assertRaisesRegex(Problem, "broken characters"):
            self.notes.create("Kiln", "\ud800")
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_facts(self):
        a = self.notes.create("A", "See [[n-other]] and [[n-more|that one]].", {
            "labels": ["pottery", "clay"], "collection": "tests", "due": "2030-04-01", "my.room": "kitchen", "links_to": ["n-x"], "created": "nonsense"})
        facts = a.facts()
        self.assertEqual(facts["label"], ["pottery", "clay"])
        self.assertEqual((facts["collection"], facts["due"], facts["my.room"]), ("tests", "2030-04-01", "kitchen"))
        self.assertEqual(facts["links_to"], ["n-x", "n-other", "n-more"])
        self.assertNotIn("created", facts)  # never guessed


class OutsideTest(BrainTest):
    """Things other programs do to the notes folder."""

    def only(self):
        self.notes.scan()
        rows = self.notes.rows()
        self.assertEqual(len(rows), 1)
        return self.notes.get(rows[0]["id"])

    def test_file_without_header(self):
        words = "# Science fair\n\nBring the volcano.\n"
        (self.folder / "fair.md").write_text(words)
        note = self.only()
        self.assertEqual((note.title, note.text), ("Science fair", words))
        self.assertTrue((self.folder / "fair.md").read_text().startswith("---\nformat: 1\nid: n-"))
        self.assertEqual(self.notes.versions(note.id)[0].read_text(), words)  # as it was

    def test_header_of_another_program(self):
        (self.folder / "x.md").write_text("---\ntags: [a]\naliases:\n  - b\n---\nwords")
        note = self.only()
        self.assertEqual(note.header.lines[:3], ["tags: [a]", "aliases:", "  - b"])
        self.assertEqual((note.title, note.text), ("x", "words"))

    def test_outside_edit_goes_to_history(self):
        note = self.notes.create("Kiln", "old words")
        path = self.file(note.id)
        path.write_text(path.read_text().replace("old", "new"))
        self.assertEqual(self.only().text, "new words")
        self.assertIn("old words", self.notes.versions(note.id)[-1].read_text())

    def test_quick_edit_of_the_same_size_is_noticed(self):
        note = self.notes.create("Kiln", "aaa")
        path = self.file(note.id)
        info = path.stat()
        path.write_text(path.read_text().replace("aaa", "bbb"))
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
        self.assertEqual(self.only().text, "bbb")

    def test_duplicate_id(self):
        note = self.notes.create("Kiln", "x", private=True)
        path = self.file(note.id)
        copy = self.folder / "A copy.md"
        copy.write_text(path.read_text().replace("keep_from_assistant: true\n", ""))
        wait_for_new_time(copy)  # even with an older date, the known file keeps its id
        self.reopen()
        self.assertEqual(self.notes.get(note.id).path, "Kiln.md")
        self.assertEqual(len(self.notes.rows()), 2)
        self.assertIn(note.id, self.notes.notices[0])
        self.assertEqual(self.shared_ids(), set())  # the copy keeps the mark

    def test_two_new_files_with_one_id(self):
        for name in ("b.md", "a.md"):
            (self.folder / name).write_text(f"---\nformat: 1\nid: n-same\ntitle: {name}\nadded: 2030-01-01\n---\n")
        wait_for_new_time(self.folder / "b.md")
        self.notes.scan()
        self.assertEqual(self.notes.get("n-same").path, "b.md")  # the newer file got a new id

    def test_dangerous_id_is_replaced(self):
        (self.folder / "x.md").write_text("---\nformat: 1\nid: ../../../evil\ntitle: X\nadded: 2030-01-01\n---\nw")
        self.assertRegex(self.only().id, r"^n-[0-9a-f]{8}$")

    def test_moved_and_edited_elsewhere(self):
        note = self.notes.create("Kiln", "x")
        (self.folder / "sub").mkdir()
        os.rename(self.file(note.id), self.folder / "sub" / "New name.md")
        moved = self.only()
        self.assertEqual((moved.id, moved.path), (note.id, "sub/New name.md"))

    def test_lost_header_is_recognised(self):
        note = self.notes.create("Kiln", "same words", private=True)
        self.file(note.id).write_text("same words")
        self.assertEqual(self.only().id, note.id)
        self.file(note.id).unlink()
        (self.folder / "other.md").write_text("same words")  # moved too
        self.assertEqual(self.only().id, note.id)
        self.assertEqual(self.shared_ids(), set())

    def test_deleted_file_goes_to_the_archive_list(self):
        note = self.notes.create("Kiln", "words", {"labels": ["clay"]})
        self.file(note.id).unlink()
        self.notes.scan()
        self.assertEqual([r["id"] for r in self.notes.rows(archived=True)], [note.id])
        self.assertEqual(self.brain.search("words"), [])
        back = self.notes.bring_back(note.id)
        self.assertEqual((back.id, back.text, back.state), (note.id, "words", "active"))

    def test_file_that_returns_by_itself(self):
        note = self.notes.create("Kiln", "words")
        path = self.file(note.id)
        os.rename(path, self.root / "away")
        self.notes.scan()
        os.rename(self.root / "away", path)
        self.assertEqual(self.only().id, note.id)

    def test_things_that_are_not_notes(self):
        secret = self.root / "secret.md"
        secret.write_text("outside")
        os.symlink(secret, self.folder / "link.md")
        os.symlink(self.root, self.folder / "linked folder")
        os.mkfifo(self.folder / "pipe.md")
        (self.folder / "photo.jpg").write_bytes(b"\xff")
        (self.folder / "bad.md").write_bytes(b"\xff\xfe\x00broken")
        (self.folder / "future.md").write_text("---\nformat: 2\nid: n-1\n---\nx")
        with open(os.fsencode(self.folder) + b"/name\xff.md", "wb") as handle:
            handle.write(b"x")
        (self.folder / "line\nbreak.md").write_text("x")
        (self.folder / ".hidden.md").write_text("x")
        before = (self.folder / "future.md").read_bytes()
        self.reopen()
        self.assertEqual(self.notes.rows(), [])
        self.assertEqual(len(self.notes.problems), 8)
        self.assertEqual((self.folder / "future.md").read_bytes(), before)
        self.assertEqual(secret.read_text(), "outside")

    def test_note_that_becomes_unreadable_is_not_lost_or_shared(self):
        note = self.notes.create("Kiln", "words")
        path = self.file(note.id)
        path.write_bytes(b"\xff\xff")
        self.assertEqual(self.shared_ids(), set())
        self.assertEqual(path.read_bytes(), b"\xff\xff")
        self.assertEqual(self.notes._row(note.id)["state"], "active")

    def test_archive_line_dropped_elsewhere_is_put_back(self):
        note = self.notes.create("Kiln", "words")
        self.notes.archive(note.id)
        path = self.file(note.id)
        path.write_text(path.read_text().replace("archived: true\n", ""))
        self.notes.scan()
        self.assertEqual(self.notes.get(note.id).state, "archived")
        self.assertEqual(self.shared_ids(), set())


class DeleteTest(BrainTest):
    def test_archive_and_back(self):
        note = self.notes.create("Kiln", "words")
        self.brain.archive([note.id])
        self.assertEqual((self.brain.search("words"), self.shared_ids()), ([], set()))
        self.assertTrue(self.file(note.id).exists())
        self.brain.undo(self.last_activity())
        self.assertEqual(self.shared_ids(), {note.id})

    def test_delete_forever_leaves_no_trace(self):
        word = "zanzibarblue"
        note = self.notes.create("Kiln", f"{word} one")
        self.notes.edit(note, f"{word} two")
        self.brain.search(word)
        plan = self.notes.plan_delete([note.id])
        self.assertTrue(any("1 earlier version" in line for line in plan[0][1]))
        self.brain.delete_forever(plan)
        self.brain.close()
        for path in self.home.rglob("*"):
            if path.is_file():
                self.assertNotIn(word.encode(), path.read_bytes(), path)
        self.open()
        with self.assertRaises(Problem):
            self.notes.get(note.id)

    def test_plan_is_refused_if_the_note_changed(self):
        note = self.notes.create("Kiln", "words")
        plan = self.notes.plan_delete([note.id])
        self.notes.edit(note, "more")
        with self.assertRaisesRegex(Problem, "Nothing was deleted"):
            self.brain.delete_forever(plan)
        self.assertEqual(self.notes.get(note.id).text, "more")

    def test_names_are_not_reused_against_you(self):
        # Another file took the name of a deleted note. It must survive.
        note = self.notes.create("Kiln", "words")
        plan = self.notes.plan_delete([note.id])
        self.file(note.id).write_text("---\nformat: 1\nid: n-new\ntitle: Kiln\nadded: 2030-01-01\n---\nother")
        self.brain.delete_forever(plan)
        self.assertTrue((self.folder / "Kiln.md").exists())


class CrashTest(BrainTest):
    def test_edit(self):
        note = self.notes.create("Kiln", "old")

        def check(brain):
            self.assertIn(brain.notes.get(note.id).text, ("old", "new"))
            self.assertEqual(len(brain.notes.rows()), 1)
            if brain.notes.get(note.id).text == "new":
                self.assertTrue(any(p.read_text().endswith("old") for p in brain.notes.versions(note.id)))

        self.crash_everywhere(lambda brain: brain.notes.edit(note, "new"), check)

    def test_create(self):
        def check(brain):
            self.assertIn([n.text for n in brain.notes.active()], ([], ["words"]))
        self.crash_everywhere(lambda brain: brain.notes.create("Kiln", "words"), check)

    def test_rename(self):
        note = self.notes.create("Kiln", "words")

        def check(brain):
            self.assertEqual([(n.id, n.text) for n in brain.notes.active()], [(note.id, "words")])
        self.crash_everywhere(lambda brain: brain.notes.rename(note.id, "Oven"), check)

    def test_mark_and_unmark_fail_on_the_private_side(self):
        note = self.notes.create("Kiln", "words")

        def unmark(brain):
            brain.notes.set_mark(note.id)
            os.write(marked, b"x")
            brain.notes.clear_mark(note.id)
            os.write(cleared, b"x")

        import tempfile
        with tempfile.TemporaryFile() as a, tempfile.TemporaryFile() as b:
            marked, cleared = a.fileno(), b.fileno()
            seen = [0, 0]

            def check(brain):
                now = [os.fstat(marked).st_size, os.fstat(cleared).st_size]
                if now[0] > seen[0] and now[1] == seen[1]:
                    row = brain.privacy.has("note", note.id)
                    self.assertEqual(bool(brain.notes_for_assistant()), not row)
                seen[:] = now
            self.crash_everywhere(unmark, check)

    def test_delete_is_finished_after_a_crash(self):
        note = self.notes.create("Kiln", "words")
        self.notes.edit(note, "zanzibarblue")

        def check(brain):
            left = [p for p in self.home.rglob("*") if p.is_file() and b"zanzibarblue" in p.read_bytes()]
            if brain.notes._row(note.id):
                self.assertEqual(brain.notes.get(note.id).text, "zanzibarblue")
            else:
                self.assertEqual(left, [])
        self.crash_everywhere(lambda brain: brain.delete_forever(brain.notes.plan_delete([note.id])), check)


if __name__ == "__main__":
    unittest.main()
