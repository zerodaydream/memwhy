#!/bin/sh
# Runs the 5 demos on every Python version from 3.8 to 3.14.
# Needs the test images first:
#   for v in 3.8 3.9 3.12 3.13 3.14; do docker build --build-arg TAG=$v-slim -t memwhy-test:$v tests; done
#   for v in 3.10 3.11; do docker build --build-arg TAG=$v-slim-bookworm -t memwhy-test:$v tests; done
cd "$(dirname "$0")/.."
for v in 3.8 3.9 3.10 3.11 3.12 3.13 3.14; do
  IMAGE=memwhy-test:$v sh test_demos.sh | grep -E "^(PASS|FAIL)|error:" | sed "s/^/[$v] /"
done
# 3.14 normally uses sys.remote_exec; also check the gdb path works there.
MEMWHY_ATTACH=gdb IMAGE=memwhy-test:3.14 sh test_demos.sh | grep -E "^(PASS|FAIL)|error:" | sed "s/^/[3.14 via gdb] /"
