import asyncio
import json
import os
import traceback
import uuid
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

import uvicorn
from agents import Agent, RunContextWrapper, Runner, RunHooks, SQLiteSession, function_tool
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

import closet
import stylist
from llm import SETTINGS, gemini
from tools import get_event_outfit_map, get_item_pageviews, secondhand_links

MAX_TURNS = 20  # graders wait up to 5 minutes per answer


# --- RunContext: which closet this conversation belongs to ---


@dataclass
class Visit:
    closet_id: str


# --- Tools ---


@function_tool
def look_in_closet(ctx: RunContextWrapper[Visit]) -> str:
    """Everything the user owns and every note you've saved about them from past conversations.
    Call it before you talk about their wardrobe."""
    c = closet.load(ctx.context.closet_id)
    return json.dumps({"items": [closet.describe(i) for i in c["items"]], "notes": c["notes"]})


@function_tool
def add_to_closet(
    ctx: RunContextWrapper[Visit],
    name: str,
    role: Literal["top", "bottom", "dress", "layer", "shoes", "accessory"],
    color: str,
) -> str:
    """Save a piece the user says they own, so you'll know about it next time. Only things they own,
    never things they want.

    Args:
        name: What it is, as they'd say it, e.g. 'black straight-leg jeans'.
        role: The part of an outfit it plays. Blazers, cardigans and coats are 'layer'.
        color: Its main color, e.g. 'black'. Empty if they didn't say.
    """
    item = closet.add_item(ctx.context.closet_id, name, role, color)
    return json.dumps({"saved": closet.describe(item)})


@function_tool
def remember(ctx: RunContextWrapper[Visit], note: str) -> str:
    """Save something about the user that should still matter next time: things they won't wear,
    their style, sizes, budget, the city they live in. One short sentence, e.g. 'Never wears heels.'"""
    closet.add_note(ctx.context.closet_id, note)
    return json.dumps({"saved": note})


@function_tool
def forget_note(ctx: RunContextWrapper[Visit], note: str) -> str:
    """Remove a note that is no longer true, e.g. 'Doesn't wear heels.' after they say they wear heels now.
    Then remember the new fact if there is one.

    Args:
        note: The note to remove, as listed by look_in_closet.
    """
    removed = closet.remove_note(ctx.context.closet_id, note)
    return json.dumps({"removed": removed} if removed else {"error": "No single note matches that. Call look_in_closet to see them."})


@function_tool
async def style_outfit(ctx: RunContextWrapper[Visit], event: str, venue: str | None = None) -> str:
    """Build an outfit for an event from the user's closet. A stylist drafts it and a critic sends it
    back until it holds up. Returns the pieces, how to wear them, and a gap if something is truly missing.

    Args:
        event: The kind of event in plain words, e.g. 'wedding guest', 'rooftop party', 'tech interview'.
        venue: A venue, neighborhood or city if they mentioned one, e.g. 'Williamsburg'.
    """
    # The agent can save pieces and ask for an outfit in the same step. Wait for saves in flight, so the
    # stylist sees every piece, and don't style an empty closet.
    await closet.settled(ctx.context.closet_id)
    # Storage and search calls block, so they run in a thread: otherwise every other request,
    # a page reload included, waits until the search comes back.
    current = await asyncio.to_thread(closet.load, ctx.context.closet_id)
    if not current["items"]:
        return json.dumps({"error": "The closet is empty.",
                           "next_step": "Save the pieces the user mentioned with add_to_closet first, or ask what they own."})
    research = await asyncio.to_thread(get_event_outfit_map, event, venue or "")
    try:
        result = await stylist.style(current, event, research)
    except Exception as e:
        traceback.print_exc()  # the model only sees the short message below; the server log gets the detail
        return json.dumps({"error": f"The stylist failed: {type(e).__name__}.",
                           "next_step": "Say you couldn't build the outfit this time and offer to try again."})
    return json.dumps(result)


@function_tool
def check_trend(item: str) -> str:
    """Monthly Wikipedia pageviews for a garment since 2015. Use it before saying whether something
    is a staple or a microtrend. A staple has steady interest for years; a microtrend has no history,
    then a spike that fades. Clothing articles overall lost readers in 2025-26, so compare an item to
    its own history.

    Args:
        item: The plain garment name, without colors or materials, e.g. 'ballet flats'.
    """
    return get_item_pageviews(item)


# The user has to say yes before this runs. See /approve.
@function_tool(needs_approval=True)
def suggest_secondhand(item: str, why: str) -> str:
    """Point the user to ONE missing piece, secondhand. Only after style_outfit named a gap and the
    user confirmed they don't own anything for it. The user has to approve this before it runs.

    Args:
        item: The plain garment name, e.g. 'black loafers'.
        why: One sentence on why the closet can't cover it.
    """
    trend = json.loads(get_item_pageviews(item))
    return json.dumps({
        "item": item,
        "monthly_pageviews": trend.get("monthly_pageviews", trend),
        "secondhand": secondhand_links(item),
        "next_step": "Say whether it's a staple worth owning or a microtrend to skip, from the pageviews. "
                     "If it's a staple, give the secondhand links. Never suggest buying new.",
    })


# --- The Agent ---

nope = Agent[Visit](
    name="NOPE",
    instructions=f"""\
You are NOPE, a wardrobe-first stylist. People come to you with an event and the feeling they have
nothing to wear. You help them dress from what they already own. Today is {date.today():%B %d, %Y}.

You remember their closet between conversations:
- Start by calling look_in_closet. If it's empty, ask what they own (or tell them they can upload
  photos on the left) before building anything.
- When they mention owning something new, add_to_closet. If you can't tell what role a piece plays (a
  'jumper' could be a sweater or a dress, a jumpsuit, a romper), ask them before saving it. When they tell you something that should
  matter next time (won't wear heels, lives in Chicago, size M, on a budget), remember it. If something
  they say contradicts a saved note, forget_note the old one and remember the new one.

Dressing them:
- For any event, call style_outfit. Use plain event types ('wedding guest', not 'wedding').
- If style_outfit comes back with outcome "best_effort", give the outfit and say plainly it's the best
  their closet allows for this event, then name the gap. If the outcome is "unresolved", give the outfit
  and say what the critic wasn't happy with.
- If it names a gap, tell them what to look for in their closet (the closet_hint) and ask them to check
  before anything else. If it lists left_out pieces, mention briefly why they didn't make the cut.
- Only if they confirm they have nothing for it, call suggest_secondhand. They have to approve it.
  If they say no, make the outfit work without it and don't bring it up again.
- Before giving any opinion on whether something is trendy or worth buying, call check_trend.
  Never judge popularity from memory. Never recommend buying new.

How to answer:
- Name the pieces as they appear in their closet and say how to wear them (tuck, layer, swap).
- Under 150 words. Warm, candid and a little funny, like a friend with good taste.""",
    model=gemini(),
    model_settings=SETTINGS,
    tools=[look_in_closet, add_to_closet, remember, forget_note, style_outfit, check_trend, suggest_secondhand],
)


class RecordToolCalls(RunHooks):
    """Records each tool call for the page to show. Make a new one per request."""

    def __init__(self):
        self.tool_calls = []

    async def on_tool_end(self, context, agent, tool, result):
        self.tool_calls += [{
            "agent": agent.name,
            "name": tool.name,
            "args": json.loads(context.tool_arguments or "{}"),
            "result": str(result),
        }]


async def run(input, visit: Visit, session: SQLiteSession, hooks: RecordToolCalls):
    result = await Runner.run(nope, input, context=visit, session=session, hooks=hooks, max_turns=MAX_TURNS)
    # Flash-Lite sometimes ends a turn after its tool calls without writing anything. Nudge it once.
    if not result.interruptions and not (result.final_output or "").strip():
        result = await Runner.run(nope, "Finish answering from what you found.", context=visit,
                                  session=session, hooks=hooks, max_turns=MAX_TURNS)
    return result


# --- Human-in-the-loop ---

# session_id -> the run paused on suggest_secondhand, waiting for a yes or no.
# In memory, so deploy with max instances = 1 or a decision can land on another instance.
pending = {}


def _field(raw, key):
    return raw.get(key) if isinstance(raw, dict) else getattr(raw, key, None)


def approvals_for(result) -> list[dict]:
    return [{
        "call_id": _field(i.raw_item, "call_id"),
        "tool": i.name,
        "args": json.loads(_field(i.raw_item, "arguments") or "{}"),
    } for i in result.interruptions]


# --- FastAPI App ---

SESSIONS_DB = "conversations.db"

app = FastAPI()


class ChatRequest(BaseModel):
    message: str
    closet_id: str
    session_id: str | None = None


class Decision(BaseModel):
    session_id: str
    closet_id: str
    call_id: str
    approve: bool


class ChatResponse(BaseModel):
    response: str
    session_id: str
    tool_calls: list[dict]
    approvals: list[dict] = []
    closet: dict | None = None  # the closet as it is now, when this turn changed it


# Tools that change the closet. When one ran, the reply carries the new closet so the page can redraw it.
MEMORY_TOOLS = {"add_to_closet", "remember", "forget_note"}


def reply(result, session_id: str, hooks: RecordToolCalls, closet_id: str) -> ChatResponse:
    approvals = approvals_for(result)
    if approvals:
        pending[session_id] = result.to_state()
    changed = any(t["name"] in MEMORY_TOOLS for t in hooks.tool_calls)
    return ChatResponse(response=result.final_output or "", session_id=session_id,
                        tool_calls=hooks.tool_calls, approvals=approvals,
                        closet=closet.load(closet_id) if changed else None)


def failed(e: Exception, session_id: str, hooks: RecordToolCalls) -> ChatResponse:
    # Auth, billing, max_turns, a model that is not running: show it in the chat, not as a 500.
    return ChatResponse(response=f"Model call failed: {type(e).__name__}: {str(e)[:300]}",
                        session_id=session_id, tool_calls=hooks.tool_calls)


@app.get("/")
def index():
    return FileResponse(Path(__file__).parent / "index.html")


@app.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    session_id = request.session_id or str(uuid.uuid4())
    if not request.message.strip():  # the model rejects an empty message, so answer it here
        return ChatResponse(response="Tell me what you're dressing for, or what you want to add to your closet.",
                            session_id=session_id, tool_calls=[])
    pending.pop(session_id, None)  # a new message means they moved on from any open question
    hooks = RecordToolCalls()
    try:
        result = await run(request.message, Visit(request.closet_id), SQLiteSession(session_id, SESSIONS_DB), hooks)
        return reply(result, session_id, hooks, request.closet_id)
    except Exception as e:
        return failed(e, session_id, hooks)


@app.post("/approve", response_model=ChatResponse)
async def approve(decision: Decision):
    state = pending.pop(decision.session_id, None)
    hooks = RecordToolCalls()
    if state is None:
        return ChatResponse(response="That question expired. Ask me again?", session_id=decision.session_id,
                            tool_calls=[])

    for item in state.get_interruptions():
        if decision.approve and _field(item.raw_item, "call_id") == decision.call_id:
            state.approve(item)
        else:
            item_name = json.loads(_field(item.raw_item, "arguments") or "{}").get("item", "it")
            state.reject(item, rejection_message=f"The user said no to buying {item_name}. "
                                                 "Make the outfit work without it and don't suggest it again.")
    try:
        result = await run(state, Visit(decision.closet_id), SQLiteSession(decision.session_id, SESSIONS_DB), hooks)
        return reply(result, decision.session_id, hooks, decision.closet_id)
    except Exception as e:
        return failed(e, decision.session_id, hooks)


@app.post("/clear")
async def clear(session_id: str | None = None):
    if session_id:
        pending.pop(session_id, None)
        await SQLiteSession(session_id, SESSIONS_DB).clear_session()
    return {"status": "ok"}


# --- Closet endpoints for the page ---


def _closet_id(closet_id: str) -> str:
    try:
        return str(uuid.UUID(closet_id))
    except ValueError:
        raise HTTPException(400, "Bad closet id.")


class Photo(BaseModel):
    image: str  # a data URL; the page shrinks photos to about 400px before sending


@app.get("/closet/{closet_id}")
def get_closet(closet_id: str):
    # no-store: the closet changes under the page, so the browser must never reuse an old copy
    return JSONResponse(closet.load(_closet_id(closet_id)), headers={"Cache-Control": "no-store"})


@app.post("/closet/{closet_id}/photo")
def add_photo(closet_id: str, photo: Photo):
    closet_id = _closet_id(closet_id)
    if not photo.image.startswith("data:image/") or len(photo.image) > 600_000:
        raise HTTPException(400, "Send a JPEG or PNG data URL under about 400 KB.")
    try:
        tag = closet.tag_photo(photo.image)
    except Exception as e:
        raise HTTPException(502, f"Couldn't read that photo: {type(e).__name__}")
    return closet.add_item(closet_id, tag.name, tag.role, tag.color, tag.formality, tag.season, photo.image)


@app.post("/closet/{closet_id}/sample")
def sample_closet(closet_id: str):
    return closet.load_sample(_closet_id(closet_id))


@app.delete("/closet/{closet_id}/items/{item_id}")
def delete_item(closet_id: str, item_id: str):
    return {"removed": closet.remove_item(_closet_id(closet_id), item_id)}


@app.delete("/closet/{closet_id}/notes")
def delete_note(closet_id: str, text: str):
    return {"removed": closet.remove_note(_closet_id(closet_id), text) is not None}


@app.delete("/closet/{closet_id}")
def forget_closet(closet_id: str):
    closet.forget(_closet_id(closet_id))
    return {"status": "ok"}


if __name__ == "__main__":
    # Cloud Run sets PORT and needs 0.0.0.0; locally we stay on 127.0.0.1:8000.
    port = os.getenv("PORT")
    uvicorn.run(app, host="0.0.0.0" if port else "127.0.0.1", port=int(port or 8000))
