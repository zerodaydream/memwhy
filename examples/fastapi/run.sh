#!/bin/sh
# Runs the FastAPI example under growing traffic and lets memwhy judge it.
#   sh examples/fastapi/run.sh                  # normal service
#   sh examples/fastapi/run.sh fixed            # same, with MALLOC_ARENA_MAX=2
#   sh examples/fastapi/run.sh buggy            # with the caching bug
#   sh examples/fastapi/run.sh verify           # compare allocator fixes (~4 min)
#   sh examples/fastapi/run.sh verify-buggy     # same, on the buggy service
cd "$(dirname "$0")/../.."
docker build -q -t memwhy-fastapi examples/fastapi >/dev/null
case "$1" in
  fixed) ENV="-e MALLOC_ARENA_MAX=2" ;;
  buggy) ENV="-e MODE=buggy" ;;
  *)     ENV="" ;;
esac
case "$1" in verify*)
  [ "$1" = verify-buggy ] && ENV="-e MODE=buggy"
  exec docker run --rm $ENV -v "$PWD":/w -w /w memwhy-fastapi \
    python -m memwhy verify --load "python examples/fastapi/load.py" \
      -- uvicorn --app-dir examples/fastapi app:app --log-level warning ;;
esac
docker run --rm --cap-add=SYS_PTRACE $ENV -v "$PWD":/w -w /w memwhy-fastapi sh -c '
  uvicorn --app-dir examples/fastapi app:app --log-level warning & P=$!; sleep 3
  python examples/fastapi/load.py & sleep 20
  python -m memwhy $P --duration 60 --interval 3'
