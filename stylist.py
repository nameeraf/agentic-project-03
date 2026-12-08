"""Generator/critic. The stylist drafts an outfit from the closet and the critic tries to break it.

Code checks what code can check first (does every piece exist, is it a whole outfit), so the critic
model only has to argue about the things that need judgment: does it suit the event, and is a
"gap" real or just an excuse to shop.
"""

import json
import re

from agents import Agent, Runner
from pydantic import BaseModel, Field

from closet import describe
from llm import CRITIC_MODEL, SETTINGS, gemini
from tools import CLOSET_HINTS

MAX_ROUNDS = 3


class Outfit(BaseModel):
    item_ids: list[str] = Field(description="ids of the closet pieces to wear, copied exactly")
    how_to_wear: str = Field(description="How to put it together: tucks, layers, rolled sleeves, what to swap")
    left_out: list[str] = Field(default_factory=list, description="ids of closet pieces you chose not to wear because they don't suit "
                                            "this event (too casual, wrong season). Empty if none.")
    gap: str = Field(description="The one role nothing in the closet can fill for this event "
                                 "(top, bottom, dress, layer, shoes or accessory), or an empty string")
    reasoning: str = Field(description="Why these pieces work for this event, in a sentence or two")


class Verdict(BaseModel):
    approved: bool
    problems: list[str] = Field(description="What to fix, naming item ids. Empty if approved.")


stylist = Agent(
    name="Stylist",
    instructions="""\
You dress people from what they already own. You get their closet (one piece per line, with an id),
notes about them, the event, and sometimes what articles say people wear there.

- Use only pieces from the closet, by id. Never invent a piece.
- A full outfit is a dress and shoes, or a top, a bottom and shoes. Add a layer if the event or weather
  calls for one, and accessories when they have them.
- Respect the notes. If they say they never wear heels, don't put them in heels.
- Restyle before you give up on a piece: a slip skirt with a tee and sneakers is a day look, the same
  skirt with a tank and boots is a night look.
- Leave out a piece that looks wrong at this event only if something else in the closet can fill its
  role. A hoodie is not a wedding top, but if the hoodie is the only top they own, still use the best
  piece they have for each role, style it as well as you can, and name the role that falls short as
  the gap. Never return an outfit with no pieces.
- If a role is left empty, name it as the gap: the one role nothing they own can fill for this event.
  Name 'dress' if a dress would replace both the top and the bottom. A gap is a last resort.
- List in left_out every closet piece you passed over because it doesn't suit this event, so the user
  knows why it isn't in the outfit.
- If you get feedback from the critic, fix every problem it names.""",
    model=gemini(),
    model_settings=SETTINGS,
    output_type=Outfit,
)

critic = Agent(
    name="Critic",
    instructions="""\
You're the anti-shopping critic. A stylist built an outfit from someone's closet. Your job is to catch
two things: an outfit that doesn't suit the event, and a "gap" that's really an excuse to shop.

Reject if:
- The stylist named a gap, but something in the closet could fill that role for this event. Say which id.
- A piece is wrong for the event (hiking boots at a black-tie wedding, a parka on a rooftop in July).
- It ignores something in the notes.
- how_to_wear is vague ("style it how you like").

If nothing in the closet suits the event, a best-effort outfit with an honest gap is correct. Don't
reject it for formality the closet can't meet; the gap already says so. Do reject the same pieces if
the stylist claims no gap.

Don't reject over taste. If it's a reasonable outfit a friend with good taste would sign off on, approve
it. Keep each problem to one sentence.""",
    model=gemini(CRITIC_MODEL),
    model_settings=SETTINGS,
    output_type=Verdict,
)


def closet_lines(items: list[dict]) -> str:
    return "\n".join(
        f"{i['id']} | {i['name']} | {i['role']} | {i.get('color', '')} | {i.get('formality', '')} | {i.get('season', '')}"
        for i in items
    ) or "(empty)"


def check(outfit: Outfit, items: list[dict]) -> list[str]:
    """The rules that don't need a model."""
    by_id = {i["id"]: i for i in items}
    problems = [f"{x} isn't in the closet. Use ids from the list." for x in outfit.item_ids if x not in by_id]
    if not any(x in by_id for x in outfit.item_ids):
        problems.append("The outfit has no pieces. Build the best outfit you can from the closet and "
                        "name only the one missing role as the gap.")
    if not outfit.how_to_wear.strip():
        problems.append("how_to_wear is empty. Say how to put the pieces together.")

    roles = {by_id[x]["role"] for x in outfit.item_ids if x in by_id}
    gap = outfit.gap.strip().lower()
    needed = ["dress", "shoes"] if "dress" in roles or gap == "dress" else ["top", "bottom", "shoes"]
    missing = [r for r in needed if r not in roles]

    if missing and gap not in missing:
        problems.append(f"The outfit has no {' or '.join(missing)}. Add one from the closet, "
                        f"or name it as the gap if nothing fits.")
    if gap and not missing and gap != "layer":
        problems.append(f"The outfit already covers '{gap}', so it isn't a gap. Leave gap empty, "
                        f"or take out the piece that doesn't suit the event.")
    return problems


def _research(research: str) -> dict:
    try:
        data = json.loads(research)
        return data if isinstance(data, dict) else {}
    except (TypeError, ValueError):
        return {}


def _search_status(research: str) -> str:
    """ok, unavailable (the search failed or found nothing), or skipped (nobody searched)."""
    data = _research(research)
    return "ok" if data.get("snippets") else "unavailable" if data.get("error") else "skipped"


def _sources(research: str) -> list[dict]:
    return _research(research).get("snippets", [])[:3]


def _coverage(outfit: Outfit, by_id: dict) -> int:
    """How many of the required roles this outfit fills: top, bottom and shoes, or dress and shoes."""
    roles = {by_id[x]["role"] for x in outfit.item_ids if x in by_id}
    needed = ["dress", "shoes"] if "dress" in roles else ["top", "bottom", "shoes"]
    return sum(r in roles for r in needed)


def _flagged(problems: list[str], by_id: dict) -> set[str]:
    """The closet pieces a list of objections names, by id."""
    text = " ".join(problems)
    return {i for i in by_id if re.search(rf"\b{re.escape(i)}\b", text)}


async def style(closet: dict, event: str, research: str = "") -> dict:
    """Draft, check, critique, redraft. Returns the best draft and what happened in each round.

    The best draft is not necessarily the last: a later round can come out worse (a lone hoodie) than an
    earlier one. It stops early when the stylist repeats itself or the critic repeats the same objection.
    """
    items = closet["items"]
    by_id = {i["id"]: i for i in items}
    brief = (
        f"Event: {event}\n\n"
        f"Closet (id | name | role | color | formality | season):\n{closet_lines(items)}\n\n"
        f"Notes about them: {json.dumps(closet.get('notes', []))}\n\n"
        f"What articles say people wear there: {research or 'not checked'}"
    )

    rounds, drafts, feedback, stopped_early = [], [], "", False
    for _ in range(MAX_ROUNDS):
        draft = (await Runner.run(stylist, brief + feedback)).final_output
        problems = check(draft, items)
        critic_ran = False
        if not problems:
            # Only spend a critic call on drafts that pass the rules.
            earlier = "".join(f"\nRound {n} you said: {'; '.join(r['problems'])}" for n, r in enumerate(rounds, 1) if r["critic_ran"] and r["problems"])
            history = f"\n\nYou already critiqued earlier drafts. Stay consistent with it and don't reverse yourself:{earlier}" if earlier else ""
            verdict = (await Runner.run(critic, f"{brief}\n\nThe stylist's outfit:\n{draft.model_dump_json()}{history}")).final_output
            critic_ran = True
            problems = [] if verdict.approved else (verdict.problems or ["Rejected without a reason."])

        rounds.append({"item_ids": draft.item_ids, "gap": draft.gap, "problems": problems, "critic_ran": critic_ran})
        drafts.append((draft, problems))
        if not problems:
            break

        # Stop spending model calls on a loop that has stopped moving.
        if len(rounds) >= 2:
            prev = rounds[-2]
            repeated_outfit = set(draft.item_ids) == set(prev["item_ids"]) and draft.gap == prev["gap"]
            flagged = _flagged(problems, by_id)
            repeated_objection = critic_ran and prev["critic_ran"] and flagged and flagged == _flagged(prev["problems"], by_id)
            if repeated_outfit or repeated_objection:
                stopped_early = True
                break
        feedback = "\n\nThe critic sent your last outfit back:\n" + "\n".join(f"- {p}" for p in problems)

    # Best draft: an approved one, else the one filling the most required roles, else the one with most pieces.
    # Ties go to the later draft, which has had more feedback.
    best, best_problems = max(
        enumerate(drafts),
        key=lambda t: (not t[1][1], _coverage(t[1][0], by_id), len([x for x in t[1][0].item_ids if x in by_id]), t[0]),
    )[1]

    wearing = {x for x in best.item_ids if x in by_id}
    approved = not best_problems
    # Not approved, but the stylist built what it could and named what's missing: the closet is the limit.
    outcome = "approved" if approved else "best_effort" if best.gap.strip() and wearing else "unresolved"
    return {
        "event": event,
        "search": _search_status(research),
        "sources": _sources(research),
        "left_out": [describe(by_id[x]) for x in dict.fromkeys(best.left_out) if x in by_id and x not in wearing],
        "closet_hint": CLOSET_HINTS.get(best.gap.strip().lower(), ""),
        "approved": approved,
        "outcome": outcome,
        "stopped_early": stopped_early,
        "item_ids": [x for x in best.item_ids if x in by_id],
        "pieces": [describe(by_id[x]) for x in best.item_ids if x in by_id],
        "how_to_wear": best.how_to_wear,
        "gap": best.gap,
        "reasoning": best.reasoning,
        "rounds": rounds,
    }
