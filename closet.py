"""The closet: what you own and what NOPE has learned about you. This is the memory that lasts
between chats. One JSON document per closet, keyed by an id the browser keeps in localStorage.

Cloud Run's disk is wiped whenever an instance restarts, so in production the documents live in a
Cloud Storage bucket (CLOSET_BUCKET). Locally they're files in closets/.
"""

import asyncio
import json
import os
import threading
import time
import uuid
from datetime import date
from pathlib import Path
from typing import Literal

import litellm
from pydantic import BaseModel

from llm import MODEL

Role = Literal["top", "bottom", "dress", "layer", "shoes", "accessory"]

BUCKET = os.getenv("CLOSET_BUCKET")
LOCAL_DIR = Path(__file__).parent / "closets"
SAMPLE = Path(__file__).parent / "data" / "sample_closet.json"

# When each closet was last saved, so style_outfit can wait for saves still in flight (see settled).
_last_write: dict[str, float] = {}

# The model often calls two memory tools at once. Each one is load, change, save, so without a lock the
# second save overwrites the first. One lock is enough with a single instance (see README: max instances 1).
_write = threading.Lock()


_client = None


def _blob(closet_id: str):
    from google.cloud import storage  # only needed in production

    # Making a client fetches credentials, so make it once, not on every read and write.
    global _client
    if _client is None:
        _client = storage.Client()
    return _client.bucket(BUCKET).blob(f"closets/{closet_id}.json")


def _check_id(closet_id: str) -> str:
    # It ends up in a file path, so it has to be exactly a UUID.
    return str(uuid.UUID(closet_id))


def load(closet_id: str) -> dict:
    closet_id = _check_id(closet_id)
    if BUCKET:
        from google.api_core.exceptions import NotFound

        try:  # one request, not an exists() check and then a download
            return json.loads(_blob(closet_id).download_as_text())
        except NotFound:
            return {"items": [], "notes": []}
    path = LOCAL_DIR / f"{closet_id}.json"
    return json.loads(path.read_text()) if path.exists() else {"items": [], "notes": []}


def save(closet_id: str, closet: dict) -> None:
    closet_id = _check_id(closet_id)
    _last_write[closet_id] = time.monotonic()
    text = json.dumps(closet)
    if BUCKET:
        _blob(closet_id).upload_from_string(text, content_type="application/json")
    else:
        LOCAL_DIR.mkdir(exist_ok=True)
        (LOCAL_DIR / f"{closet_id}.json").write_text(text)


async def settled(closet_id: str, quiet: float = 0.4, limit: float = 3.0) -> None:
    """Wait until nothing has been saved to this closet for `quiet` seconds, for at most `limit`."""
    closet_id = _check_id(closet_id)
    start = time.monotonic()
    while time.monotonic() - _last_write.get(closet_id, 0) < quiet and time.monotonic() - start < limit:
        await asyncio.sleep(0.1)


def forget(closet_id: str) -> None:
    save(closet_id, {"items": [], "notes": []})


def add_item(closet_id: str, name: str, role: str, color: str = "", formality: str = "",
             season: str = "any", photo: str | None = None) -> dict:
    with _write:
        return _add_item(closet_id, name, role, color, formality, season, photo)


def _add_item(closet_id, name, role, color, formality, season, photo) -> dict:
    closet = load(closet_id)
    # The model sometimes saves the same piece twice. The same name and role is the same piece.
    for item in closet["items"]:
        if item["role"] == role and item["name"].strip().lower() == name.strip().lower():
            return item
    item = {
        "id": uuid.uuid4().hex[:6],
        "name": name,
        "role": role,
        "color": color,
        "formality": formality,
        "season": season,
        "photo": photo,
        "added": date.today().isoformat(),
    }
    closet["items"].append(item)
    save(closet_id, closet)
    return item


def remove_item(closet_id: str, item_id: str) -> bool:
    with _write:
        closet = load(closet_id)
        kept = [i for i in closet["items"] if i["id"] != item_id]
        save(closet_id, {**closet, "items": kept})
        return len(kept) < len(closet["items"])


def add_note(closet_id: str, note: str) -> None:
    with _write:
        closet = load(closet_id)
        if note not in closet["notes"]:
            closet["notes"].append(note)
            save(closet_id, closet)


def remove_note(closet_id: str, text: str) -> str | None:
    """Remove one note, under the same lock as every other write. Returns the note removed, or None.
    Matches the exact text (ignoring case), or else a single note that contains it."""
    wanted = text.strip().lower()
    with _write:
        closet = load(closet_id)
        notes = closet["notes"]
        hits = [n for n in notes if n.strip().lower() == wanted] or [n for n in notes if wanted and wanted in n.lower()]
        if len(hits) != 1:
            return None
        notes.remove(hits[0])
        save(closet_id, closet)
        return hits[0]


def load_sample(closet_id: str) -> dict:
    closet = json.loads(SAMPLE.read_text())
    save(closet_id, closet)
    return closet


def describe(item: dict) -> dict:
    """An item without its photo, for the model. Photos are for the page."""
    return {k: v for k, v in item.items() if k not in ("photo", "added")}


# --- Photo tagging ---


class Tag(BaseModel):
    name: str
    role: Role
    color: str
    formality: Literal["casual", "smart casual", "dressy", "formal"]
    season: Literal["warm", "cold", "any"]


TAG_PROMPT = """This is a photo of one piece of clothing or an accessory from someone's closet.
Describe it the way a friend would name it out loud: short and specific, e.g. "black straight-leg
jeans", "cream cable-knit sweater", "gold hoop earrings". Leave the brand out.
If there are several pieces in the photo, describe the most prominent one."""


def tag_photo(data_url: str) -> Tag:
    reply = litellm.completion(
        model=MODEL,
        vertex_location="global",
        messages=[{"role": "user", "content": [
            {"type": "text", "text": TAG_PROMPT},
            {"type": "image_url", "image_url": {"url": data_url}},
        ]}],
        response_format=Tag,
    )
    return Tag.model_validate_json(reply.choices[0].message.content)
