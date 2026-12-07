#!/bin/sh
# Runs every demo in its own Linux container with memwhy watching it,
# and checks that memwhy gives the expected verdict. Exits 1 if any fails.
#
#   sh test_demos.sh
#   IMAGE=memwhy-test:3.11 sh test_demos.sh    # another Python (see tests/)
#   RETRIES=1 sh test_demos.sh                 # retry a failed demo once (CI)
#   DOCKER_ARGS="--cpus=0.8" sh test_demos.sh  # simulate a smaller machine
#
# These are timing-based tests on live programs: rarely, a run lands on a
# noisy moment. RETRIES says so out loud instead of hiding it.
cd "$(dirname "$0")"
RESULTS=$(mktemp)

run_once() {  # demo-name -> prints memwhy's output
  docker run --rm --cap-add=SYS_PTRACE ${DOCKER_ARGS} -v "$PWD":/w -w /w -e PYTHONDONTWRITEBYTECODE=1 -e MEMWHY_ATTACH "${IMAGE:-python:3.14-slim}" sh -c "
    python demos/$1.py & P=\$!; sleep ${WARMUP:-10}
    python -m memwhy \$P --duration ${DURATION:-60} --interval ${INTERVAL:-2}; kill \$P" 2>&1
}

ok() {  # got allowed: allowed may list several verdicts as "A|B"
  [ -n "$1" ] && case "|$2|" in *"|$1|"*) return 0;; esac; return 1
}

check() {  # demo-name expected-verdict(s)
  attempt=0
  while :; do
    out=$(run_once "$1")
    got=$(echo "$out" | sed -n 's/^VERDICT: \([^.]*\)\..*/\1/p')
    ok "$got" "$2" && break
    [ "$attempt" -ge "${RETRIES:-0}" ] && break
    attempt=$((attempt + 1))
    echo "RETRY $1 -> '$got' (expected $2), trying again"
  done
  if ok "$got" "$2"; then
    note=""; [ "$attempt" -gt 0 ] && note=" (after $attempt retry)"
    echo "PASS  $1 -> $got$note" | tee -a "$RESULTS"
  else
    echo "FAIL  $1 -> '$got' (expected $2)" | tee -a "$RESULTS"
    [ -z "$got" ] && echo "$out" | grep -v "^  RSS" | tail -4 | sed 's/^/      error: /'
  fi
  echo "$out" | sed -n '/^Process/,$p' | sed 's/^/      /'
}

check real_leak      "REAL LEAK in Python code" &
check native_leak    "REAL LEAK in C code" &
check glibc_hoarding "NOT A LEAK" &
check mmap_leak      "GROWTH OUTSIDE PYTHON AND GLIBC" &
# healthy is there to catch false alarms: any verdict that isn't a leak passes.
check healthy        "NOT GROWING|UNCLEAR" &
wait

failed=$(grep -c "^FAIL" "$RESULTS")
rm -f "$RESULTS"
[ "$failed" -eq 0 ] || { echo "$failed demo(s) failed"; exit 1; }
