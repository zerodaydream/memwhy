"""Test case 3: a leak in C code (a "native" leak).

Simulates a buggy C library: it calls malloc() and never calls free().
Python's own tracker sees nothing, because no Python objects are involved.
memwhy should say: native leak, glibc's in-use memory is growing.
"""
import ctypes
import time

libc = ctypes.CDLL(None)
libc.malloc.restype = ctypes.c_void_p
libc.malloc.argtypes = [ctypes.c_size_t]
libc.memset.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t]

SIZE = 64 * 1024
while True:
    for _ in range(4):
        p = libc.malloc(SIZE)
        libc.memset(p, 1, SIZE)  # touch it so it really uses RAM
        # no free(p): leaked
    time.sleep(0.1)
