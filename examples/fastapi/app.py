"""A small FastAPI service, like many real ones.

GET /report/{customer_id} builds a JSON report. The endpoint is a plain `def`,
so FastAPI runs it in a pool of worker threads, and each thread can get its
own glibc memory pool. That is the setup behind most "our FastAPI service
leaks memory" stories.

Set MODE=buggy to add a real leak: a cache whose key never repeats.
"""
import json
import os
import random
import time

from fastapi import FastAPI

app = FastAPI()
BUGGY = os.environ.get("MODE") == "buggy"
recent_reports = {}


@app.get("/report/{customer_id}")
def report(customer_id: int):
    rows = [{"order": i, "notes": "x" * random.randint(500, 5000)} for i in range(200)]
    body = json.dumps(rows)
    if BUGGY:
        # "Cache the latest report preview per customer"... but the key also
        # contains the time, so it never repeats and the dict grows forever.
        recent_reports[(customer_id, time.time())] = body[:4000]
    return {"customer": customer_id, "size": len(body)}
