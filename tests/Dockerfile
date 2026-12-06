# Test image: one per Python version. gdb is needed to attach to Python < 3.14.
# TAG examples: 3.14-slim, 3.10-slim-bullseye (older Debian, glibc 2.31)
ARG TAG=3.14-slim
FROM python:${TAG}
RUN apt-get update && apt-get install -y --no-install-recommends gdb && rm -rf /var/lib/apt/lists/*
