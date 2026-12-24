"""Keys and passwords for modules: one private file, outside the brain folder.

It is not in backups and not encrypted. It is a simple start; a later version
can use the computer's own key store behind the same three functions.
"""

import json
import os
from pathlib import Path

from . import files
from .errors import Problem


class Keys:
    def __init__(self, home):
        self.folder = Path(home) / "keys"
        self.path = self.folder / "keys.json"

    def _read(self):
        try:
            data = json.loads(files.read_file(self.path)[0])
        except FileNotFoundError:
            return {}
        except ValueError:
            data = None
        if not isinstance(data, dict) or not all(isinstance(value, dict) for value in data.values()):
            raise Problem(f"The keys file is damaged: {self.path}. Move it away and set the keys again.")
        return data

    def _write(self, data):
        files.make_folder(self.folder)
        files.tighten(self.folder)
        files.write_atomic(self.path, json.dumps(data, indent=2).encode())
        os.chmod(self.path, 0o600)

    def get(self, module, name):
        return self._read().get(module, {}).get(name)

    def names(self, module):
        return sorted(self._read().get(module, {}))

    def set(self, module, name, value):
        if not isinstance(value, str) or not value or len(value) > 100_000:
            raise Problem("The key is empty or far too long. Nothing was saved.")
        data = self._read()
        data.setdefault(module, {})[name] = value
        self._write(data)

    def forget(self, module, name=None):
        """Remove one key, or all keys of a module. Returns True if there was one."""
        data = self._read()
        mine = data.get(module, {})
        if name is None:
            found = data.pop(module, None) is not None
        else:
            found = mine.pop(name, None) is not None
            if not mine:
                data.pop(module, None)
        if found:
            self._write(data)
        return found
