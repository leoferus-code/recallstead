"""What every map logic must answer. Written by hand from the design, not by running a logic."""

TODAY = "2030-03-10"

MAP = """
format = 1
[[group]]
id = "pots"
name = "Pottery"
all = [ { field = "label", is = "Pottery" } ]
none = [ { field = "label", is = "finished" } ]
[[group]]
id = "recent"
name = "Recent"
parent = "pots"
all = [ { field = "created", within_days = 5 } ]
[[group]]
id = "rooms"
name = "Kitchen or garden"
any = [ { field = "my.room", is = "kitchen" }, { field = "my.room", one_of = ["garden", "yard"] } ]
[[group]]
id = "shelf"
name = "A heading"
parent = "pots"
[[group]]
id = "glaze"
name = "Glaze"
parent = "shelf"
all = [ { field = "text", contains = "GLAZE" }, { field = "title", is_not = "Old list" } ]
[[group]]
id = "early"
name = "Written before March"
any = [ { field = "created", before = 2030-03-01 }, { field = "label", is = "old" } ]
[[group]]
id = "late"
name = "Due later"
all = [ { field = "due", after = 2030-03-10 } ]
[[group]]
id = "strict"
name = "Room, and unsure without one"
all = [ { field = "my.room", is = "kitchen", if_missing = "not-sure" }, { field = "due", exists = false } ]
[[group]]
id = "other"
name = "Not from the folder"
none = [ { field = "source", is = "my-folder" }, { field = "updated", before = 2030-01-01 } ]
[[group]]
id = "plain"
name = "Not kitchen"
all = [ { field = "my.room", is_not = "kitchen" }, { field = "type", is_not = "book", if_missing = "no" } ]
[[filter]]
id = "from"
name = "From my folder"
all = [ { field = "source", is = "my-folder" } ]
"""

NOTES = [
    {"id": "n-1", "facts": {"title": "Kiln", "text": "Blue glaze cracked.", "label": ["pottery", "test"], "created": "2030-03-05", "source": "my-folder", "my.room": "Kitchen", "type": "note"}},
    {"id": "n-2", "facts": {"title": "Old  LIST", "text": "glaze", "label": ["POTTERY"], "due": "2030-03-11"}},
    {"id": "n-3", "facts": {"title": "Done", "label": ["pottery", "Finished"], "created": "2030-02-28", "updated": "2029-12-31", "my.room": "yard"}},
    {"id": "n-4", "facts": {"title": "Loose", "text": "", "label": ["old"], "due": "2030-03-10", "updated": "2030-01-01", "type": "List"}},
]

I, O, N = "in", "out", "not-sure"
#            pots recent rooms shelf glaze early late strict other plain from
EXPECTED = {
    "n-1": [I, I, I, O, I, O, O, I, O, O, I],
    "n-2": [I, N, O, O, O, N, I, O, N, O, O],
    "n-3": [O, O, I, O, O, I, O, O, O, O, O],
    "n-4": [O, O, O, O, O, I, O, O, I, I, O],
}
BOXES = ["pots", "recent", "rooms", "shelf", "glaze", "early", "late", "strict", "other", "plain", "from"]
