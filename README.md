# memwhy

**Stop hunting memory leaks that aren't there.**

Is it a memory leak, or not? Point memwhy at a running Python process and it
tells you which of five things is happening:

| Verdict | Meaning | What to do |
|---|---|---|
| REAL LEAK in Python code | Python objects keep piling up | Fix the code at the line memwhy shows |
| REAL LEAK in C code | A C library calls malloc() without free() | `memray run --native` / heaptrack |
| NOT A LEAK | glibc keeps freed memory instead of returning it | `MALLOC_ARENA_MAX=2` or jemalloc |
| GROWTH OUTSIDE PYTHON AND GLIBC | Something calls mmap directly | Watch `/proc/<pid>/smaps`, trace mmap |
| NOT GROWING | Memory is flat or just going up and down | Nothing |

Your Python app's memory keeps climbing. memwhy tells you if it's really a leak, in one minute.
## Use

Linux, Python 3.8 to 3.14. Run memwhy inside the same machine or container as
the program you want to check.

```bash
python -m memwhy <pid>                 # watch for 60s, then give a verdict
python -m memwhy <pid> --duration 300  # watch longer for slow leaks
```

- Run it as the same user as the target (or root). In Docker, add `--cap-add=SYS_PTRACE`.
- **Python 3.14:** nothing else needed (uses Python's built-in `sys.remote_exec`).
- **Python 3.8 to 3.13:** install gdb first (`apt-get install gdb`). memwhy uses it
  to ask the program to run memwhy's probe at its next safe moment. It never
  interrupts a thread that is inside the memory allocator.

## How it works

Every few seconds it takes one reading from each layer of memory:

1. **Python objects**: tracemalloc, switched on inside the process
2. **glibc**: `mallinfo2()` and `malloc_info()`, called inside the process
3. **The OS**: `/proc/<pid>/status`, read from outside

Then it looks at which layer the growth is in, over the second half of the
watch (to skip warm-up), following the lowest points (to ignore normal bursts
of work), and only if the growth is steady.

## Test

```bash
sh test_demos.sh            # the 5 demos in demos/, on Python 3.14, in Docker
sh tests/test_versions.sh   # the 5 demos on every Python from 3.8 to 3.14
```

## Known limits

- Linux with glibc only. Alpine (musl) gets no glibc layer.
- Tested on Debian bookworm (glibc 2.36) and trixie (glibc 2.41). Older glibc
  (< 2.33) falls back to `mallinfo()`, which is untested and wraps past 4 GB.
- tracemalloc adds some CPU and memory overhead while memwhy watches. memwhy
  subtracts its own memory and switches tracemalloc off when it finishes.
- The target must be running Python code now and then (not stuck inside one C call).
- Point it at a program that has been running for a while. In its first minute,
  glibc is still settling and a healthy program can look like "NOT A LEAK".
- Test results: 79 of 80 checks pass across Python 3.8 to 3.14 (5 demos, 8
  setups, 2 rounds). The one miss was that warm-up case.
- The free-threaded (no-GIL) builds of 3.13/3.14 are untested.
- The jemalloc comparison mode is not built yet.
