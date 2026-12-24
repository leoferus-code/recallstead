"""The mind map: the owner's map file, the logic module, and what to show.

choices/map.toml is the map in use. choices/map-history/ holds every map
that was ever applied. Nothing here changes a note, and no answer is stored:
answers are worked out again whenever notes or rules changed.
"""

import json
from datetime import date

from . import files, map_samples, mapfile
from .errors import Problem
from .manifest import manifest_of, collect
from .modules import SHIPPED, Ready, launch
from .notes import digest

NO_MAP = "format = 1\n"
ANSWERS = ("in", "out", "not-sure")
CHUNK_ANSWERS = 30_000   # asked for in one run of the logic, so a reply stays small
CHUNK_BYTES = 8_000_000


class MindMap:
    def __init__(self, brain):
        self.brain = brain
        self.path = brain.folder / "choices" / "map.toml"
        self.history = brain.folder / "choices" / "map-history"
        self.problem = None   # why map.toml itself is not in use, if so
        self._cached = (None, None)

    # ---- The file --------------------------------------------------------

    def _versions(self):
        return sorted(self.history.glob("[0-9]*.toml")) if self.history.is_dir() else []

    def _keep(self, text):
        files.make_folder(self.history)
        versions = self._versions()
        number = int(versions[-1].stem) + 1 if versions else 1
        files.write_atomic(self.history / f"{number:06d}.toml", text.encode("utf-8"), replace=False)

    def _put(self, text):
        """Make this the map in use. A file we could not use is set aside, not lost."""
        if self.problem and self.path.exists():
            number = len(list(self.history.glob("set-aside-*"))) + 1
            files.make_folder(self.history)
            files.write_atomic(self.history / f"set-aside-{number}.toml", self.path.read_bytes(), replace=False)
        self._keep(text)
        files.write_atomic(self.path, text.encode("utf-8"))

    def text(self):
        """The text of the map in use. A broken map.toml leaves the last good one in use."""
        self.problem = None
        versions = self._versions()
        last = files.read_file(versions[-1])[0].decode("utf-8") if versions else NO_MAP
        try:
            text = files.read_file(self.path, mapfile.SIZE)[0].decode("utf-8")
            if text != last:  # edited in another program
                mapfile.read(text, self._tests())
                self._keep(text)
            return text
        except FileNotFoundError:
            if versions and last != NO_MAP:
                self.problem = "The file choices/map.toml is gone. The last good map is still in use. To put it back, apply a map or undo."
        except UnicodeDecodeError:
            self.problem = "The file choices/map.toml is not UTF-8 text. The last good map is still in use."
        except Problem as error:
            self.problem = f"The file choices/map.toml cannot be used, so the last good map is still in use. {error}"
        return last

    def current(self):
        return mapfile.read(self.text(), self._tests())

    # ---- The logic -------------------------------------------------------

    def _logic(self):
        """The module that does the job. Without a choice, the shipped one."""
        chosen = self.brain.modules._load()["jobs"].get("map-logic")
        if chosen:
            return self.brain.modules.ready(chosen)
        # Straight from the program folder: it is as trusted as this file is.
        program = SHIPPED / "map-logic"
        return Ready(manifest_of(collect(program)), program, self.brain.modules._boxed(True), {})

    def _tests(self):
        """Extra tests of the logic in use, such as near.distance."""
        data = self.brain.modules._load()
        chosen = data["jobs"].get("map-logic")
        tests = data["modules"].get(chosen, {}).get("tests", []) if chosen else []
        return tuple(test for test in tests if isinstance(test, str))

    def _describe(self, ready):
        """Ask a logic which tests it knows. Returns its extra ones."""
        reply = launch(self.brain, ready, {"do": "describe"})[0].reply
        tests = reply.get("tests")
        if not reply["ok"] or not isinstance(tests, list) or not all(isinstance(test, str) and len(test) < 100 for test in tests):
            raise Problem(f"The logic could not say which tests it knows. {reply.get('say', '')}".strip())
        missing = [test for test in mapfile.TESTS if test not in tests]
        if missing:
            raise Problem(f"This logic lacks tests that every logic must have: {', '.join(missing)}.")
        extra = [test for test in tests if test not in mapfile.TESTS]
        for test in extra:
            if not test.startswith(ready.manifest.id + ".") or test.count(".") != 1:
                raise Problem(f"The extra test {test!r} must start with the id of its module: {ready.manifest.id}.")
        return extra

    def _judge(self, ready, map_, notes, today):
        """{note id: {group or filter id: (answer, rule number, reason)}}, fully checked."""
        boxes = map_["groups"] + map_["filters"]
        if not boxes or not notes:
            return {note["id"]: {} for note in notes}
        rules = {box["id"]: len(mapfile.rules_of(box)) for box in boxes}
        found, start = {}, 0
        while start < len(notes):
            end = size = 0
            for note in notes[start:]:
                size += len(json.dumps(note))
                if end and (size > CHUNK_BYTES or (end + 1) * len(boxes) > CHUNK_ANSWERS):
                    break
                end += 1
            part = notes[start:start + end]
            start += end
            request = {"do": "judge", "today": today, "notes": part, "map": {"groups": map_["groups"], "filters": map_["filters"]}}
            result, _ = launch(self.brain, ready, request)
            if not result.reply["ok"]:
                raise Problem(f"The map logic {ready.manifest.id} did not work: {result.reply['say']}")
            found.update(_checked_answers(result.reply.get("answers"), [note["id"] for note in part], rules))
        return found

    def check_logic(self, ready):
        """The test every logic must pass. Returns [(what, passed, why not)]."""
        results = []
        try:
            self._describe(ready)
            results.append(("tests it knows", True, ""))
            map_ = mapfile.read(map_samples.MAP)
            found = self._judge(ready, map_, map_samples.NOTES, map_samples.TODAY)
            for note, expected in map_samples.EXPECTED.items():
                wrong = [f"{box}: {found[note][box][0]} instead of {want}" for box, want in zip(map_samples.BOXES, expected) if found[note][box][0] != want]
                results.append((f"sample note {note}", not wrong, ", ".join(wrong)))
        except Problem as error:
            results.append(("samples", False, str(error)))
        return results

    def check_logic_fits(self, ready):
        """Refuse a logic that lacks tests the owner's map uses. Returns its extra tests."""
        extra = self._describe(ready)
        lacking = sorted(mapfile.extra_tests_used(self.text()) - set(extra))
        if lacking:
            raise Problem(f"The module {ready.manifest.id} does not know these tests, which your map uses: {', '.join(lacking)}. Nothing was switched.")
        return extra

    def use_logic(self, module_id):
        """Let another module do the job. Returns how many answers differ from before.

        The one that did the job stays, switched off. 'map-logic' is the shipped one.
        """
        modules = self.brain.modules
        chosen = modules._load()["jobs"].get("map-logic")
        shipped = module_id == "map-logic" and module_id not in modules._load()["modules"]
        if module_id == chosen or (shipped and not chosen):
            raise Problem(f"{module_id} already does this job.")
        if shipped:
            program = SHIPPED / "map-logic"
            ready = Ready(manifest_of(collect(program)), program, modules._boxed(True), {})
        else:
            entry = modules._entry(modules._load(), module_id)
            if entry["kind"] != "map-logic":
                raise Problem(f"{module_id} is not a map logic module.")
            with modules.change() as data:
                data["modules"][module_id]["on"] = True
            try:
                ready = modules.ready(module_id)
            except Problem:
                self._put_off(module_id)
                raise
        try:
            extra = self.check_logic_fits(ready)
            bad = [f"{name}: {why}" for name, ok, why in self.check_logic(ready) if not ok]
            if bad:
                raise Problem("The module did not pass its test, so nothing was switched.\n" + "\n".join(bad))
            map_ = mapfile.read(self.text(), extra)
            new = self._judge(ready, map_, self._facts(map_), date.today().isoformat())
            try:
                old = {note: {box: a[0] for box, a in answers.items()} for note, answers in self.answers()[1].items()}
            except Problem:
                old = None  # the old logic is broken, which can be the reason to switch
        except BaseException:
            if not shipped:
                self._put_off(module_id)
            raise
        with modules.change() as data:
            if chosen and chosen in data["modules"]:
                data["modules"][chosen]["on"] = False
            if shipped:
                data["jobs"].pop("map-logic", None)
            else:
                data["jobs"]["map-logic"] = module_id
                data["modules"][module_id].update(on=True, tests=extra)
        self._cached = (None, None)
        self.brain.records.log("chose the map logic", module_id)
        return None if old is None else sum(old.get(note, {}).get(box) != a[0] for note, answers in new.items() for box, a in answers.items())

    def _put_off(self, module_id):
        with self.brain.modules.change() as data:
            data["modules"][module_id]["on"] = False

    # ---- Answers ---------------------------------------------------------

    def _facts(self, map_):
        """Only the facts the rules use, of the notes the assistant may see."""
        fields = sorted({rule["field"] for box in map_["groups"] + map_["filters"] for _, rule in mapfile.rules_of(box)})
        return [
            {"id": note.id, "facts": {field: note.facts[field] for field in fields if field in note.facts}}
            for note in self.brain.notes_for_assistant()
        ]

    def answers(self, map_=None):
        """(map, {note id: {group or filter id: (answer, rule, reason)}}) for a map, or for the one in use."""
        ready, map_, today = self._logic(), map_ or self.current(), date.today().isoformat()
        facts = self._facts(map_)
        key = digest(json.dumps([str(ready.program), map_, facts, today]).encode())
        if self._cached[0] != key:
            self._cached = (key, self._judge(ready, map_, facts, today))
        return map_, self._cached[1]

    # ---- What to show ----------------------------------------------------

    def view(self, path=()):
        """What the screen shows after tapping the groups and filters in `path`.

        {"path", "groups", "notes", "not_sure", "nowhere", "next", "problem"}:
        - groups: [{"id", "name", "shown_name", "parent", "heading", "question",
          "color", "count", "notes" (shown here, not in an inner one), "split"}]
        - notes: ids that fit every step so far
        - not_sure: [{"note", "reasons"}]; nowhere: ids that every group said out to
        - next: [{"id", "name", "kind", "count"}], only steps with something in them
        """
        map_, answers = self.answers()
        groups, by_id = map_["groups"], {box["id"]: box for box in map_["groups"] + map_["filters"]}
        inner = {group["id"]: [] for group in groups}
        for group in groups:
            above, seen = group["parent"], set()
            while above and above not in seen:
                inner[above].append(group["id"])
                seen.add(above)
                above = by_id[above]["parent"]
        heading = {box_id for box_id, box in by_id.items() if not mapfile.rules_of(box)}

        def answer(note, box_id):
            """A heading holds what the groups inside it hold."""
            if box_id not in heading:
                return answers[note][box_id][0]
            found = {answers[note][i][0] for i in inner[box_id] if i not in heading}
            return "in" if "in" in found else "not-sure" if "not-sure" in found else "out"

        path = list(dict.fromkeys(path))
        for step in path:
            if step not in by_id:
                raise Problem(f"There is no group or filter {step!r} in the map.")
        fits = {note: [answer(note, step) for step in path] for note in answers}
        shown = [note for note, got in fits.items() if all(a == "in" for a in got)]
        names = [group["name"] for group in groups]
        listed = []
        for group in groups:
            mine = [note for note in shown if answer(note, group["id"]) == "in"]
            here = [] if group["id"] in heading else [n for n in mine if not any(answers[n][i][0] == "in" for i in inner[group["id"]] if i not in heading)]
            name = group["name"]
            if names.count(name) > 1 and group["parent"]:
                name = f"{name} (in {by_id[group['parent']]['name']})"
            listed.append({
                "id": group["id"], "name": group["name"], "shown_name": name, "parent": group["parent"], "heading": group["id"] in heading,
                "question": group["question"], "color": group["color"], "count": len(mine), "notes": here, "split": len(here) > map_["split_after"],
            })
        real = [group["id"] for group in groups if group["id"] not in heading]
        if path:
            unsure = [note for note, got in fits.items() if "out" not in got and "not-sure" in got]
            asked = [i for step in path for i in ([step] if step not in heading else inner[step]) if i not in heading]
            nowhere = []
        else:
            loose = [note for note in answers if not any(answers[note][i][0] == "in" for i in real)]
            unsure = [note for note in loose if any(answers[note][i][0] == "not-sure" for i in real)]
            nowhere = [note for note in loose if note not in set(unsure)]
            asked = real
        steps = []
        for box in map_["groups"] + map_["filters"]:
            count = sum(answer(note, box["id"]) == "in" for note in shown)
            if count and box["id"] not in path:
                steps.append({"id": box["id"], "name": box["name"], "kind": "filter" if box in map_["filters"] else "group", "count": count})
        return {
            "path": path, "groups": listed, "notes": shown, "nowhere": nowhere, "next": steps, "problem": self.problem,
            "not_sure": [{"note": n, "reasons": [f"{by_id[i]['name']}: {answers[n][i][2]}" for i in asked if answers[n][i][0] == "not-sure"]} for n in unsure],
        }

    def why(self, note_id, box_id):
        """Why a note is here, or missing. {"answer", "reason", "rule", "name"}.

        answer is in, out, not-sure, or not-on-map. rule is the owner's own
        rule in plain words, or None when no single rule decided.
        """
        note = self.brain.notes.get(note_id)
        map_, answers = self.answers()
        box = next((box for box in map_["groups"] + map_["filters"] if box["id"] == box_id), None)
        if not box:
            raise Problem(f"There is no group or filter {box_id!r} in the map.")
        if note_id not in answers:
            reasons = self.brain.privacy.reasons(note.id, note.header)
            why = "It is in the archive list." if note.state == "archived" else "Its file is gone." if note.state == "missing" else f"It is kept from the assistant: {'; '.join(reasons)}."
            return {"answer": "not-on-map", "reason": why, "rule": None, "name": box["name"]}
        answer, number, reason = answers[note_id][box_id]
        rule = mapfile.in_words(*mapfile.rules_of(box)[number]) if number is not None else None
        return {"answer": answer, "reason": reason, "rule": rule, "name": box["name"]}

    # ---- Try, apply, undo ------------------------------------------------

    def try_out(self, text):
        """What a new map would change. Nothing is saved. Raises MapProblem if it is not valid.

        Returns [{"note", "leaves", "enters"}] with group names, only for notes that move.
        "Not sure yet" and "Not in any group" count as places.
        """
        new_map = mapfile.read(text, self._tests())
        old_map, old = self.answers()
        _, new = self.answers(new_map)

        def places(map_, answers):
            real = [group for group in map_["groups"] if mapfile.rules_of(group)]
            found = [(group["id"], group["name"]) for group in real if answers[group["id"]][0] == "in"]
            none = "Not sure yet" if any(answers[group["id"]][0] == "not-sure" for group in real) else "Not in any group"
            return dict(found or [(none, none)])

        moves = []
        for note in new:
            before, after = places(old_map, old[note]), places(new_map, new[note])
            leaves = [name for key, name in before.items() if key not in after]
            enters = [name for key, name in after.items() if key not in before]
            if leaves or enters:
                moves.append({"note": note, "leaves": leaves, "enters": enters})
        return moves

    def apply(self, text):
        """Use a new map. The old one is kept."""
        mapfile.read(text, self._tests())
        now = self.text()
        if text == now and self.path.exists() and not self.problem:
            raise Problem("This is the map you already use.")
        versions = self._versions()
        if not versions or files.read_file(versions[-1])[0] != now.encode("utf-8"):
            self._keep(now)
        self._put(text)
        self.brain.records.log("changed the map")

    def undo(self):
        """Go back to the map before this one. Doing it twice brings this one back."""
        self.text()
        versions = self._versions()
        if len(versions) < 2:
            raise Problem("There is no earlier map.")
        text = files.read_file(versions[-2])[0].decode("utf-8")
        mapfile.read(text, self._tests())
        self._put(text)
        self.brain.records.log("went back to the earlier map")


def _checked_answers(answers, notes, rules):
    """The answers of a logic module, only if they are complete and in the agreed form."""
    found = {note: {} for note in notes}
    good = isinstance(answers, list) and len(answers) == len(notes) * len(rules)
    for each in answers if good else []:
        note, group, answer = (each.get("note"), each.get("group"), each.get("answer")) if isinstance(each, dict) else (None, None, None)
        good = isinstance(note, str) and note in found and isinstance(group, str) and group in rules and group not in found[note] and answer in ANSWERS
        number = each.get("rule") if good else None
        if not good or not (number is None or isinstance(number, int) and not isinstance(number, bool) and 0 <= number < rules[group]):
            good = False
            break
        say = each.get("say") if isinstance(each.get("say"), str) else ""
        found[note][group] = (answer, number, " ".join(say.split())[:500] or "The logic gave no reason.")
    if not good:
        raise Problem("The map logic sent answers that are incomplete or not in the agreed form. Nothing was changed.")
    return found
