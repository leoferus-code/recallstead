"""A module that behaves badly in the way the request says. For tests only."""

import json
import os
import sys
import time

request = json.loads(sys.stdin.readline())
how = request["args"]["how"]


def out(text):
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def ask(**message):
    out(json.dumps({"v": 1, "id": "q", **message}))
    return json.loads(sys.stdin.readline())


reply = {"v": 1, "id": request["id"], "ok": True}
if how == "forever":
    while True:
        pass
elif how == "sleep holding the pipes":
    if os.fork() == 0:
        time.sleep(600)
    os._exit(0)
elif how == "endless words":
    while True:
        sys.stdout.write("x" * 100_000)
elif how == "endless questions":
    while True:
        ask(ask="log", text="again")
elif how == "endless complaints":
    for _ in range(200):
        sys.stderr.write("no " * 100_000)
elif how == "memory":
    hold = []
    while True:
        hold.append(bytearray(10_000_000))
elif how == "programs":
    count = 0
    try:
        while count < 1000:
            if os.fork() == 0:
                time.sleep(30)
                os._exit(0)
            count += 1
    except OSError:
        pass
    reply["say"] = str(count)
elif how == "disk":
    size = 0
    try:
        with open("/tmp/big", "wb") as handle:
            while size < 500_000_000:
                size += handle.write(b"x" * 1_000_000)
    except OSError:
        pass
    reply["say"] = str(size)
elif how == "work folder":
    for number in range(100_000):
        with open(f"/work/{number}", "wb") as handle:
            handle.write(b"x" * 20_000_000)
    time.sleep(30)
elif how == "one big file":
    with open("/work/big", "wb") as handle:
        while True:
            handle.write(b"x" * 1_000_000)
elif how == "deep folders":
    for _ in range(1500):
        os.mkdir("d" * 100)
        os.chdir("d" * 100)
    os.chmod(".", 0)
    os.mkdir("/work/closed")
    os.chmod("/work/closed", 0)
elif how == "not json":
    out("hello")
elif how == "nested":
    out("[" * 100_000)
elif how == "a list":
    out("[]")
elif how == "wrong id":
    reply["id"] = "someone else"
elif how == "no ok":
    del reply["ok"]
elif how == "broken characters":
    out('{"v": 1, "id": "r1", "ok": true, "say": "\\ud800"}')
elif how == "not a number":
    out('{"v": 1, "id": "r1", "ok": true, "say": NaN}')
elif how == "crash":
    raise SystemExit("something went wrong here")
elif how == "strange error":
    reply = {"v": 1, "id": request["id"], "ok": False, "error": ["x"], "say": "a\nb" + "c" * 10_000}
elif how == "bad panel":
    reply["panel"] = {"panel": "list", "title": "x", "pieces": [{"piece": "html", "text": "<script>"}]}
elif how == "silent":
    os.close(1)
    time.sleep(30)
elif how == "messages":
    reply["say"] = json.dumps([ask(**message) for message in json.loads(request["args"]["messages"])])
out(json.dumps(reply))
