"""The map file: checking it, and turning it into a simple form for the logic.

A rule in the file is { field = "label", is = "pottery" }. In the simple form
it is {"field": "label", "test": "is", "value": "pottery", "if_missing": None}.
"""

import re
import tomllib
from datetime import date, datetime

from .errors import Problem
from .header import day_of
from .manifest import ID as MODULE_ID
from .notes import MY_FIELD

DATES = ("added", "created", "updated", "due")
FIELDS = ("label", "collection", "source", "type", "title", "text", *DATES, "links_to")
TESTS = ("is", "is_not", "one_of", "contains", "before", "after", "within_days", "exists")
LISTS = ("all", "any", "none")
_BOX_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
_COLOR = re.compile(r"[a-z]{1,20}")
SIZE, BOXES, RULES = 1_000_000, 500, 100


class MapProblem(Problem):
    """The map file was refused. `lines` holds (line number or None, what is wrong)."""

    def __init__(self, lines):
        self.lines = lines
        super().__init__("The map was refused:\n" + "\n".join(f"line {number}: {say}" if number else say for number, say in lines))


class _Finder:
    """Finds the line of a table in the file, for messages."""

    def __init__(self, text):
        self.lines = text.split("\n")
        self.starts = {"group": [], "filter": []}
        self.tables = []
        for number, line in enumerate(self.lines, 1):
            if match := re.match(r"\s*\[+\s*\"?(\w+)", line):
                self.tables.append(number)
                if match[1] in self.starts and line.lstrip().startswith("[["):
                    self.starts[match[1]].append(number)

    def line(self, kind, index, *words, part=None):
        """The first line of this table that holds one of the words, or its first line.

        With `part`, such as "none", looking starts at the line of that list.
        """
        if index >= len(self.starts[kind]):
            return None
        start = self.starts[kind][index]
        end = next((n for n in self.tables if n > start), len(self.lines) + 1)
        if part:
            start = next((n for n in range(start, end) if re.match(rf"\s*{part}\s*=", self.lines[n - 1])), start)
        for word in words:
            for number in range(start, end):
                if re.search(rf"(?<![\w.]){re.escape(word)}(?![\w.])", self.lines[number - 1]):
                    return number
        return start


def _scalar(value):
    """A value as the words a note would hold, or None if it cannot be one."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, (int, float, date)):
        return str(value)
    return value if isinstance(value, str) and value.strip() and len(value) <= 1000 else None


def _rule(raw, extra_tests):
    """One rule in the simple form. Raises ValueError(what is wrong, word to look for)."""
    if not isinstance(raw, dict) or not isinstance(raw.get("field"), str):
        raise ValueError("a rule needs a field, such as { field = \"label\", is = \"pottery\" }", "")
    field = raw["field"]
    mine = MY_FIELD.fullmatch(field)
    if field not in FIELDS and not mine:
        raise ValueError(f"the field {field!r} is not known. A field of your own starts with my.", field)
    tests = {}
    for key, value in raw.items():
        if key in ("field", "if_missing"):
            continue
        if MODULE_ID.fullmatch(key) and isinstance(value, dict):  # near.distance = 5 without quotes
            tests.update({f"{key}.{inner}": deeper for inner, deeper in value.items()})
        else:
            tests[key] = value
    if len(tests) != 1:
        raise ValueError(f"the rule about {field!r} needs exactly one test. Tests are: {', '.join(TESTS)}", field)
    test, value = tests.popitem()
    missing = raw.get("if_missing")
    if missing not in (None, "no", "not-sure"):
        raise ValueError("if_missing must be \"no\" or \"not-sure\"", "if_missing")
    if test in extra_tests:
        if not (_scalar(value) or isinstance(value, list) and value and all(map(_scalar, value))):
            raise ValueError(f"the value of {test} is not allowed", test)
        value = [_scalar(v) for v in value] if isinstance(value, list) else _scalar(value)
        return {"field": field, "test": test, "value": value, "if_missing": missing}
    if test not in TESTS:
        raise ValueError(f"the test {test!r} is not known to the map logic in use", test.partition(".")[0])
    if test in ("before", "after", "within_days") and field not in DATES and not mine:
        raise ValueError(f"the test {test} works on dates, and {field!r} is not a date", test)
    if test == "contains" and field in DATES:
        raise ValueError(f"the test contains works on words, and {field!r} is a date", test)
    if test == "exists":
        if not isinstance(value, bool) or missing:
            raise ValueError("exists is true or false, and has no if_missing", test)
    elif test == "within_days":
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100_000:
            raise ValueError("within_days needs a whole number of days", test)
    elif test == "one_of":
        if not isinstance(value, list) or not value or len(value) > 1000 or not all(map(_scalar, value)):
            raise ValueError("one_of needs a list with at least one value", test)
        value = [_scalar(v) for v in value]
    else:
        value = _scalar(value)
        if value is None:
            raise ValueError(f"the test {test} needs a value that is not empty", test)
    if test in ("before", "after") or field in DATES and test in ("is", "is_not", "one_of"):
        days = [day_of(v) for v in (value if isinstance(value, list) else [value])]
        if None in days:
            raise ValueError(f"the value for {field!r} is not a date such as 2030-03-05", test)
        value = days if isinstance(value, list) else days[0]
    return {"field": field, "test": test, "value": value, "if_missing": missing}


def read(text, extra_tests=()):
    """Check a map file. Returns {"groups", "filters", "split_after"} or raises MapProblem."""
    if len(text) > SIZE:
        raise MapProblem([(None, "the map file is over 1 MB")])
    try:
        data = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, RecursionError) as error:
        raise MapProblem([(None, f"it is not valid TOML: {error}")])
    finder, bad = _Finder(text), []
    if data.get("format") != 1 or isinstance(data.get("format"), bool):
        raise MapProblem([(None, "it does not start with format = 1, so this program does not know how to read it")])
    for key in set(data) - {"format", "group", "filter", "filing"}:
        bad.append((next((n for n, line in enumerate(finder.lines, 1) if key in line), None), f"{key!r} is not known here"))
    found, first = {"group": [], "filter": []}, {}
    for kind, allowed in (("group", {"id", "name", "question", "color", "parent", *LISTS}), ("filter", {"id", "name", *LISTS})):
        tables = data.get(kind, [])
        if not isinstance(tables, list) or not all(isinstance(table, dict) for table in tables) or len(tables) > BOXES:
            bad.append((None, f"write each {kind} under its own [[{kind}]] line, {BOXES} at most"))
            continue
        for index, table in enumerate(tables):
            def wrong(say, *words, part=None):
                bad.append((finder.line(kind, index, *words, part=part), say))
            for key in sorted(set(table) - allowed):
                wrong(f"{key!r} is not known in a {kind}", key)
            box_id = table.get("id")
            if not isinstance(box_id, str) or not _BOX_ID.fullmatch(box_id):
                wrong(f"this {kind} needs an id of letters, numbers and dashes", "id")
                box_id = None
            elif box_id in first:
                wrong(f"the id {box_id!r} is used twice", "id")
            else:
                first[box_id] = kind
            clean = {"id": box_id, "name": table.get("name")}
            if not isinstance(clean["name"], str) or not clean["name"].strip() or not clean["name"].isprintable() or len(clean["name"]) > 200:
                wrong(f"this {kind} needs a name on one line", "name")
            if kind == "group":
                clean.update(parent=table.get("parent"), question=table.get("question", ""), color=table.get("color", ""))
                if not isinstance(clean["question"], str) or len(clean["question"]) > 500:
                    wrong("the question must be words", "question")
                if clean["color"] != "" and not (isinstance(clean["color"], str) and _COLOR.fullmatch(clean["color"])):
                    wrong("the color must be one word, such as blue", "color")
            for part in LISTS:
                clean[part] = []
                rules = table.get(part, [])
                if not isinstance(rules, list) or len(rules) > RULES:
                    wrong(f"{part} must be a list of at most {RULES} rules", part)
                    continue
                for raw in rules:
                    try:
                        clean[part].append(_rule(raw, extra_tests))
                    except ValueError as error:
                        wrong(error.args[0], *filter(None, (error.args[1],)), part=part)
            if kind == "filter" and not any(clean[part] for part in LISTS):
                wrong("a filter needs at least one rule", "name")
            found[kind].append(clean)
    bad += _parents(found["group"], finder)
    filing = data.get("filing", {})
    split = filing.get("suggest_split_after", 7) if isinstance(filing, dict) else None
    if not isinstance(filing, dict) or set(filing) - {"suggest_split_after"} or isinstance(split, bool) or not isinstance(split, int) or not 1 <= split <= 100_000:
        bad.append((next((n for n, line in enumerate(finder.lines, 1) if "filing" in line), None), "[filing] holds only suggest_split_after, a whole number"))
    if bad:
        raise MapProblem(sorted(bad, key=lambda entry: entry[0] or 0))
    return {"groups": found["group"], "filters": found["filter"], "split_after": split}


def _parents(groups, finder):
    bad, parents = [], {group["id"]: group["parent"] for group in groups if group["id"]}
    for index, group in enumerate(groups):
        parent = group["parent"]
        if parent is None:
            continue
        if not isinstance(parent, str) or parent not in parents:
            bad.append((finder.line("group", index, "parent"), f"the parent {parent!r} is not a group in this file"))
            continue
        seen, at = set(), group["id"]
        while isinstance(at, str) and at in parents and at not in seen:
            seen.add(at)
            at = parents[at]
        if at is not None and at == group["id"]:
            bad.append((finder.line("group", index, "parent"), f"the group {group['id']!r} is inside itself, through its parents"))
    return bad


def rules_of(box):
    """All rules of a group or filter in the order their numbers count: all, any, none."""
    return [(part, rule) for part in LISTS for rule in box[part]]


def extra_tests_used(text):
    """Tests with a dot in their name, such as near.distance, without checking the rest."""
    try:
        data = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, RecursionError):
        return set()
    used = set()
    for table in [t for kind in ("group", "filter") for t in (data.get(kind) if isinstance(data.get(kind), list) else []) if isinstance(t, dict)]:
        for raw in [r for part in LISTS for r in (table.get(part) if isinstance(table.get(part), list) else []) if isinstance(r, dict)]:
            for key, value in raw.items():
                if "." in key:
                    used.add(key)
                elif key != "field" and isinstance(value, dict):
                    used.update(f"{key}.{inner}" for inner in value)
    return used


def in_words(part, rule):
    """A rule as the owner could say it."""
    test, value = rule["test"], rule["value"]
    if isinstance(value, list):
        value = ", ".join(value)
    says = {
        "is": f"is {value}", "is_not": f"is not {value}", "one_of": f"is one of: {value}", "contains": f"contains {value}", "before": f"is before {value}",
        "after": f"is after {value}", "within_days": f"is within {value} days of today", "exists": "is filled in" if value is True else "is not filled in",
    }
    start = {"all": "must fit", "any": "one of these must fit", "none": "must not fit"}[part]
    return f"{start}: {rule['field'].replace('_', ' ')} {says.get(test, f'{test} {value}')}"
