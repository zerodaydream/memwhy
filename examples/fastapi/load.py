"""Traffic that grows over time, like a service through the morning:
one more concurrent client every 2 seconds, up to 32."""
import random
import threading
import time
import urllib.request

URL = "http://127.0.0.1:8000/report/"


def client():
    while True:
        try:
            urllib.request.urlopen(URL + str(random.randint(1, 500)), timeout=10).read()
        except Exception:
            time.sleep(0.1)


for _ in range(32):
    threading.Thread(target=client, daemon=True).start()
    time.sleep(2)
while True:
    time.sleep(1)
