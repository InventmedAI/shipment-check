import os
import sys
import urllib.request

base = os.environ.get("SMOKE_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
for path in ("/health", "/ready"):
    with urllib.request.urlopen(base + path, timeout=10) as response:
        if response.status != 200:
            print(path, response.status)
            sys.exit(1)
print("ok")
