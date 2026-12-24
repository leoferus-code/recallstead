"""The closed box a module runs in, and the conversation with it.

The box is made with bubblewrap: no brain, no home, no other programs and no
network. Two things are added, because bubblewrap alone is not enough:

- a kernel filter that allows only ordinary local and internet connections,
- one shared limit on memory and number of programs, through systemd.

If any of the three does not work, why_not() says so, and only modules that
came with Recallstead may run (see modules.py).
"""

import json
import os
import platform
import shutil
import struct
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .errors import Problem

ERRORS = ("not-allowed", "not-found", "bad-request", "too-big", "too-slow", "conflict", "unavailable", "internal")
OUTPUT_LIMIT = 16_000_000   # everything a module says in one run
WORK_LIMIT = 300_000_000    # files a connector may put in its work folder
WORK_FILES = 2000
ONE_FILE = 60_000_000
ASK_LIMIT = 10_000
PROGRAMS = 64
RETRIES = (0.1, 0.3, 1)     # seconds to wait when systemd is too busy to start the box
PYTHON = "/usr/bin/python3"
_SYSTEM = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}


def reply_error(message_id, code, say):
    return {"v": 1, "id": message_id, "ok": False, "error": code, "say": say}


# ---- The filter on connections --------------------------------------------

# AUDIT_ARCH, number of socket(), and calls a module never needs. io_uring can
# make connections without socket(), so it would go around the filter. The
# key calls reach the owner's kernel keyring.
_MACHINES = {
    "x86_64": (0xC000003E, 41, (425, 426, 427, 248, 249, 250, 101, 298, 321, 323)),
    "aarch64": (0xC00000B7, 198, (425, 426, 427, 217, 218, 219, 117, 241, 280, 282)),
}
_FAMILIES = (1, 2, 10)  # local, IPv4, IPv6


def connection_filter(machine=None):
    """The filter as kernel instructions, or None for an unknown processor."""
    known = _MACHINES.get(machine or platform.machine())
    if not known:
        return None
    arch, socket_call, refused = known
    LOAD, EQUAL, AT_LEAST, RETURN = 0x20, 0x15, 0x35, 0x06
    REFUSE, KILL, ALLOW = 0x00050001, 0x80000000, 0x7FFF0000
    steps = [(LOAD, 0, 0, 4), (EQUAL, 1, 0, arch), (RETURN, 0, 0, KILL)]
    # Above this number are calls in another style that could dodge the list.
    steps += [(LOAD, 0, 0, 0), (AT_LEAST, 0, 1, 0x40000000), (RETURN, 0, 0, KILL)]
    for call in refused:
        steps += [(EQUAL, 0, 1, call), (RETURN, 0, 0, REFUSE)]
    steps += [(EQUAL, 1, 0, socket_call), (RETURN, 0, 0, ALLOW), (LOAD, 0, 0, 16)]
    for family in _FAMILIES:
        steps += [(EQUAL, 0, 1, family), (RETURN, 0, 0, ALLOW)]
    steps.append((RETURN, 0, 0, REFUSE))
    return b"".join(struct.pack("HBBI", *step) for step in steps)


# ---- The command -----------------------------------------------------------


def _bwrap():
    return os.environ.get("RECALLSTEAD_BWRAP") or shutil.which("bwrap")


def _as_file(data):
    handle = tempfile.TemporaryFile()
    handle.write(data)
    handle.flush()
    handle.seek(0)
    return handle


def _limits(memory_mb):
    return [
        "systemd-run", "--user", "--scope", "--quiet", "--collect", "-p", f"MemoryMax={memory_mb}M",
        "-p", "MemorySwapMax=0", "-p", f"TasksMax={PROGRAMS}", "--",
    ]


def _single_limits():
    return ["prlimit", f"--fsize={ONE_FILE}", "--core=0", "--nofile=512", "--"]


def _box_options(program, folders, work, gate, certificates):
    """Options for bubblewrap. Everything not named here does not exist inside."""
    options = [
        "--unshare-all", "--unshare-user", "--disable-userns", "--die-with-parent", "--new-session", "--cap-drop", "ALL", "--clearenv",
        "--setenv", "PATH", "/usr/bin", "--setenv", "LANG", "C.UTF-8", "--setenv", "HOME", "/tmp", "--hostname", "box", "--ro-bind", "/usr", "/usr",
    ]
    for name in ("bin", "sbin", "lib", "lib32", "lib64"):
        path = f"/{name}"
        if os.path.islink(path):
            options += ["--symlink", os.readlink(path), path]
        elif os.path.isdir(path):
            options += ["--ro-bind", path, path]
    options += ["--proc", "/proc", "--dev", "/dev", "--size", "50000000", "--tmpfs", "/tmp", "--ro-bind", str(program), "/module"]
    for inside, outside in folders.items():
        options += ["--ro-bind", str(outside), inside]
    if work:
        options += ["--bind", str(work), "/work"]
    if gate:
        options += ["--ro-bind", str(gate), "/gate"]
        # Public certificates, so a module can check who it is talking to.
        for path in certificates:
            options += ["--ro-bind-try", path, path]
    return options + ["--chdir", "/work" if work else "/tmp", "--remount-ro", "/", "--"]


_CERTIFICATES = ("/etc/ssl/certs", "/etc/pki/tls/certs", "/etc/pki/ca-trust/extracted")


def _start(command, options, memory_mb):
    """Start a command in the box. Returns the process."""
    # The options go through a file: a command line is visible inside the box.
    given = [_as_file(b"".join(option.encode() + b"\0" for option in options)), _as_file(connection_filter())]
    try:
        numbers = [handle.fileno() for handle in given]
        full = _limits(memory_mb) + _single_limits() + [_bwrap(), "--args", str(numbers[0]), "--seccomp", str(numbers[1]), *command]
        env = dict(_SYSTEM)
        for name in ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"):  # systemd-run needs these; the box does not get them
            env[name] = os.environ.get(name) or {"XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}", "DBUS_SESSION_BUS_ADDRESS": f"unix:path=/run/user/{os.getuid()}/bus"}[name]
        return subprocess.Popen(full, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, pass_fds=numbers)
    finally:
        for handle in given:
            handle.close()


# ---- Does it work here? ----------------------------------------------------

_LOOK_INSIDE = """
import json, os, socket
seen = {"home": os.path.exists("/home") or os.path.exists("/root"), "odd": True}
for family in (40, 38, 17, 16):
    try: socket.socket(family, socket.SOCK_STREAM if family == 40 else socket.SOCK_RAW)
    except PermissionError: pass
    except OSError as error: seen["odd"] = f"family {family}: {error}"; break
    else: seen["odd"] = f"family {family} was allowed"; break
else: seen["odd"] = False
seen["routes"] = len(open("/proc/net/route").readlines()) - 1
print(json.dumps(seen))
"""

_LOOK_AT_LIMITS = """
import json
group = open("/proc/self/cgroup").read().strip().splitlines()[-1].partition("::")[2]
print(json.dumps({name: open(f"/sys/fs/cgroup{group}/{name}").read().strip() for name in ("memory.max", "pids.max")}))
"""


@lru_cache(maxsize=1)
def _checked(bwrap):
    for wait in RETRIES:
        why, busy = _probe(bwrap)
        if not busy:
            break
        time.sleep(wait)
    return why


def _busy(complaint):
    """systemd now and then drops a request when many arrive at once. Nothing was started then."""
    return complaint.lstrip().startswith(b"Failed to start transient scope unit")


def _probe(bwrap):
    """Returns (why the box does not work or None, whether trying again may help)."""
    said = [b""]
    return _try_box(bwrap, said), _busy(said[0])


def _try_box(bwrap, said):
    if not connection_filter():
        return f"There is no connection filter for this kind of processor ({platform.machine()})."
    if not bwrap or not os.access(bwrap, os.X_OK):
        return "The program bubblewrap (bwrap) was not found. Install the package bubblewrap."
    for name in ("systemd-run", "prlimit"):
        if not shutil.which(name):
            return f"The program {name} was not found, so memory and number of programs cannot be limited."
    try:
        env = {**_SYSTEM, "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}", "DBUS_SESSION_BUS_ADDRESS": f"unix:path=/run/user/{os.getuid()}/bus"}
        env.update({name: os.environ[name] for name in env if name in os.environ and name not in _SYSTEM})
        limits = subprocess.run([*_limits(64), PYTHON, "-I", "-c", _LOOK_AT_LIMITS], env=env, capture_output=True, timeout=15, stdin=subprocess.DEVNULL)
        said[0] = limits.stderr
        if limits.returncode or json.loads(limits.stdout) != {"memory.max": str(64 * 1024 * 1024), "pids.max": str(PROGRAMS)}:
            return "The shared limit on memory and number of programs does not work here. It needs systemd with a user session."
        # Any folder will do in place of a module. This one is certainly there.
        process = _start([PYTHON, "-I", "-c", _LOOK_INSIDE], _box_options("/usr/share", {}, None, None, ()), 64)
        out, err = process.communicate(timeout=15)
        said[0] = err
        if process.returncode:
            return f"bubblewrap could not make the box: {_tail(err) or 'it gave no reason'}"
        seen = json.loads(out)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        return f"The box could not be tested: {type(error).__name__}."
    if seen["home"] or seen["routes"] > 0:
        return "The box is not closed: something outside it could be seen."
    if seen["odd"]:
        return "The connection filter does not work here."
    return None


def why_not():
    """None if the box works on this computer. Otherwise one plain sentence."""
    return _checked(_bwrap())


# ---- One run ---------------------------------------------------------------


@dataclass
class Result:
    reply: dict      # always has "ok"; when False also "error" and "say"
    stderr: str      # the end of what the program complained about
    seconds: float


def _tail(data):
    return data.decode("utf-8", "replace").strip()[-1500:]


def _too_much(work):
    """Has the module put too much in its work folder?"""
    size = count = 0
    todo = [work]
    while todo:
        try:
            for entry in list(os.scandir(todo.pop())):
                info = entry.stat(follow_symlinks=False)
                size, count = size + info.st_blocks * 512, count + 1
                if entry.is_dir(follow_symlinks=False):
                    todo.append(entry.path)
                if size > WORK_LIMIT or count > WORK_FILES:
                    return True
        except FileNotFoundError:
            pass  # it is still busy there
        except OSError:
            return True  # such as names that are too deep to follow
    return False


def _parse(line):
    """One message, or ValueError. Refuses text that could not be saved."""
    def refuse(name):
        raise ValueError(name)
    try:
        message = json.loads(line, parse_constant=refuse)
        json.dumps(message, ensure_ascii=False).encode("utf-8")
    except RecursionError:
        raise ValueError("nested too deeply")
    if not isinstance(message, dict):
        raise ValueError("not an object")
    return message


def run(program, file, request, answer, *, boxed=True, **options):
    """Run a module once: one request in, one reply out. Returns a Result.

    The options are those of _run_once(). It starts again only if the box
    itself did not start, so a module never runs twice for one request.
    """
    for wait in (*RETRIES, None):
        result, started = _run_once(program, file, request, answer, boxed=boxed, **options)
        if started or not boxed:
            break
        if wait is None:
            result.reply = reply_error(request["id"], "unavailable", "The closed box could not be started, so the module did not run. Try again.")
        else:
            time.sleep(wait)
    return result


def _run_once(program, file, request, answer, *, seconds, memory_mb, boxed, folders=None, work=None, gate=None):
    """Returns (Result, whether the module was started).

    `answer(message)` is called for each thing the module asks for, and
    returns the reply as a dict. `folders` maps a place inside the box to a
    real folder. Without the box these places do not exist, so the caller
    must use real paths in the request.
    """
    if boxed:
        if why_not():
            raise Problem(why_not())
        options = _box_options(program, folders or {}, work, gate, _CERTIFICATES)
        process = _start([PYTHON, "-I", "-B", f"/module/{file}"], options, memory_mb)
    else:
        command = [*(_single_limits() if shutil.which("prlimit") else []), PYTHON if os.path.exists(PYTHON) else shutil.which("python3"), "-I", "-B", str(Path(program) / file)]
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_SYSTEM, cwd=work or "/", start_new_session=True)

    stopped, done, complaints, heard = [], threading.Event(), [b""], []

    def stop(code, say):
        stopped.append((code, say))
        _kill(process, boxed)

    def watch():
        while not done.wait(0.05):
            if _too_much(work):
                return stop("too-big", "This module put too many or too large files in its work folder, so it was stopped.")

    def listen():
        while part := process.stderr.read1(65536):
            complaints[0] = (complaints[0] + part)[-4000:]  # keep reading, or the module would hang

    started = time.monotonic()
    timer = threading.Timer(seconds, stop, ("too-slow", f"This module was not ready after {seconds} seconds, so it was stopped."))
    helpers = [timer, threading.Thread(target=listen, daemon=True)] + ([threading.Thread(target=watch, daemon=True)] if work else [])
    reply = None
    try:
        for helper in helpers:
            helper.start()
        reply = _talk(process, request, answer, stop, heard)
    finally:
        done.set()
        timer.cancel()
        if reply is None and not stopped:
            try:
                process.wait(1)
            except subprocess.TimeoutExpired:
                pass
        code = process.poll()
        _kill(process, boxed)
        process.wait()
        for helper in helpers:
            if helper.ident:
                helper.join(5)
        for pipe in (process.stdin, process.stdout, process.stderr):
            try:
                pipe.close()
            except OSError:
                pass
    failed = reply is None and not stopped and not heard and _busy(complaints[0])
    if stopped:
        reply = reply_error(request["id"], *stopped[0])
    elif reply is None and code in (137, 143, -9, -15):  # the kernel, or systemd after it
        reply = reply_error(request["id"], "too-big", f"This module was stopped by the system. It most likely needed more than {memory_mb} MB of memory.")
    elif reply is None:
        reply = reply_error(request["id"], "internal", "This module ended without an answer.")
    return Result(_clean_reply(reply, request["id"]), _tail(complaints[0]), round(time.monotonic() - started, 2)), not failed


def _kill(process, boxed):
    # In the box, everything inside ends with its first process.
    try:
        process.kill() if boxed else os.killpg(process.pid, 9)
    except ProcessLookupError:
        pass


def _talk(process, request, answer, stop, lines):
    heard = asks = 0

    def send(message):
        process.stdin.write(json.dumps(message, ensure_ascii=False).encode("utf-8", "replace") + b"\n")
        process.stdin.flush()

    try:
        send(request)
        while True:
            line = process.stdout.readline(OUTPUT_LIMIT - heard + 1)
            heard += len(line)
            if not line:
                return None
            lines.append(True)
            if heard > OUTPUT_LIMIT:
                return stop("too-big", f"This module sent more than {OUTPUT_LIMIT // 1_000_000} MB, so it was stopped.")
            try:
                message = _parse(line)
            except ValueError:
                return stop("bad-request", "This module sent something that is not in the agreed form, so it was stopped.")
            if "ask" not in message:
                if message.get("v") != 1 or message.get("id") != request["id"] or not isinstance(message.get("ok"), bool):
                    return stop("bad-request", "This module sent a reply that does not belong to the request, so it was stopped.")
                return message
            asks += 1
            if asks > ASK_LIMIT:
                return stop("too-big", "This module asked for too many things, so it was stopped.")
            send(answer(message))
    except (BrokenPipeError, ConnectionResetError):
        return None  # it ended, or we stopped it


def _clean_reply(reply, message_id):
    if reply["ok"]:
        return reply
    code = reply.get("error") if reply.get("error") in ERRORS else "internal"
    say = reply.get("say") if isinstance(reply.get("say"), str) and reply["say"].strip() else "The module gave no reason."
    return {**reply_error(message_id, code, " ".join(say.split())[:500])}


def empty_folder(path):
    """Remove a folder that a module could write to, whatever it left there."""
    path = str(path)
    if not os.path.lexists(path):
        return
    try:
        shutil.rmtree(path)
    except (OSError, RecursionError):
        # Closed or absurdly deep folders. These two tools cope, and do not follow links.
        subprocess.run(["chmod", "-R", "u+rwx", "--", path], capture_output=True)
        subprocess.run(["rm", "-rf", "--", path], capture_output=True)
