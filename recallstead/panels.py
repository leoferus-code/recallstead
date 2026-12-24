"""Panels: a module describes one, the console draws it.

check() lets through only the known pieces, as plain words and numbers, so a
module cannot send page code, styles or pictures. The clean copy is stored
for the console.
"""

import math

from .errors import Problem
from .notes import _ID as NOTE_ID

ELEMENTS, DEPTH, LONG, SHORT = 2000, 6, 5000, 300
FIELD_TYPES = ("text", "yes-no", "number", "date", "choice")
_PIECES = {
    "heading": ({"text"}, set()), "text": ({"text"}, set()), "list": ({"items"}, set()), "tree": ({"items"}, set()),
    "form": ({"fields", "command", "text"}, {"args"}), "button": ({"text", "command"}, {"args"}),
    "chart": ({"kind", "points"}, {"title"}), "note": ({"note", "text"}, set()),
}


class _Checker:
    def __init__(self, manifest):
        self.manifest = manifest
        self.left = ELEMENTS

    def shape(self, value, needed, allowed, what):
        self.left -= 1
        if self.left < 0:
            raise Problem(f"The panel has more than {ELEMENTS} parts.")
        if not isinstance(value, dict) or not needed <= set(value) or set(value) - needed - allowed:
            raise Problem(f"A {what} in the panel has the wrong form.")
        return value

    def text(self, value, limit=SHORT):
        if not isinstance(value, str) or len(value) > limit:
            raise Problem(f"Words in the panel are missing or longer than {limit} characters.")
        return value

    def many(self, value, limit=ELEMENTS):
        if not isinstance(value, list) or len(value) > limit:
            raise Problem("A list in the panel has the wrong form or is too long.")
        return value

    def action(self, value):
        """The command of a button or form, with fixed extra words."""
        if value["command"] not in self.manifest.commands:
            raise Problem("The panel uses a command that is not in the manifest.")
        return {"command": value["command"], "args": self.args(value.get("args", {}))}

    @staticmethod
    def args(value):
        if not isinstance(value, dict) or len(value) > 20 or not all(isinstance(v, str) and len(k) <= 50 and len(v) <= LONG for k, v in value.items()):
            raise Problem("The args of a button or form must be a few short words.")
        return dict(value)

    def note(self, value):
        if not isinstance(value, str) or not NOTE_ID.fullmatch(value):
            raise Problem("The panel names a note in the wrong way.")
        return value

    def items(self, values, tree=False, depth=0):
        if depth > DEPTH:
            raise Problem("The tree in the panel is too deep.")
        clean = []
        for value in self.many(values):
            self.shape(value, {"text"}, {"note", "buttons", "items"} if tree else {"note", "buttons"}, "list item")
            item = {"text": self.text(value["text"], LONG)}
            if value.get("note") is not None:
                item["note"] = self.note(value["note"])
            if value.get("buttons"):
                item["buttons"] = [self.button(b) for b in self.many(value["buttons"], 10)]
            if value.get("items"):
                item["items"] = self.items(value["items"], True, depth + 1)
            clean.append(item)
        return clean

    def button(self, value):
        self.shape(value, {"text", "command"}, {"args"}, "button")
        return {"text": self.text(value["text"]), **self.action(value)}

    def field(self, value):
        self.shape(value, {"id", "label", "type"}, {"options"}, "form field")
        options = [self.text(o) for o in self.many(value.get("options", []), 200)]
        if value["type"] not in FIELD_TYPES or (value["type"] == "choice") != bool(options):
            raise Problem("A form field in the panel has an unknown type or wrong options.")
        return {"id": self.text(value["id"], 50), "label": self.text(value["label"]), "type": value["type"], "options": options}

    def point(self, value):
        self.shape(value, {"text", "value"}, set(), "chart point")
        number = value["value"]
        if isinstance(number, bool) or not isinstance(number, (int, float)) or abs(number) > 1e15 or not math.isfinite(number):
            raise Problem("A chart point in the panel needs an ordinary number.")
        return {"text": self.text(value["text"]), "value": number}

    def piece(self, value):
        kind = value.get("piece") if isinstance(value, dict) else None
        if not isinstance(kind, str) or kind not in _PIECES:
            raise Problem(f"The panel has a piece that is not known. Pieces are: {', '.join(_PIECES)}.")
        needed, allowed = _PIECES[kind]
        self.shape(value, needed | {"piece"}, allowed, kind)
        clean = {"piece": kind}
        if kind in ("heading", "text", "form", "button", "note"):
            clean["text"] = self.text(value["text"], LONG if kind == "text" else SHORT)
        if kind in ("form", "button"):
            clean.update(self.action(value))
        if kind in ("list", "tree"):
            clean["items"] = self.items(value["items"], kind == "tree")
        elif kind == "form":
            clean["fields"] = [self.field(f) for f in self.many(value["fields"], 50)]
        elif kind == "note":
            clean["note"] = self.note(value["note"])
        elif kind == "chart":
            if value["kind"] not in ("bar", "line"):
                raise Problem("A chart in the panel must be a bar or a line chart.")
            clean.update(kind=value["kind"], title=self.text(value.get("title", "")), points=[self.point(p) for p in self.many(value["points"], 500)])
        return clean


def check(panel, manifest):
    """Return a clean copy of a panel, or raise Problem.

    The short form {"panel", "title", "items"} is one list. The long form has
    "pieces" instead of "items".
    """
    checker = _Checker(manifest)
    if not isinstance(panel, dict) or ("items" in panel) == ("pieces" in panel):
        raise Problem("A panel needs either items or pieces.")
    checker.shape(panel, {"panel", "title"}, {"items", "pieces"}, "panel")
    if panel["panel"] not in manifest.panels:
        raise Problem("The module sent a panel that is not in its manifest.")
    pieces = [{"piece": "list", "items": panel["items"]}] if "items" in panel else checker.many(panel["pieces"], 200)
    return {"panel": panel["panel"], "title": checker.text(panel["title"]), "pieces": [checker.piece(p) for p in pieces]}
