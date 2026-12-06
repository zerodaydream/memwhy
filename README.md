# memwhy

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

Linux and Python 3.14+ only (it uses `sys.remote_exec` to look inside the process).

```bash
python -m memwhy <pid>                 # watch for 60s, then give a verdict
python -m memwhy <pid> --duration 300  # watch longer for slow leaks
```

Run it as the same user as the target (or root). In Docker, add `--cap-add=SYS_PTRACE`.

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
sh test_demos.sh    # runs the 5 demos in demos/ in Docker and checks each verdict
```

## Known limits

- Linux with glibc only. Alpine (musl) gets no glibc layer.
- tracemalloc adds some CPU and memory overhead while memwhy watches. memwhy
  subtracts its own memory and switches tracemalloc off when it finishes.
- The target must be running Python code now and then (not stuck inside one C call).
- Python 3.13 and older are not supported yet (would need gdb to attach).
- The jemalloc comparison mode is not built yet.
