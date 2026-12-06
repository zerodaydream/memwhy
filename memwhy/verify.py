"""memwhy verify: prove an allocator fix on YOUR app before you deploy it.

Starts your app once per setup (plain glibc, MALLOC_ARENA_MAX=2, jemalloc if
it is installed), each time with the same traffic, and measures how fast its
memory grows. Setups run one after another so they don't compete for CPU or
ports. Nothing is attached to the app: memory is read from /proc.
"""
import argparse
import glob
import os
import signal
import subprocess
import sys
import tempfile
import time

from .verdict import MB, _slope

JEMALLOC_PATHS = [
    "/usr/lib/*/libjemalloc.so.2", "/usr/lib/libjemalloc.so.2",
    "/usr/local/lib/libjemalloc.so.2", "/usr/lib64/libjemalloc.so.2",
]


def find_jemalloc():
    for pattern in JEMALLOC_PATHS:
        hits = glob.glob(pattern)
        if hits:
            return hits[0]
    return None


def tree_rss(root):
    """RSS of a process plus all its children (e.g. gunicorn/uvicorn workers)."""
    parents = {}
    for stat in glob.glob("/proc/[0-9]*/stat"):
        try:
            with open(stat) as f:
                fields = f.read().rsplit(")", 1)[1].split()
            parents[int(stat.split("/")[2])] = int(fields[1])
        except (OSError, IndexError, ValueError):
            continue
    family, changed = {root}, True
    while changed:
        changed = False
        for pid, ppid in parents.items():
            if ppid in family and pid not in family:
                family.add(pid)
                changed = True
    total = 0
    for pid in family:
        try:
            with open(f"/proc/{pid}/status") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        total += int(line.split()[1]) * 1024
        except OSError:
            pass
    return total


def _stop(proc):
    if proc and proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(timeout=10)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def run_setup(name, extra_env, cmd, load, warmup, duration, interval, log):
    env = dict(os.environ, **extra_env)
    errors = tempfile.TemporaryFile()  # a file, not a pipe: a chatty app can't block on it
    app = subprocess.Popen(cmd, env=env, start_new_session=True,
                           stdout=subprocess.DEVNULL, stderr=errors)
    traffic = None
    try:
        time.sleep(2)  # let the app start listening
        if app.poll() is not None:
            errors.seek(0)
            err = errors.read().decode(errors="replace").strip()[-400:]
            raise RuntimeError(f"your app exited right away:\n{err}")
        if load:
            traffic = subprocess.Popen(load, shell=True, start_new_session=True,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print(f"  [{name}] warming up {warmup:.0f}s, then measuring {duration:.0f}s...", file=log)
        time.sleep(warmup)
        ts, rss = [], []
        end = time.monotonic() + duration
        while time.monotonic() < end:
            if app.poll() is not None:
                raise RuntimeError(f"your app stopped during the {name} run")
            ts.append(time.monotonic())
            rss.append(tree_rss(app.pid))
            time.sleep(interval)
    finally:
        _stop(traffic)
        _stop(app)
        errors.close()
    window = ts[-1] - ts[0] if len(ts) > 1 else 0
    growth = _slope(ts, rss) * window if window else 0
    return {"name": name, "env": extra_env, "rss": rss, "start": rss[0], "end": rss[-1],
            "peak": max(rss), "growth": growth,
            "per_hour": growth / window * 3600 if window else 0}


def sparkline(values, width=24):
    bars = "▁▂▃▄▅▆▇█"
    if len(values) > width:  # shrink to width by sampling evenly
        values = [values[int(i * len(values) / width)] for i in range(width)]
    lo, hi = min(values), max(values)
    span = hi - lo or 1
    return "".join(bars[int((v - lo) / span * (len(bars) - 1))] for v in values)


def render(results, jemalloc_missing):
    base = results[0]
    lines = ["", f"  {'setup':22} {'start':>8} {'end':>8} {'growth':>9} {'per hour':>10}  shape (each on its own scale)"]
    for r in results:
        lines.append(f"  {r['name']:22} {r['start'] / MB:7.0f}M {r['end'] / MB:7.0f}M "
                     f"{r['growth'] / MB:+8.1f}M {r['per_hour'] / MB:+9,.0f}M  {sparkline(r['rss'])}")
    lines.append("")
    best = min(results, key=lambda r: r["growth"])
    if base["growth"] < 5 * MB:
        lines.append("VERDICT: your app's memory is not growing much even without a fix")
        lines.append(f"({base['growth'] / MB:+.1f} MB). No allocator change needed. If it grows in")
        lines.append("production, the traffic here may not match: try a longer --duration or a heavier --load.")
    elif best is base or best["growth"] > 0.5 * base["growth"]:
        lines.append("VERDICT: no allocator fix cuts the growth by half or more. The growth is")
        lines.append("probably not glibc hoarding: run `memwhy <pid>` on the app to find out why.")
    else:
        cut = 1 - best["growth"] / base["growth"]
        env = " ".join(f"{k}={v}" for k, v in best["env"].items())
        lines.append(f"VERDICT: use {best['name']}. It cuts memory growth by {cut:.0%} "
                     f"({base['growth'] / MB:+.0f} MB -> {best['growth'] / MB:+.0f} MB).")
        lines.append(f"Start your app with:  {env} <your start command>")
        lines.append("In a Dockerfile:      ENV " + env)
        lines.append("Note: fewer arenas can cost some speed under heavy multi-threaded load.")
        lines.append("Check your latency after the change.")
    if jemalloc_missing:
        lines.append("")
        lines.append("Tip: jemalloc was not tested because it is not installed "
                     "(Debian/Ubuntu: apt-get install libjemalloc2).")
    return "\n".join(lines)


def verify_main(argv):
    ap = argparse.ArgumentParser(
        prog="memwhy verify",
        description="Run your app with each allocator fix and compare how fast memory grows.",
        epilog="example: memwhy verify --load 'python load.py' -- uvicorn app:app")
    ap.add_argument("--load", help="shell command that sends traffic to your app (started after it)")
    ap.add_argument("--duration", type=float, default=60, help="seconds to measure each setup (default 60)")
    ap.add_argument("--warmup", type=float, default=15, help="seconds to skip at the start (default 15)")
    ap.add_argument("--interval", type=float, default=2, help="seconds between readings (default 2)")
    ap.add_argument("cmd", nargs=argparse.REMAINDER, help="-- then your app's start command")
    args = ap.parse_args(argv)
    cmd = args.cmd[1:] if args.cmd[:1] == ["--"] else args.cmd
    if not cmd:
        ap.error("give your app's start command after --, e.g.: memwhy verify -- python app.py")
    if not os.path.isdir("/proc/self"):
        sys.exit("memwhy: verify runs on Linux only")

    setups = [("plain glibc", {}), ("MALLOC_ARENA_MAX=2", {"MALLOC_ARENA_MAX": "2"})]
    jemalloc = find_jemalloc()
    if jemalloc:
        setups.append(("jemalloc", {"LD_PRELOAD": jemalloc}))
    log = sys.stderr
    total = len(setups) * (args.warmup + args.duration + 2)
    print(f"memwhy verify: {len(setups)} setups, about {total / 60:.0f} minutes. "
          "Each one restarts your app.", file=log)
    results = []
    try:
        for name, env in setups:
            results.append(run_setup(name, env, cmd, args.load, args.warmup,
                                     args.duration, args.interval, log))
    except RuntimeError as e:
        sys.exit(f"memwhy: {e}")
    except KeyboardInterrupt:
        if not results:
            sys.exit("memwhy: stopped")
        print("  stopped early, showing what was measured", file=log)
    print(render(results, jemalloc_missing=not jemalloc))
    return results
