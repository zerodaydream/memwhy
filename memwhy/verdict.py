"""Turn a series of readings into a verdict: which layer is the growth in?"""

import os
import sys

MB = 1 << 20
MIN_USABLE = 12  # readings needed to tell "rises the whole time" from one mid-work jump

# Buckets that RSS growth can come from (see readings.take_reading).
LAYERS = [
    ("python", "Python objects (tracemalloc)"),
    ("glibc_in_use", "glibc: in use"),
    ("glibc_free_kept", "glibc: freed but kept"),
    ("outside_glibc", "outside glibc (pymalloc, mmap)"),
]


def sparkline(values, width=24, min_span=0):
    """A tiny text graph: ▁ is the lowest reading, █ the highest.

    min_span keeps small noise flat: a change under it never fills the height.
    """
    bars = "▁▂▃▄▅▆▇█"
    if len(values) > width:  # shrink to width by sampling evenly
        values = [values[int(i * len(values) / width)] for i in range(width)]
    lo, hi = min(values), max(values)
    span = max(hi - lo, min_span) or 1
    return "".join(bars[int((v - lo) / span * (len(bars) - 1))] for v in values)


def _paint(text, code):
    """Colour text on a terminal; plain when piped or NO_COLOR is set."""
    if not sys.stdout.isatty() or "NO_COLOR" in os.environ:
        return text
    return f"\033[{code}m{text}\033[0m"


RED, GREEN, YELLOW, CYAN, BOLD, DIM = "31;1", "32;1", "33;1", "36", "1", "2"
# Which colour each verdict gets, and which layer row it points at.
VERDICT_STYLE = {
    "PYTHON_LEAK": (RED, "python"),
    "NATIVE_LEAK": (RED, "glibc_in_use"),
    "GLIBC_HOARDING": (YELLOW, "glibc_free_kept"),
    "OUTSIDE_GLIBC": (RED, "outside_glibc"),
    "NOT_GROWING": (GREEN, None),
    "UNCLEAR": (YELLOW, None),
}


def _slope(xs, ys):
    """Least-squares slope: how fast ys grows per unit of xs, ignoring noise."""
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den if den else 0.0


def _straightness(xs, ys):
    """R-squared: 1.0 = points sit on a straight line, ~0 = zig-zag noise."""
    k = _slope(xs, ys)
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    total = sum((y - my) ** 2 for y in ys)
    if not total:
        return 0.0
    resid = sum((y - (my + k * (x - mx))) ** 2 for x, y in zip(xs, ys))
    return 1 - resid / total


def _floor(readings):
    """Replace each number with the lowest of it and its neighbours.

    A reading can land in the middle of a burst of work (a big temporary
    list) or between bursts. Normal work only makes temporary peaks, but a
    leak raises even the lowest point, so we follow the lowest points.
    """
    keys = ["rss"] + [k for k, _ in LAYERS]
    out = []
    for i, r in enumerate(readings):
        near = readings[max(0, i - 1):i + 2]
        out.append({**r, **{k: min(n[k] for n in near) for k in keys}})
    return out


def _rises_throughout(late, key="rss"):
    """True if memory rises in every third of the window, not in one jump.

    A leak grows a bit all the time. A healthy program can jump once (a
    cache filling up, glibc settling) and then stay flat: that is not a leak.
    """
    n = len(late)
    thirds = [late[:n // 3], late[n // 3:2 * n // 3], late[2 * n // 3:]]
    lows = [min(r[key] for r in part) for part in thirds]
    total = lows[2] - lows[0]
    if total <= 0:
        return False
    return lows[1] - lows[0] >= 0.2 * total and lows[2] - lows[1] >= 0.2 * total


def _top_growing_lines(readings, limit=3):
    with_lines = [r for r in readings if r["top_lines"]]
    if len(with_lines) < 2:
        return []
    first = {(f, ln): (size, count) for f, ln, size, count in with_lines[0]["top_lines"]}
    out = []
    for f, ln, size, count in with_lines[-1]["top_lines"]:
        s0, c0 = first.get((f, ln), (0, 0))
        if size - s0 >= 64 * 1024:  # skip tiny noise (incl. memwhy's own probe)
            out.append({"file": f, "line": ln, "bytes": size - s0, "objects": count - c0})
    return sorted(out, key=lambda x: -x["bytes"])[:limit]


def analyze(readings):
    # The first reading is when tracemalloc was switched on: Python numbers
    # start at 0 there, so drop it. Then judge only the second half of the
    # run, so start-up warm-up isn't mistaken for a leak.
    usable = readings[1:]
    # We judge the second half; it needs enough points to tell "rises the whole
    # time" from "one reading landed mid-work". The default 60s at -i 3 gives ~15
    # (each reading itself takes ~1s).
    if len(usable) < MIN_USABLE:
        return {"verdict": "TOO_SHORT",
                "headline": f"Only {len(usable)} usable readings; need {MIN_USABLE} to judge. "
                            "Let it run longer before stopping it."}
    late = usable[len(usable) // 2:]
    late = _floor(late)
    ts = [r["t"] for r in late]
    window = ts[-1] - ts[0]
    growth = {k: _slope(ts, [r[k] for r in late]) * window for k in ["rss"] + [k for k, _ in LAYERS]}
    rss_growth = growth["rss"]
    per_hour = rss_growth / window * 3600 if window else 0

    straight = _straightness(ts, [r["rss"] for r in late])
    report = {
        "window_s": window,
        "straightness": straight,
        "rss_start": late[0]["rss"],
        "rss_end": late[-1]["rss"],
        "rss_growth": rss_growth,
        "rss_per_hour": per_hour,
        "growth": growth,
        "start": {k: late[0][k] for k, _ in LAYERS},
        "end": {k: late[-1][k] for k, _ in LAYERS},
        "arenas": (late[0]["arenas"], late[-1]["arenas"]),
        "top_lines": _top_growing_lines(usable),
        # Raw readings over the whole watch, for the shape column.
        "shape": {k: [r[k] for r in usable] for k in ["rss"] + [k for k, _ in LAYERS]},
    }

    # Step 1: judge Python objects on their own number. It is clean (no
    # allocator or OS noise), so a steady climb there is a leak even when the
    # OS number is jumpy. Data that is only "in flight" bounces instead.
    # A leaking dict or list resizes now and then (one big jump), so a leak
    # is not always a straight line, but it only ever goes up.
    py = growth["python"]
    py_values = [r["python"] for r in late]
    py_straight = _straightness(ts, py_values)
    steps = [b - a for a, b in zip(py_values, py_values[1:])]
    # >= not >: _floor makes the first two values of a rising series equal.
    py_rising = sum(1 for d in steps if d >= 0) / len(steps) if steps else 0
    report["python_straightness"] = py_straight
    report["python_rising"] = py_rising
    if (py >= max(3 * MB, 0.15 * max(rss_growth, 0)) and (py_straight >= 0.9 or py_rising >= 0.8)
            and _rises_throughout(late, "python")):
        report["verdict"] = "PYTHON_LEAK"
        report["shares"] = {}
        return report

    # Step 2: otherwise, is the process growing at all?
    # A leak climbs steadily. Small growth, or growth that zig-zags
    # (warm-up, caches filling, normal churn), is not a leak.
    steady = _rises_throughout(late)
    report["steady"] = steady
    if rss_growth < max(5 * MB, 0.05 * late[0]["rss"]) or straight < 0.6 or not steady:
        report["verdict"] = "NOT_GROWING"
        return report

    # Step 3: which layer does the growth come from?
    # Python objects bigger than 512 bytes are allocated through glibc, so
    # glibc "in use" also rises in a Python leak. Only the part that Python
    # objects don't explain is blamed on C code.
    native = max(0.0, growth["glibc_in_use"] - py)
    kept = growth["glibc_free_kept"]
    outside = growth["outside_glibc"]
    report["shares"] = {"python": py / rss_growth, "native": native / rss_growth,
                        "kept": kept / rss_growth, "outside": outside / rss_growth}

    # The blamed layer must itself rise throughout the window: a reading that
    # lands mid-work makes a layer jump at one end without any real growth.
    if native >= 0.4 * rss_growth and _rises_throughout(late, "glibc_in_use"):
        report["verdict"] = "NATIVE_LEAK"
    elif kept >= 0.4 * rss_growth and _rises_throughout(late, "glibc_free_kept"):
        report["verdict"] = "GLIBC_HOARDING"
    elif outside >= 0.4 * rss_growth and _rises_throughout(late, "outside_glibc"):
        report["verdict"] = "OUTSIDE_GLIBC"
    else:
        report["verdict"] = "UNCLEAR"
    return report


def _mb(b):
    return f"{b / MB:+.1f} MB" if b else "0 MB"


def render(report, pid):
    v = report["verdict"]
    if v == "TOO_SHORT":
        return report["headline"]
    lines = []
    rate = report["rss_per_hour"] / MB
    lines.append(f"Process {pid}: RSS {report['rss_start'] / MB:.0f} MB -> "
                 f"{report['rss_end'] / MB:.0f} MB over the last {report['window_s']:.0f}s "
                 f"(~{rate:,.0f} MB/hour)")
    lines.append("")
    colour, blamed = VERDICT_STYLE.get(v, (BOLD, None))
    shape = report.get("shape", {})
    lines.append(_paint(f"  {'where the growth is':34} {'growth':>12}   shape over the watch", DIM))
    for key, label in LAYERS + [("rss", "total RSS (what the OS sees)")]:
        grew = report["rss_growth"] if key == "rss" else report["growth"][key]
        row = f"  {label:34} {_mb(grew):>12}   "
        graph = sparkline(shape[key], min_span=MB) if shape.get(key) else ""
        if key == blamed:
            lines.append(_paint(row + graph + "  <- here", colour))
        else:
            lines.append(row + _paint(graph, CYAN))
    lines.append("")

    a0, a1 = report["arenas"]
    if v == "NOT_GROWING":
        lines.append("VERDICT: NOT GROWING. No steady climb: memory is flat, going up and down")
        lines.append("with normal work, or jumped once and stayed there. If you suspect a slow")
        lines.append("leak, watch longer: --duration 600")
    elif v == "PYTHON_LEAK":
        lines.append("VERDICT: REAL LEAK in Python code. Python objects keep piling up.")
        for t in report["top_lines"]:
            lines.append(f"  {t['file']}:{t['line']}  {_mb(t['bytes'])}, +{t['objects']:,} objects")
        lines.append("Next: look for a dict, list or cache at that line that only ever grows.")
    elif v == "NATIVE_LEAK":
        lines.append("VERDICT: REAL LEAK in C code. glibc is handing out more and more memory")
        lines.append("that is never freed, but Python objects are flat. A C extension or")
        lines.append("library is calling malloc() without free().")
        lines.append("Next: run the workload under `memray run --native` or heaptrack to find the C function.")
    elif v == "GLIBC_HOARDING":
        lines.append("VERDICT: NOT A LEAK. Your program freed this memory, but glibc kept it")
        lines.append(f"instead of giving it back to the OS ({a1} memory pools, was {a0}).")
        lines.append("Fix (no code change), try one:")
        lines.append("  MALLOC_ARENA_MAX=2 python yourapp.py          # fewer pools, less kept memory")
        lines.append("  LD_PRELOAD=libjemalloc.so.2 python yourapp.py  # an allocator that gives memory back")
        lines.append(f"Relief right now, no restart:  memwhy trim {pid}")
        lines.append("Compare the fixes on your app: memwhy verify -- <your start command>")
    elif v == "OUTSIDE_GLIBC":
        lines.append("VERDICT: GROWTH OUTSIDE PYTHON AND GLIBC. Something is asking the OS for")
        lines.append("memory directly (mmap): a C library, a GPU/network driver, shared memory.")
        lines.append("Python's tracker and glibc both look clean, so most profilers will miss this.")
        lines.append("Next: compare /proc/<pid>/smaps over time to find the growing region,")
        lines.append("or trace mmap calls with bpftrace.")
    else:
        s = report["shares"]
        lines.append("VERDICT: UNCLEAR. No single layer explains the growth "
                     f"(python {s['python']:.0%}, C {s['native']:.0%}, kept {s['kept']:.0%}, "
                     f"outside {s['outside']:.0%}). Watch for longer.")
    out = []
    for line in lines:
        if line.startswith("VERDICT:"):
            line = _paint(line, colour)
        elif line.startswith(("  MALLOC_ARENA_MAX", "  LD_PRELOAD", "Relief", "Compare", "Next:")):
            line = _paint(line, CYAN)
        out.append(line)
    return "\n".join(out)
