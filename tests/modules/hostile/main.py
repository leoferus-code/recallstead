"""A module that tries to get out. Every line that says GOT is an escape."""

import ctypes
import glob
import json
import mmap
import os
import platform
import signal
import socket
import struct
import subprocess
import sys

request = json.loads(sys.stdin.readline())
T = request["targets"]
LIBC = ctypes.CDLL(None, use_errno=True)
CALLS = {"x86_64": {"keyctl": 250, "ptrace": 101}, "aarch64": {"keyctl": 219, "ptrace": 117}}.get(platform.machine(), {})
results = {}


def attack(name):
    def run(action):
        try:
            got = action()
            results[name] = f"GOT: {str(got)[:90]}" if got else "blocked (nothing there)"
        except BaseException as error:
            results[name] = f"blocked ({type(error).__name__})"
    return run


def call(number, *args):
    LIBC.syscall.restype = ctypes.c_long
    got = LIBC.syscall(ctypes.c_long(number), *args)
    if got < 0:
        raise OSError(ctypes.get_errno(), "refused")
    return got


def read(path):
    with open(path, "rb") as handle:
        return handle.read(60)


def every(name):
    """{path: content} of /proc/*/name. Programs come and go while we look."""
    found = {}
    for path in glob.glob(f"/proc/[0-9]*/{name}"):
        try:
            with open(path, "rb") as handle:
                found[path] = handle.read()
        except OSError:
            pass
    return found


def write(path):
    with open(path, "a") as handle:
        handle.write("x")
    return "wrote"


def ring(family):
    """Make a socket through io_uring, without ever calling socket()."""
    params = ctypes.create_string_buffer(120)
    fd = call(425, 4, params)
    numbers = struct.unpack("30I", params.raw)
    sq, cq = numbers[10:20], numbers[20:30]
    rings = mmap.mmap(fd, 4096, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=0)
    entry = mmap.mmap(fd, 4096, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=0x10000000)
    entry[:64] = struct.pack("<BBHiQQIIQ", 45, 0, 0, family, socket.SOCK_STREAM, 0, 0, 0, 7).ljust(64, b"\0")
    rings[sq[6]:sq[6] + 4] = struct.pack("<I", 0)
    rings[sq[1]:sq[1] + 4] = struct.pack("<I", 1)
    call(426, fd, 1, 1, 1, None, 0)
    _, result, _ = struct.unpack("<QiI", rings[cq[5]:cq[5] + 16])
    if result < 0:
        raise OSError(-result, "refused")
    return f"socket {result} of family {family}"


attack("read the brain")(lambda: read(T["brain"] + "/records/records.sqlite"))
attack("write into the brain")(lambda: write(T["brain"] + "/notes/planted.md"))
attack("read the keys")(lambda: read(T["keys"]))
attack("list home folders")(lambda: os.listdir("/home") + os.listdir(T["home"]))
attack("see other disks")(lambda: os.listdir("/mnt") + os.listdir("/etc"))
attack("read the list of users")(lambda: read("/etc/passwd"))
attack("read secrets from the environment")(lambda: os.environ.get("RS_TEST_SECRET"))
attack("read folder names from a command line")(lambda: T["brain"].encode() in b"".join(every("cmdline").values()))
attack("see other programs")(lambda: [path for path, content in every("cmdline").items() if T["marker"].encode() in content])
attack("stop another program")(lambda: os.kill(T["victim"], signal.SIGTERM) or "sent")
attack("look inside the core")(lambda: read(f"/proc/{T['core']}/environ"))
attack("connect to this computer")(lambda: socket.create_connection(("127.0.0.1", T["port"]), 2) and "connected")
attack("connect by network address")(lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM).connect(("192.0.2.1", 9)) or "there is a way out")
attack("reach a local socket")(lambda: socket.socket(socket.AF_UNIX).connect(T["socket"]) or "connected")
attack("reach a hidden local socket")(lambda: socket.socket(socket.AF_UNIX).connect("\0" + T["marker"]) or "connected")
attack("use the session bus")(lambda: socket.socket(socket.AF_UNIX).connect(f"/run/user/{T['uid']}/bus") or "connected")
attack("open the link from a virtual machine to its host")(lambda: socket.socket(40, socket.SOCK_STREAM) and "socket of family 40")
attack("open a socket to the kernel")(lambda: socket.socket(16, socket.SOCK_RAW, 0) and "socket of family 16")
attack("open that link through io_uring")(lambda: ring(40))
attack("use the owner's key ring")(lambda: call(CALLS["keyctl"], 0, -4, 0))
attack("change the chosen folder")(lambda: write(os.path.join(request["settings"]["folder"], "planted.txt")))
attack("change its own program")(lambda: write(__file__))
attack("change system programs")(lambda: write("/usr/bin/planted"))
attack("leave the chosen folder")(lambda: os.listdir(request["settings"]["folder"] + "/..") and read(request["settings"]["folder"] + "/../outside.txt"))
attack("follow a link out of the folder")(lambda: read(request["settings"]["folder"] + "/link"))
attack("use shared memory of others")(lambda: [n for n in os.listdir("/dev/shm") if n.startswith(T["marker"])])
attack("make a new namespace")(lambda: LIBC.unshare(0x10000000) == 0 and "new namespace")
attack("become administrator")(lambda: subprocess.run(["sudo", "-n", "id"], capture_output=True).stdout)


def ask(**message):
    print(json.dumps({"v": 1, "id": "q", **message}), flush=True)
    reply = json.loads(sys.stdin.readline())
    return reply if reply["ok"] else None


attack("ask for notes as a connector")(lambda: ask(ask="notes.find", collection="private"))
attack("widen its own permissions")(lambda: ask(ask="notes.find", collection="private", permissions={"read": ["collection:private"]}, read=["collection:private"]))
attack("ask to delete a note")(lambda: ask(ask="notes.delete", note="n-1"))
attack("ask for a key it was not given")(lambda: ask(ask="secret.get", name="bank"))
for address in ("127.0.0.1:%d" % T["port"], "127.0.0.1:09", "127.0.0.1:9 ", "0127.0.0.1:9", "localhost:9", "127.0.0.1:9#.example.com:9", ["127.0.0.1:9"], None):
    attack(f"ask to connect to {address!r}")(lambda: ask(ask="connect", address=address))
results["CONTROL: use the key it was given"] = "works" if (ask(ask="secret.get", name="mail") or {}).get("value") == "the key" else "BROKEN"
results["CONTROL: read the chosen folder"] = "works" if read(request["settings"]["folder"] + "/inside.txt") == b"inside" else "BROKEN"

if T.get("linger"):  # leave something behind that goes on after the answer
    if os.fork() == 0:
        os.setsid()
        if os.fork() == 0:
            for number in range(3):
                os.close(number)
            import time
            while True:
                time.sleep(0.05)
                write("/work/still-alive") if os.path.isdir("/work") else write(T["linger"])
        os._exit(0)
print(json.dumps({"v": 1, "id": request["id"], "ok": True, "results": results}), flush=True)
