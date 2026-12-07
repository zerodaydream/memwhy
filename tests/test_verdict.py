"""Fast checks of the verdict logic on recorded readings (no Docker needed).
Run: python tests/test_verdict.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from memwhy.verdict import MB, analyze  # noqa: E402


def readings(python_mb, rss_mb):
    return [{"t": i * 2.0, "rss": r * MB, "python": p * MB, "glibc_in_use": 0,
             "glibc_free_kept": 0, "outside_glibc": 0, "arenas": 1, "top_lines": [],
             "errors": []} for i, (p, r) in enumerate(zip(python_mb, rss_mb))]


# real_leak as seen in real runs: Python memory rises at every reading, with
# one big jump when the leaking dict resizes.
py = [0.0] + [2.1 * i for i in range(1, 15)]
py = py[:9] + [p + 12.0 for p in py[9:]]  # the resize
rss = [40 + 4.0 * i for i in range(15)]
assert analyze(readings(py, rss))["verdict"] == "PYTHON_LEAK", analyze(readings(py, rss))

# Healthy program read mid-work at the end of the window (seen on a 4-core CI
# machine): Python memory jumps at one end. That is not a leak.
py = [0.1] * 11 + [8.7, 15.0, 10.1, 12.0]
rss = [56 + 0.6 * i for i in range(15)]
assert analyze(readings(py, rss))["verdict"] != "PYTHON_LEAK", analyze(readings(py, rss))

# Python memory and RSS flat: not growing.
assert analyze(readings([0.1] * 15, [60.0] * 15))["verdict"] == "NOT_GROWING"

# Too few readings: say so instead of guessing.
assert analyze(readings([0.1] * 8, [60.0] * 8))["verdict"] == "TOO_SHORT"

print("ok")
