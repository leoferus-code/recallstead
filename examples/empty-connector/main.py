"""An empty connector to copy. It hands over three made-up items."""

import json
import os
import sys

FILE_LIMIT = 50_000_000

# Replace this with your source. A real one has an id that never changes.
SAMPLES = [
    {"id": "a1", "title": "Kiln test results", "words": "The blue glaze cracked.", "date": "2030-03-02T10:00:00Z", "number": 1},
    {"id": "a2", "title": "An item without a date", "words": "Nobody knows when.", "date": None, "number": 2},
    {"id": "a3", "title": "A huge item", "words": "", "date": None, "number": 3, "size": 51_000_000},
    {"id": "a4", "title": "A broken item", "words": None, "date": None, "number": 4},
    {"id": "a5", "title": "With a file", "words": "See the file.", "date": "2030-03-04", "number": 5, "file": "shelf 1, shelf 2"},
]


def fetch(settings, after):
    """Everything newer than the bookmark `after`, oldest first."""
    return [entry for entry in SAMPLES if entry["number"] > after]


def make_item(source, entry):
    """Turn one entry into an item. A ValueError means: skip this one, and say why."""
    if entry.get("size", 0) > FILE_LIMIT:
        raise ValueError("It is over 50 MB.")
    if entry["words"] is None:
        raise ValueError("It cannot be read.")
    item = {
        "format": 1, "source": source, "source_id": entry["id"], "title": entry["title"], "status": "present",
        "content_type": "text/plain", "text": entry["words"], "created": entry["date"],  # never guess a date
    }
    if "file" in entry:  # files go in the folder "out", inside the work folder we start in
        os.makedirs("out", exist_ok=True)
        with open(f"out/{entry['id']}.txt", "w") as handle:
            handle.write(entry["file"])
        item["attachments"] = [{"name": "shelf.txt", "type": "text/plain", "file": f"out/{entry['id']}.txt"}]
    return item


def collect(source, entries):
    items, problems = [], []
    for entry in entries:
        try:
            items.append(make_item(source, entry))
        except ValueError as error:
            problems.append({"source_id": entry["id"], "error": "bad-request", "say": str(error)})
    return items, problems


def main():
    request = json.loads(sys.stdin.readline())
    do, settings = request["do"], request["settings"]
    if do == "describe":
        reply = {"reads": "Made-up items.", "leaves": "Nothing."}
    elif do == "check":
        reply = {"say": "The settings work."}
    elif do == "preview":
        items, problems = collect(request["source"], fetch(settings, 0)[:10])
        reply = {"items": items, "problems": problems}
    else:
        after = int(request.get("bookmark") or 0)
        waiting = fetch(settings, after)
        batch = waiting[:3]  # up to 100
        items, problems = collect(request["source"], batch)
        reply = {"items": items, "problems": problems, "next_bookmark": str(batch[-1]["number"] if batch else after), "more": len(waiting) > len(batch)}
    print(json.dumps({"v": 1, "id": request["id"], "ok": True, **reply}), flush=True)


main()
