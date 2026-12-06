"""Test case 1: a REAL leak in Python code.

A cache that never removes anything. Every request adds an entry, forever.
memwhy should say: real Python leak, and point at the line below.
"""
import time

CACHE = {}


def handle_request(i):
    CACHE[i] = {"user_id": i, "profile": "x" * 200}  # <- the leak: never evicted


i = 0
while True:
    for _ in range(500):
        handle_request(i)
        i += 1
    time.sleep(0.1)
