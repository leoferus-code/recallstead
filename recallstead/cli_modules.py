"""The command line for modules, sources, keys, the map, and erasing items."""

import getpass
import json
import sys
from pathlib import Path

from . import box
from .cli import SAMPLE, clean, confirm, one_line, say, say_report, show_items, show_progress
from .errors import Problem
from .mapfile import SIZE
from .modules import shipped_names


def pairs(values):
    found = {}
    for pair in values:
        name, equals, value = pair.partition("=")
        if not equals or not name:
            raise Problem(f"{pair!r} is not understood. Write name=value.")
        found[name] = value
    return found


def typed(manifest, values):
    """Turn typed words into the kind of value each setting needs."""
    found = pairs(values)
    for name, value in found.items():
        kind = manifest.settings.get(name, {}).get("type")
        if kind == "yes-no":
            if value.lower() not in ("yes", "no", "true", "false"):
                raise Problem(f"{name} is yes or no.")
            found[name] = value.lower() in ("yes", "true")
        elif kind == "number":
            try:
                found[name] = float(value) if "." in value else int(value)
            except ValueError:
                raise Problem(f"{name} must be a number.")
    return found


def read_text(path, limit=SIZE):
    try:
        data = sys.stdin.buffer.read(limit + 1) if path == "-" else Path(path).read_bytes()
        if len(data) > limit:
            raise Problem(f"{path} is too big.")
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise Problem(f"{path} is not UTF-8 text.")


# ---- Erase -----------------------------------------------------------------


def do_erase(brain, args):
    confirm(
        f"The words and files of {len(set(args.ids))} item(s) will be erased now. Undo is then not possible. "
        "The same content will not come back. Backups you made earlier can still hold it.", "erase", args.yes)
    done = brain.intake.erase(args.ids)
    say(f"{len(done)} item(s) erased. This cannot be undone.")


def do_rejected(brain, args):
    rows = brain.intake.erasable()
    say(f"{len(rows)} rejected item(s) are still kept, so you can undo. To remove one now: recallstead erase ID")
    show_rows = rows if args.all else rows[-SAMPLE:]
    for row in show_rows:
        say(f"{row['id']}  {one_line(json.loads(row['item'])['title']) or 'Untitled'}  ({row['source']})")
    if len(rows) > len(show_rows):
        say(f"... and {len(rows) - len(show_rows)} older. Add --all to see them.")


# ---- Modules ---------------------------------------------------------------


def do_module_list(brain, args):
    found = brain.modules.listed()
    for module in found:
        facts = ["on" if module["on"] else "off"]
        facts += [f"does the job {module['job']}"] if module["job"] else []
        facts += [f"sources: {', '.join(module['sources'])}"] if module["sources"] else []
        facts += [f"needs the key {name}" for name in module["keys_missing"]]
        say(f"{module['id']}  {module['name']} {module['version']}  ({module['kind']}, {', '.join(facts)})")
        if module["why_off"]:
            say(f"    {module['why_off']}")
    say(f"{len(found)} module(s).")
    others = [name for name in shipped_names() if name not in {m["id"] for m in found} and name != "map-logic"]
    if others:
        say(f"Comes with Recallstead, not added yet: {', '.join(others)}. Add one with: recallstead module add NAME")


def do_module_show(brain, args):
    module = next((m for m in brain.modules.listed() if m["id"] == args.id), None)
    if not module:
        raise Problem(f"There is no module {args.id!r}. 'recallstead module list' shows what you have.")
    for line in brain.modules.about(args.id):
        say(line)
    manifest = brain.modules.manifest(args.id)
    say(f"Commands: {', '.join(manifest.commands) or 'none'}")
    for name, setting in manifest.settings.items():
        value = module["settings"][name]
        value = "yes" if value is True else "no" if value is False else "empty" if value is None else value
        value = "" if manifest.kind == "connector" else f", now {value}"
        say(f"Setting {name}: {setting['label']} ({setting['type']}{value})")
    say(f"Version {module['version']}, {'on' if module['on'] else 'off'}." + (f" {module['why_off']}" if module["why_off"] else ""))


def do_module_add(brain, args):
    plan = brain.modules.look(args.folder)
    say(f"{plan.manifest.name} {plan.manifest.version}")
    for line in plan.lines:
        say(line)
    confirm("Add this module?", "add", args.yes)
    missing = brain.modules.add(plan)
    say(f"{plan.manifest.id} passed its test and was added.")
    for name in missing:
        say(f"It needs a key: recallstead key set {plan.manifest.id} {name}")
    if plan.manifest.kind == "connector":
        folders = " ".join(f"{name}=FOLDER" for name in plan.manifest.folders)
        say(f"Now tell it where to look: recallstead source add NAME {plan.manifest.id} {folders}".rstrip())
    if plan.manifest.kind == "map-logic":
        say(f"It does nothing until you choose it: recallstead module use {plan.manifest.id}")


def do_module_update(brain, args):
    plan = brain.modules.look(args.folder)
    say(f"{plan.manifest.name}: new version {plan.manifest.version}")
    for line in plan.lines:
        say(line)
    if plan.grown:
        say("New, compared with what you approved:")
        for line in plan.grown:
            say(f"  - {line}")
        confirm("Do you agree to that?", "agree", args.yes)
    brain.modules.update(plan, agreed=bool(plan.grown))
    say(f"{plan.manifest.id} is now version {plan.manifest.version}. It passed its test.")


def do_module_on(brain, args):
    brain.modules.switch(args.id, True)
    say(f"{args.id} is on.")


def do_module_off(brain, args):
    brain.modules.switch(args.id, False)
    say(f"{args.id} is off. Nothing was deleted.")


def do_module_set(brain, args):
    brain.modules.set(args.id, typed(brain.modules.manifest(args.id), args.values))
    say("Saved.")


def do_module_use(brain, args):
    differ = brain.map.use_logic(args.id)
    say(f"{args.id} now decides what goes where on the map. No note was changed.")
    say("It could not be compared with the one before." if differ is None else f"{differ} answer(s) differ from before.")


def do_module_remove(brain, args):
    confirm(f"The program, its keys and its panels will be removed. Its notes stay. Its settings stay for 30 days, in case you add it again.", "remove", args.yes)
    sources = brain.modules.remove(args.id)
    say(f"{args.id} is removed." + (f" These sources stop with it: {', '.join(sources)}." if sources else ""))


def do_module_test(brain, args):
    plan = brain.modules.look(args.folder)
    results = brain.modules.trial_of(plan)
    for name, ok, why in results:
        say(f"{'passed' if ok else 'FAILED'}  {name}" + (f": {why}" if why else ""))
    return 0 if all(ok for _, ok, _ in results) else 1


def do_module_box(brain, args):
    why = box.why_not()
    say(f"The closed box does not work here. {why} Only modules that come with Recallstead can run." if why else "The closed box for modules works on this computer.")
    return 1 if why else 0


def tell_outcome(found):
    if found["say"]:
        say(found["say"])
    for line in found["log"]:
        say(f"log: {line}")
    if found["panel"]:
        say(f"The panel {found['panel']['title']!r} is stored for the console.")
    if not found["ok"]:
        if found["complaint"]:
            say(f"What the module last said:\n{found['complaint']}")
        raise Problem(f"The module did not finish ({found['error']}).")


def do_module_run(brain, args):
    tell_outcome(brain.modules.run(args.id, args.name, pairs(args.values)))


def do_module_panel(brain, args):
    found = brain.modules.panel(args.id, args.name)
    if found["panel"]:
        say(json.dumps(found["panel"], ensure_ascii=False, indent=2))
    tell_outcome(found)


# ---- Keys ------------------------------------------------------------------


def do_key_set(brain, args):
    if args.name not in brain.modules.manifest(args.module).secrets:
        raise Problem(f"{args.module} does not use a key named {args.name!r}.")
    value = getpass.getpass("The key (it is not shown): ") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\n")
    brain.modules.keys.set(args.module, args.name, value)
    say(f"Saved in {brain.modules.keys.path}. It is private to your account, not encrypted, and not in backups.")


def do_key_list(brain, args):
    names = [(module["id"], name) for module in brain.modules.listed() for name in brain.modules.keys.names(module["id"])]
    for module, name in names:
        say(f"{module}: {name}")
    say(f"{len(names)} key(s).")


def do_key_remove(brain, args):
    if not brain.modules.keys.forget(args.module, args.name):
        raise Problem(f"There is no key {args.name!r} for {args.module!r}.")
    say("The key is removed here. If someone may have seen it, also change it where it came from.")


# ---- Sources ---------------------------------------------------------------


def do_source_list(brain, args):
    found = brain.connectors.sources()
    for name, source in found.items():
        settings = ", ".join(f"{key}={value}" for key, value in source["settings"].items())
        say(f"{name}: {source['module']}" + (f" ({settings})" if settings else ""))
    say(f"{len(found)} configured source(s).")


def do_source_add(brain, args):
    say(brain.connectors.add(args.name, args.module, typed(brain.modules.manifest(args.module), args.values)))
    say(f"Look first: recallstead source preview {args.name}\nThen take everything in: recallstead source pull {args.name}")


def do_source_set(brain, args):
    source = brain.connectors.sources().get(args.name)
    if not source:
        raise Problem(f"There is no configured source {args.name!r}.")
    say(brain.connectors.set(args.name, typed(brain.modules.manifest(source["module"]), args.values)))


def do_source_remove(brain, args):
    brain.connectors.remove(args.name)
    say(f"{args.name} is removed. Its notes stay. To hide or delete those: recallstead archive --source {args.name}, or delete --source {args.name}")


def do_source_check(brain, args):
    say(brain.connectors.check(args.name))


def do_source_preview(brain, args):
    items, problems = brain.connectors.preview(args.name)
    for item in items:
        say(f"{one_line(item['title']) or 'Untitled'}  ({item['source_id']})")
        start = one_line(item["text"][:500])[:120]
        if start:
            say(f"    {start}")
    for source_id, why in problems:
        say(f"cannot be taken: {source_id}: {why}")
    say(f"{len(items)} item(s) shown. Nothing was saved.")


def do_source_pull(brain, args):
    report, more = brain.connectors.pull(args.name, show_progress)
    say_report(report)
    if more:
        say("There is more. Run this again to go on.")


def do_source_submit(brain, args):
    say_report(brain.connectors.submit(args.name, read_text(args.file, 5_000_000)))


# ---- The map ---------------------------------------------------------------


def do_map_show(brain, args):
    view = brain.map.view(args.steps)
    if view["problem"]:
        say(view["problem"])
    if not view["groups"]:
        say("There is no map yet. Write one and use: recallstead map try FILE. docs/MODULES.md shows how.")
        return

    def title(note_id):
        return f"{note_id}  {brain.notes.get(note_id).title}"

    names = {step["id"]: step for step in view["next"]}
    if args.steps:
        for note_id in view["notes"]:
            say(title(note_id))
        say(f"{len(view['notes'])} note(s) fit." if view["notes"] else "Nothing here yet.")
        say("Next steps: " + (", ".join(f"{step['id']} {step['name']} ({step['count']})" for step in names.values()) or "none"))
    else:
        def show(parent, depth):
            for group in [g for g in view["groups"] if g["parent"] == parent]:
                say("  " * depth + f"{group['shown_name']} [{group['id']}]  {group['count']} note(s)" + ("  You could split this group." if group["split"] else ""))
                for note_id in group["notes"]:
                    say("  " * depth + f"  - {title(note_id)}")
                show(group["id"], depth + 1)

        show(None, 0)
    for kind, entries in (("Not sure yet", view["not_sure"]), ("Not in any group", [{"note": n, "reasons": []} for n in view["nowhere"]])):
        if entries:
            say(f"{kind}: {len(entries)}")
            for entry in entries:
                say(f"  - {title(entry['note'])}")
                for reason in entry["reasons"]:
                    say(f"      {reason}")


def do_map_try(brain, args):
    moves = brain.map.try_out(read_text(args.file))
    for move in moves[:200]:
        where = [f"leaves {', '.join(move['leaves'])}"] if move["leaves"] else []
        where += [f"goes to {', '.join(move['enters'])}"] if move["enters"] else []
        say(f"{move['note']}  {brain.notes.get(move['note']).title}: {'; '.join(where)}")
    say(f"{len(moves)} note(s) would move. Nothing was changed. To use this map: recallstead map apply {clean(args.file)}")


def do_map_apply(brain, args):
    brain.map.apply(read_text(args.file))
    say("The new map is in use. The old one is kept. To go back: recallstead map undo")


def do_map_undo(brain, args):
    brain.map.undo()
    say("The earlier map is in use again. Doing this once more brings the other one back.")


def do_map_why(brain, args):
    found = brain.map.why(args.note, args.group)
    start = {"in": "It is in", "out": "It is not in", "not-sure": "It is not sure if it belongs in", "not-on-map": "It is not on the map, so not in"}[found["answer"]]
    say(f"{start} {found['name']}. {found['reason']}")
    if found["rule"]:
        say(f"Your rule: {found['rule']}")


def do_map_text(brain, args):
    print(clean(brain.map.text()), end="")


# ---- Reading the command line ----------------------------------------------


def add_commands(command):
    def yes(sub):
        sub.add_argument("--yes", action="store_true", help="do not ask")

    sub = command("erase", do_erase, "remove the words of a held or rejected item at once; this cannot be undone")
    sub.add_argument("ids", nargs="+", metavar="ID")
    yes(sub)
    sub = command("rejected", do_rejected, "list rejected items whose words are still kept")
    sub.add_argument("--all", action="store_true", help="show the whole list")

    def family(name, text, entries):
        deeper = command(name, None, text).add_subparsers(dest="action", required=True, metavar="ACTION")
        for action, run, words, arguments in entries:
            sub = deeper.add_parser(action, help=words, description=words)
            sub.set_defaults(run=run)
            for argument in arguments:
                yes(sub) if argument == "--yes" else sub.add_argument(argument.rstrip("*"), **({"nargs": "*", "metavar": "NAME=VALUE"} if argument == "values*" else {"nargs": "*"} if argument.endswith("*") else {}))

    family("module", "add, run and manage modules", (
        ("list", do_module_list, "list your modules", ()),
        ("show", do_module_show, "say what a module does, reads, changes and sends", ("id",)),
        ("add", do_module_add, "add a module, by folder or by the name of one that comes with Recallstead", ("folder", "--yes")),
        ("update", do_module_update, "put a new version in place of the old one", ("folder", "--yes")),
        ("on", do_module_on, "switch a module on", ("id",)),
        ("off", do_module_off, "switch a module off", ("id",)),
        ("set", do_module_set, "change settings", ("id", "values*")),
        ("run", do_module_run, "run a command of a module", ("id", "name", "values*")),
        ("panel", do_module_panel, "ask a module for a panel", ("id", "name")),
        ("use", do_module_use, "let another map logic do the job; map-logic is the one that comes with Recallstead", ("id",)),
        ("remove", do_module_remove, "remove a module, but not its notes", ("id", "--yes")),
        ("test", do_module_test, "test a module folder with made-up data", ("folder",)),
        ("box", do_module_box, "say if the closed box for modules works here", ()),
    ))
    family("key", "keep the keys that modules need", (
        ("set", do_key_set, "save a key; it is asked for, never typed on this line", ("module", "name")),
        ("list", do_key_list, "list the names of keys, not the keys", ()),
        ("remove", do_key_remove, "remove a key", ("module", "name")),
    ))
    family("source", "bring in notes from other places", (
        ("list", do_source_list, "list the places you set up", ()),
        ("add", do_source_add, "set up a place, such as: source add my-folder folder folder=/path", ("name", "module", "values*")),
        ("set", do_source_set, "change its settings", ("name", "values*")),
        ("check", do_source_check, "ask if the settings work", ("name",)),
        ("preview", do_source_preview, "show up to ten items, without saving", ("name",)),
        ("pull", do_source_pull, "take in what is new", ("name",)),
        ("submit", do_source_submit, "hand over a file with one thing to take in; - reads from a pipe", ("name", "file")),
        ("remove", do_source_remove, "forget a place, but keep its notes", ("name",)),
    ))
    family("map", "see and change the map of your notes", (
        ("show", do_map_show, "show the map, or what fits all the steps you name", ("steps*",)),
        ("try", do_map_try, "see what a new map file would change", ("file",)),
        ("apply", do_map_apply, "use a new map file", ("file",)),
        ("undo", do_map_undo, "go back to the map before", ()),
        ("why", do_map_why, "why is this note here, or missing?", ("note", "group")),
        ("text", do_map_text, "print the map file in use", ()),
    ))
