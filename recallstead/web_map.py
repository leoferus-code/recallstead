"""What the page can do with the map: look, ask why, and change it without a file.

The page works on a draft: the groups and filters in the simple form that
mapfile.read() gives. to_toml() writes a draft as a map file again, and the
engine checks that file as it checks any other.
"""

import json
import re
from collections import Counter

from . import mapfile
from .errors import Problem
from .privacy import same
from .web_core import action
from .web_notes import by_id

PAGE = 50
_WORD = re.compile(r"[^\W\d_]{4,}")
_SMALL = {"about", "after", "again", "from", "have", "into", "more", "note", "notes", "other", "over", "that", "their", "then", "this", "untitled", "version", "what", "when", "with", "your"}
_TEST = re.compile(r"[a-z][a-z0-9_-]*(\.[a-z0-9_-]+)?")


@action("map")
def map_(console, args, brain):
    """One step of the map. `list` picks what `notes` holds: here, unsure or nowhere."""
    steps, start, which = args.texts("steps", [], 100), args.number("start", 0), args.text("list", "here")
    view = brain.map.view(steps)
    groups = {group["id"]: group for group in view["groups"]}
    names = {**{box["id"]: box["name"] for box in brain.map.current()["filters"]}, **{key: group["shown_name"] for key, group in groups.items()}}
    last = next((step for step in reversed(view["path"]) if step in groups), None)
    inner = [group for group in view["groups"] if group["parent"] == last and group["count"] and group["id"] not in view["path"]] if last or not view["path"] else []
    shown = {group["id"] for group in inner}
    reasons = {entry["note"]: entry["reasons"] for entry in view["not_sure"]}
    ids = list(reasons) if which == "unsure" else view["nowhere"] if which == "nowhere" else view["notes"] if view["path"] else []
    return {
        "empty": not view["groups"], "problem": view["problem"] and "The map file was changed outside the console and cannot be used. The last good map is still in use.",
        "path": [{"id": step, "name": names[step], "question": groups[step]["question"] if step in groups else ""} for step in view["path"]],
        "inner": [{"id": group["id"], "name": group["shown_name"], "count": group["count"], "split": group["split"]} for group in inner],
        "more": [{**step, "name": names[step["id"]]} for step in view["next"] if step["id"] not in shown],
        "unsure": len(reasons), "nowhere": len(view["nowhere"]), "fits": len(view["notes"]), "total": len(ids),
        "notes": [{**told, "reasons": reasons.get(told["id"], []) if which == "unsure" else []} for told in by_id(brain, ids[start:start + PAGE])],
    }


@action("map-why")
def map_why(console, args, brain):
    return brain.map.why(args.text("note"), args.text("group"))


# ---- A first map -----------------------------------------------------------


@action("map-suggest")
def map_suggest(console, args, brain):
    """Groups that fit notes you have: by place, label, collection, and words that many titles share.

    Each is tried with the real map logic, so the numbers are true. Nothing is saved.
    """
    notes, ideas = {note.id: note for note in brain.notes_for_assistant()}, []
    counts = {kind: Counter() for kind in ("source", "label", "collection", "title")}
    spelled = {}
    for note in notes.values():
        for kind in ("source", "label", "collection"):
            values = note.facts.get(kind) or []
            for value in [values] if isinstance(values, str) else values:
                counts[kind][same(value)] += 1
                spelled.setdefault((kind, same(value)), value)
        for word in {same(word): word for word in _WORD.findall(note.title)}.items():
            if word[0] not in _SMALL:
                counts["title"][word[0]] += 1
                spelled.setdefault(("title", word[0]), word[1])
    for kind, most, least in (("source", 8, 1), ("label", 8, 1), ("collection", 8, 1), ("title", 6, 3)):
        for value, count in counts[kind].most_common(most):
            if count >= least and same(spelled[kind, value]):
                name = spelled[kind, value]
                ideas.append({"kind": kind, "name": {"source": f"From {name}"}.get(kind, name[:1].upper() + name[1:])[:200],
                              "rule": {"field": kind, "test": "contains" if kind == "title" else "is", "value": name, "if_missing": None}})
    if not ideas:
        return {"ideas": []}
    text, _ = to_toml({"groups": [{"id": f"i{number}", "name": idea["name"], "all": [idea["rule"]]} for number, idea in enumerate(ideas)]})
    _, answers = brain.map.answers(mapfile.read(text, brain.map._tests()))
    have = [group["all"] for group in brain.map.current()["groups"] if not group["any"] and not group["none"]]
    found, seen = [], set()
    for number, idea in enumerate(ideas):
        inside = tuple(note for note, answer in answers.items() if answer[f"i{number}"][0] == "in")
        if not inside or idea["kind"] == "title" and inside in seen:
            continue  # two words of the same titles say the same
        if idea["kind"] == "title":
            seen.add(inside)
        if [idea["rule"]] in have:
            continue
        found.append({**idea, "count": len(inside), "titles": [notes[note].title for note in inside[:3]]})
    return {"ideas": found}


# ---- Changing the map -----------------------------------------------------


@action("map-draft")
def map_draft(console, args, brain):
    current, data = brain.map.current(), brain.modules._load()
    return {**current, "remarks": any(line.lstrip().startswith("#") for line in brain.map.text().splitlines()), "undo": len(brain.map._versions()) > 1,
            "labels": sorted({label for note in brain.notes.active() for label in note.facts()["label"]}, key=str.casefold)[:200],
            "places": sorted({*data["sources"], *(row[0] for row in brain.records.all("SELECT DISTINCT source FROM source_items"))})}


def _value(value):
    """A value as TOML. JSON strings are TOML strings, except for one sign."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(_value(each) for each in value) + "]"
    if not isinstance(value, str):
        raise Problem("A rule holds a value that is not understood. Look at the rules again.")
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


def _rule(rule):
    if not isinstance(rule, dict) or not isinstance(rule.get("field"), str) or not isinstance(rule.get("test"), str) or not _TEST.fullmatch(rule["test"]):
        raise Problem("A rule is not complete. Look at the rules again.")
    test, value = rule["test"], rule.get("value")
    if test == "within_days" and isinstance(value, str) and value.strip().isdecimal():
        value = int(value)
    parts = [f"field = {_value(rule['field'])}", f"{_value(test) if '.' in test else test} = {_value(value)}"]
    if rule.get("if_missing"):
        parts.append(f"if_missing = {_value(rule['if_missing'])}")
    return "{ " + ", ".join(parts) + " }"


def to_toml(draft):
    """Write a draft as a map file. Returns (text, [(first line, name of the box)])."""
    lines, starts = ["format = 1"], []
    for kind, keys in (("group", ("id", "name", "parent", "question", "color")), ("filter", ("id", "name"))):
        for box in draft.get(kind + "s", []):
            if not isinstance(box, dict):
                raise Problem("The draft of the map is not understood. Reload the page.")
            lines += ["", f"[[{kind}]]"]
            starts.append((len(lines), str(box.get("name") or "without a name")))
            lines += [f"{key} = {_value(box[key])}" for key in keys if box.get(key)]
            for part in mapfile.LISTS:
                if box.get(part):
                    lines += [f"{part} = [", *(f"  {_rule(rule)}," for rule in box[part]), "]"]
    lines += ["", "[filing]", f"suggest_split_after = {_value(draft.get('split_after', 7))}"]
    return "\n".join(lines) + "\n", starts


def _draft_text(args, brain):
    """The map file of the draft in a request, checked. Problems name the group, not a line."""
    draft = args.table("draft")
    if not all(isinstance(draft.get(key, []), list) for key in ("groups", "filters")):
        raise Problem("The draft of the map is not understood. Reload the page.")
    text, starts = to_toml(draft)
    try:
        mapfile.read(text, brain.map._tests())
    except mapfile.MapProblem as error:
        said = []
        for number, say in error.lines:
            name = next((name for start, name in reversed(starts) if number and start <= number), None)
            said.append(f"{name}: {say}." if name else f"{say}.")
        raise Problem("This cannot be used yet. " + " ".join(dict.fromkeys(said)))
    return text


@action("map-try")
def map_try(console, args, brain):
    moves = brain.map.try_out(_draft_text(args, brain))
    told = by_id(brain, [move["note"] for move in moves[:PAGE]])
    return {"count": len(moves), "moves": [{**note, "leaves": move["leaves"], "enters": move["enters"]} for note, move in zip(told, moves)]}


@action("map-apply")
def map_apply(console, args, brain):
    brain.map.apply(_draft_text(args, brain))


@action("map-undo")
def map_undo(console, args, brain):
    brain.map.undo()
