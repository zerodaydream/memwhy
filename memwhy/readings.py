"""Take one reading of a process: from outside (the OS) and inside (the probe)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PROBE = (Path(__file__).parent / "probe_template.py").read_text()
GDB_SCRIPT = str(Path(__file__).parent / "gdb_inject.py")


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


def target_python_version(pid):
    """Which Python version the target runs, e.g. (3, 11), from its loaded files."""
    try:
        with open(f"/proc/{pid}/maps") as f:
            m = re.search(r"libpython(\d+)\.(\d+)", f.read())
        if not m:
            m = re.search(r"python(\d+)\.(\d+)", os.readlink(f"/proc/{pid}/exe"))
        return (int(m.group(1)), int(m.group(2))) if m else None
    except OSError:
        return None


def _inject_remote_exec(pid, script_path):
    """Python 3.14+: the interpreter's own, built-in way to run code in a process."""
    try:
        sys.remote_exec(pid, script_path)
    except PermissionError as e:
        raise ProbeError(
            f"not allowed to attach to {pid} ({e}). Run memwhy as the same user, "
            "or as root; in Docker add --cap-add=SYS_PTRACE") from e
    except RuntimeError as e:
        raise ProbeError(f"could not attach to {pid}: {e}") from e


def _inject_gdb(pid, script_path, patience=20.0):
    """Python 3.8-3.13: use the gdb debugger to ask the target to run our probe."""
    gdb = shutil.which("gdb")
    if not gdb:
        raise ProbeError("this target needs gdb to attach (Python < 3.14, or a "
                         "different version than memwhy's). Install it: apt-get install gdb")
    env = dict(os.environ, MEMWHY_SCRIPT=script_path)
    give_up = time.monotonic() + patience
    while time.monotonic() < give_up:
        try:
            out = subprocess.run(
                [gdb, "-p", str(pid), "-batch", "-nx", "-q", "-x", GDB_SCRIPT],
                env=env, capture_output=True, text=True, timeout=30)
        except subprocess.TimeoutExpired:
            raise ProbeError(f"gdb did not finish attaching to {pid} within 30s")
        text = out.stdout + out.stderr
        if "MEMWHY_OK" in text:
            return
        if "MEMWHY_BUSY" in text:  # a thread was inside malloc: try again shortly
            time.sleep(0.02)
            continue
        err = re.search(r"MEMWHY_ERR (.*)", text)
        if err:
            raise ProbeError(f"gdb could not set up the probe: {err.group(1)}")
        if "ptrace" in text.lower() or "not permitted" in text.lower():
            raise ProbeError(f"not allowed to attach to {pid}. Run as the same user or "
                             "root; in Docker add --cap-add=SYS_PTRACE")
        raise ProbeError(f"gdb failed to attach to {pid}: {text.strip()[-300:]}")
    raise ProbeError(f"process {pid} was always busy inside malloc; try again")


def run_probe(pid, action="read", timeout=15.0):
    """Run probe_template.py inside the target process and return its readings."""
    tmp = tempfile.gettempdir()
    stamp = f"{pid}-{time.monotonic_ns()}"
    out_path = os.path.join(tmp, f"memwhy-out-{stamp}.json")
    script_path = os.path.join(tmp, f"memwhy-probe-{stamp}.py")
    with open(script_path, "w") as f:
        f.write(PROBE.replace("__OUT__", out_path).replace("__ACTION__", action))
    os.chmod(script_path, 0o644)  # the target may run as another user
    try:
        # sys.remote_exec only works when memwhy and the target run the same
        # Python version, and that version is 3.14 or newer.
        same = target_python_version(pid) == tuple(sys.version_info[:2])
        if hasattr(sys, "remote_exec") and same and os.environ.get("MEMWHY_ATTACH") != "gdb":
            _inject_remote_exec(pid, script_path)
        else:
            _inject_gdb(pid, script_path)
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
