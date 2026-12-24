"""A second map logic, written differently on purpose.

The shipped one looks at one note at a time. This one looks at one rule at a
time and keeps three sets of notes for it: yes, no, and unknown. Groups are
then plain set arithmetic. It adds one test of its own: second-logic.longer.
"""

import json
import re
import sys
import unicodedata
from datetime import datetime, timedelta

OWN = "second-logic.longer"
TESTS = "is is_not one_of contains before after within_days exists".split() + [OWN]
ISO = re.compile(r"(\d\d\d\d-\d\d-\d\d)(?=$|[Tt ])", re.ASCII)


def fold(value):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value).casefold()).strip()


def iso(value):
    """Dates compare well as text, so only check that this is a real one."""
    found = ISO.match(value.strip())
    if found:
        try:
            datetime.strptime(found[1], "%Y-%m-%d")
            return found[1]
        except ValueError:
            pass
    return None


class Table:
    def __init__(self, notes, today):
        self.ids = frozenset(note["id"] for note in notes)
        self.today = datetime.strptime(today, "%Y-%m-%d")
        self.columns = {}
        for note in notes:
            for field, value in note["facts"].items():
                values = [v for v in ([value] if isinstance(value, str) else value) if fold(v)]
                if values:
                    self.columns.setdefault(field, {})[note["id"]] = values

    def matcher(self, rule):
        test, value = rule["test"], rule["value"]
        if test == "contains":
            piece = fold(value)
            return fold, lambda v: piece in v
        if test == "within_days":
            try:
                first = (self.today - timedelta(days=value)).strftime("%Y-%m-%d").zfill(10)
            except OverflowError:
                first = "0000-00-00"
            try:
                last = (self.today + timedelta(days=value)).strftime("%Y-%m-%d").zfill(10)
            except OverflowError:
                last = "9999-99-99"
            return iso, lambda v: first <= v <= last
        if test == "before":
            return iso, lambda v: v < value
        if test == "after":
            return iso, lambda v: v > value
        if test == OWN:
            return fold, lambda v: len(v) > int(value)
        targets = {fold(v) for v in (value if test == "one_of" else [value])}
        return fold, targets.__contains__

    def split(self, rule):
        """The notes for which this rule says (yes, unknown). All others: no."""
        column = self.columns.get(rule["field"], {})
        if rule["test"] == "exists":
            return (frozenset(column) if rule["value"] else self.ids - column.keys()), frozenset()
        turn, fits = self.matcher(rule)
        usable, yes = set(), set()
        for note, values in column.items():
            turned = [t for t in map(turn, values) if t]
            if turned:
                usable.add(note)
                if any(map(fits, turned)):
                    yes.add(note)
        missing = self.ids - usable
        if rule["test"] == "is_not":
            yes = usable - yes
        default = "yes" if rule["test"] == "is_not" else "not-sure" if rule["field"] in ("created", "updated") else "no"
        fate = rule["if_missing"] or default
        return frozenset(yes | (missing if fate == "yes" else set())), frozenset(missing if fate == "not-sure" else ())


def settle(table, box):
    """{note: (answer, rule number)} for one group or filter, without parents."""
    parts = {part: [table.split(rule) for rule in box[part]] for part in ("all", "any", "none")}
    number, base = {}, 0
    for part in ("all", "any", "none"):
        number[part], base = base, base + len(parts[part])
    left, done = set(table.ids), {}

    def close(notes, answer, rule):
        for note in notes & left:
            done[note] = (answer, rule)
        left.difference_update(notes)

    if not base:
        close(table.ids, "out", None)
    for i, (yes, _) in enumerate(parts["none"]):
        close(yes, "out", number["none"] + i)
    for i, (yes, unknown) in enumerate(parts["all"]):
        close(table.ids - yes - unknown, "out", number["all"] + i)
    some = frozenset().union(*(yes for yes, _ in parts["any"]))
    maybe = frozenset().union(*(unknown for _, unknown in parts["any"]))
    if parts["any"]:
        close(table.ids - some - maybe, "out", number["any"])
    for part, notes in (("none", table.ids), ("all", table.ids), ("any", table.ids - some)):
        for i, (_, unknown) in enumerate(parts[part]):
            close(unknown & notes, "not-sure", number[part] + i)
    if parts["all"]:
        close(table.ids, "in", 0)
    for i, (yes, _) in enumerate(parts["any"]):
        close(yes, "in", number["any"] + i)
    close(table.ids, "in", None)
    return done


def judge(request):
    table, groups = Table(request["notes"], request["today"]), request["map"]["groups"]
    parent = {group["id"]: group["parent"] for group in groups}
    headings = {group["id"] for group in groups if not (group["all"] or group["any"] or group["none"])}
    own = {box["id"]: settle(table, box) for box in groups + request["map"]["filters"]}
    final = {}
    for group in groups:
        chain, at = [], parent[group["id"]]
        while at:
            chain.append(at)
            at = parent[at]
        sets = {}  # the worst answer of everything above
        for above in chain:
            if above not in headings and group["id"] not in headings:
                for note, (answer, _) in own[above].items():
                    if answer == "out" or (answer == "not-sure" and sets.get(note) != "out"):
                        sets[note] = answer
        final[group["id"]] = {
            note: (sets[note], None) if note in sets and answer != "out" and (sets[note] == "out" or answer == "in") else (answer, rule)
            for note, (answer, rule) in own[group["id"]].items()
        }
    final.update({box["id"]: own[box["id"]] for box in request["map"]["filters"]})
    return [{"note": note, "group": box, "answer": answer, "rule": rule, "say": "By sets."} for box, found in final.items() for note, (answer, rule) in found.items()]


if __name__ == "__main__":
    request = json.loads(sys.stdin.readline())
    reply = {"tests": TESTS} if request["do"] == "describe" else {"answers": judge(request)}
    print(json.dumps({"v": 1, "id": request["id"], "ok": True, **reply}), flush=True)
