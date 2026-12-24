"""The map file, both logics, what the screen shows, and changing safely."""

import json
import random
import unittest
from datetime import date, timedelta
from unittest import mock

from recallstead import map_samples, mapfile
from recallstead.errors import Problem
from recallstead.mapfile import MapProblem
from recallstead.modules import SHIPPED
from tests.module_helper import MODULES, ModuleTest, needs_box
from tests.test_connectors import load

first = load(SHIPPED / "map-logic" / "main.py")
second = load(MODULES / "second-logic" / "main.py")

MAP = """format = 1
[[group]]
id = "g1"
name = "Pottery"
question = "Which kind of test?"
color = "blue"
all = [ { field = "label", is = "pottery" } ]
none = [ { field = "label", is = "finished" } ]

[[group]]
id = "g2"
name = "Recent tests"
parent = "g1"
all = [ { field = "created", within_days = 90 } ]

[[group]]
id = "g3"
name = "Kitchen or garden"
any = [
  { field = "my.room", is = "kitchen" },
  { field = "my.room", is = "garden" },
]

[[filter]]
id = "f1"
name = "From my folder"
all = [ { field = "source", is = "my-folder" } ]

[filing]
suggest_split_after = 7
"""


def judge_first(request):
    today, answers = date.fromisoformat(request["today"]), {}
    for note in request["notes"]:
        found = first.place(request["map"]["groups"], note["facts"], today)
        found.update({f["id"]: first.judge(f, note["facts"], today) for f in request["map"]["filters"]})
        answers.update({(note["id"], box): (a, rule) for box, (a, rule, _) in found.items()})
    return answers


def judge_second(request):
    return {(a["note"], a["group"]): (a["answer"], a["rule"]) for a in second.judge(request)}


class MapFileTest(unittest.TestCase):
    def refuse(self, old, new, line, says):
        self.assertIn(old, MAP)
        with self.assertRaises(MapProblem, msg=new) as caught:
            mapfile.read(MAP.replace(old, new, 1))
        self.assertTrue(any(says in say and (line is None or number == line) for number, say in caught.exception.lines), caught.exception.lines)

    def test_the_example_from_the_design(self):
        found = mapfile.read(MAP)
        self.assertEqual([g["id"] for g in found["groups"]], ["g1", "g2", "g3"])
        self.assertEqual((found["split_after"], len(mapfile.rules_of(found["groups"][0]))), (7, 2))

    def test_the_line_and_the_problem_are_named(self):
        self.refuse('id = "g2"', 'id = "g1"', 11, "used twice")
        self.refuse('id = "f1"', 'id = "g1"', 25, "used twice")
        self.refuse('parent = "g1"', 'parent = "gone"', 13, "not a group")
        self.refuse('parent = "g1"', 'parent = "g2"', 13, "inside itself")
        self.refuse('parent = "g1"', 'parent = "f1"', 13, "not a group")
        self.refuse('field = "my.room", is = "garden"', 'field = "room", is = "garden"', 21, "my.")
        self.refuse("within_days = 90", "within = 90", 14, "within")
        self.refuse("within_days = 90", 'within_days = "90"', 14, "whole number")
        self.refuse('field = "created", within_days', 'field = "label", within_days', 14, "not a date")
        self.refuse(', is = "finished"', "", 8, "exactly one test")
        self.refuse('is = "finished"', 'is = "finished", contains = "x"', 8, "exactly one test")
        self.refuse('is = "finished"', 'is = " "', 8, "empty")
        self.refuse('is = "finished"', 'exists = "yes"', 8, "exists")
        self.refuse('is = "finished"', 'is = "finished", if_missing = "yes"', 8, "if_missing")
        self.refuse('is = "finished"', "one_of = []", 8, "one_of")
        self.refuse('is = "finished"', "near.distance = 5", 8, "near.distance")
        self.refuse('color = "blue"', 'color = "blue; url(x)"', 6, "color")
        self.refuse('color = "blue"', 'colour = "blue"', 6, "colour")
        self.refuse("format = 1", "format = 2", None, "format")
        self.refuse("suggest_split_after = 7", "suggest_split_after = 0", 29, "suggest_split_after")
        self.refuse("[filing]", "[filling]", 29, "filling")
        self.refuse("name = \"Pottery\"\n", "", 2, "name")
        self.refuse("[[group]]", "[[group", None, "TOML")
        self.refuse('all = [ { field = "source", is = "my-folder" } ]', "", 26, "at least one rule")

    def test_a_longer_loop(self):
        text = "format = 1\n" + "".join(f'[[group]]\nid = "a{n}"\nname = "x"\nparent = "a{(n + 1) % 3}"\n' for n in range(3))
        with self.assertRaises(MapProblem) as caught:
            mapfile.read(text)
        self.assertEqual([line for line, _ in caught.exception.lines], [5, 9, 13])

    def test_values_are_read_kindly(self):
        text = 'format = 1\n[[group]]\nid = "a"\nname = "x"\nall = [ {field = "due", before = 2030-03-01}, {field = "my.done", is = true}, {field = "my.size", one_of = [1, 2]} ]'
        self.assertEqual([r["value"] for _, r in mapfile.rules_of(mapfile.read(text)["groups"][0])], ["2030-03-01", "true", ["1", "2"]])

    def test_odd_files_never_crash(self):
        rng = random.Random(4)
        pieces = ["group", "[[group]]", "[group]", "=", "id", '"g1"', "[", "]", "{", "}", "all", "field", "is", "1", "true", "\n", ",", "2030-01-01", "filter = 5", "filing = 1", 'parent = ["x"]', "format = 1"]
        for _ in range(3000):
            text = "format = 1\n" + " ".join(rng.choice(pieces) for _ in range(rng.randrange(12)))
            try:
                mapfile.read(text)
            except MapProblem:
                pass
            mapfile.extra_tests_used(text)
            lines = MAP.split("\n")
            lines[rng.randrange(len(lines))] = rng.choice(pieces)
            try:
                mapfile.read("\n".join(lines))
            except MapProblem:
                pass


class TwoLogicsTest(unittest.TestCase):
    """Two logics, written in different ways, must agree on everything."""

    FIELDS = {
        "label": ["pottery", "Pottery ", "finished", "\uff30ottery", "old  one", "Old one", "straße", "STRASSE"], "collection": ["tests", "Tests", "x"], "source": ["my-folder", "mail"],
        "type": ["note", "list"], "title": ["Kiln  test", "kiln", "Old list"], "text": ["The blue\nglaze cracked", "glaze", "", "  "], "links_to": ["n-1", "n-2"],
        "added": None, "created": None, "updated": None, "due": None, "my.room": ["kitchen", "Garden", "2030-03-01", "2030-02-30", "2030-03-09T10:00", "20300309"], "my.size": ["1", "true"],
    }

    def day(self, rng):
        return (date(2030, 3, 10) + timedelta(days=rng.choice([-400, -31, -30, -7, -1, 0, 1, 7, 30, 400]))).isoformat()

    def value(self, rng, field):
        return self.day(rng) if self.FIELDS[field] is None else rng.choice(self.FIELDS[field])

    def rule(self, rng):
        field = rng.choice(list(self.FIELDS))
        dates = self.FIELDS[field] is None
        tests = ["is", "is_not", "one_of", "exists"] + (["before", "after", "within_days"] if dates or field.startswith("my.") else []) + ([] if dates else ["contains"])
        test = rng.choice(tests)
        value = {
            "exists": lambda: rng.random() < 0.5, "within_days": lambda: rng.choice([0, 1, 7, 30, 100_000]), "one_of": lambda: [self.value(rng, field) or "x" for _ in range(rng.randrange(1, 4))],
            "before": lambda: self.day(rng), "after": lambda: self.day(rng), "contains": lambda: rng.choice(["a", "glaze", "KILN", "o", "blue glaze"]),
        }.get(test, lambda: self.value(rng, field).strip() or "x")()
        return {"field": field, "test": test, "value": value, "if_missing": rng.choice([None, None, "no", "not-sure"]) if test != "exists" else None}

    def random_map(self, rng):
        groups = []
        for number in range(rng.randrange(1, 9)):
            parent = rng.choice([None] + [g["id"] for g in groups])
            groups.append({"id": f"g{number}", "name": f"G{number}", "parent": parent, **{part: [self.rule(rng) for _ in range(rng.choice([0, 0, 1, 2]))] for part in mapfile.LISTS}})
        rng.shuffle(groups)  # a parent may come later in the file
        filters = [{"id": f"f{n}", "name": "F", "all": [self.rule(rng)], "any": [self.rule(rng) for _ in range(rng.randrange(3))], "none": []} for n in range(rng.randrange(3))]
        return {"groups": groups, "filters": filters}

    def random_note(self, rng, number):
        facts = {}
        for field in self.FIELDS:
            if rng.random() < 0.6:
                facts[field] = [self.value(rng, field) for _ in range(rng.randrange(4))] if field in ("label", "links_to") else self.value(rng, field)
        return {"id": f"n-{number}", "facts": facts}

    def test_thousands_of_random_notes_and_rules(self):
        rng, count, seen = random.Random(2030), 0, set()
        for _ in range(500):
            request = {"today": "2030-03-10", "map": self.random_map(rng), "notes": [self.random_note(rng, n) for n in range(40)]}
            one, two = judge_first(request), judge_second(request)
            self.assertEqual(len(one), 40 * (len(request["map"]["groups"]) + len(request["map"]["filters"])))
            if one != two:
                key = next(k for k in one if one[k] != two[k])
                self.fail(f"{key}: {one[key]} and {two[key]}\n{json.dumps(request['map'], indent=1)}\n{next(n for n in request['notes'] if n['id'] == key[0])}")
            count += len(one)
            seen |= {answer for answer, _ in one.values()}
        self.assertGreater(count, 80_000)
        self.assertEqual(seen, {"in", "out", "not-sure"})

    def test_the_samples_written_by_hand(self):
        map_ = mapfile.read(map_samples.MAP)
        for judge in (judge_first, judge_second):
            found = judge({"today": map_samples.TODAY, "map": map_, "notes": map_samples.NOTES})
            for note, expected in map_samples.EXPECTED.items():
                self.assertEqual([found[note, box][0] for box in map_samples.BOXES], expected, (judge, note))

    def test_the_comparison_can_see_a_mistake(self):
        """Control: with one wrong default, the same random notes must show a difference."""
        with mock.patch.object(first, "REAL_LIFE_DATES", ("created",)):
            with self.assertRaises(AssertionError):
                self.test_thousands_of_random_notes_and_rules()


class ViewTest(ModuleTest):
    def setUp(self):
        super().setUp()
        self.map = self.brain.map
        recent, old = (date.today() - timedelta(days=5)).isoformat(), (date.today() - timedelta(days=200)).isoformat()
        make = lambda title, **fields: self.notes.create(title, "words", fields).id
        self.new = make("New kiln test", labels=["Pottery"], created=recent, source="my-folder")
        self.old = make("Old kiln test", labels=["pottery"], created=old, **{"my.room": "garden"})
        self.undated = make("Kiln test without a date", labels=["pottery"])
        self.done = make("Done", labels=["pottery", "finished"], created=recent)
        self.loose = make("Loose", source="my-folder")
        self.hidden = make("Hidden", labels=["pottery"], keep_from_assistant=True)
        self.gone = make("Archived", labels=["pottery"])
        self.notes.archive(self.gone)

    def group(self, view, box):
        return next(g for g in view["groups"] if g["id"] == box)

    def test_no_map_yet(self):
        view = self.map.view()
        self.assertEqual((view["groups"], view["next"], len(view["nowhere"])), ([], [], 5))

    def test_where_notes_show(self):
        before = {p: p.read_bytes() for p in self.folder.rglob("*")}
        self.map.apply(MAP)
        view = self.map.view()
        self.assertEqual(self.group(view, "g1")["count"], 3)
        self.assertEqual(set(self.group(view, "g1")["notes"]), {self.old, self.undated})  # the new one shows further in
        self.assertEqual(self.group(view, "g2")["notes"], [self.new])
        self.assertEqual(self.group(view, "g3")["notes"], [self.old])
        self.assertEqual((view["not_sure"], set(view["nowhere"])), ([], {self.done, self.loose}))
        self.assertNotIn(self.hidden, json.dumps(view))
        self.assertEqual({p: p.read_bytes() for p in self.folder.rglob("*")}, before)

    def test_steps_narrow(self):
        self.map.apply(MAP)
        self.assertEqual({s["id"]: s["count"] for s in self.map.view()["next"]}, {"g1": 3, "g2": 1, "g3": 1, "f1": 2})
        view = self.map.view(["g1"])
        self.assertEqual((set(view["notes"]), {s["id"]: s["count"] for s in view["next"]}), ({self.new, self.old, self.undated}, {"g2": 1, "g3": 1, "f1": 1}))
        view = self.map.view(["g1", "f1"])
        self.assertEqual((view["notes"], [s["id"] for s in view["next"]]), ([self.new], ["g2"]))
        self.assertEqual(self.map.view(["g3", "f1"])["notes"], [])
        view = self.map.view(["g2"])
        self.assertEqual((view["notes"], [n["note"] for n in view["not_sure"]]), ([self.new], [self.undated]))
        self.assertIn("no created date", view["not_sure"][0]["reasons"][0])
        with self.assertRaises(Problem):
            self.map.view(["nothing"])

    def test_not_sure_yet(self):
        self.map.apply('format = 1\n[[group]]\nid = "a"\nname = "Recent"\nall = [ { field = "created", within_days = 90 } ]')
        view = self.map.view()
        self.assertEqual({n["note"] for n in view["not_sure"]}, {self.undated, self.loose})
        self.assertEqual(view["nowhere"], [self.old])

    def test_headings(self):
        self.map.apply('format = 1\n[[group]]\nid = "h"\nname = "Things"\n[[group]]\nid = "a"\nname = "Pots"\nparent = "h"\nall = [ { field = "label", is = "pottery" } ]\n[[group]]\nid = "b"\nname = "Pots"\n[filing]\nsuggest_split_after = 2')
        view = self.map.view()
        heading = self.group(view, "h")
        self.assertEqual((heading["heading"], heading["count"], heading["notes"]), (True, 4, []))
        self.assertEqual((self.group(view, "a")["shown_name"], self.group(view, "a")["split"], self.group(view, "b")["count"]), ("Pots (in Things)", True, 0))
        self.assertEqual(len(self.map.view(["h"])["notes"]), 4)

    def test_why(self):
        self.map.apply(MAP)
        why = self.map.why(self.new, "g1")
        self.assertEqual((why["answer"], why["rule"]), ("in", "must fit: label is pottery"))
        why = self.map.why(self.done, "g1")
        self.assertEqual((why["answer"], why["rule"], why["reason"]), ("out", "must not fit: label is finished", "Its label is finished."))
        self.assertIn("inside Pottery", self.map.why(self.done, "g2")["reason"])
        self.assertEqual(self.map.why(self.undated, "g2")["answer"], "not-sure")
        self.assertIn("kept from the assistant", self.map.why(self.hidden, "g1")["reason"])
        self.assertIn("archive", self.map.why(self.gone, "g1")["reason"])

    def test_try_apply_undo(self):
        moves = {m["note"]: m for m in self.map.try_out(MAP)}
        self.assertEqual(moves[self.new]["enters"], ["Pottery", "Recent tests"])
        self.assertEqual(moves[self.new]["leaves"], ["Not in any group"])
        self.assertNotIn(self.loose, moves)
        self.assertFalse(self.map.path.exists())
        self.map.apply(MAP)
        other = MAP.replace('is = "finished"', 'is = "nothing"')
        self.assertEqual(self.map.try_out(other), [{"note": self.done, "leaves": ["Not in any group"], "enters": ["Pottery", "Recent tests"]}])
        self.map.apply(other)
        with self.assertRaisesRegex(Problem, "already use"):
            self.map.apply(other)
        self.map.undo()
        self.assertEqual(self.map.text(), MAP)
        self.map.undo()
        self.assertEqual(self.map.text(), other)
        with self.assertRaises(MapProblem):
            self.map.apply(MAP.replace("format = 1", "format = 9"))
        self.assertEqual(self.map.text(), other)

    def test_the_first_map_can_be_undone(self):
        with self.assertRaises(Problem):
            self.map.undo()
        self.map.apply(MAP)
        self.map.undo()
        self.assertEqual(self.map.view()["groups"], [])

    def test_a_map_edited_elsewhere(self):
        self.map.apply(MAP)
        self.map.path.write_text(MAP.replace("Pottery", "Clay"))
        self.assertEqual(self.group(self.map.view(), "g1")["name"], "Clay")
        self.map.undo()
        self.assertEqual(self.map.text(), MAP)
        for broken in (b"format = ", b"\xff", MAP.replace("within_days", "around").encode()):
            self.map.path.write_bytes(broken)
            view = self.map.view()
            self.assertEqual(self.group(view, "g1")["name"], "Pottery")
            self.assertIn("last good map", view["problem"])
        self.map.undo()  # it is broken and about to be replaced, but may be hours of work
        self.assertIn(MAP.replace("within_days", "around"), [p.read_text() for p in self.map.history.glob("set-aside-*")])
        self.map.undo()
        self.map.path.unlink()
        self.assertIn("gone", self.map.view()["problem"])
        self.map.apply(MAP)
        self.assertIsNone(self.map.view()["problem"])

    def test_crashes_while_applying(self):
        self.map.apply(MAP)
        other = MAP.replace("Pottery", "Clay")

        def check(brain):
            self.assertIn(brain.map.text(), (MAP, other))
        self.crash_everywhere(lambda brain: (brain.map.apply(other), brain.map.undo(), brain.map.apply(other)), check)

    def test_only_needed_facts_are_handed_over(self):
        self.map.apply(MAP)
        facts = self.map._facts(self.map.current())
        self.assertEqual({key for note in facts for key in note["facts"]}, {"label", "created", "source", "my.room"})
        self.assertNotIn(self.hidden, [note["id"] for note in facts])


@needs_box
class SwapTest(ModuleTest):
    def setUp(self):
        super().setUp()
        self.map = self.brain.map
        for number in range(30):
            self.notes.create(f"Note {number}", "words", {"labels": ["pottery"] if number % 3 else [], "created": "2030-03-02" if number % 2 else None, "my.room": "garden" if number % 5 else None})
        self.map.apply(MAP)

    def test_swapping_changes_nothing_else(self):
        before = {p: p.read_bytes() for p in (self.home / "brain/notes").rglob("*")}
        views = self.map.view(), self.map.view(["g1"])
        self.add(MODULES / "second-logic")
        with self.assertRaisesRegex(Problem, "module use"):
            self.modules.switch("second-logic", True)
        self.assertEqual(self.map.use_logic("second-logic"), 0)
        self.assertEqual(self.modules.listed()[0]["job"], "map-logic")
        for view, now in zip(views, (self.map.view(), self.map.view(["g1"]))):
            for old, new in ((view, now),):
                self.assertEqual({k: v for k, v in old.items() if k != "not_sure"}, {k: v for k, v in new.items() if k != "not_sure"})
                self.assertEqual([n["note"] for n in old["not_sure"]], [n["note"] for n in new["not_sure"]])
        self.assertEqual(self.map.text(), MAP)
        self.assertEqual({p: p.read_bytes() for p in (self.home / "brain/notes").rglob("*")}, before)
        for refused in (lambda: self.modules.remove("second-logic"), lambda: self.map.use_logic("second-logic")):
            with self.assertRaises(Problem):
                refused()

    def test_a_logic_that_lacks_a_test_is_refused(self):
        self.add(MODULES / "second-logic")
        special = MAP.replace('is = "finished"', "second-logic.longer = 3")
        with self.assertRaisesRegex(MapProblem, "second-logic.longer"):
            self.map.apply(special)
        self.map.use_logic("second-logic")
        self.map.apply(special)
        self.map.view()
        with self.assertRaisesRegex(Problem, "(?s)second-logic.longer.*Nothing was switched"):
            self.map.use_logic("map-logic")
        self.assertEqual(self.modules.listed()[0]["job"], "map-logic")
        self.map.undo()
        self.assertEqual(self.map.use_logic("map-logic"), 0)
        self.assertEqual((self.modules.listed()[0]["job"], self.modules.listed()[0]["on"]), (None, False))
        with self.assertRaises(MapProblem):  # going back to the map with the special test is no longer possible
            self.map.undo()

    def test_a_wrong_logic_is_not_added(self):
        for number, (old, new) in enumerate(((".days) <= int(wanted)", ".days) < int(wanted)"), ('return "yes", say', 'return "no", say'), ('TESTS = ["is", ', "TESTS = ["), ("reply[\"answers\"] = answers", "reply[\"answers\"] = answers[1:]"))):
            folder = self.copy(SHIPPED / "map-logic", f"wrong{number}")
            self.edit(folder, 'id = "map-logic"', 'id = "wrong-logic"')
            self.edit(folder, old, new, "main.py")
            with self.assertRaisesRegex(Problem, "did not pass its test"):
                self.add(folder)
        self.assertEqual(self.modules.listed(), [])

    def test_a_tampered_logic_stops_and_the_owner_can_go_back(self):
        self.add(MODULES / "second-logic")
        self.map.use_logic("second-logic")
        program = next((self.modules.folder / "second-logic").iterdir())
        self.edit(program, "By sets.", "By guessing.", "main.py")
        with self.assertRaisesRegex(Problem, "switched off"):
            self.map.view()
        self.assertIsNone(self.map.use_logic("map-logic"))
        self.assertTrue(self.map.view()["groups"])

    def test_hostile_answers(self):
        good = {"note": "n", "group": "g", "answer": "in", "rule": 0, "say": "x"}
        from recallstead.mindmap import _checked_answers
        self.assertEqual(_checked_answers([good], {"n"}, {"g": 1})["n"]["g"][0], "in")
        for bad in (None, [], {}, [good, good], [{**good, "note": "m"}], [{**good, "group": ["g"]}], [{**good, "answer": "maybe"}], [{**good, "rule": 1}], [{**good, "rule": -1}], [{**good, "rule": "0"}], [{**good, "rule": True}], [5]):
            with self.assertRaises(Problem, msg=bad):
                _checked_answers(bad, {"n"}, {"g": 1})

    def test_a_big_map_goes_in_parts(self):
        with mock.patch("recallstead.mindmap.CHUNK_ANSWERS", 40), mock.patch("recallstead.mindmap.launch", side_effect=__import__("recallstead.modules", fromlist=["launch"]).launch) as launched:
            self.brain.map._cached = (None, None)
            parts = self.map.view()
        self.assertEqual(launched.call_count, 3)
        self.brain.map._cached = (None, None)
        self.assertEqual(self.map.view(), parts)


if __name__ == "__main__":
    unittest.main()
