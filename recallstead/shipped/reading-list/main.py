"""Reading list: a small example of a feature module."""

import json
import sys


class Refused(Exception):
    pass


def ask(name, **values):
    """Ask the core for something and wait for the answer."""
    print(json.dumps({"v": 1, "id": "q1", "ask": name, **values}), flush=True)
    reply = json.loads(sys.stdin.readline())
    if not reply["ok"]:
        raise Refused(reply)
    return reply


def unread(newest_first):
    notes, more = [], True
    while more:
        found = ask("notes.find", collection="reading", limit=100, start=len(notes))
        notes, more = notes + found["notes"], found["more"]
    notes = [note for note in notes if "read" not in note["facts"].get("label", [])]
    return sorted(notes, key=lambda note: (note["facts"]["added"], note["title"]), reverse=newest_first)


def panel(notes):
    done = [{"text": "Done", "command": "done"}]
    items = [{"text": note["title"], "note": note["note"], "buttons": [{**done[0], "args": {"note": note["note"]}}]} for note in notes[:200]]
    return {"panel": "list", "title": "To read", "pieces": [
        {"piece": "list", "items": items} if items else {"piece": "text", "text": "Nothing to read. Add something."},
        {"piece": "form", "text": "Add", "command": "add", "fields": [{"id": "title", "label": "What do you want to read?", "type": "text"}]},
    ]}


def run(request):
    command, args = request.get("command"), request.get("args", {})
    if command == "add":
        if not args.get("title", "").strip():
            return {"ok": False, "error": "bad-request", "say": "Say what to add, such as title=\"Glaze handbook\"."}
        ask("notes.save", collection="reading", title=args["title"], text=args.get("why", ""))
        say = "It is on your reading list."
    elif command == "done":
        note = ask("notes.read", note=args.get("note"))
        labels = note["facts"].get("label", [])
        ask("notes.save", note=note["note"], version=note["version"], labels=labels + ["read"])
        say = "Marked as read."
    else:
        say = None
    notes = unread(request["settings"]["newest-first"])
    if say is None:
        say = "\n".join(f"{note['note']}  {note['title']}" for note in notes) or "Nothing to read."
    return {"ok": True, "say": say, "panel": panel(notes)}


request = json.loads(sys.stdin.readline())
try:
    reply = run(request)
except Refused as error:
    reply = {"ok": False, "error": error.args[0]["error"], "say": error.args[0]["say"]}
print(json.dumps({"v": 1, "id": request["id"], **reply}, ensure_ascii=False), flush=True)
