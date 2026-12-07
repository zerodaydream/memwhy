"""memwhy: is it a memory leak, or not?

  memwhy <pid>                    watch a running Python process, say why its memory grows
  memwhy trim <pid>               make glibc give its kept memory back to the OS, right now
  memwhy verify [opts] -- <cmd>   run your app with each allocator fix and compare memory
"""
import argparse
import json
import os
import sys
import time

from .readings import ProbeError, read_os, run_probe, take_reading
from .verdict import MB, MIN_USABLE, analyze, render


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "trim":
        return trim_main(argv[1:])
    if argv and argv[0] == "verify":
        from .verify import verify_main
        return verify_main(argv[1:])
    return watch_main(argv)


def trim_main(argv):
    ap = argparse.ArgumentParser(
        prog="memwhy trim",
        description="Make glibc give the memory it is keeping back to the OS, now, without a restart.")
    ap.add_argument("pid", type=int, help="process ID of the Python program")
    args = ap.parse_args(argv)
    if not os.path.exists(f"/proc/{args.pid}/status"):
        sys.exit(f"memwhy: no process {args.pid} (memwhy runs on Linux only)")
    try:
        result = run_probe(args.pid, "trim", timeout=60)
    except ProbeError as e:
        sys.exit(f"memwhy: {e}")
    if "error" in result:
        sys.exit(f"memwhy: could not trim (is this glibc? Alpine/musl has no malloc_trim): {result['error']}")
    # Measured inside the process, right before and after the call.
    before, after = result["rss_before"], result["rss_after"]
    freed = before - after
    print(f"memwhy: asked glibc in process {args.pid} to give back the memory it was keeping.")
    print(f"  RSS {before / MB:,.0f} MB -> {after / MB:,.0f} MB   "
          f"(gave back {max(freed, 0) / MB:,.0f} MB, took {result['seconds'] * 1000:.0f} ms)")
    if freed < 1 * MB:
        print("Almost nothing to give back: glibc was not keeping much free memory.")
        print(f"If memory is still growing, find out why with: memwhy {args.pid}")
    else:
        print("This is relief, not a cure: kept memory will build up again, faster if the")
        print("program keeps doing the same bursts of work.")
        print("For a lasting fix, restart with MALLOC_ARENA_MAX=2 or jemalloc.")
        print("Check which works best for your app with: memwhy verify -- <your start command>")
    return result


def watch_main(argv):
    ap = argparse.ArgumentParser(prog="memwhy", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pid", type=int, help="process ID of the Python program to watch")
    ap.add_argument("--duration", type=float, default=60, help="seconds to watch (default 60)")
    ap.add_argument("--interval", type=float, default=3, help="seconds between readings (default 3)")
    ap.add_argument("--json", action="store_true", help="print the verdict as JSON")
    args = ap.parse_args(argv)

    if not os.path.exists(f"/proc/{args.pid}/status"):
        sys.exit(f"memwhy: no process {args.pid} (memwhy runs on Linux only)")

    readings = []
    log = sys.stderr
    print(f"memwhy: watching {args.pid} for {args.duration:.0f}s "
          f"(Ctrl-C to stop early)...", file=log)
    end = time.monotonic() + args.duration
    try:
        while True:
            r = take_reading(args.pid)
            readings.append(r)
            for e in r["errors"]:
                print(f"  warning: {e}", file=log)
            print(f"  RSS {r['rss'] / MB:8.1f} MB | python {r['python'] / MB:7.1f} | "
                  f"glibc used {r['glibc_in_use'] / MB:7.1f} kept {r['glibc_free_kept'] / MB:7.1f} | "
                  f"outside {r['outside_glibc'] / MB:7.1f}", file=log)
            # +1: the first reading is dropped. Slow readings (big heaps) can
            # outlast --duration, so keep going until there are enough.
            if time.monotonic() + args.interval > end and len(readings) >= MIN_USABLE + 1:
                break
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("  stopped early", file=log)
    except ProbeError as e:
        sys.exit(f"memwhy: {e}")
    finally:
        try:
            run_probe(args.pid, "stop")  # switch tracemalloc off again
        except (ProbeError, OSError):
            pass

    report = analyze(readings)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print()
        print(render(report, args.pid))
    return report


def console():
    """Entry point for the `memwhy` command (pip install creates it)."""
    main()
    return 0


if __name__ == "__main__":
    main()
