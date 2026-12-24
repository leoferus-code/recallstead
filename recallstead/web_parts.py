"""What the page can do with parts (modules) and places (sources)."""

import re
import secrets
from pathlib import Path

from . import box
from .connectors import BATCHES, pull_batch
from .errors import Problem
from .manifest import summary
from .modules import shipped_names
from .notes import one_line
from .web_backup import folder_from
from .web_core import Args, Job, action
from .web_review import WORDS

MAP_LOGIC = "map-logic"
MISSING = re.compile(r"It can also use the program (\S+), which is not on this computer\.")


def in_plain_words(lines):
    """Say what a missing program means, not only that it is missing."""
    def meaning(match):
        if match[1] == "pdftotext":
            return ("PDF files will be skipped for now. To read them, install the program pdftotext. "
                    "It is often in the package poppler-utils. After that, look for new items again.")
        return f"It works without the program {match[1]}, but it may do less. That program is not on this computer."
    return [MISSING.sub(meaning, line) for line in lines]


def _settings(manifest, values):
    return [{"id": key, "label": setting["label"], "type": setting["type"], "options": setting["options"], "value": values.get(key)} for key, setting in manifest.settings.items()]


@action("parts")
def parts(console, args, brain):
    found, listed = [], brain.modules.listed()
    for module in listed:
        told = {key: module[key] for key in ("id", "name", "version", "kind", "on", "why_off", "job", "sources", "keys_missing", "shipped")}
        told.update(lines=[], panels=[], settings=[], keys=[])
        try:
            manifest = brain.modules.manifest(module["id"])
        except Problem as error:
            told["why_off"] = str(error)
        else:
            told.update(lines=summary(manifest), panels=list(manifest.panels), keys=list(manifest.secrets),
                        settings=[] if manifest.kind == "connector" else _settings(manifest, module["settings"]))
        found.append(told)
    have = {module["id"] for module in listed}
    others = [_offer(brain, name) for name in shipped_names() if name not in have and name != MAP_LOGIC]
    return {"parts": found, "offers": others, "own_logic": any(module["job"] == MAP_LOGIC for module in listed)}


def _offer(brain, name):
    try:
        plan = brain.modules.look(name)
        return {"id": name, "name": plan.manifest.name, "summary": plan.manifest.summary, "problem": None}
    except Problem as error:
        return {"id": name, "name": name, "summary": "", "problem": str(error)}


@action("part-look")
def part_look(console, args, brain):
    """Read a module and say what it would mean to add it. Nothing is changed."""
    name = args.text("name", None)
    if name is not None and name not in shipped_names():
        raise Problem("This part does not come with Recallstead.")
    where = name or str(folder_from(args))
    plan = brain.modules.look(where)
    looked = console.memory.setdefault("looked", {})
    if len(looked) > 20:
        looked.clear()
    token = secrets.token_hex(8)
    looked[token] = (where, plan.fingerprint)
    have = next((module for module in brain.modules.listed() if module["id"] == plan.manifest.id), None)
    return {"token": token, "id": plan.manifest.id, "name": plan.manifest.name, "version": plan.manifest.version, "kind": plan.manifest.kind,
            "lines": in_plain_words(plan.lines), "grown": plan.grown, "have": have and have["version"], "shipped": plan.shipped}


@action("part-add")
def part_add(console, args, brain):
    """Add or update a module the owner has just looked at and agreed to."""
    where, seen = console.memory.get("looked", {}).get(args.text("token"), (None, None))
    if not where:
        raise Problem("Look at the part first, then add it.")
    plan = brain.modules.look(where)
    if plan.fingerprint != seen:
        raise Problem("The files of this part changed after you looked at it. Nothing was added. Look at it again.")
    if any(module["id"] == plan.manifest.id for module in brain.modules.listed()):
        brain.modules.update(plan, agreed=True)
    else:
        brain.modules.add(plan)
    return {"id": plan.manifest.id}


@action("part-switch")
def part_switch(console, args, brain):
    brain.modules.switch(args.text("id"), args.yes("on"))


@action("part-remove")
def part_remove(console, args, brain):
    return {"places": brain.modules.remove(args.text("id"))}


@action("part-use")
def part_use(console, args, brain):
    return {"differ": brain.map.use_logic(args.text("id"))}


@action("part-set")
def part_set(console, args, brain):
    brain.modules.set(args.text("id"), args.table("values"))


@action("part-key")
def part_key(console, args, brain):
    module_id, name, value = args.text("id"), args.text("name"), args.text("value", limit=100_000)
    if name not in brain.modules.manifest(module_id).secrets:
        raise Problem("This part does not use such a key.")
    brain.modules.keys.set(module_id, name, value) if value else brain.modules.keys.forget(module_id, name)


@action("part-panel")
def part_panel(console, args, brain):
    module_id = args.text("id")
    found = brain.modules.panel(module_id, args.text("panel"))
    return {**found, "name": brain.modules.manifest(module_id).name}


@action("part-run")
def part_run(console, args, brain):
    return brain.modules.run(args.text("id"), args.text("command"), args.table("args", {}))


@action("box", needs_brain=False)
def box_works(console, args):
    return {"why_not": box.why_not()}


# ---- Places that notes come from ------------------------------------------


@action("places")
def places(console, args, brain):
    configured = brain.connectors.sources()
    names = {row[0] for row in brain.records.all("SELECT source FROM source_items UNION SELECT source FROM tray WHERE status IN ('waiting', 'later', 'held')")}
    found = []
    for name in sorted(names | set(configured), key=str.casefold):
        source = configured.get(name)
        told = {"name": name, "set_up": source is not None, "part": source and source["module"], "settings": [], "commands": [],
                "trusted": brain.intake.trusted(name), "kept": brain.privacy.has("source", name), "from_part": name.startswith("module:"),
                "notes": len(brain.intake.notes_from(name)), "waiting": len(brain.intake.tray(source=name)), "looked": brain.intake.bookmark(name) is not None}
        if source:
            try:
                manifest = brain.modules.manifest(source["module"])
                told.update(settings=_settings(manifest, source["settings"]), commands=list(manifest.commands))
            except Problem:
                pass
        found.append(told)
    kinds = []
    for module in brain.modules.listed():
        if module["kind"] == "connector" and module["on"]:
            kinds.append({"id": module["id"], "name": module["name"], "settings": _settings(brain.modules.manifest(module["id"]), {})})
    return {"places": found, "kinds": kinds}


def _values(args, manifest):
    values = args.table("settings")
    for name in manifest.folders:
        if isinstance(values.get(name), str):
            values[name] = str(folder_from(Args(values), name))
    return {name: value for name, value in values.items() if value is not None}


@action("place-add")
def place_add(console, args, brain):
    """Set up a place. The connector looks if the settings work, and tells how much is there."""
    module_id = args.text("part")
    manifest = brain.modules.manifest(module_id)
    values, name = _values(args, manifest), one_line(args.text("name", "", 100))
    if not name:  # named after its folder
        folder = next((values[key] for key in manifest.folders if key in values), "")
        base = (one_line(Path(folder).name.replace(":", " ")) or manifest.name)[:80]
        taken, name, number = brain.connectors.sources(), base, 1
        while name in taken:
            number += 1
            name = f"{base} {number}"
    return {"name": name, "say": brain.connectors.add(name, module_id, values)}


@action("place-set")
def place_set(console, args, brain):
    name = args.text("name")
    source = brain.connectors.sources().get(name)
    if not source:
        raise Problem("This place is not set up any more.")
    return {"say": brain.connectors.set(name, _values(args, brain.modules.manifest(source["module"])))}


@action("place-preview")
def place_preview(console, args, brain):
    name = args.text("name")
    say = brain.connectors.check(name)
    items, problems = brain.connectors.preview(name)
    return {
        "say": say, "items": [{"title": one_line(item["title"]) or "Untitled", "place": item["source_id"], "start": one_line(item["text"][:500])[:160]} for item in items],
        "problems": [{"place": place, "why": why} for place, why in problems],
    }


@action("place-pull", needs_brain=False)
def place_pull(console, args):
    """Bring in everything new, batch by batch. Between two batches the page can do other things."""
    name = args.text("name")
    with console.brain() as brain:
        if name not in brain.connectors.sources():
            raise Problem("This place is not set up any more.")
    job = Job("import", "Bringing in items", about=name)
    job.can_stop = True

    def work(job):
        total, more = dict.fromkeys(WORDS, 0), True
        for _ in range(BATCHES):
            with console.brain() as brain:
                ready, settings = brain.connectors._open(name)
                before = brain.intake.bookmark(name)
                report, after, more, _ = pull_batch(brain, ready, name, settings, before, keys=brain.modules.keys)
            job.lines += [f"{place}: {why}" for place, why in report.pop("problems")]
            for key, count in report.items():
                total[key] += count
            job.done = sum(total.values())
            if more and after == before:
                raise Problem(f"{name} says there is more, but does not get any further. What came in so far is stored.")
            if not more or job.stopping:
                break
        told = [f"{total[key]} {words}." for key, words in WORDS.items() if total[key]]
        if job.lines:
            told.append(f"{len(job.lines)} could not be taken. The list says why.")
        if more:
            told.append("There is more. Look for new items again to go on.")
        return " ".join(told) or "There was nothing new."

    return {"job": console.start(job, work)}


@action("place-remove")
def place_remove(console, args, brain):
    brain.connectors.remove(args.text("name"))


@action("place-trust")
def place_trust(console, args, brain):
    brain.intake.trust(args.text("name"), args.yes("on"))
