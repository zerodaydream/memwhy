"""Take one reading of a process: from outside (the OS) and inside (the probe)."""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

PROBE = (Path(__file__).parent / "probe_template.py").read_text()


class ProbeError(RuntimeError):
    pass


def read_os(pid):
    """Layer 3: what the OS says, from /proc/<pid>/status (no attaching needed).

    RssAnon  = private memory not backed by a file (malloc, mmap(MAP_PRIVATE)...)
    RssShmem = shared memory not backed by a file (mmap(MAP_SHARED), /dev/shm)
    RssFile  = code and files mapped in; not interesting for leaks.
    """
    values = {}
    with open(f"/proc/{pid}/status") as f:
        for line in f:
            parts = line.split()
            if len(parts) >= 3 and parts[2] == "kB":
                values[parts[0].rstrip(":")] = int(parts[1]) * 1024
    return {
        "rss_bytes": values.get("VmRSS", 0),
        "anon_bytes": values.get("RssAnon", 0) + values.get("RssShmem", 0),
    }


def run_probe(pid, action="read", timeout=15.0):
    """Run probe_template.py inside the target with sys.remote_exec (Python 3.14+)."""
    if not hasattr(sys, "remote_exec"):
        raise ProbeError("memwhy needs Python 3.14+ (sys.remote_exec) to look inside a process")
    tmp = tempfile.gettempdir()
    stamp = f"{pid}-{time.monotonic_ns()}"
    out_path = os.path.join(tmp, f"memwhy-out-{stamp}.json")
    script_path = os.path.join(tmp, f"memwhy-probe-{stamp}.py")
    with open(script_path, "w") as f:
        f.write(PROBE.replace("__OUT__", out_path).replace("__ACTION__", action))
    os.chmod(script_path, 0o644)  # the target may run as another user
    try:
        try:
            sys.remote_exec(pid, script_path)
        except PermissionError as e:
            raise ProbeError(
                f"not allowed to attach to {pid} ({e}). Run memwhy as the same user, "
                "or as root; in Docker add --cap-add=SYS_PTRACE") from e
        except RuntimeError as e:
            raise ProbeError(f"could not attach to {pid}: {e}") from e
        # The target runs the script the next time it executes Python code.
        deadline = time.monotonic() + timeout
        while not os.path.exists(out_path):
            if time.monotonic() > deadline:
                raise ProbeError(
                    f"process {pid} did not run the probe within {timeout:.0f}s. "
                    "Is it stuck in C code, or a different Python version?")
            time.sleep(0.05)
        with open(out_path) as f:
            return json.load(f)
    finally:
        for p in (script_path, out_path):
            try:
                os.unlink(p)
            except FileNotFoundError:
                pass


def take_reading(pid):
    inside = run_probe(pid)
    outside = read_os(pid)
    g = inside.get("glibc", {})
    # Anonymous RAM glibc does not account for: Python's small-object pools
    # (pymalloc), direct mmap calls, thread stacks, other allocators.
    glibc_mapped = g.get("pool_bytes", 0) + g.get("big_block_bytes", 0)
    outside_bytes = outside["anon_bytes"] - glibc_mapped
    overhead = inside.get("tracemalloc_overhead_bytes", 0)
    return {
        "t": time.monotonic(),
        # memwhy's own tracking costs RAM; take it out so we don't blame the app
        "rss": outside["rss_bytes"] - overhead,
        "python": inside.get("python_bytes", 0),
        "glibc_in_use": g.get("in_use_bytes", 0) - overhead,
        "glibc_free_kept": g.get("free_kept_bytes", 0),
        "outside_glibc": outside_bytes,
        "arenas": g.get("arena_count", 0),
        "top_lines": inside.get("top_lines", []),
        "errors": inside.get("errors", []),
    }
