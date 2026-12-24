"""Modules: adding, running, updating, replacing and removing them.

choices/modules.json holds what the owner approved. choices/modules/ holds
the programs, one folder for each version. Before every run the files are
compared with the fingerprint that was approved.
"""

import json
import os
import re
import shutil
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from . import box, files, panels
from .desk import Desk
from .errors import Problem
from .gate import Gate
from .keys import Keys
from .manifest import CORE_API, ID, KINDS_NOW, Manifest, check_setting, collect, fingerprint, growth, manifest_of, summary

SHIPPED = Path(__file__).parent / "shipped"
KEEP_SETTINGS_DAYS = 30
_PROGRAM = re.compile(r"p-[A-Za-z0-9_]{1,40}")
EMPTY = {"format": 1, "modules": {}, "jobs": {}, "sources": {}, "removed": {}}


@dataclass(frozen=True)
class Plan:
    """What adding or updating a module would mean. Shown to the owner first."""

    manifest: Manifest
    files: dict = field(repr=False)
    fingerprint: str
    shipped: bool
    lines: list     # the plain summary
    grown: list     # only for an update: what it may do that it could not before


@dataclass(frozen=True)
class Ready:
    """A module that passed every check and may run now."""

    manifest: Manifest
    program: Path
    boxed: bool
    settings: dict


def shipped_names():
    return sorted(path.name for path in SHIPPED.iterdir() if (path / "module.toml").is_file())


def _shipped_print(name):
    return fingerprint(collect(SHIPPED / name)) if name in shipped_names() else None


def with_defaults(manifest, given):
    """All settings: the default, or a given value that still fits."""
    settings = {}
    for name, setting in manifest.settings.items():
        settings[name] = setting["default"]
        if name in given:
            try:
                settings[name] = check_setting(name, setting, given[name])
            except Problem:
                pass  # an update changed what is allowed
    return settings


def launch(brain, ready, request, *, settings=None, keys=None, network=True, work=None, seconds=None):
    """Run a module once and return (box.Result, desk)."""
    manifest, folders, settings = ready.manifest, {}, dict(settings or {})
    for name in manifest.folders:
        if settings.get(name) and ready.boxed:
            folders[f"/folder/{name}"] = settings[name]
            settings[name] = f"/folder/{name}"
    request = {"v": 1, "id": "r1", **request, "settings": settings}
    gate = Gate(manifest.network, "/gate" if ready.boxed else None) if manifest.network and network else None
    desk = Desk(brain, manifest, keys, gate)
    try:
        result = box.run(
            ready.program, manifest.file, request, desk.answer, seconds=seconds or manifest.seconds, memory_mb=manifest.memory_mb,
            boxed=ready.boxed, folders=folders, work=work, gate=gate and gate.folder,
        )
    finally:
        if gate:
            gate.close()
    return result, desk


class Modules:
    def __init__(self, brain):
        self.brain = brain
        self.path = brain.folder / "choices" / "modules.json"
        self.folder = brain.folder / "choices" / "modules"
        self.keys = Keys(brain.home)

    # ---- The choices file ------------------------------------------------

    def _load(self):
        try:
            data = json.loads(files.read_file(self.path)[0])
        except FileNotFoundError:
            return json.loads(json.dumps(EMPTY))
        except ValueError:
            data = None
        if not _sound(data):
            raise Problem(f"The file with your module choices cannot be used: {self.path}. Restore it from a backup, or move it away and add your modules again.")
        return data

    def _store(self, data):
        today = date.today().isoformat()
        data["removed"] = {key: old for key, old in data["removed"].items() if old["until"] >= today}
        files.write_atomic(self.path, (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode())

    @contextmanager
    def change(self):
        data = self._load()
        yield data
        self._store(data)

    def _entry(self, data, module_id):
        entry = data["modules"].get(module_id)
        if not entry:
            raise Problem(f"There is no module {module_id!r}. 'recallstead module list' shows what you have.")
        return entry

    def tidy(self):
        """Remove program folders that no choice points to, left by a crash."""
        if not self.folder.is_dir() or not self.path.exists():
            return
        try:
            entries = self._load()["modules"]
            wanted = {(key, entry["program"]) for key, entry in entries.items()}
        except (Problem, KeyError, TypeError):
            return  # leave everything until the owner has looked at it
        for path in list(self.folder.iterdir()):
            for program in list(path.iterdir()) if path.is_dir() and not path.is_symlink() else []:
                if (path.name, program.name) not in wanted:
                    box.empty_folder(program)
            if path.name not in entries:
                box.empty_folder(path) if path.is_dir() else files.remove_file(path)

    # ---- Looking ---------------------------------------------------------

    def listed(self):
        """[{"id", "name", "version", "kind", "on", "why_off", "job", "sources", "settings", "keys_missing", "shipped"}]"""
        data, found = self._load(), []
        for module_id, entry in sorted(data["modules"].items()):
            manifest = self._manifest(module_id, entry)
            found.append({
                "id": module_id, "name": manifest.name if manifest else module_id, "version": entry["version"], "kind": entry["kind"],
                "on": entry["on"], "why_off": entry.get("why_off"), "job": next((job for job, who in data["jobs"].items() if who == module_id), None),
                "sources": sorted(name for name, source in data["sources"].items() if source["module"] == module_id),
                "settings": with_defaults(manifest, entry["settings"]) if manifest else {},
                "keys_missing": [name for name in manifest.secrets if self.keys.get(module_id, name) is None] if manifest else [],
                "shipped": entry["fingerprint"] == _shipped_print(module_id),
            })
        return found

    def about(self, module_id):
        """The plain summary of a module that was added."""
        return summary(self.manifest(module_id))

    def manifest(self, module_id):
        """The manifest of a module that was added, or Problem."""
        manifest = self._manifest(module_id, self._entry(self._load(), module_id))
        if not manifest:
            raise Problem(f"The files of the module {module_id} cannot be read. Update or remove it.")
        return manifest

    def _manifest(self, module_id, entry):
        try:
            return manifest_of(collect(self.folder / module_id / entry["program"]))
        except (Problem, OSError):
            return None

    def look(self, folder):
        """Read a module folder, or a shipped module by name. Changes nothing."""
        name = str(folder)
        shipped = name in shipped_names()
        found = collect(SHIPPED / name if shipped else Path(folder).expanduser())
        manifest = manifest_of(found)
        mark = fingerprint(found)
        shipped = mark == _shipped_print(manifest.id)
        if not shipped and manifest.id in shipped_names():
            raise Problem(f"The id {manifest.id!r} belongs to a module that comes with Recallstead, and this is not that module. It was refused.")
        self._usable(manifest, shipped)
        lines = summary(manifest)
        lines.append(f"Made by: {manifest.maker}" + (" (it comes with Recallstead)" if shipped else " (this is what the module says about itself; nobody checked it)"))
        if [when for when in manifest.runs_when if when != "on-demand"]:
            lines.append("It would like to run on a schedule. This version runs modules only when you start them.")
        for program in manifest.optional:
            if not shutil.which(program, path="/usr/bin"):
                lines.append(f"It can also use the program {program}, which is not on this computer.")
        entry = self._load()["modules"].get(manifest.id)
        old = self._manifest(manifest.id, entry) if entry else None
        # If the old files are unreadable, we cannot compare, so everything counts as new.
        grown = growth(old, manifest) if old else ["everything listed above"] if entry else []
        return Plan(manifest, found, mark, shipped, lines, grown)

    def _usable(self, manifest, shipped):
        if manifest.kind not in KINDS_NOW or manifest.language != "python":
            raise Problem(f"This version of Recallstead cannot use modules of the kind {manifest.kind if manifest.kind not in KINDS_NOW else manifest.language!r} yet.")
        if not manifest.fits_core():
            raise Problem(f"This module needs core version {manifest.core_api}. This Recallstead has {CORE_API[0]}.{CORE_API[1]}.")
        for program in manifest.required:
            if not shutil.which(program, path="/usr/bin"):
                raise Problem(f"This module needs the program {program}, which is not on this computer.")
        self._boxed(shipped)

    def _boxed(self, shipped):
        """Must this run in the box? Raises Problem if it must and cannot."""
        why = box.why_not()
        if not why:
            return True
        if not shipped:
            raise Problem(f"The closed box for modules does not work on this computer. {why} Until it does, only modules that come with Recallstead can run.")
        notice = f"The closed box for modules does not work on this computer. {why} A module that comes with Recallstead ran without it."
        if notice not in self.brain.notes.notices:
            self.brain.notes.notices.append(notice)
        return False

    # ---- Adding and updating ---------------------------------------------

    def add(self, plan):
        """Add a module the owner agreed to. Returns the names of keys it still needs."""
        manifest = plan.manifest
        if manifest.id in self._load()["modules"]:
            raise Problem(f"You already have the module {manifest.id}. Use: recallstead module update {manifest.id} FOLDER")
        program = self._place(plan)
        with self.change() as data:
            old = data["removed"].pop(manifest.id, None)
            # Another program with the same id must not inherit a folder the owner once picked.
            if not old or old["fingerprint"] != plan.fingerprint:
                old = {"settings": {}, "sources": {}}
            settings = {key: value for key, value in old["settings"].items() if key in manifest.settings}
            # Map logic waits until the owner chooses it for the job.
            data["modules"][manifest.id] = {**self._facts(plan, program), "on": manifest.kind != "map-logic", "settings": settings}
            for name, source in old["sources"].items():
                if manifest.kind == "connector":
                    data["sources"].setdefault(name, source)
        self.brain.records.log("added a module", f"{manifest.id} {manifest.version}")
        return [name for name in manifest.secrets if self.keys.get(manifest.id, name) is None]

    @staticmethod
    def _facts(plan, program):
        return {"version": plan.manifest.version, "kind": plan.manifest.kind, "program": program.name, "fingerprint": plan.fingerprint}

    def _place(self, plan):
        """Copy the program in, and let it pass its test before it counts."""
        self._usable(plan.manifest, plan.shipped)
        home = self.folder / plan.manifest.id
        files.make_folder(home)
        program = Path(tempfile.mkdtemp(prefix="p-", dir=home))
        try:
            for path, data in plan.files.items():
                files.make_folder((program / path).parent)
                files.write_atomic(program / path, data)
            if fingerprint(collect(program, everything=True)) != plan.fingerprint:
                raise Problem("The module could not be copied exactly. Nothing was changed.")
            bad = [f"{name}: {say}" for name, ok, say in self.trial(plan.manifest, program, plan.shipped) if not ok]
            if bad:
                raise Problem("The module did not pass its test, so nothing was changed.\n" + "\n".join(bad[:10]))
        except BaseException:
            box.empty_folder(program)
            if not any(home.iterdir()):
                files.remove_folder(home)
            raise
        return program

    def update(self, plan, agreed=False):
        """Replace the program of a module. The old one stays unless the new one passes its test."""
        module_id = plan.manifest.id
        entry = self._entry(self._load(), module_id)
        if entry["kind"] != plan.manifest.kind:
            raise Problem("The new version is another kind of module. Remove the old one first.")
        if entry["fingerprint"] == plan.fingerprint and self._intact(module_id, entry):
            raise Problem(f"This is the same as what you have: {module_id} {entry['version']}.")
        old = self._manifest(module_id, entry)
        grown = growth(old, plan.manifest) if old else plan.grown
        if grown and not agreed:
            raise Problem(f"The new version of {module_id} asks for more: {'; '.join(grown)}. It needs your yes first. Nothing was changed.")
        program = self._place(plan)
        try:
            tests = None
            if self._load()["jobs"].get("map-logic") == module_id:
                tests = self.brain.map.check_logic_fits(Ready(plan.manifest, program, self._boxed(plan.shipped), {}))
            with self.change() as data:
                entry = self._entry(data, module_id)
                before = self.folder / module_id / entry["program"]
                entry.update(self._facts(plan, program), **({} if tests is None else {"tests": tests}))
                if entry.pop("why_off", None):  # it was switched off for its files, and those are new now
                    entry["on"] = plan.manifest.kind != "map-logic" or data["jobs"].get("map-logic") == module_id
        except BaseException:
            box.empty_folder(program)
            raise
        box.empty_folder(before)
        self.forget_panels(module_id)
        self.brain.records.log("updated a module", f"{module_id} {plan.manifest.version}")

    def _intact(self, module_id, entry):
        try:
            return fingerprint(collect(self.folder / module_id / entry["program"], everything=True)) == entry["fingerprint"]
        except (Problem, OSError):
            return False

    # ---- On, off, settings, removing -------------------------------------

    def switch(self, module_id, on):
        with self.change() as data:
            entry = self._entry(data, module_id)
            if entry["kind"] == "map-logic":
                raise Problem("Map logic is not switched on or off. Choose which one does the job: recallstead module use ID")
            if on and not self._intact(module_id, entry):
                raise Problem(f"The files of {module_id} are not the ones you approved. Update or remove it.")
            entry["on"] = on
            entry.pop("why_off", None)
        self.brain.records.log("switched a module on" if on else "switched a module off", module_id)

    def _switch_off(self, module_id, why):
        with self.change() as data:
            data["modules"][module_id].update(on=False, why_off=why)
        self.brain.records.log("switched a module off", f"{module_id}: {why}")
        raise Problem(f"The module {module_id} was switched off. {why} Update or remove it.")

    def set(self, module_id, values):
        """Change settings of a module. Connectors keep theirs with each source."""
        with self.change() as data:
            entry = self._entry(data, module_id)
            manifest = self._manifest(module_id, entry)
            if manifest and manifest.kind == "connector":
                raise Problem("The settings of a connector belong to a source: recallstead source set NAME SETTING=VALUE")
            entry["settings"].update(self.checked_settings(manifest, values))

    def checked_settings(self, manifest, values):
        clean = {}
        for name, value in values.items():
            setting = manifest.settings.get(name) if manifest else None
            if not setting:
                known = ", ".join(manifest.settings) if manifest and manifest.settings else "none"
                raise Problem(f"There is no setting {name!r}. Settings are: {known}.")
            clean[name] = check_setting(name, setting, value)
            if setting["type"] == "folder":
                clean[name] = self.check_folder(value)
        return clean

    def check_folder(self, value):
        """A folder for a connector: real, and never one that shows Recallstead itself."""
        try:
            real = Path(value).expanduser().resolve(strict=True)
        except (OSError, RuntimeError):
            real = None
        if not real or not real.is_dir():
            raise Problem(f"There is no folder {value}. Is the disk connected?")
        home = self.brain.home.resolve()
        if real == home or real in home.parents or home in real.parents:
            raise Problem(f"The folder {real} holds Recallstead's own files, or is inside them. Pick another folder.")
        return str(real)

    def remove(self, module_id):
        """Remove program, keys and panels. Notes stay. Settings stay for 30 days."""
        with self.change() as data:
            entry = self._entry(data, module_id)
            if module_id in data["jobs"].values():
                raise Problem(f"{module_id} does a job for you. First choose another: recallstead module use map-logic")
            sources = {name: source for name, source in data["sources"].items() if source["module"] == module_id}
            until = (date.today() + timedelta(days=KEEP_SETTINGS_DAYS)).isoformat()
            data["removed"][module_id] = {"fingerprint": entry["fingerprint"], "settings": entry["settings"], "sources": sources, "until": until}
            data["sources"] = {name: source for name, source in data["sources"].items() if name not in sources}
            del data["modules"][module_id]
        self.keys.forget(module_id)
        self.forget_panels(module_id)
        box.empty_folder(self.folder / module_id)
        self.brain.records.log("removed a module", module_id)
        return sorted(sources)

    # ---- Running ---------------------------------------------------------

    def ready(self, module_id):
        """Check a module right before it runs. Switches it off if something is wrong."""
        entry = self._entry(self._load(), module_id)
        if not entry["on"]:
            why = f" {entry['why_off']}" if entry.get("why_off") else ""
            raise Problem(f"The module {module_id} is switched off.{why}")
        program = self.folder / module_id / entry["program"]
        if not self._intact(module_id, entry):
            self._switch_off(module_id, "Its files were changed without an update.")
        try:
            manifest = manifest_of(collect(program))
            if not manifest.fits_core():
                raise Problem(f"It needs core version {manifest.core_api}, and this Recallstead has {CORE_API[0]}.{CORE_API[1]}.")
        except Problem as error:
            self._switch_off(module_id, str(error))
        boxed = self._boxed(entry["fingerprint"] == _shipped_print(module_id))
        return Ready(manifest, program, boxed, with_defaults(manifest, entry["settings"]))

    def run(self, module_id, command, args=None):
        """Run a command of a feature module. Returns what outcome() returns."""
        ready = self.ready(module_id)
        if ready.manifest.kind != "feature":
            raise Problem("Only a feature module has commands. Use 'recallstead source' for a connector and 'recallstead map' for the map.")
        if command not in ready.manifest.commands:
            raise Problem(f"{module_id} has no command {command!r}. It has: {', '.join(ready.manifest.commands) or 'none'}.")
        return self._go(ready, {"do": "run", "command": command, "args": panels._Checker.args(args or {})})

    def panel(self, module_id, name):
        """Ask a module for a fresh panel. Same result as run()."""
        ready = self.ready(module_id)
        if name not in ready.manifest.panels:
            raise Problem(f"{module_id} has no panel {name!r}. It has: {', '.join(ready.manifest.panels) or 'none'}.")
        return self._go(ready, {"do": "panel", "panel": name})

    def _go(self, ready, request):
        module_id = ready.manifest.id
        result, desk = launch(self.brain, ready, request, settings=ready.settings, keys=self.keys)
        found = outcome(ready.manifest, result, desk)
        self.brain.records.log("ran a module", f"{module_id} {request.get('command') or request.get('panel')}: {'done' if found['ok'] else found['error']}")
        if found["panel"]:
            self._keep_panel(module_id, found["panel"])
        return found

    # ---- Panels ----------------------------------------------------------

    def _panel_path(self, module_id):
        return self.brain.state / "panels" / f"{module_id}.json"

    def stored_panels(self, module_id):
        """The last checked panels of a module, as {name: panel}."""
        try:
            return json.loads(files.read_file(self._panel_path(module_id))[0])
        except (OSError, ValueError, Problem):
            return {}

    def _keep_panel(self, module_id, panel):
        path = self._panel_path(module_id)
        files.make_folder(path.parent)
        files.write_atomic(path, json.dumps({**self.stored_panels(module_id), panel["panel"]: panel}, ensure_ascii=False).encode())

    def forget_panels(self, module_id=None):
        """Panels hold words from notes, so they go when notes are deleted forever."""
        if module_id:
            files.remove_file(self._panel_path(module_id)) if self._panel_path(module_id).exists() else None
        else:
            files.remove_folder(self.brain.state / "panels")

    # ---- Testing ---------------------------------------------------------

    @contextmanager
    def trial_brain(self):
        """A throwaway brain with nothing in it, so a test never touches the real one."""
        from .brain import Brain, create  # brain builds on modules

        fast = "/dev/shm" if os.access("/dev/shm", os.W_OK) else self.brain.state
        folder = Path(tempfile.mkdtemp(prefix="trial-", dir=fast))
        try:
            create(folder / "home")
            with Brain(folder / "home") as brain:
                yield brain, folder
        finally:
            box.empty_folder(folder)

    def trial_of(self, plan):
        """Test a module that was looked at but not added. Same result as trial()."""
        folder = Path(tempfile.mkdtemp(prefix="work-", dir=self.brain.state))
        try:
            for path, data in plan.files.items():
                (folder / path).parent.mkdir(parents=True, exist_ok=True)
                (folder / path).write_bytes(data)
            return self.trial(plan.manifest, folder, plan.shipped)
        finally:
            box.empty_folder(folder)

    def trial(self, manifest, program, shipped=False):
        """Test a module with made-up data only. Returns [(what, passed, why not)]."""
        ready = Ready(manifest, Path(program), self._boxed(shipped), with_defaults(manifest, {}))
        if manifest.kind == "feature":
            results = []
            for path in sorted((ready.program / "test").glob("*.json")):
                with self.trial_brain() as (brain, _):
                    why = _sample(brain, ready, path.name)
                    results.append((path.name, not why, why))
            return results or [("samples", False, "The module has no samples in its test folder.")]
        with self.trial_brain() as (brain, folder):
            if manifest.kind == "connector":
                from .connectors import contract
                return contract(brain, folder, ready)
            return brain.map.check_logic(ready)


def _sound(data):
    """Is the choices file in the form we wrote it? It is plain text, so anyone may have edited it."""
    def fits(value, **kinds):
        return isinstance(value, dict) and all(isinstance(value.get(key), kind) for key, kind in kinds.items())

    if not fits(data, modules=dict, jobs=dict, sources=dict, removed=dict) or data.get("format") != 1:
        return False
    # The program becomes part of a path, and old programs are deleted.
    return (
        all(ID.fullmatch(key) and fits(e, version=str, kind=str, program=str, fingerprint=str, on=bool, settings=dict) and _PROGRAM.fullmatch(e["program"]) for key, e in data["modules"].items())
        and all(fits(source, module=str, settings=dict) for source in data["sources"].values())
        and all(fits(old, fingerprint=str, settings=dict, sources=dict, until=str) for old in data["removed"].values())
        and all(isinstance(who, str) for who in data["jobs"].values())
    )


def outcome(manifest, result, desk):
    """{"ok", "say", "error", "panel", "log", "complaint", "seconds"} for the owner."""
    reply = result.reply
    found = {
        "ok": reply["ok"], "say": reply["say"][:20_000] if isinstance(reply.get("say"), str) else "", "error": reply.get("error") if not reply["ok"] else None,
        "panel": None, "log": desk.log, "complaint": result.stderr if not reply["ok"] else "", "seconds": result.seconds,
    }
    if reply["ok"] and reply.get("panel") is not None:
        try:
            found["panel"] = panels.check(reply["panel"], manifest)
        except Problem as error:
            found.update(ok=False, error="bad-request", say=f"The module did its work, but its panel was refused. {error}")
    return found


def read_test_file(program, name):
    try:
        return json.loads(files.read_file(program / "test" / name)[0])
    except (OSError, ValueError, Problem):
        raise Problem(f"test/{name} is missing or is not valid JSON.")


def _sample(brain, ready, name):
    """Run one sample of a feature module: made-up notes, then steps. Returns what went wrong, or ''."""
    try:
        sample = read_test_file(ready.program, name)
        for note in sample.get("notes", []):
            fields = {key: value for key, value in note.items() if key not in ("id", "title", "text")}
            brain.notes.create(note["title"], note.get("text", ""), fields, note_id=note.get("id"))
        for step in sample["steps"]:
            result, desk = launch(brain, ready, step["request"], settings={**ready.settings, **sample.get("settings", {})}, network=False)
            found = outcome(ready.manifest, result, desk)
            if not _contains(found, step["expect"]):
                return f"{json.dumps(step['request'])} gave: {json.dumps(found)}"[:2000]
    except Problem as error:
        return str(error)
    except (KeyError, TypeError, AttributeError):
        return "The sample is not in the agreed form."
    return ""


def _contains(found, expected):
    """Is everything we expect in there? Extra keys are fine, list lengths must match."""
    if isinstance(expected, dict):
        return isinstance(found, dict) and all(key in found and _contains(found[key], value) for key, value in expected.items())
    if isinstance(expected, list):
        return isinstance(found, list) and len(found) == len(expected) and all(map(_contains, found, expected))
    return found == expected
