"""Run all test files at the same time: python3 -m tests

Each file runs in a process of its own. The slowest one decides how long it takes.
"""

import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).parent


def run(name):
    started = time.monotonic()
    done = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-p", f"{name}.py"], cwd=HERE.parent, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return name, done.returncode, done.stdout, time.monotonic() - started


started, failed, total, skipped = time.monotonic(), [], 0, 0
names = sorted(path.stem for path in HERE.glob("test_*.py"))
with ThreadPoolExecutor(8) as pool:
    for name, code, output, seconds in pool.map(run, names):
        count = int((re.findall(r"^Ran (\d+) test", output, re.M) or [0])[-1])
        skips = int((re.findall(r"skipped=(\d+)", output) or [0])[-1])
        total, skipped = total + count, skipped + skips
        print(f"{'ok    ' if not code else 'FAILED'}  {name}  {count} tests" + (f", {skips} skipped" if skips else "") + f", {seconds:.0f} s", flush=True)
        if code:
            failed.append(name)
            print(output)
print(f"\n{total} tests, {skipped} skipped, {time.monotonic() - started:.0f} seconds. " + (f"FAILED: {', '.join(failed)}" if failed else "All passed."))
if skipped:
    print("Skipped tests need a program that is not here. 'python3 -m recallstead module box' says what the closed box lacks.")
sys.exit(1 if failed else 0)
