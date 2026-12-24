"""The manifest of a module: reading it, checking it, and saying it in plain words.

Everything the core allows a module to do is decided from the manifest that
the owner approved, never from what the module says while it runs.
"""

import hashlib
import os
import re
import stat
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .errors import Problem
from .files import read_file

CORE_API = (1, 0)
KINDS = ("feature", "connector", "assistant", "search", "map-logic", "page-writer", "backup")
KINDS_NOW = ("feature", "connector", "map-logic")
JOBS = ("search", "map-logic", "page-writer", "assistant", "backup")
WHEN = ("on-demand", "hourly", "daily", "weekly")
SETTING_TYPES = ("yes-no", "text", "number", "choice", "folder")
CONNECTOR_REQUESTS = ("describe", "check", "preview", "pull", "submit")

FILES_LIMIT, BYTES_LIMIT = 2000, 50_000_000
LEAVE_OUT = ("__pycache__", ".git")  # never copied from the folder of a maker

ID = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
_COMMAND = re.compile(r"[a-z][a-z0-9_-]{0,39}")
_FILE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_][A-Za-z0-9_.-]*)*")
_VERSION = re.compile(r"\d{1,6}\.\d{1,6}\.\d{1,6}")
_ADDRESS = re.compile(r"(?=.{1,253}:)[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*:([1-9]\d{0,4})")
_RANGE = re.compile(r"(>=|<=|<|>|==)\s*(\d{1,4})\.(\d{1,4})")

# section: {key: (type, required)}
_TOP = {
    "manifest": (int, True), "id": (str, True), "name": (str, True), "version": (str, True), "kind": (str, True),
    "core_api": (str, True), "summary": (str, True), "maker": (str, True), "systems": (list, True),
    "run": (dict, True), "permissions": (dict, True), "provides": (dict, False), "needs": (dict, False), "setting": (list, False),
}
_RUN = {"language": (str, True), "file": (str, True), "timeout_seconds": (int, True), "memory_mb": (int, True)}
_PERMISSIONS = {key: (list, True) for key in ("read", "write", "network", "secrets", "runs_when")}
_PROVIDES = {"job": (str, False), "panels": (list, False), "commands": (list, False)}
_NEEDS = {"required": (list, False), "optional": (list, False)}
_SETTING = {"id": (str, True), "label": (str, True), "type": (str, True), "default": (object, False), "options": (list, False)}


@dataclass(frozen=True)
class Manifest:
    id: str
    name: str
    version: str
    kind: str
    summary: str
    maker: str
    core_api: str
    language: str
    file: str
    seconds: int
    memory_mb: int
    read: tuple      # collection names
    write: tuple
    network: tuple   # exact host:port
    secrets: tuple
    runs_when: tuple
    job: str
    panels: tuple
    commands: tuple
    required: tuple
    optional: tuple
    settings: dict   # id -> {"label", "type", "default", "options"}

    @property
    def folders(self):
        return tuple(key for key, setting in self.settings.items() if setting["type"] == "folder")

    def fits_core(self):
        return all(_compare(CORE_API, sign, (int(a), int(b))) for sign, a, b in _RANGE.findall(self.core_api))


def _compare(left, sign, right):
    return {">=": left >= right, "<=": left <= right, "<": left < right, ">": left > right, "==": left == right}[sign]


def _section(data, spec, where):
    """Check keys and types. An unknown key is refused: it may be a permission we do not enforce."""
    unknown = sorted(set(data) - set(spec))
    if unknown:
        raise Problem(f"The manifest has something this version does not know{where}: {', '.join(map(repr, unknown))}.")
    for key, (kind, required) in spec.items():
        if key not in data:
            if required:
                raise Problem(f"The manifest has no {key!r}{where}.")
        elif not isinstance(data[key], kind) or (kind is int and isinstance(data[key], bool)):
            raise Problem(f"{key!r}{where} in the manifest has the wrong form.")
    return data


def _words(data, key, limit=200):
    value = data[key]
    if not value.strip() or len(value) > limit or not value.isprintable():
        raise Problem(f"{key!r} in the manifest must be plain words on one line, {limit} characters at most.")
    return value.strip()


def _names(data, key, pattern, what):
    values = data.get(key, [])
    for value in values:
        if not isinstance(value, str) or not pattern.fullmatch(value):
            raise Problem(f"{value!r} under {key!r} in the manifest is not allowed. {what}")
    if len(set(values)) != len(values) or len(values) > 100:
        raise Problem(f"{key!r} in the manifest repeats something, or is far too long.")
    return tuple(values)


def _collections(data, key):
    found = []
    for value in data[key]:
        name = value.removeprefix("collection:").strip() if isinstance(value, str) else ""
        if not name or not value.startswith("collection:") or not name.isprintable() or len(name) > 100 or set(name) & set("*?"):
            raise Problem(f"{value!r} under {key!r} is not allowed. Name one collection, such as collection:reading.")
        found.append(name)
    return tuple(found)


def _addresses(data):
    listed = _names(data, "network", _ADDRESS, "List exact addresses in small letters with a port, such as mail.example.com:993.")
    for address in listed:
        if int(address.rpartition(":")[2]) > 65535:
            raise Problem(f"{address!r} in the manifest has a port that does not exist.")
    return listed


def _setting(data):
    if not isinstance(data, dict):
        raise Problem("A setting in the manifest has the wrong form.")
    where = f" in setting {data.get('id')!r}"
    _section(data, _SETTING, where)
    if not ID.fullmatch(data["id"]) or data["type"] not in SETTING_TYPES:
        raise Problem(f"The id or type{where} is not allowed. Types are: {', '.join(SETTING_TYPES)}.")
    options = data.get("options", [])
    if (data["type"] == "choice") != bool(options) or not all(isinstance(o, str) and o and o.isprintable() for o in options):
        raise Problem(f"The options{where} are wrong. Only a choice has options, and it needs at least one.")
    setting = {"label": _words(data, "label"), "type": data["type"], "options": options, "default": None}
    if "default" in data:
        if data["type"] == "folder":
            raise Problem("A folder setting cannot have a default. The owner picks the folder.")
        setting["default"] = check_setting(data["id"], setting, data["default"])
    return data["id"], setting


def check_setting(name, setting, value):
    """Return a clean value for one setting. Folders are checked elsewhere."""
    kind = setting["type"]
    fits = {
        "yes-no": isinstance(value, bool),
        "number": isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) < 1e15,
        "choice": value in setting["options"] if isinstance(value, str) else False,
        "text": isinstance(value, str) and len(value) <= 10_000,
        "folder": isinstance(value, str) and bool(value),
    }[kind]
    if not fits:
        hint = f" Choose from: {', '.join(setting['options'])}." if kind == "choice" else ""
        raise Problem(f"The setting {name!r} ({setting['label']}) needs a value of the kind {kind}.{hint}")
    return value


def read(text):
    """Turn the text of module.toml into a Manifest, or say what is wrong."""
    try:
        data = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, RecursionError) as error:
        raise Problem(f"module.toml is not valid TOML: {error}.")
    number = data.get("manifest")
    if number != 1 or isinstance(number, bool):
        raise Problem(f"This module uses manifest number {number!r}. This version of Recallstead knows only number 1.")
    _section(data, _TOP, "")
    run, allow = _section(data["run"], _RUN, " under [run]"), _section(data["permissions"], _PERMISSIONS, " under [permissions]")
    provides, needs = _section(data.get("provides", {}), _PROVIDES, " under [provides]"), _section(data.get("needs", {}), _NEEDS, " under [needs]")

    if not ID.fullmatch(data["id"]) or len(data["id"]) > 40:
        raise Problem("The id in the manifest may use small letters, numbers and dashes only, and starts with a letter.")
    if data["kind"] not in KINDS:
        raise Problem(f"The kind {data['kind']!r} is unknown. It is one of: {', '.join(KINDS)}.")
    if not _VERSION.fullmatch(data["version"]):
        raise Problem("The version in the manifest must look like 1.0.0.")
    parts = [part.strip() for part in data["core_api"].split(",")]
    if not all(_RANGE.fullmatch(part) for part in parts):
        raise Problem("core_api in the manifest must look like \">=1.0, <2.0\".")
    if "linux" not in data["systems"]:
        raise Problem("This module is not made for Linux.")
    if run["language"] not in ("python", "instructions"):
        raise Problem(f"The language {run['language']!r} is unknown.")
    if not _FILE.fullmatch(run["file"]) or ".." in run["file"]:
        raise Problem("The file under [run] must be a plain path inside the module's folder.")
    if not 1 <= run["timeout_seconds"] <= 600 or not 32 <= run["memory_mb"] <= 2048:
        raise Problem("A module may ask for 1 to 600 seconds and 32 to 2048 MB of memory.")
    if provides.get("job", "") not in ("", *JOBS):
        raise Problem(f"The job {provides['job']!r} is unknown. Jobs are: {', '.join(JOBS)}.")
    settings = [_setting(entry) for entry in data.get("setting", [])]
    if len(dict(settings)) != len(settings):
        raise Problem("Two settings in the manifest have the same id.")
    for when in allow["runs_when"]:
        if when not in WHEN:
            raise Problem(f"{when!r} under 'runs_when' is unknown. Use: {', '.join(WHEN)}.")

    manifest = Manifest(
        id=data["id"], name=_words(data, "name"), version=data["version"], kind=data["kind"], summary=_words(data, "summary", 500),
        maker=_words(data, "maker"), core_api=data["core_api"], language=run["language"], file=run["file"],
        seconds=run["timeout_seconds"], memory_mb=run["memory_mb"],
        read=_collections(allow, "read"), write=_collections(allow, "write"), network=_addresses(allow),
        secrets=_names(allow, "secrets", ID, "Use small letters, numbers and dashes."), runs_when=tuple(allow["runs_when"]),
        job=provides.get("job", ""),
        panels=_names(provides, "panels", _COMMAND, "Use one short word."), commands=_names(provides, "commands", _COMMAND, "Use one short word."),
        required=_names(needs, "required", _FILE, "Name a program."), optional=_names(needs, "optional", _FILE, "Name a program."),
        settings=dict(settings),
    )
    _check_kind(manifest)
    return manifest


def _check_kind(m):
    if (m.job or None) != (m.kind if m.kind in JOBS else None):
        raise Problem(f"The kind {m.kind!r} and the job {m.job!r} in the manifest do not belong together.")
    if m.folders and m.kind != "connector":
        raise Problem("Only a connector may ask for a folder.")
    if m.kind == "connector":
        if m.read or m.write or m.panels:
            raise Problem("A connector hands over items. It may not read or change notes, or have panels.")
        if not {"describe", "check", "preview"} <= set(m.commands) or not {"pull", "submit"} & set(m.commands) or set(m.commands) - set(CONNECTOR_REQUESTS):
            raise Problem("A connector lists describe, check, preview, and pull or submit or both, as its commands, and nothing else.")
    if m.kind == "map-logic" and (m.read or m.write or m.network or m.secrets or m.panels or m.commands or m.settings):
        # It is given facts about every shared note, so it gets no way to send or keep them.
        raise Problem("A map logic module gets its facts from the core. It may not ask for permissions, settings, panels or commands.")


# ---- The files of a module -------------------------------------------------


def collect(folder, everything=False):
    """All files of a module as {path: bytes}. Refuses links and odd files.

    `everything` is for the copy we keep: nothing may be there that the
    fingerprint does not cover.
    """
    folder, found, size = Path(folder), {}, 0
    if folder.is_symlink() or not folder.is_dir():
        raise Problem(f"There is no module folder at {folder}.")
    todo = [""]
    while todo:
        inside = todo.pop()
        for entry in list(os.scandir(folder / inside)):
            path = inside + entry.name
            mode = entry.stat(follow_symlinks=False).st_mode
            if stat.S_ISDIR(mode):
                if everything or entry.name not in LEAVE_OUT:
                    todo.append(path + "/")
                    if path.count("/") > 20:
                        raise Problem("The module has folders inside folders, too deep.")
            elif not stat.S_ISREG(mode):
                raise Problem(f"The module contains {path!r}, which is a link or not an ordinary file.")
            else:
                try:
                    path.encode()
                except UnicodeEncodeError:
                    raise Problem("A file name in the module is not UTF-8 text.")
                found[path] = read_file(entry.path, BYTES_LIMIT)[0]
                size += len(found[path])
            if len(found) + len(todo) > FILES_LIMIT or size > BYTES_LIMIT:
                raise Problem(f"The module is too big. The limit is {FILES_LIMIT} files and {BYTES_LIMIT // 1_000_000} MB.")
    return found


def fingerprint(found):
    total = hashlib.sha256()
    for path in sorted(found):
        total.update(f"{len(path.encode())}:{path}:{hashlib.sha256(found[path]).hexdigest()}\n".encode())
    return "sha256:" + total.hexdigest()


def manifest_of(found):
    """The checked manifest from collected files."""
    if "module.toml" not in found:
        raise Problem("There is no module.toml in this folder, so it is not a module.")
    try:
        manifest = read(found["module.toml"].decode("utf-8"))
    except UnicodeDecodeError:
        raise Problem("module.toml is not UTF-8 text.")
    if manifest.file not in found:
        raise Problem(f"The module has no file {manifest.file!r}, which its manifest names.")
    return manifest


# ---- Plain words -----------------------------------------------------------


def _join(words):
    words = list(words)
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def summary(m):
    """The three lines the owner agrees to: what it does, touches and sends."""
    does = f"What it does: {m.summary}"
    touches = []
    both = [name for name in m.read if name in m.write]
    only_read, only_write = [n for n in m.read if n not in both], [n for n in m.write if n not in both]
    if both:
        touches.append(f"read, add and change notes in the collection {_join(both)}")
    if only_read:
        touches.append(f"read notes in the collection {_join(only_read)}")
    if only_write:
        touches.append(f"add notes in the collection {_join(only_write)}")
    if m.write:
        touches.append("put suggestions in your review tray")
    if m.folders:
        touches.append("read everything in the folder you pick (it cannot write there)")
    if m.kind == "connector":
        touches.append("hand over items for your review tray")
    if m.kind == "map-logic":
        touches.append("see the facts your map rules use, of every note not kept from the assistant")
    if m.secrets:
        touches.append(f"use the key you give it named {_join(m.secrets)}")
    can = f"What it can read and change: It can {_join(touches)}." if touches else "What it can read and change: Nothing of yours."
    if m.read or m.write or m.kind == "map-logic":
        can += " It never gets notes marked as kept from the assistant."
    if m.network:
        places = _join(f"{a.rpartition(':')[0]} (port {a.rpartition(':')[2]})" for a in m.network)
        leaves = f"What leaves your computer: It can send anything it can read to {places}, and to no other address."
    else:
        leaves = "What leaves your computer: Nothing."
    return [does, can, leaves]


def growth(old, new):
    """What the new version may do that the approved one may not. In plain words."""
    grown = []
    for name, words in (("read", "read the collection"), ("write", "change the collection"), ("network", "send to"), ("secrets", "use a key named"), ("folders", "read a folder, setting")):
        grown += [f"{words} {value}" for value in getattr(new, name) if value not in getattr(old, name)]
    grown += [f"run {when}" for when in new.runs_when if when not in old.runs_when]
    if new.seconds > old.seconds:
        grown.append(f"run for {new.seconds} seconds instead of {old.seconds}")
    if new.memory_mb > old.memory_mb:
        grown.append(f"use {new.memory_mb} MB of memory instead of {old.memory_mb}")
    return grown
