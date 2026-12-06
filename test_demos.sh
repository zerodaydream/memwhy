#!/bin/sh
# Runs every demo in its own Linux container with memwhy watching it,
# and checks that memwhy gives the expected verdict. Usage: sh test_demos.sh
cd "$(dirname "$0")"
check() {  # demo-name expected-verdict
  out=$(docker run --rm --cap-add=SYS_PTRACE -v "$PWD":/w -w /w -e MEMWHY_ATTACH "${IMAGE:-python:3.14-slim}" sh -c "
    python demos/$1.py & P=\$!; sleep ${WARMUP:-10}
    python -m memwhy \$P --duration ${DURATION:-40} --interval ${INTERVAL:-2}; kill \$P" 2>&1)
  got=$(echo "$out" | sed -n 's/^VERDICT: \([^.]*\)\..*/\1/p')
  if [ "$got" = "$2" ]; then echo "PASS  $1 -> $got"; else
    echo "FAIL  $1 -> '$got' (expected $2)"
    [ -z "$got" ] && echo "$out" | grep -v "^  RSS" | tail -4 | sed 's/^/      error: /'
  fi
  echo "$out" | sed -n '/^Process/,$p' | sed 's/^/      /'
}
check real_leak      "REAL LEAK in Python code" &
check native_leak    "REAL LEAK in C code" &
check glibc_hoarding "NOT A LEAK" &
check mmap_leak      "GROWTH OUTSIDE PYTHON AND GLIBC" &
check healthy        "NOT GROWING" &
wait
