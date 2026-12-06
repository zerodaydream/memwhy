"""Test case 2: NOT a leak. glibc holds on to freed memory.

Worker threads each build up ~20 MB of data, then free almost all of it.
The program's live data stays tiny, but every thread gets its own glibc
"arena" (pool), and each pool keeps the freed memory instead of giving it
back to the OS, because one small object at the end of the pool pins it.
A new worker starts every 2 seconds, so RSS climbs steadily.
memwhy should say: not a leak, glibc is holding freed memory.
"""
import random
import threading
import time


def worker():
    pinned = None
    while True:
        batch = [bytes(random.randint(10_000, 90_000)) for _ in range(400)]  # ~20 MB
        new_pin = bytes(1024)  # allocated last, sits at the end of the pool
        del batch               # free the 20 MB
        pinned = new_pin        # keep one tiny object alive
        time.sleep(0.5)


for _ in range(40):
    threading.Thread(target=worker, daemon=True).start()
    time.sleep(2)

while True:
    time.sleep(0.1)
