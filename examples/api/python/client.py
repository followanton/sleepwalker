"""A tiny, dependency-free Sleepwalker client for Python 3.8+.

Copy it into your project, or run the example against your own instance:
    export SLEEPWALKER_API_BASE_URL=http://localhost:8000
    export SLEEPWALKER_API_KEY=sw_api_live_...
    python client.py

It handles auth, errors, run polling, and cursor pagination with the
standard library only. No requests, no SDK.
"""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

TERMINAL = {"completed", "partially_completed", "failed", "cancelled"}


class SleepwalkerError(Exception):
    def __init__(self, message, status=None, payload=None):
        super().__init__(message)
        self.status = status
        self.payload = payload


def error_message(status, payload):
    """Turn the body of a failed request into one line of text."""
    detail = payload.get("detail", payload) if isinstance(payload, dict) else payload
    if isinstance(detail, str):
        return detail
    if isinstance(detail, dict):
        for key in ("message", "error", "reason"):
            if isinstance(detail.get(key), str):
                return detail[key]
    if isinstance(detail, list):  # 422: one entry per wrong field
        return "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in detail)
    return f"HTTP {status}"


class SleepwalkerClient:
    # The timeout covers actions that answer when the work is done, such as a
    # content score or the run of a saved test.
    def __init__(self, api_key=None, base_url=None, timeout=600.0):
        self.api_key = api_key or os.environ.get("SLEEPWALKER_API_KEY")
        if not self.api_key:
            raise ValueError("Set SLEEPWALKER_API_KEY or pass api_key.")
        base_url = base_url or os.environ.get("SLEEPWALKER_API_BASE_URL") or "http://localhost:8000"
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def request(self, method, path, query=None, body=None):
        url = self.base_url + path
        if query:
            clean = {k: v for k, v in query.items() if v not in (None, "")}
            if clean:
                url += "?" + urllib.parse.urlencode(clean)
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Authorization": f"Bearer {self.api_key}"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as res:
                text = res.read().decode("utf-8")
                return json.loads(text) if text else None
        except urllib.error.HTTPError as exc:
            try:
                payload = json.loads(exc.read().decode("utf-8"))
            except ValueError:  # not JSON, for example the error page of a proxy
                payload = None
            raise SleepwalkerError(error_message(exc.code, payload), status=exc.code, payload=payload) from exc

    # Actions
    def serialize_page(self, url, **opts):
        return self.request("POST", "/v1/pages/content/serialize", body={"url": url, **opts})

    def create_visibility_run(self, **body):
        return self.request("POST", "/v1/visibility/runs", body=body)

    def get_visibility_run(self, run_id, **query):
        return self.request("GET", f"/v1/visibility/runs/{run_id}", query=query)

    def score_content(self, url, **opts):
        return self.request("POST", "/v1/content-intelligence/content/score", body={"url": url, **opts})

    # Saved tests
    def create_test(self, **body):
        return self.request("POST", "/v1/tests", body=body)["test"]

    def update_test(self, test_id, **changes):
        return self.request("PATCH", f"/v1/tests/{test_id}", body=changes)["test"]

    def run_test(self, test_id):
        return self.request("POST", f"/v1/tests/{test_id}/run")

    def get_test_run(self, test_id, run_id):
        return self.request("GET", f"/v1/tests/{test_id}/runs/{run_id}")["run"]

    # Reads
    def usage(self, **query):
        return self.request("GET", "/v1/usage", query=query)

    def wait_for_run(self, run_id, interval=5.0, timeout=900.0, **query):
        started = time.time()
        while True:
            run = self.get_visibility_run(run_id, **query)
            if str(run.get("status", "")).lower() in TERMINAL:
                return run
            if time.time() - started > timeout:
                raise SleepwalkerError(f"Run {run_id} still {run.get('status')} after {timeout}s", payload=run)
            time.sleep(interval)

    # Works for /v1/tests, /v1/tests/{test_id}/runs, /v1/visibility/runs and
    # /v1/content-intelligence/runs.
    def paginate(self, path, query=None, page_size=50):
        after = None
        while True:
            page = self.request("GET", path, query={**(query or {}), "limit": page_size, "starting_after": after})
            for item in page.get("runs") or page.get("items") or page.get("tests") or []:
                yield item
            if not page.get("has_more"):
                return
            after = page.get("next_starting_after")


if __name__ == "__main__":
    sw = SleepwalkerClient()
    run = sw.create_visibility_run(
        url="https://www.example.com",
        target_entity="Acme Outdoor",
        prompts=["What are the best waterproof hiking jackets?"],
        platforms=["perplexity"],
    )
    print("queued:", run["run_id"])
    done = sw.wait_for_run(run["run_id"], include_results=True)
    print("status:", done["status"])
