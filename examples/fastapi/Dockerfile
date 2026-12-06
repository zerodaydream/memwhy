FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends gdb libjemalloc2 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir fastapi==0.115.* uvicorn==0.32.*
