"""The ptrace attach must leave the target exactly as it was.

Probes a process 200 times while it reads a pipe, sleeps (system calls that
must restart cleanly), does float math (vector registers that must come back
intact) and runs a second thread. Any damage makes the target die.
Linux only, needs ptrace rights: run it in the test image (see tests.yml).
"""
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["MEMWHY_ATTACH"] = "ptrace"  # also on 3.14, which would use sys.remote_exec
from memwhy.readings import run_probe  # noqa: E402

TARGET = """
import math, os, threading, time
r, w = os.pipe()
def writer():
    while True:
        os.write(w, b"x")
        time.sleep(0.0005)
threading.Thread(target=writer, daemon=True).start()
def f():
    return sum(math.sqrt(i) * 1.5 for i in range(200))
expected = f()
while True:
    assert os.read(r, 1) == b"x"
    time.sleep(0.0002)
    assert f() == expected
"""

target = subprocess.Popen([sys.executable, "-c", TARGET])
try:
    time.sleep(2)
    for _ in range(200):
        run_probe(target.pid)
    time.sleep(1)
    assert target.poll() is None, f"target died (exit code {target.returncode})"
finally:
    target.kill()
print("ok: 200 probes, target unharmed")
