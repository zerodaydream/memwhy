"""Test case 5: a healthy program. Busy, but memory stays flat.

memwhy should say: not growing.
"""
import time

while True:
    data = [{"n": i, "s": str(i) * 10} for i in range(50_000)]
    total = sum(d["n"] for d in data)
    del data
    time.sleep(0.1)
