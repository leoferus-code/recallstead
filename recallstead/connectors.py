"""Connectors: configured sources, preview, pull, submit, and the contract test.

A connector only hands over items. What happens to them is decided in
intake.py, the same way as for items from anywhere else.
"""

import json
import os
import tempfile
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from . import box
from .errors import Problem
from .intake import BATCH_LIMIT, BadItem, _attachments, _checked, _fingerprint
from .modules import launch, read_test_file, with_defaults
from .notes import digest

PREVIEW = 10
BATCHES = 100                 # in one pull; run it again for more
PULL_BYTES = 2_000_000_000    # files in one pull
BOOKMARK_LIMIT = 4_000_000
PROBLEMS_LIMIT = 1000


@contextmanager
def work_folder(brain):
    folder = Path(tempfile.mkdtemp(prefix="work-", dir=brain.state))
    try:
        yield folder
    finally:
        box.empty_folder(folder)


def request(brain, ready, do, source, settings, work, keys=None, network=True, seconds=None, **more):
    """One request to a connector. Returns its reply, or raises Problem with its reason."""
    result, _ = launch(brain, ready, {"do": do, "source": source, **more}, settings=settings, keys=keys, network=network, work=work, seconds=seconds)
    if not result.reply["ok"]:
        raise Problem(f"{source}: {result.reply['say']}" + (f"\nWhat the module last said:\n{result.stderr}" if result.reply["error"] == "internal" and result.stderr else ""))
    return result.reply


def _items(reply):
    items, problems = reply.get("items"), reply.get("problems", [])
    if not isinstance(items, list) or not isinstance(problems, list) or len(problems) > PROBLEMS_LIMIT:
        raise Problem("The connector sent a list that is not in the agreed form. Nothing was taken.")
    problems = [p if isinstance(p, dict) else {} for p in problems]
    return items, [{"source_id": str(p.get("source_id") or "?")[:2000], "say": str(p.get("say") or p.get("error") or "No reason was given.")[:500]} for p in problems]


def pull_batch(brain, ready, source, settings, bookmark, **options):
    """Pull and store one batch. Returns (report, new bookmark, more, bytes of files)."""
    with work_folder(brain) as work:
        reply = request(brain, ready, "pull", source, settings, work, bookmark=bookmark, **options)
        items, problems = _items(reply)
        new = reply.get("next_bookmark")
        if new is not None and (not isinstance(new, str) or len(new) > BOOKMARK_LIMIT):
            raise Problem("The connector sent a bookmark that is not in the agreed form. Nothing was taken.")
        report = brain.intake.take(source, items, new, problems, files_root=work)
        size = sum(path.lstat().st_size for path in work.rglob("*") if path.is_file() and not path.is_symlink())
        return report, new if new is not None else bookmark, reply.get("more") is True, size


class Connectors:
    def __init__(self, brain):
        self.brain, self.modules = brain, brain.modules

    def sources(self):
        """{name: {"module", "settings"}} for every configured source."""
        return self.modules._load()["sources"]

    def _open(self, name):
        source = self.sources().get(name)
        if not source:
            raise Problem(f"There is no configured source {name!r}. 'recallstead source list' shows them.")
        ready = self.modules.ready(source["module"])
        return ready, self._settings(ready.manifest, source["settings"])

    def _settings(self, manifest, given):
        settings = with_defaults(manifest, given)
        for folder in manifest.folders:
            if not settings[folder]:
                raise Problem(f"Say which folder to use: {folder}=/path/to/folder")
            settings[folder] = self.modules.check_folder(settings[folder])  # again, right before use
        return settings

    def _ask(self, name, do, **more):
        ready, settings = self._open(name)
        if do not in ready.manifest.commands:
            raise Problem(f"The connector of {name} does not offer {do}.")
        with work_folder(self.brain) as work:
            return request(self.brain, ready, do, name, settings, work, keys=self.modules.keys, **more)

    def add(self, name, module_id, values):
        """Configure a source, if the connector says its settings work. Returns its answer."""
        if not name.strip() or name != name.strip() or not name.isprintable() or ":" in name or len(name) > 100:
            raise Problem("A source needs a short, plain name without a colon, such as my-folder.")
        if name in self.sources():
            raise Problem(f"There is already a source named {name}. Pick another name, or remove that one first.")
        return self._save(name, module_id, values)

    def set(self, name, values):
        """Change settings of a source. The bookmark is dropped, so everything is looked at again."""
        source = self.sources().get(name)
        if not source:
            raise Problem(f"There is no configured source {name!r}.")
        return self._save(name, source["module"], values, source["settings"])

    def _save(self, name, module_id, values, before=None):
        ready = self.modules.ready(module_id)
        if ready.manifest.kind != "connector":
            raise Problem(f"{module_id} is not a connector.")
        given = {**(before or {}), **self.modules.checked_settings(ready.manifest, values)}
        with work_folder(self.brain) as work:
            answer = request(self.brain, ready, "check", name, self._settings(ready.manifest, given), work, keys=self.modules.keys)
        with self.modules.change() as data:
            data["sources"][name] = {"module": module_id, "settings": given}
        self.brain.records.run("DELETE FROM bookmarks WHERE source = ?", name)
        self.brain.records.log("changed a source" if before is not None else "added a source", name)
        return _say(answer)

    def remove(self, name):
        """Forget the settings of a source. Its notes and decisions stay."""
        with self.modules.change() as data:
            if data["sources"].pop(name, None) is None:
                raise Problem(f"There is no configured source {name!r}.")
        self.brain.records.run("DELETE FROM bookmarks WHERE source = ?", name)
        self.brain.records.log("removed a source", name)

    def check(self, name):
        """Do the settings work? Returns the connector's sentence, or raises Problem."""
        return _say(self._ask(name, "check"))

    def preview(self, name):
        """Up to ten items, as (items, problems). Nothing is saved."""
        items, problems = _items(self._ask(name, "preview"))
        good, bad = [], [(p["source_id"], p["say"]) for p in problems]
        for item in items[:PREVIEW]:
            try:
                good.append(_checked(item, name))
            except BadItem as error:
                bad.append((str(item.get("source_id", "?")) if isinstance(item, dict) else "?", str(error)))
        return good, bad

    def pull(self, name, progress=None):
        """Take in everything new. Returns (report, whether there is more).

        progress(count, None) is called after each batch: how many items were
        looked at so far. Nobody knows the total before the end.

        Each batch is stored together with its bookmark, so after a problem
        the next pull goes on from the last batch that was stored.
        """
        ready, settings = self._open(name)
        if "pull" not in ready.manifest.commands:
            raise Problem(f"The connector of {name} does not offer pull.")
        total, problems, size, more = Counter(), [], 0, True
        bookmark = self.brain.intake.bookmark(name)
        for _ in range(BATCHES):
            before = bookmark
            report, bookmark, more, bytes_ = pull_batch(self.brain, ready, name, settings, bookmark, keys=self.modules.keys)
            problems += report.pop("problems")
            total.update(report)
            size += bytes_
            if progress and more:
                progress(sum(total.values()), None)
            if more and bookmark == before:
                raise Problem(f"The connector of {name} says there is more, but does not get any further. What it sent so far is stored.")
            if not more or size > PULL_BYTES:
                break
        return {**total, "problems": problems}, more

    def submit(self, name, data):
        """Pass on something that was sent to a source, such as a quick note."""
        ready, settings = self._open(name)
        if "submit" not in ready.manifest.commands:
            raise Problem(f"The connector of {name} does not offer submit.")
        with work_folder(self.brain) as work:
            items, problems = _items(request(self.brain, ready, "submit", name, settings, work, keys=self.modules.keys, data=data))
            return self.brain.intake.take(name, items, None, problems, files_root=work)


def _say(reply):
    return " ".join(str(reply.get("say") or "The settings work.").split())[:1000]


# ---- The contract test -----------------------------------------------------


class _Failed(Exception):
    pass


def _need(condition, say):
    if not condition:
        raise _Failed(say)


def _build(folder, wanted):
    """Make the sample files: {"a.md": "words", "big.bin": {"bytes": 51000000}, "bad.txt": {"hex": "ff"}}."""
    for name, content in wanted.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, str):
            path.write_text(content, encoding="utf-8", newline="")
        elif "bytes" in content:
            with open(path, "wb") as handle:
                handle.truncate(content["bytes"])  # takes no room on the disk
        else:
            path.write_bytes(bytes.fromhex(content["hex"]))
        os.utime(path, (1_900_000_000, 1_900_000_000))


def contract(brain, folder, ready):
    """What every connector must do right, tried on its own made-up samples.

    test/contract.json holds: "settings", "files" for a folder connector,
    "submit" (data) if it offers that, and "expect" with "items" (how many
    good ones), and the source_id of a sample "no_date", "too_big", "bad_item".
    """
    manifest, source = ready.manifest, "contract-test"
    try:
        sample = read_test_file(ready.program, "contract.json")
        expect, settings = sample["expect"], with_defaults(manifest, sample.get("settings", {}))
        if manifest.folders:
            (folder / "sample").mkdir()
            _build(folder / "sample", sample["files"])
            settings.update({name: str(folder / "sample") for name in manifest.folders})
        wanted = expect["items"], expect["no_date"], expect["too_big"], expect["bad_item"]
        sent = sample["submit"] if "submit" in manifest.commands else None
    except Problem as error:
        return [("sample", False, str(error))]
    except (KeyError, TypeError, ValueError, AttributeError, OSError):
        return [("sample", False, "test/contract.json is not in the agreed form.")]

    def ask(do, seconds=None, **more):
        with work_folder(brain) as work:
            return _seen(request(brain, ready, do, source, settings, work, network=False, seconds=seconds, **more), source, work)

    def everything():
        """All batches from the start, without storing anything."""
        bookmark, items, problems = None, [], []
        for _ in range(BATCHES):
            reply = ask("pull", bookmark=bookmark)
            items, problems = items + reply["good"], problems + reply["bad"]
            _need(len(reply["items"]) <= BATCH_LIMIT, f"a batch has more than {BATCH_LIMIT} items")
            _need(isinstance(reply.get("next_bookmark"), str), "a pull gave no next_bookmark")
            if reply.get("more") is not True:
                return items, problems
            _need(reply["next_bookmark"] != bookmark, "it says there is more, but the bookmark does not move")
            bookmark = reply["next_bookmark"]
        raise _Failed("the pull does not end")

    def store():
        total, bookmark = Counter(), brain.intake.bookmark(source)
        for _ in range(BATCHES):
            report, bookmark, more, _ = pull_batch(brain, ready, source, settings, bookmark, network=False)
            total.update({key: value for key, value in report.items() if key != "problems"})
            if not more:
                break
        return total

    def describes():
        reply = ask("describe")
        _need(isinstance(reply.get("reads"), str) and isinstance(reply.get("leaves"), str), "describe must say what it reads and what leaves the computer")
        ask("check")

    def previews():
        reply = ask("preview")
        _need(0 < len(reply["items"]) <= PREVIEW, f"preview gave {len(reply['items'])} items, and it should be 1 to {PREVIEW}")
        _need(len(brain.intake.tray()) == 0, "preview saved something")

    def bad_ones():
        items, problems = everything()
        ids = [item["source_id"] for item in items]
        _need(len(ids) == wanted[0], f"it gave {len(ids)} good items instead of {wanted[0]}")
        _need(len(set(ids)) == len(ids), "two items have the same source_id")
        for what, name in (("huge", wanted[2]), ("bad", wanted[3])):
            _need(name in problems and name not in ids, f"the {what} item {name!r} was not listed as a problem")

    def dates():
        found = [item for item in everything()[0] if item["source_id"] == wanted[1]]
        _need(found, f"the item without a date, {wanted[1]!r}, did not come")
        _need(found[0].get("created") is None, "it guessed a created date")

    def crash():
        first = everything()
        try:
            ask("pull", seconds=0.01, bookmark=None)  # it is stopped in the middle
        except Problem:
            pass
        _need(brain.intake.bookmark(source) is None and not brain.intake.tray(), "something was stored after a crash")
        _need(everything() == first, "after a crash it gave other items than before")

    def repeats():
        total = store()
        _need(total["waiting"] + total["held"] == wanted[0], f"{total['waiting'] + total['held']} items reached the tray instead of {wanted[0]}")
        _need(not any(store()[key] for key in ("waiting", "held", "gone")), "the same items came again as new")
        brain.records.run("DELETE FROM bookmarks")  # as after a crash before the bookmark was saved
        again = store()
        _need(not again["waiting"] and not again["held"], "without its bookmark, known items came again as new")

    def submits():
        reply = ask("submit", data=sent)
        _need(reply["good"], "submit gave no item for the sample")

    steps = [("describe and check", describes)]
    if "pull" in manifest.commands:
        steps += [("preview", previews), ("a huge and a bad item", bad_ones), ("missing dates", dates), ("a crash in the middle", crash), ("repeats", repeats)]
    if "submit" in manifest.commands:
        steps.append(("submit", submits))
    results = []
    for name, step in steps:
        try:
            step()
            results.append((name, True, ""))
        except (_Failed, Problem) as error:
            results.append((name, False, str(error)))
    return results


def _seen(reply, source, work):
    """Add "good" (checked items with the true fingerprint) and "bad" (ids) to a reply with items."""
    if "items" in reply:
        items, problems = _items(reply)
        good, bad = [], [p["source_id"] for p in problems]
        for item in items:
            try:
                clean = _checked(item, source)
                found = _attachments(clean, work)
                true = _fingerprint(digest(clean["text"].encode()), [(a["name"], digest(data)) for a, data in found])
                if clean["fingerprint"] not in (None, true):
                    raise BadItem("bad-item", "wrong fingerprint")
                good.append(json.loads(json.dumps({**clean, "fingerprint": true})))
            except BadItem:
                bad.append(str(item.get("source_id")) if isinstance(item, dict) else "?")
        reply.update(good=good, bad=bad)
    return reply
