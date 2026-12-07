# This file is NOT run by memwhy directly. memwhy copies it, fills in
# __OUT__ and __ACTION__, and has it run INSIDE the target process (with
# sys.remote_exec on Python 3.14+, or through ptrace_inject.py otherwise).
# It must only use the standard library and work on Python 3.8+, and it
# writes its readings to a JSON file that memwhy then reads.


def _memwhy_probe(out_path, action):
    import ctypes
    import json
    import os
    import re
    import tempfile
    import tracemalloc

    if action == "stop":
        if tracemalloc.is_tracing():
            tracemalloc.stop()
        with open(out_path + ".tmp", "w") as f:
            json.dump({"stopped": True}, f)
        os.replace(out_path + ".tmp", out_path)
        return

    if action == "trim":
        # Ask glibc to give its freed-but-kept memory back to the OS, in
        # every pool. Nothing in use is touched, so the program is unaffected.
        import time

        def rss():
            with open("/proc/self/status") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        return int(line.split()[1]) * 1024
            return 0

        result = {}
        try:
            libc = ctypes.CDLL(None)
            libc.malloc_trim.argtypes = [ctypes.c_size_t]
            result["rss_before"] = rss()
            start = time.monotonic()
            result["released"] = bool(libc.malloc_trim(0))
            result["seconds"] = time.monotonic() - start
            result["rss_after"] = rss()
        except Exception as e:  # e.g. musl / Alpine has no malloc_trim
            result["error"] = repr(e)
        with open(out_path + ".tmp", "w") as f:
            json.dump(result, f)
        os.replace(out_path + ".tmp", out_path)
        return

    result = {"errors": []}

    # --- Layer 2: glibc's own books -------------------------------------
    # Read first, before we allocate anything big ourselves.
    try:
        class MallInfo2(ctypes.Structure):
            _fields_ = [(n, ctypes.c_size_t) for n in (
                "arena", "ordblks", "smblks", "hblks", "hblkhd",
                "usmblks", "fsmblks", "uordblks", "fordblks", "keepcost")]

        libc = ctypes.CDLL(None)
        if hasattr(libc, "mallinfo2"):  # glibc 2.33+
            libc.mallinfo2.restype = MallInfo2
            mi = libc.mallinfo2()
        else:  # older glibc: same numbers, but 32-bit, so they wrap past 4 GB
            class MallInfo(ctypes.Structure):
                _fields_ = [(n, ctypes.c_uint) for n, _ in MallInfo2._fields_]
            libc.mallinfo.restype = MallInfo
            mi = libc.mallinfo()
        result["glibc"] = {
            # memory glibc got from the OS for its pools
            "pool_bytes": mi.arena,
            # big blocks glibc got with their own mmap (returned on free)
            "big_block_bytes": mi.hblkhd,
            # handed out to the program and not freed yet
            "in_use_bytes": mi.uordblks + mi.hblkhd,
            # freed by the program, but glibc kept it
            "free_kept_bytes": mi.fordblks,
        }
        # malloc_info() writes XML with one <heap> per arena (pool).
        libc.fopen.restype = ctypes.c_void_p
        libc.fopen.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        libc.malloc_info.argtypes = [ctypes.c_int, ctypes.c_void_p]
        libc.fclose.argtypes = [ctypes.c_void_p]
        fd, xml_path = tempfile.mkstemp(prefix="memwhy-mi-")
        os.close(fd)
        fp = libc.fopen(xml_path.encode(), b"w")
        libc.malloc_info(0, fp)
        libc.fclose(fp)
        with open(xml_path) as f:
            xml = f.read()
        os.unlink(xml_path)
        result["glibc"]["arena_count"] = len(re.findall(r'<heap nr="\d+">', xml))
    except Exception as e:  # e.g. musl / Alpine has no mallinfo2
        result["errors"].append(f"glibc: {e!r}")

    # --- Layer 1: Python objects (tracemalloc) ---------------------------
    # First visit: switch tracemalloc on. It only sees allocations made
    # from now on, which is fine: we care about growth, not the total.
    first = not tracemalloc.is_tracing()
    if first:
        tracemalloc.start(1)
    current, _peak = tracemalloc.get_traced_memory()
    result["python_bytes"] = current
    result["tracemalloc_overhead_bytes"] = tracemalloc.get_tracemalloc_memory()
    result["top_lines"] = []
    if not first:
        snap = tracemalloc.take_snapshot().filter_traces([
            tracemalloc.Filter(False, tracemalloc.__file__),
            tracemalloc.Filter(False, "<frozen *>"),
            tracemalloc.Filter(False, "<string>"),
            tracemalloc.Filter(False, "*memwhy-probe-*"),
        ])
        for stat in snap.statistics("lineno")[:25]:
            frame = stat.traceback[0]
            result["top_lines"].append([frame.filename, frame.lineno, stat.size, stat.count])
        del snap

    with open(out_path + ".tmp", "w") as f:
        json.dump(result, f)
    os.replace(out_path + ".tmp", out_path)


try:
    _memwhy_probe("__OUT__", "__ACTION__")
finally:
    del _memwhy_probe
