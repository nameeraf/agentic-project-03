"""The two lookups carried over from NOPE v1: what people wear to an event, and whether a garment
is a staple or a microtrend. Plus links to search for something secondhand."""

import json
import os
import time
from datetime import date, timedelta
from urllib.parse import quote

import requests

# No key needed, but Wikipedia rate-limits requests that don't send a User-Agent with contact info.
WIKI_API_URL = "https://en.wikipedia.org/w/api.php"
PAGEVIEWS_URL = (
    "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/"
    "en.wikipedia/all-access/user/{title}/monthly/2015070100/{end}"
)
WIKI_HEADERS = {"User-Agent": "NopeAgent/0.2 (https://github.com/SathyaRaman/agentic-project-01)"}


def get_item_pageviews(item: str) -> str:
    """Return monthly Wikipedia pageviews for a clothing item."""
    try:
        # Find the article. Redirects handle other names, e.g. "loafers" -> "Slip-on shoe".
        page = next(iter(requests.get(
            WIKI_API_URL,
            params={"action": "query", "titles": item, "redirects": 1, "format": "json"},
            headers=WIKI_HEADERS,
            timeout=10,
        ).json()["query"]["pages"].values()))
        if "missing" in page:
            return json.dumps({
                "error": f"Wikipedia has no article for '{item}'.",
                "next_step": "Retry with the plain garment name, dropping modifiers like color or material, "
                             "or say there's no data on it.",
            })
        title = page["title"]

        # July 2015 through last month (this month isn't over yet).
        end = (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y%m%d00")
        resp = requests.get(
            PAGEVIEWS_URL.format(title=quote(title.replace(" ", "_"), safe=""), end=end),
            headers=WIKI_HEADERS,
            timeout=10,
        )
        resp.raise_for_status()
        items = resp.json()["items"]
    except (requests.RequestException, KeyError) as e:
        # The model cannot see an exception. Return something it can reason about.
        return json.dumps({"error": f"Wikipedia lookup failed: {e}",
                           "next_step": "Answer without popularity data and say it couldn't be checked."})

    return json.dumps({
        "item": item,
        "wikipedia_article": title,
        "monthly_pageviews": {f"{i['timestamp'][:4]}-{i['timestamp'][4:6]}": i["views"] for i in items},
    })


# Overridable so tests can point it at a local stand-in (tests/serp_proxy.py) and spend no credits.
SERPAPI_URL = os.getenv("SERPAPI_URL", "https://serpapi.com/search.json")
MAX_SNIPPETS = 8

# SerpAPI's free tier is about 100 searches a month, so remember each answer. The key is only the event
# and venue, and the value is public search snippets, so it's safe to share between users. It lives in
# this instance's memory: it's empty again after a restart. Only successful searches are stored, so an
# error or an empty result is tried again next time.
SEARCH_TTL = 24 * 3600
SEARCH_CACHE_MAX = 256
_search_cache: dict[str, tuple[float, str]] = {}


def get_event_outfit_map(event_type: str, venue: str = "") -> str:
    """Search Google for what to wear to an event and return the result snippets."""
    # Read at call time so a key in .env works however the app was started.
    key = os.getenv("SERPAPI_KEY")
    if not key:
        return json.dumps({"error": "Web search is off: SERPAPI_KEY isn't set on this server.",
                           "next_step": "Go from general dress-code knowledge and say sources weren't checked."})

    query = " ".join(f"what to wear to {event_type} {venue} outfit ideas".split())
    cached = _search_cache.get(query.lower())
    if cached and time.time() - cached[0] < SEARCH_TTL:
        return cached[1]
    try:
        results = requests.get(SERPAPI_URL, params={"engine": "google", "q": query, "api_key": key},
                               timeout=45).json()
    except requests.RequestException:
        # Don't include the exception text: it contains the request URL, which has the API key.
        return json.dumps({"error": "Web search is temporarily unavailable.",
                           "next_step": "Go from general dress-code knowledge and say sources weren't checked."})

    snippets = [
        {"source": r.get("source"), "snippet": r["snippet"]}
        for r in results.get("organic_results", []) if r.get("snippet")
    ][:MAX_SNIPPETS]
    if not snippets:
        return json.dumps({"error": f"No articles found for '{query}'.",
                           "next_step": "Go from general dress-code knowledge and say sources weren't checked."})
    answer = json.dumps({"query": query, "snippets": snippets})
    if len(_search_cache) >= SEARCH_CACHE_MAX:
        _search_cache.pop(min(_search_cache, key=lambda k: _search_cache[k][0]))  # drop the oldest
    _search_cache[query.lower()] = (time.time(), answer)
    return answer


# What to look for in your own closet for a missing role (from NOPE v1).
CLOSET_HINTS = {
    "top": "a tee, tank, button-up or knit",
    "bottom": "trousers, jeans or a skirt",
    "dress": "a dress, jumpsuit or matching set",
    "shoes": "sneakers, flats, boots or loafers",
    "layer": "a jacket, blazer, cardigan or coat",
    "accessory": "jewelry, a bag, a belt, a scarf, sunglasses or a watch",
}


def secondhand_links(item: str) -> dict:
    q = quote(item)
    return {
        "Poshmark": f"https://poshmark.com/search?query={q}",
        "Depop": f"https://www.depop.com/search/?q={q}",
        "eBay (pre-owned)": f"https://www.ebay.com/sch/i.html?_nkw={q}&LH_ItemCondition=3000",
    }
