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


# Recorded from a real_leak run that was wrongly called UNCLEAR: Python memory
# rises at every reading, with one jump when the leaking dict resized.
py = [0.0, 2.3, 4.5, 6.6, 8.7, 10.9, 13.0, 15.1, 27.2, 29.4, 31.6]
rss = [42.4, 48.6, 57.2, 66.9, 75.5, 81.1, 93.9, 101.3, 115.1, 119.2, 116.6]
assert analyze(readings(py, rss))["verdict"] == "PYTHON_LEAK"

# Python memory flat while RSS is flat: not a leak.
assert analyze(readings([0.1] * 11, [60.0] * 11))["verdict"] == "NOT_GROWING"

print("ok")
