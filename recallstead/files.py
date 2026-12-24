"""Careful file work: private permissions, whole-or-nothing writes, no links.

Every file the core writes goes through here.
"""

import errno
import os
import re
import secrets
import shutil
import stat
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from .errors import ChangedMeanwhile, Problem

TEMP_PREFIX = ".recallstead-"
TEMP_SUFFIX = ".tmp"


class NotAPlainFile(Problem):
    pass


def is_temp(name):
    return name.startswith(TEMP_PREFIX) and name.endswith(TEMP_SUFFIX)


def sync_folder(folder):
    """Make a rename or delete inside `folder` survive a power cut."""
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def make_folder(path):
    """Create a private folder, and any missing parents."""
    path = Path(path)
    if path.is_dir():
        return
    make_folder(path.parent)
    try:
        os.mkdir(path, 0o700)
    except FileExistsError:
        if not path.is_dir():
            raise Problem(f"{path} is a file, but a folder is needed there. Move it away and try again.")
        return
    sync_folder(path.parent)


def write_atomic(path, data, replace=True):
    """Write all of `data` or nothing. A crash leaves the old file whole.

    With replace=False an existing file is never overwritten; FileExistsError
    is raised instead.
    """
    path = Path(path)
    temp = path.parent / f"{TEMP_PREFIX}{secrets.token_hex(8)}{TEMP_SUFFIX}"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if replace:
            os.replace(temp, path)
        else:
            _place_new(temp, path)
        sync_folder(path.parent)
    except Exception:
        try:
            os.unlink(temp)
        except FileNotFoundError:
            pass
        raise


@dataclass
class Write:
    """One file of a group for write_together()."""

    owner: str                             # writes of one owner stop together
    stage: int                             # lower stages are safe on disk first
    path: Path
    data: bytes
    expected: bytes | None = None          # what must be there now, or nothing is replaced
    other_names: Iterator[Path] | None = None  # for a new file: never overwrite, try these


def write_together(writes):
    """Write a group of files with few waits for the disk.

    All contents are forced to disk first, under temporary names. Then each
    stage is renamed into place and forced, before the next stage begins. So
    no name ever shows half a file, and a later stage is never there without
    the earlier ones. If a file turns out to be changed by another program,
    the rest of its owner's writes are dropped. Returns {owner: error}.
    """
    failed, touched = {}, set()
    for folder in {write.path.parent for write in writes}:
        while not folder.is_dir():
            touched.add(folder.parent)
            folder = folder.parent
    for folder in {write.path.parent for write in writes}:
        os.makedirs(folder, 0o700, exist_ok=True)
    temps = [write.path.parent / f"{TEMP_PREFIX}{secrets.token_hex(8)}{TEMP_SUFFIX}" for write in writes]
    try:
        _all_at_once(_write_temp, list(zip(temps, writes)))
        for stage in sorted({write.stage for write in writes}):
            for temp, write in zip(temps, writes):
                if write.stage != stage:
                    continue
                if write.owner not in failed:
                    try:
                        _place(temp, write)
                        touched.add(write.path.parent)
                        continue
                    except ChangedMeanwhile as error:
                        failed[write.owner] = error
                os.unlink(temp)
            sync_folders(touched)
            touched.clear()
    except Exception:
        for temp in temps:
            try:
                os.unlink(temp)
            except OSError:
                pass
        raise
    return failed


def _write_temp(pair):
    temp, write = pair
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(write.data)
        handle.flush()
        os.fsync(handle.fileno())


def _place(temp, write):
    if write.other_names:
        while True:
            try:
                return _place_new(temp, write.path)
            except FileExistsError:
                write.path = next(write.other_names)
    if write.expected is not None:
        try:
            current = read_file(write.path)[0]
        except (OSError, NotAPlainFile):
            current = None
        if current != write.expected:
            raise ChangedMeanwhile("A note was just changed by another program. Nothing was saved. Try again.")
    os.replace(temp, write.path)


def sync_folders(folders):
    _all_at_once(sync_folder, list(folders))


def _all_at_once(act, things):
    """The disk can finish many waiting writes in one go, if they wait together."""
    if len(things) < 2:
        for thing in things:
            act(thing)
        return
    with ThreadPoolExecutor(min(128, len(things))) as pool:
        for _ in pool.map(act, things):
            pass  # raises what went wrong


def _place_new(temp, path):
    # A hard link fails if the name is taken, which a rename would not.
    try:
        os.link(temp, path)
    except OSError as error:
        if error.errno not in (errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EMLINK):
            raise
        # Some disks have no hard links. Check, then rename.
        if os.path.lexists(path):
            raise FileExistsError(errno.EEXIST, "exists", str(path))
        os.replace(temp, path)
        return
    os.unlink(temp)


def read_file(path, limit=None):
    """Return (bytes, stat). Refuses links, pipes and devices."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise NotAPlainFile("It is a link. Links are not followed.")
        raise
    return _read_open(fd, limit)


def read_beneath(root, relative, limit):
    """Read a file a module named, without ever leaving `root`.

    Each step is opened from the one before it and links are refused, so a
    name such as "../../secret" or a planted link cannot reach other files.
    """
    parts = relative.split("/")
    if not relative or "\0" in relative or any(part in ("", ".", "..") for part in parts):
        raise NotAPlainFile("Its file path is not allowed.")
    folder = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in parts[:-1]:
            deeper = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder)
            os.close(folder)
            folder = deeper
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    finally:
        os.close(folder)
    return _read_open(fd, limit)[0]


def _read_open(fd, limit):
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise NotAPlainFile("It is not an ordinary file.")
        data = handle.read() if limit is None else handle.read(limit + 1)
    if limit is not None and len(data) > limit:
        raise NotAPlainFile(f"It is over {limit // 1_000_000} MB.")
    return data, info


def inside(root, relative):
    """Turn a path relative to `root` into a real path that stays inside it."""
    parts = relative.split("/")
    for part in parts:
        if not part or part.startswith(".") or any(unicodedata.category(c) in ("Cc", "Cs") for c in part):
            raise Problem(
                f"The path {relative!r} is not allowed. Use plain folder and file names "
                "inside the notes folder, with no '..' and no leading dot or slash."
            )
    current = Path(root)
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise Problem(f"{current} is a link. Recallstead does not follow links. Use a real folder.")
    return current


def safe_name(text, fallback):
    """A file name that is easy to read and works on common systems."""
    text = unicodedata.normalize("NFC", text)
    text = "".join("-" if c in '/\\:*?"<>|' else c for c in text if unicodedata.category(c) not in ("Cc", "Cf", "Cs"))
    text = re.sub(r"\s+", " ", text).strip(" .")
    stem, dot, extension = text.rpartition(".")
    if not dot or len(extension.encode()) > 10:
        stem, extension = text, ""
    # Disks limit a name to 255 bytes. Leave room for a number and ending.
    stem = stem.encode()[:150].decode(errors="ignore").strip(" .")
    if not stem:
        return fallback
    return f"{stem}.{extension}" if extension else stem


def remove_file(path):
    try:
        os.unlink(path)
    except FileNotFoundError:
        return
    sync_folder(Path(path).parent)


def remove_folder(path, sync=True):
    """Remove a folder of ours. A link in its place is unlinked, not followed."""
    path = Path(path)
    if path.is_symlink():
        os.unlink(path)
    elif path.exists():
        shutil.rmtree(path)
    else:
        return
    if sync:
        sync_folder(path.parent)


def tighten(path):
    """Make sure other users of this computer cannot look inside."""
    try:
        if stat.S_IMODE(os.stat(path).st_mode) & 0o077:
            os.chmod(path, 0o700)
    except PermissionError:
        raise Problem(f"{path} can be read by others and I may not change that. Check who owns the folder.")
