"""A burst of multi-threaded work (like a nightly batch job), then quiet.

`memwhy trim <pid>` should give most of its memory back to the OS.
"""
import random, threading, time
def job():
    for _ in range(3):
        batch = [bytes(random.randint(10_000, 90_000)) for _ in range(400)]
        pin = bytes(1024); del batch; time.sleep(0.2)
    globals().setdefault("pins", []).append(pin)
ts = [threading.Thread(target=job) for _ in range(16)]
[t.start() for t in ts]; [t.join() for t in ts]
print("burst done, now idle", flush=True)
while True: time.sleep(0.1)
