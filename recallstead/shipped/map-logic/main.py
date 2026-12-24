"""Map logic: compares facts about notes with the owner's rules.

It looks at one note at a time. The request and the answer are described in
docs/MODULES.md of Recallstead.
"""

import json
import re
import sys
import unicodedata
from datetime import date
from functools import lru_cache

TESTS = ["is", "is_not", "one_of", "contains", "before", "after", "within_days", "exists"]
REAL_LIFE_DATES = ("created", "updated")  # every note has these, known or not


@lru_cache(maxsize=5000)
def same(text):
    """Pottery and pottery count as the same word."""
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def day(text):
    """The day a date or time starts with, or None."""
    match = re.fullmatch(r"\s*([0-9]{4}-[0-9]{2}-[0-9]{2})(?:[Tt ].*)?\s*", text)
    try:
        return date.fromisoformat(match[1]) if match else None
    except ValueError:
        return None


def check(rule, facts, today):
    """Returns ("yes", "no" or "unknown", reason)."""
    field, test, wanted = rule["field"], rule["test"], rule["value"]
    name = field.replace("_", " ")
    values = facts.get(field, [])
    values = [value for value in (values if isinstance(values, list) else [values]) if value.strip()]
    if test in ("before", "after", "within_days"):
        values = [value for value in map(day, values) if value]
    if test == "exists":
        return ("yes" if bool(values) == wanted else "no"), f"Its {name} is {'filled in' if values else 'not filled in'}."
    if not values:
        say = f"This note has no {name}{' date' if field in ('created', 'updated', 'added', 'due') else ''}."
        if rule["if_missing"]:
            return ("unknown" if rule["if_missing"] == "not-sure" else "no"), say
        if test == "is_not":
            return "yes", say
        return ("unknown" if field in REAL_LIFE_DATES else "no"), say
    if test in ("is", "is_not", "one_of"):
        targets = [same(each) for each in (wanted if test == "one_of" else [wanted])]
        hit = any(same(value) in targets for value in values)
        shown = " or ".join(wanted) if test == "one_of" else wanted
        return ("yes" if hit != (test == "is_not") else "no"), f"Its {name} is {'' if hit else 'not '}{shown}."
    if test == "contains":
        hit = any(same(wanted) in same(value) for value in values)
        return ("yes" if hit else "no"), f"Its {name} {'contains' if hit else 'does not contain'} {wanted}."
    if test == "within_days":
        hit = any(abs((today - value).days) <= int(wanted) for value in values)
        return ("yes" if hit else "no"), f"Its {name} is {'' if hit else 'not '}within {wanted} days of today."
    limit = day(wanted)
    hit = any(value < limit if test == "before" else value > limit for value in values)
    return ("yes" if hit else "no"), f"Its {name} is {'' if hit else 'not '}{test} {wanted}."


def judge(box, facts, today):
    """One group or filter on its own. Returns (answer, rule number, reason)."""
    said = {part: [check(rule, facts, today) for rule in box[part]] for part in ("all", "any", "none")}
    first = {"all": 0, "any": len(said["all"]), "none": len(said["all"]) + len(said["any"])}

    def find(part, answer):
        return next(((first[part] + i, say) for i, (got, say) in enumerate(said[part]) if got == answer), None)

    if not any(said.values()):
        return "out", None, "This group has no rules. It is only a heading."
    if hit := find("none", "yes"):
        return "out", *hit
    if hit := find("all", "no"):
        return "out", *hit
    chosen = find("any", "yes")
    if said["any"] and not chosen and not find("any", "unknown"):
        return "out", first["any"], "None of the possible reasons fits: " + " ".join(say for _, say in said["any"])
    if hit := find("none", "unknown") or find("all", "unknown") or (not chosen and find("any", "unknown")):
        return "not-sure", *hit
    reasons = [say for _, say in said["all"]] + ([chosen[1]] if chosen else [])
    number = 0 if said["all"] else chosen[0] if chosen else None
    return "in", number, " ".join(reasons) or "Nothing keeps it out."


def place(groups, facts, today):
    """All groups for one note, with the parents taken into account."""
    by_id, done = {group["id"]: group for group in groups}, {}
    has_rules = {group["id"]: any(group[part] for part in ("all", "any", "none")) for group in groups}

    def answer(group_id):
        if group_id not in done:
            own = judge(by_id[group_id], facts, today)
            above = by_id[group_id]["parent"]
            while above and not has_rules[above]:  # a heading does not limit what is inside
                above = by_id[above]["parent"]
            if has_rules[group_id] and above and own[0] != "out":
                over = answer(above)
                if over[0] == "out" or (over[0] == "not-sure" and own[0] == "in"):
                    own = over[0], None, f"It is inside {by_id[above]['name']}. {over[2]}"
            done[group_id] = own
        return done[group_id]

    for group_id in by_id:
        answer(group_id)
    return done


def main():
    request = json.loads(sys.stdin.readline())
    reply = {"v": 1, "id": request["id"], "ok": True}
    if request["do"] == "describe":
        reply["tests"] = TESTS
    elif request["do"] == "judge":
        today, answers = date.fromisoformat(request["today"]), []
        for note in request["notes"]:
            found = place(request["map"]["groups"], note["facts"], today)
            found.update({each["id"]: judge(each, note["facts"], today) for each in request["map"]["filters"]})
            answers += [{"note": note["id"], "group": key, "answer": a, "rule": rule, "say": say[:400]} for key, (a, rule, say) in found.items()]
        reply["answers"] = answers
    else:
        reply = {"v": 1, "id": request["id"], "ok": False, "error": "bad-request", "say": "This module only judges."}
    print(json.dumps(reply, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    sys.setrecursionlimit(5000)
    main()
