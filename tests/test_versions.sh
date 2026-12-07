#!/bin/sh
# Runs the 5 demos on every Python version from 3.8 to 3.14. Exits 1 if any fail.
# Needs the test images first:
#   for v in 3.8 3.9 3.12 3.13 3.14; do docker build --build-arg TAG=$v-slim -t memwhy-test:$v tests; done
#   for v in 3.10 3.11; do docker build --build-arg TAG=$v-slim-bookworm -t memwhy-test:$v tests; done
cd "$(dirname "$0")/.."
status=0
run() {  # label image [attach]
  MEMWHY_ATTACH=$3 IMAGE=$2 sh test_demos.sh > /tmp/memwhy-versions.$$ 2>&1 || status=1
  grep -E "^(PASS|FAIL|RETRY)|error:" /tmp/memwhy-versions.$$ | awk -v l="$1" '{print "[" l "] " $0; fflush()}'
  rm -f /tmp/memwhy-versions.$$
}
for v in 3.8 3.9 3.10 3.11 3.12 3.13 3.14; do run "$v" "memwhy-test:$v"; done
# 3.14 normally uses sys.remote_exec; also check the ptrace path works there.
run "3.14 via ptrace" memwhy-test:3.14 ptrace
exit $status
