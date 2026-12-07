"""A local stand-in for SerpAPI, so stress tests spend no search credits.

    uv run tests/serp_proxy.py                       # canned results only
    SERPAPI_REAL_KEY=... uv run tests/serp_proxy.py  # forward each NEW query once, cache it on disk

Point the app at it with SERPAPI_URL=http://127.0.0.1:8002/search.json and any SERPAPI_KEY.
Special queries: one containing FAILTEST returns a 500, EMPTYTEST returns no results, SLOWTEST waits 3s.
GET /mode?fail=1 fails every search until /mode?fail=0.
GET /stats returns how many searches arrived, and how many were forwarded to the real SerpAPI.
"""

import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import requests

CACHE = Path(__file__).parent / "serp_cache.json"
REAL_KEY = os.getenv("SERPAPI_REAL_KEY")
cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
mode = {"fail": False}
stats = {"searches": 0, "forwarded": 0, "cached_hits": 0, "bad_key": 0, "queries": []}


def canned(q: str) -> dict:
    return {"organic_results": [
        {"source": "Vogue", "snippet": f"What to wear: a simple top, tailored trousers and clean shoes ({q})."},
        {"source": "Who What Wear", "snippet": "Stick to neutral basics you already own and add one accessory."},
        {"source": "Reddit", "snippet": "Honestly just wear dark jeans and a good jacket, nobody checks."},
        {"source": "Pinterest", "snippet": "Black ankle boots and a blazer work for almost any evening event."},
        {"source": "no snippet", },
    ]}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/stats":
            return self.send(200, stats)
        if u.path == "/mode":  # /mode?fail=1 makes every search return a 500, /mode?fail=0 turns it off
            mode["fail"] = parse_qs(u.query).get("fail", ["0"])[0] == "1"
            return self.send(200, mode)
        p = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path != "/search.json":
            return self.send(404, {"error": "not found"})
        stats["searches"] += 1
        if not p.get("api_key"):
            stats["bad_key"] += 1
            return self.send(401, {"error": "Invalid API key."})
        q = p.get("q", "")
        stats["queries"].append(q)
        if mode["fail"] or "FAILTEST" in q:
            return self.send(500, {"error": "simulated failure"})
        if "EMPTYTEST" in q:
            return self.send(200, {"organic_results": []})
        if "SLOWTEST" in q:
            time.sleep(3)
        if q in cache:
            stats["cached_hits"] += 1
            return self.send(200, cache[q])
        if REAL_KEY:
            stats["forwarded"] += 1
            res = requests.get("https://serpapi.com/search.json",
                               params={"engine": "google", "q": q, "api_key": REAL_KEY}, timeout=45).json()
            cache[q] = res
            CACHE.write_text(json.dumps(cache))
            return self.send(200, res)
        self.send(200, canned(q))


if __name__ == "__main__":
    print("SerpAPI stand-in on http://127.0.0.1:8002", "(forwarding new queries)" if REAL_KEY else "(canned only)")
    ThreadingHTTPServer(("127.0.0.1", 8002), H).serve_forever()
