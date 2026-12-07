# memwhy

[![tests](https://github.com/zerodaydream/memwhy/actions/workflows/tests.yml/badge.svg)](https://github.com/zerodaydream/memwhy/actions/workflows/tests.yml)
![Python 3.8 to 3.14](https://img.shields.io/badge/python-3.8%20to%203.14-blue)
![Linux](https://img.shields.io/badge/platform-linux-lightgrey)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**Stop hunting memory leaks that aren't there.**

Your Python app's memory keeps climbing. memwhy tells you if it's really a leak, in one minute.

```bash
memwhy <pid>           # diagnose: is it a leak, and where?
memwhy trim <pid>      # relief now: give kept memory back to the OS
memwhy verify -- <cmd> # prove the fix on your app before deploying
```

```
VERDICT: NOT A LEAK. Your program freed this memory, but glibc kept it
instead of giving it back to the OS (33 memory pools, was 28).
```

No code changes, no restart, no profiler to set up: point it at the running process and it reads the evidence.

---

## The problem

Your service's memory graph only goes up. It gets OOM-killed every few days. The team
spends a week with profilers looking for the leak... and the code turns out to be fine.

The memory was freed. **glibc, the C library underneath Python, kept it** instead of
returning it to the OS. Every worker thread gets its own memory pool, and each pool
holds on to freed space. Python's own tools can't see this, so they show nothing.

This keeps happening to real teams:
[BetterUp](https://build.betterup.com/chasing-a-memory-leak-in-our-async-fastapi-service-how-jemalloc-fixed-our-rss-creep/) (FastAPI),
[FinBox](https://www.finbox.in/blog/beyond-python-heap-fixing-memory-retention-with-jemalloc),
[PyTorch users](https://discuss.pytorch.org/t/if-your-pytorch-process-runs-out-of-memory-after-hours-of-switching-between-models-the-problem-isnt-pytorch-its-glibcs-malloc-arena-allocator/224743.md),
[Python forum](https://discuss.python.org/t/memory-leak-when-using-concurrent-futures-threadpoolexecutor-with-glibc-but-possibly-not-with-jemalloc/108311).
And sometimes it *is* a real leak, but one no Python profiler can see:
[Mistral's vLLM leak](https://mistral.ai/news/debugging-memory-leak-in-vllm) lived entirely outside Python and glibc.

memwhy runs the whole diagnosis checklist for you, in a minute.

---

## Why it's useful

- **Days of leak hunting become one minute.** Instead of trying profiler after profiler,
  you get a direct answer: leak in your code, leak in a C library, or not a leak at all.
- **You stop fixing the wrong thing.** Most "leaks" in long-running Python services are
  glibc keeping freed memory. No code change will fix that, and memwhy says so up front.
- **You ship the right fix.** The usual advice ("switch to jemalloc") made our example
  service grow 3x *faster*. `memwhy verify` measures each fix on your app before you deploy.
- **It works on the live process.** No restart, no code changes, no redeploy with a
  profiler: attach to the process that's misbehaving right now, then detach.
- **It sees what Python profilers can't.** Memory kept by glibc, leaks in C extensions,
  and memory a library maps straight from the OS are all invisible to tracemalloc alone.
- **It buys time.** When a restart isn't an option, `memwhy trim` hands kept memory back
  to the OS in milliseconds.
- **Nothing to install around it.** Pure standard-library Python, MIT licensed,
  Python 3.8 to 3.14.

---

## Real world: a FastAPI service under growing traffic

[`examples/fastapi/`](examples/fastapi/) is a typical FastAPI service: one endpoint
builds a JSON report, and traffic grows from 1 to 32 concurrent clients, like a
service through the morning. We ran memwhy on it three times.
**Everything below is real output**, from `sh examples/fastapi/run.sh [mode]`.

### 1. The normal service: "it's leaking!"... it isn't

RSS climbed **76 MB → 131 MB in one minute**. This is the graph that starts a leak hunt.

```
  where the growth is                      growth
  Python objects (tracemalloc)            +0.4 MB
  glibc: in use                           +1.5 MB
  glibc: freed but kept                  +14.7 MB   <- here
  outside glibc (pymalloc, mmap)          +1.8 MB
  total RSS (what the OS sees)           +17.7 MB

VERDICT: NOT A LEAK. Your program freed this memory, but glibc kept it
instead of giving it back to the OS (33 memory pools, was 28).
```

Python objects are flat. Nothing is leaking. FastAPI runs plain `def` endpoints
in a thread pool, each thread got its own glibc pool, and the pools hoard freed memory.

### 2. Same service, with memwhy's fix

One environment variable, no code change: `MALLOC_ARENA_MAX=2`.

| Same minute of growing traffic | RSS start | RSS end | Growth |
|---|---|---|---|
| Before | 76 MB | 131 MB | **+55 MB** |
| With `MALLOC_ARENA_MAX=2` | 56 MB | 66 MB | **+10 MB** |

```
VERDICT: NOT GROWING. No steady climb.
```

### 3. Same service, with a real bug

Now we add a classic mistake: a "recent reports" cache whose key includes the time,
so it never repeats and never shrinks.

```
  where the growth is                      growth
  Python objects (tracemalloc)           +22.7 MB   <- here
  glibc: in use                          +24.2 MB
  glibc: freed but kept                  +28.5 MB
  total RSS (what the OS sees)           +43.5 MB

VERDICT: REAL LEAK in Python code. Python objects keep piling up.
  /w/examples/fastapi/app.py:29  +45.7 MB, +31,007 objects
```

And line 29 is exactly the bug:

```python
recent_reports[(customer_id, time.time())] = body[:4000]
```

Same service, same symptom (memory going up), three different answers, each with the right next step.

### 4. Before deploying the fix: `memwhy verify`

Which fix should you ship? The internet usually says "switch to jemalloc". `verify`
starts the service once per setup, sends it the same traffic each time, and measures:

```
$ memwhy verify --load "python load.py" -- uvicorn app:app

  setup                     start      end    growth   per hour  shape
  plain glibc                 64M     111M    +45.4M    +2,817M  ▁▁▁▂▂▃▃▄▄▄▄▄▅▅▅▅▇▇▇▇▇▇▇█
  MALLOC_ARENA_MAX=2          54M      69M    +14.6M      +893M  ▁▁▁▁▂▃▃▃▃▄▅▅▅▅▅▅▆▆▆▆▆▇█▇
  jemalloc                   137M     287M   +135.7M    +8,419M  ▁▁▁▂▃▃▄▄▄▄▄▄▆▆▆▆▅▅▅▅▇▇█▇

VERDICT: use MALLOC_ARENA_MAX=2. It cuts memory growth by 68% (+45 MB -> +15 MB).
Start your app with:  MALLOC_ARENA_MAX=2 <your start command>
In a Dockerfile:      ENV MALLOC_ARENA_MAX=2
```

**For this service, the popular advice would have made things 3x worse.** jemalloc (with
its default settings) grew far faster than plain glibc, in both of our runs. Every app
is different: test, don't guess.

On the buggy version, `verify` refuses to recommend a config change, because no
allocator fixes a code bug:

```
VERDICT: no allocator fix cuts the growth by half or more. The growth is
probably not glibc hoarding: run `memwhy <pid>` on the app to find out why.
```

### 5. Can't restart right now: `memwhy trim`

The lasting fixes need a restart. `trim` gives relief immediately: it asks glibc
inside the running process to hand its kept memory back to the OS. Nothing in use is
touched. After a burst of multi-threaded work ([`demos/burst_then_idle.py`](demos/burst_then_idle.py)):

```
$ memwhy trim 6
memwhy: asked glibc in process 6 to give back the memory it was keeping.
  RSS 85 MB -> 15 MB   (gave back 70 MB, took 2 ms)
```

It's relief, not a cure: kept memory builds up again. And it helps least when a
program does the same heavy work non-stop, because that work reuses the kept memory
straight away (our always-busy demo got almost nothing back).

---

## What memwhy can tell you

| Verdict | What's happening | What to do |
|---|---|---|
| **REAL LEAK in Python code** | Python objects keep piling up | Fix the code at the file:line memwhy shows |
| **REAL LEAK in C code** | A C extension calls `malloc()` without `free()` | Find the function with `memray run --native` or heaptrack |
| **NOT A LEAK** | glibc keeps freed memory instead of returning it | `memwhy verify` to pick a fix, `memwhy trim` for relief now |
| **GROWTH OUTSIDE PYTHON AND GLIBC** | Something calls `mmap` directly (a driver, a C library) | Watch `/proc/<pid>/smaps`, trace `mmap` with bpftrace |
| **NOT GROWING** | Flat, normal ups and downs, or a one-time jump | Nothing. Watch longer if you suspect a slow leak |

## Quick start

Install it in the same machine or container as the program you want to check.
No dependencies: memwhy is pure standard-library Python.

```bash
pip install memwhy
# or the latest from GitHub:
pip install git+https://github.com/zerodaydream/memwhy
```

Then find your app's process ID (`ps aux | grep python`, or `pgrep -f uvicorn`) and:

```bash
memwhy <pid>                 # watch for 60s, then give a verdict
memwhy <pid> --duration 600  # watch longer for slow leaks
memwhy <pid> --json          # machine-readable output

memwhy trim <pid>            # give glibc's kept memory back to the OS, now

memwhy verify --load "python load.py" -- uvicorn app:app
                                       # restarts your app once per allocator setup
```

`verify` tests plain glibc, `MALLOC_ARENA_MAX=2`, and jemalloc if it is installed
(`apt-get install libjemalloc2`). Run it somewhere safe (a staging box, a container,
your laptop), not on the production instance: it starts and stops your app.

| Python | How memwhy looks inside | Needs |
|---|---|---|
| 3.14 | Python's built-in `sys.remote_exec` | nothing |
| 3.8 to 3.13 | gdb asks Python to run memwhy's probe at its next safe moment | `apt-get install gdb` |

- Run it as the same user as the target, or root. In Docker, add `--cap-add=SYS_PTRACE`.
- Point it at a process that has been running for a while (a minute or more).

## How it works

Memory in a Python program passes through three layers, and each keeps its own books.
memwhy reads all three every few seconds:

```
 Your code          cache[key] = value
                         |
 1. Python objects  tracemalloc          <- read inside the process
                         |  malloc / free
 2. glibc           mallinfo2, malloc_info   <- read inside the process
                         |  brk / mmap
 3. The OS          /proc/<pid>/status   <- read from outside (RSS)
```

A leak grows the top layer, and everything below grows with it. glibc hoarding grows
only layer 2's "freed but kept" memory. An mmap leak grows only layer 3.
memwhy finds **which layer the growth is in**:

1. **Python objects first.** If they climb in a steady line, it's a Python leak, and
   tracemalloc gives the file and line.
2. **Is memory really growing?** It uses the second half of the watch (skips warm-up),
   follows the lowest readings (ignores bursts of work) and requires a rise
   throughout (a one-time jump is not a leak).
3. **Which layer explains the growth?** In use in glibc (C leak), freed but kept
   (hoarding), or outside glibc (mmap).

When it finishes, it switches its tracking off again and subtracts its own memory use
from the numbers.

## Tested

```bash
sh test_demos.sh                    # 5 demo programs on Python 3.14
sh tests/test_versions.sh           # the 5 demos on every Python, 3.8 to 3.14
sh examples/fastapi/run.sh buggy    # the real-world example (normal | fixed | buggy)
sh examples/fastapi/run.sh verify   # verify on the example (verify | verify-buggy)
```

The [`demos/`](demos/) cover each verdict: a real leak, a C leak, glibc hoarding, an
mmap leak and a healthy program. In the latest full run, **39 of 40 checks pass** across
Python 3.8 to 3.14 (8 setups, no retries). The one miss was a young healthy program
called "NOT A LEAK" while glibc was still settling: the harmless direction. memwhy did
not call a real leak harmless in any run. `python tests/test_verdict.py` checks the
verdict logic on recorded readings in a second, without Docker.

## Contributing

Issues and pull requests are welcome. The most useful thing you can share: **a real
case**. If memwhy gave you a verdict on a real service (right or wrong), open an issue
with the output. Every pull request runs the demo suite on Python 3.8 to 3.14.

## Known limits

- Linux with glibc only. Alpine (musl), macOS and Windows are not supported.
- Tested on Debian bookworm (glibc 2.36) and trixie (glibc 2.41). glibc older than
  2.33 falls back to `mallinfo()`, which is untested and wraps past 4 GB.
- While it watches, tracemalloc adds some CPU and memory overhead to the target.
- The target must run Python code now and then (not stuck inside one long C call).
- Free-threaded (no-GIL) builds of 3.13/3.14 are untested.
- `verify` is only as good as the traffic you give it: use a `--load` that looks like
  production. It tests jemalloc with default settings only.
- `trim` needs glibc (`malloc_trim`); it does nothing on Alpine/musl.

## License

[MIT](LICENSE)
