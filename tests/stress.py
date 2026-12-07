"""Stress test for a locally running NOPE. Start the stand-in search and the app first:

    uv run tests/serp_proxy.py
    PORT=8001 SERPAPI_URL=http://127.0.0.1:8002/search.json SERPAPI_KEY=fake uv run app.py
    uv run tests/stress.py
"""

import base64
import json
import statistics
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor

APP, PROXY = "http://127.0.0.1:8001", "http://127.0.0.1:8002"
results = []


def call(method, url, body=None, timeout=280):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data, {"Content-Type": "application/json"}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read())
        except Exception:
            return e.code, None


def chat(cid, msg, sid=None):
    return call("POST", f"{APP}/chat", {"message": msg, "closet_id": cid, "session_id": sid})


def check(name, ok, detail=""):
    results.append((name, ok))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))


def new_id():
    return str(uuid.uuid4())


def tools_of(d):
    return [t["name"] for t in d["tool_calls"]]


print("A. Bad input")
check("non-UUID closet id -> 400", call("GET", f"{APP}/closet/not-a-uuid")[0] == 400)
check("path traversal id rejected", call("GET", f"{APP}/closet/..%2F..%2Fetc%2Fpasswd")[0] in (400, 404))
cid = new_id()
check("non-image photo -> 400", call("POST", f"{APP}/closet/{cid}/photo", {"image": "hello"})[0] == 400)
check("oversized photo -> 400", call("POST", f"{APP}/closet/{cid}/photo", {"image": "data:image/png;base64," + "A" * 700_000})[0] == 400)
check("delete missing item -> removed false", call("DELETE", f"{APP}/closet/{cid}/items/zzzzzz")[1] == {"removed": False})
check("chat with bad closet id doesn't 500", call("POST", f"{APP}/chat", {"message": "hi", "closet_id": "nope"})[0] != 500)
s, d = chat(new_id(), "")
check("empty message doesn't crash", s == 200, f"status {s}")
s, d = chat(new_id(), "x" * 20000)
check("20k-character message doesn't crash", s == 200, f"status {s}")
s, d = call("POST", f"{APP}/approve", {"session_id": "nope", "closet_id": new_id(), "call_id": "x", "approve": True})
check("approve with unknown session -> 'expired'", s == 200 and "expired" in d["response"])

print("B. Empty closet")
s, d = chat(new_id(), "I have a wedding on Saturday. What do I wear?")
check("empty closet asks what you own, no outfit", s == 200 and "style_outfit" not in tools_of(d), str(tools_of(d)))

print("C. Memory under concurrent writes (6 parallel chats, one closet)")
cid = new_id()
things = [("red scarf", "accessory"), ("green cardigan", "layer"), ("brown loafers", "shoes"),
          ("striped shirt", "top"), ("olive chinos", "bottom"), ("silver ring", "accessory")]
notes = ["Allergic to wool.", "Budget is under $50.", "Prefers loose fits.", "Size M.", "Works in an office.", "Hates yellow."]
with ThreadPoolExecutor(6) as ex:
    list(ex.map(lambda i: chat(cid, f"I own {things[i][0]}. Please remember: {notes[i]}"), range(6)))
c = call("GET", f"{APP}/closet/{cid}")[1]
names = " | ".join(i["name"].lower() for i in c["items"])
saved_items = sum(any(w in names for w in t[0].split()) for t in things)
check("all 6 items saved", saved_items == 6, f"{saved_items}/6: {names}")
check("all 6 notes saved", len(c["notes"]) == 6, f"{len(c['notes'])}/6: {c['notes']}")

print("D. Closet isolation")
a, b = new_id(), new_id()
call("POST", f"{APP}/closet/{a}/sample")
chat(b, "I own a purple poncho.")
ca, cb = call("GET", f"{APP}/closet/{a}")[1], call("GET", f"{APP}/closet/{b}")[1]
check("closet A has no poncho", not any("poncho" in i["name"] for i in ca["items"]))
check("closet B has no sample items", not any("tee" in i["name"] for i in cb["items"]))

print("E. Parallel outfit requests (8 at once, sample closet, search via stand-in)")
before = call("GET", f"{PROXY}/stats")[1]["searches"]
cids = [new_id() for _ in range(8)]
for c_ in cids:
    call("POST", f"{APP}/closet/{c_}/sample")
events = ["rooftop party", "job interview", "first date", "gallery opening", "beach day", "funeral", "brunch", "concert"]
lat, ok_, outfits = [], 0, 0


def one(i):
    t = time.time()
    s, d = chat(cids[i], f"What do I wear to a {events[i]}?")
    return time.time() - t, s, d


with ThreadPoolExecutor(8) as ex:
    rs = list(ex.map(one, range(8)))
for t, s, d in rs:
    lat.append(t)
    ok_ += s == 200 and bool(d["response"].strip())
    outfits += "style_outfit" in tools_of(d)
check("8/8 answered with text", ok_ == 8, f"{ok_}/8")
check("8/8 built an outfit", outfits == 8, f"{outfits}/8")
check("slowest request under the 300 s limit", max(lat) < 280, f"median {statistics.median(lat):.0f}s, max {max(lat):.0f}s")
check("none showed 'Model call failed'", not any("Model call failed" in d["response"] for _, _, d in rs))
used = call("GET", f"{PROXY}/stats")[1]["searches"] - before
check("search went through the stand-in, at most one per request", used <= 8, f"{used} new searches (repeat runs are served from the cache)")

print("F. Approval edge cases")
cid = new_id()
s, d = chat(cid, "I own a grey hoodie, light wash jeans, a band tee and white sneakers. I'm a wedding guest at a garden wedding.")
sid = d["session_id"]
s, d = chat(cid, "I checked, I really don't have anything.", sid)
if d["approvals"]:
    call_id = d["approvals"][0]["call_id"]
    s1, d1 = call("POST", f"{APP}/approve", {"session_id": sid, "closet_id": cid, "call_id": call_id, "approve": True})
    s2, d2 = call("POST", f"{APP}/approve", {"session_id": sid, "closet_id": cid, "call_id": call_id, "approve": True})
    check("first approve runs the purchase tool", "suggest_secondhand" in tools_of(d1), str(tools_of(d1)))
    check("second approve is refused, not run twice", "expired" in d2["response"] and "suggest_secondhand" not in tools_of(d2))
    s, d = chat(cid, "I checked, I really don't have anything.", None)
    if d["approvals"]:
        chat(cid, "Actually never mind, what's the weather like for it?", d["session_id"])
        s3, d3 = call("POST", f"{APP}/approve", {"session_id": d["session_id"], "closet_id": cid, "call_id": d["approvals"][0]["call_id"], "approve": True})
        check("a new message cancels the open question", "expired" in d3["response"])
else:
    check("approval card appeared", False, "model didn't ask; rerun")

print("G. Search failure handling (sample closet, every search returns a 500)")
cid = new_id()
call("POST", f"{APP}/closet/{cid}/sample")
n0 = len(call("GET", f"{PROXY}/stats")[1]["queries"])
call("GET", f"{PROXY}/mode?fail=1")
s, d = chat(cid, "What do I wear to a dinner party?")
call("GET", f"{PROXY}/mode?fail=0")
tried = len(call("GET", f"{PROXY}/stats")[1]["queries"]) - n0
check("search was attempted and failed", tried >= 1, f"{tried} failed searches")
check("agent still builds an outfit when search fails", s == 200 and "style_outfit" in tools_of(d) and bool(d["response"].strip())
      and "Model call failed" not in d["response"], d["response"][:80].replace("\n", " "))

print("I. Search cache is shared between users")
def searches():
    return len(call("GET", f"{PROXY}/stats")[1]["queries"])
a_, b_ = new_id(), new_id()
call("POST", f"{APP}/closet/{a_}/sample"); call("POST", f"{APP}/closet/{b_}/sample")
chat(a_, "What do I wear to a gallery opening in Chelsea? Search for it for Chelsea specifically.")
n1 = searches()
chat(b_, "What do I wear to a gallery opening in Chelsea? Search for it for Chelsea specifically.")
n2 = searches()
check("a second user asking the same event costs no new search", n2 == n1, f"{n2 - n1} new searches")

print("H. Photo upload (tiny PNG through the real tagger)")
png = base64.b64encode(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")).decode()
cid = new_id()
s, d = call("POST", f"{APP}/closet/{cid}/photo", {"image": "data:image/png;base64," + png})
check("photo tagged and saved", s == 200 and d and d.get("role") in ("top", "bottom", "dress", "layer", "shoes", "accessory"), f"status {s} {d if s != 200 else d['name']}")

print("\n" + f"{sum(ok for _, ok in results)}/{len(results)} passed")
for n, ok in results:
    if not ok:
        print("  FAILED:", n)
