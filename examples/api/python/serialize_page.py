import json
import os
import urllib.request


api_key = os.environ.get("SLEEPWALKER_API_KEY")
if not api_key:
    raise SystemExit("Set SLEEPWALKER_API_KEY first.")
api_base_url = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000").rstrip("/")

payload = json.dumps({
    "url": "https://www.example.com",
    "max_chars": 2000,
}).encode("utf-8")

request = urllib.request.Request(
    f"{api_base_url}/v1/pages/content/serialize",
    data=payload,
    headers={
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    },
    method="POST",
)

with urllib.request.urlopen(request, timeout=60) as response:
    print(json.dumps(json.load(response), indent=2))
