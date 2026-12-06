"""memwhy <pid>: watch a running Python process and say why its memory grows."""
import argparse
import json
import os
import sys
import time

from .readings import ProbeError, run_probe, take_reading
from .verdict import MB, analyze, render


def main(argv=None):
    ap = argparse.ArgumentParser(prog="memwhy", description=__doc__)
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
            if time.monotonic() + args.interval > end:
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


if __name__ == "__main__":
    main()
