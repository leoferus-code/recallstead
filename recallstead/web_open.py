"""Opening the console in the owner's browser, for `recallstead console --open`.

A start link lets anyone in, once. Other users of the computer can see the
words of every command that runs, so the link never goes on a command line.
It goes into a small page in a folder that only the owner can read. The
browser opens that page, the page leads to the link, and then it is removed.
"""

import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from . import files

PATIENCE = 20   # seconds for the browser to come
PAGE = '<!doctype html><meta charset="utf-8"><meta name="referrer" content="no-referrer"><meta http-equiv="refresh" content="0;url={link}"><title>Recallstead</title><p><a href="{link}">Open the console</a></p>\n'
WINDOWS = "/mnt/c/Windows/System32"


def in_wsl():
    return Path("/proc/sys/fs/binfmt_misc/WSLInterop").exists() or Path("/proc/sys/fs/binfmt_misc/WSLInterop-late").exists()


def command_for(page):
    """The command that opens a page in the usual browser, or None if this computer has no way."""
    if in_wsl():
        opener = shutil.which("rundll32.exe", path=f"{os.environ.get('PATH', '')}:{WINDOWS}")
        try:
            told = subprocess.run(["wslpath", "-w", str(page)], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return [opener, "url.dll,FileProtocolHandler", told.stdout.strip()] if opener and told.returncode == 0 else None
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        opener = shutil.which("xdg-open")
        return [opener, str(page)] if opener else None
    return None


def private_folder():
    """In the owner's own folder: some browsers may not look into /tmp or hidden folders."""
    for place in (Path.home(), None):
        try:
            return Path(tempfile.mkdtemp(prefix="recallstead-open-", dir=place))
        except OSError:
            continue
    return None


def open_browser(server):
    """True once the browser came in. Otherwise the link it was given no longer works."""
    folder = private_folder()
    if not folder:
        return False
    link, page = server.new_link(), folder / "open.html"
    try:
        files.write_atomic(page, PAGE.format(link=link).encode())  # only the owner can read it
        command = command_for(page)
        if not command:
            return False
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        threading.Thread(target=child.wait, daemon=True).start()  # some openers stay as long as the browser does
        end = time.monotonic() + PATIENCE
        while time.monotonic() < end:
            if not server.waits(link):
                return True
            time.sleep(0.1)
        return False
    except OSError:
        return False
    finally:
        server.forget(link)
        files.remove_folder(folder)
