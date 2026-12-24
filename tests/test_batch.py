"""Many notes at once: whole groups or nothing, and few waits for the disk."""

import os
from pathlib import Path
from unittest import mock

from recallstead import files
from recallstead.errors import Problem
from recallstead.records import Records
from tests.helper import SOURCE, BrainTest, item


class DiskOrder:
    """Watches the order of disk steps, as a power cut would punish it.

    - a file gets its name only after its contents were forced to disk
    - an old version is safe in history before the note is replaced
    - the records say "done" only after every folder was forced to disk
    """

    def __init__(self):
        self.forced, self.waiting, self.commits, self.waits = set(), set(), 0, 0

    def __enter__(self):
        real = {name: getattr(os, name) for name in ("fsync", "link", "replace", "mkdir", "unlink", "rmdir")}

        def fsync(fd):
            path = os.readlink(f"/proc/self/fd/{fd}")
            self.forced.add(path)
            self.waiting.discard(path)
            self.waits += 1

        def named(act):
            def wrapper(source, target, **more):
                assert str(source) in self.forced, f"{target} got its name too early"
                if "/notes/" in str(target):
                    assert not [p for p in self.waiting if "/history" in p], "the old version was not safe yet"
                act(source, target, **more)
                self.waiting.add(str(Path(target).parent))
            return wrapper

        def changed(act):
            def wrapper(path, *args, **more):
                act(path, *args, **more)
                if os.path.isabs(path):
                    self.waiting = {p for p in self.waiting if p != str(path)} | {str(Path(path).parent)}
            return wrapper

        def commit(records):
            assert not self.waiting, f"recorded before these were safe: {self.waiting}"
            self.commits += 1
            real_commit(records)

        real_commit = Records._commit
        fakes = {"fsync": fsync, **{n: named(real[n]) for n in ("link", "replace")}, **{n: changed(real[n]) for n in ("mkdir", "unlink", "rmdir")}}
        self.patches = [mock.patch.object(os, name, fake) for name, fake in fakes.items()] + [mock.patch.object(Records, "_commit", commit)]
        for patch in self.patches:
            patch.start()
        return self

    def __exit__(self, *_):
        for patch in self.patches:
            patch.stop()


class _Batch(BrainTest):
    def setUp(self):
        super().setUp()
        (self.root / "f").write_bytes(b"\0photo")
        self.photo = [{"name": "p.jpg", "type": "image/jpeg", "bytes": 6, "file": "f"}]

    def small_groups(self):
        patch = mock.patch("recallstead.notes.GROUP", 2)
        patch.start()
        self.addCleanup(patch.stop)

    def ready_mix(self):
        """One note to update, and four new items, two of them with files."""
        self.take(item("u", text="old"))
        self.accept_one()
        self.take(item("u", text="new"), *[item(f"n{i}", text=f"fresh {i}", attachments=self.photo * (i % 2)) for i in range(4)], files_root=self.root)
        return self.tray_ids()

    def texts(self, brain):
        return sorted(note.text for note in brain.notes.active())

    ALL = ["fresh 0", "fresh 1", "fresh 2", "fresh 3", "new"]


class BatchTest(_Batch):
    def test_order_of_disk_steps(self):
        with DiskOrder():
            self.accept_and_undo()
            (self.folder / "outside.md").write_text("no header")
            (self.folder / "outside 2.md").write_text("no header either")
            self.notes.scan()
            self.brain.delete_forever(self.notes.plan_delete([row["id"] for row in self.notes.rows()]))
        self.assertEqual(self.notes.rows(), [])

    def accept_and_undo(self):
        ids = self.ready_mix()
        self.assertEqual(self.intake.accept(ids), (ids, []))
        self.assertEqual(self.texts(self.brain), self.ALL)
        accepted = self.last_activity()
        self.brain.archive([row["id"] for row in self.notes.rows()])
        self.assertEqual(self.brain.undo(self.last_activity()), (5, []))
        self.assertEqual(self.brain.undo(accepted), (5, []))
        self.assertEqual(self.texts(self.brain), ["old"])

    def test_many_items_need_few_waits(self):
        for start in range(0, 200, 100):
            self.take(*[item(f"i{i}", text=f"words {i}") for i in range(start, start + 100)])
        ids, seen = self.tray_ids(), []
        with DiskOrder() as disk:
            done, left = self.intake.accept(ids, progress=lambda count, total: seen.append((count, total)))
        self.assertEqual((len(done), left), (200, []))
        self.assertLess(disk.commits, 10)
        self.assertLess(disk.waits, 200 * 7 + 20)
        self.assertEqual(seen[-1], (200, 200))
        self.assertEqual(len(self.brain.search("words", limit=300)), 200)

    def test_same_titles_and_repeated_ids_in_one_batch(self):
        self.take(item("a", text="a", title="Club"), item("b", text="b", title="Club 2"), item("c", text="c", title="Club"))
        ids = self.tray_ids()
        self.assertEqual(self.intake.accept(ids + ids)[1], [])
        self.assertEqual(self.texts(self.brain), ["a", "b", "c"])

    def test_items_about_each_other_in_one_batch(self):
        self.take(item("a"), item("b"), item("c"))
        first, second, third = self.tray_ids()
        done, left = self.intake.accept([second, third, first], moved=True)
        self.assertEqual(done, [second, third])  # b takes the place of a; then a no longer waits
        self.assertEqual([tray_id for tray_id, _ in left], [first])

    def test_one_changed_note_does_not_stop_the_rest(self):
        ids = self.ready_mix()
        path = next(self.folder.glob("*.md"))
        real = files.write_together

        def meddle(writes):
            if len(writes) > 3:
                path.write_text(path.read_text().replace("old", "edited elsewhere"))
            return real(writes)

        with mock.patch("recallstead.files.write_together", meddle):
            done, left = self.intake.accept(ids)
        self.assertEqual((len(done), len(left)), (4, 1))
        self.assertEqual(self.texts(self.brain), ["fresh 0", "fresh 1", "fresh 2", "fresh 3"])
        self.notes.scan()
        self.assertIn("edited elsewhere", self.texts(self.brain))
        self.assertEqual(len(self.tray_ids()), 1)  # the update waits again
        self.assertEqual(self.brain.undo(self.last_activity()), (4, []))

    def test_full_disk_in_a_group_is_finished_by_the_next_call(self):
        ids = self.ready_mix()
        with mock.patch("recallstead.files._write_temp", side_effect=OSError(28, "No space left on device")), self.assertRaises(OSError):
            self.intake.accept(ids)
        self.assertEqual(self.texts(self.brain), ["old"])
        self.assertEqual(list(self.home.rglob(".recallstead-*")), [])
        self.intake.accept([])
        self.assertEqual(self.texts(self.brain), self.ALL)

    def test_archive_says_what_is_wrong_before_it_starts(self):
        note = self.notes.create("A", "a")
        with self.assertRaises(Problem):
            self.brain.archive([note.id, "n-none"])
        self.assertEqual(self.notes.get(note.id).state, "active")

    def test_many_files_from_outside_with_a_marked_pair(self):
        text = "---\nformat: 1\nid: n-twin\ntitle: T\nadded: 2030-01-01\nkeep_from_assistant: true\n---\nx"
        (self.folder / "a.md").write_text(text)
        (self.folder / "b.md").write_text(text.replace("keep_from_assistant: true\n", ""))
        os.utime(self.folder / "a.md", (1, 1))
        self.assertEqual(self.shared_ids(), set())
        self.assertEqual(len(self.notes.rows()), 2)


class BatchCrashTest(_Batch):
    """Stops at every disk step, also between groups. A group here is two notes."""

    def setUp(self):
        super().setUp()
        self.small_groups()

    def test_accept(self):
        ids = self.ready_mix()
        seen = set()

        def check(brain):
            texts, waiting = self.texts(brain), len(brain.intake.tray())
            self.assertIn(waiting, (5, 3, 1, 0))  # whole groups
            seen.add(waiting)
            self.assertEqual(len(texts), 5 - waiting if waiting < 5 else 1)
            self.assertEqual(brain.notes.problems, [])
            if waiting == 5:
                self.assertEqual(texts, ["old"])
                return
            self.assertIn("new", texts)
            line = brain.records.one("SELECT max(id) FROM activity WHERE action = 'accepted'")[0]
            self.assertEqual(brain.undo(line), (5 - waiting, []))
            self.assertEqual((self.texts(brain), len(brain.intake.tray())), (["old"], 5))
        self.crash_everywhere(lambda brain: brain.intake.accept(ids), check)
        self.assertEqual(seen, {5, 3, 1, 0})

    def test_undo(self):
        self.intake.accept(self.ready_mix())
        line = self.last_activity()

        def check(brain):
            if not brain.records.one("SELECT undone FROM activity WHERE id = ?", line)[0]:
                self.assertEqual(brain.undo(line)[1], [])
            self.assertEqual((self.texts(brain), len(brain.intake.tray())), (["old"], 5))
        self.crash_everywhere(lambda brain: brain.undo(line), check)

    def make_notes(self):
        return [self.notes.create(f"N{i}", f"zanzibar {i}").id for i in range(5)]

    def test_archive(self):
        ids = self.make_notes()

        def check(brain):
            row = brain.records.one("SELECT max(id) FROM activity WHERE action = 'archived'")[0]
            hidden = len(brain.notes.rows(archived=True))
            self.assertEqual(hidden + len(brain.notes.rows()), 5)
            if hidden:
                self.assertEqual(brain.undo(row)[1], [])  # whatever was archived has a line
                self.assertEqual(len(brain.notes.rows()), 5)
        self.crash_everywhere(lambda brain: brain.archive(ids), check)

    def test_undo_of_archive(self):
        ids = self.make_notes()
        self.notes.rename(ids[0], "Other")
        self.brain.archive(ids)
        line = self.last_activity()

        def check(brain):
            if not brain.records.one("SELECT undone FROM activity WHERE id = ?", line)[0]:
                self.assertEqual(brain.undo(line)[1], [])
            self.assertEqual(len(brain.notes.rows()), 5)
        self.crash_everywhere(lambda brain: brain.undo(line), check)

    def test_delete(self):
        ids = self.make_notes()

        def check(brain):
            left = [p for p in (self.home / "brain").rglob("*") if p.is_file() and b"zanzibar" in p.read_bytes()]
            self.assertIn((len(brain.notes.rows()), bool(left)), ((5, True), (0, False)))
        self.crash_everywhere(lambda brain: brain.delete_forever(brain.notes.plan_delete(ids)), check)

    def test_many_edits_from_outside(self):
        ids = self.make_notes()
        for note_id in ids:  # the headers are gone, and the words are new
            self.file(note_id).write_text(f"new words of {note_id}")

        def action(brain):
            for note_id in ids:
                path = self.folder / f"N{ids.index(note_id)}.md"
                path.write_text(f"newer words of {note_id}")
            brain.notes.scan()

        def check(brain):
            self.assertEqual({row["id"] for row in brain.notes.rows()}, set(ids))
            for note_id in ids:
                self.assertIn(f"words of {note_id}", brain.notes.get(note_id).text)
                self.assertTrue(any("zanzibar" in path.read_text() for path in brain.notes.versions(note_id)))
        self.crash_everywhere(action, check)
