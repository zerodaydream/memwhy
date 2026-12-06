"""Test case 4: memory that never goes through malloc at all.

Asks the OS for memory directly with mmap and keeps it. This is the kind of
leak Mistral found in vLLM: Python's tracker and glibc both look clean,
only the OS-level numbers grow.
memwhy should say: memory outside glibc is growing (direct mmap).
"""
import mmap
import time

KEPT = []
SIZE = 256 * 1024
while True:
    m = mmap.mmap(-1, SIZE)
    for off in range(0, SIZE, 4096):
        m[off] = 1  # touch every page so it really uses RAM
    KEPT.append(m)
    time.sleep(0.1)
