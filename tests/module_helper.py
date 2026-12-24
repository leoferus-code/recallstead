"""Pieces for the tests of modules. All names and dates are invented."""

import shutil
import unittest
from pathlib import Path

from recallstead import box
from recallstead.manifest import collect, manifest_of
from recallstead.modules import Ready, launch, with_defaults
from tests.helper import BrainTest

MODULES = Path(__file__).parent / "modules"
EMPTY_CONNECTOR = Path(__file__).parent.parent / "examples" / "empty-connector"
NO_BOX = box.why_not()
needs_box = unittest.skipIf(NO_BOX, f"the closed box does not work here: {NO_BOX}")


class ModuleTest(BrainTest):
    def setUp(self):
        super().setUp()
        self.modules, self.connectors = self.brain.modules, self.brain.connectors

    def open(self):
        super().open()
        self.modules, self.connectors = self.brain.modules, self.brain.connectors

    def copy(self, source, name=None, **changes):
        """A changeable copy of a module folder. `changes` maps text in module.toml to other text."""
        source = Path(source)
        target = self.root / (name or f"{source.name}-copy")
        shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__"))
        return target

    @staticmethod
    def edit(folder, old, new, file="module.toml"):
        text = (folder / file).read_text()
        assert old in text, old
        (folder / file).write_text(text.replace(old, new))

    def add(self, folder):
        return self.modules.add(self.modules.look(folder))

    def launch(self, folder, request, boxed=True, settings=None, **more):
        """Run a module that was never added, straight from a folder."""
        manifest = manifest_of(collect(folder))
        ready = Ready(manifest, Path(folder), boxed, {})
        return launch(self.brain, ready, request, settings={**with_defaults(manifest, {}), **(settings or {})}, **more)
