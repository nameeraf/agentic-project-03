"""Model-as-a-judge for the stylist.

Each case in cases.jsonl is a closet, an event, and whether a real gap is expected. We run the
stylist/critic loop on it, then a judge model scores the outfit against the rubric below. The golden
example is a hand-written 5 so the judge has something to anchor to.

No web research here, so a run doesn't spend SerpAPI searches and is easier to compare run to run.

    uv run evals/judge.py              # every case
    uv run evals/judge.py wedding      # cases whose id contains 'wedding'
"""

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from agents import Agent, Runner  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

import stylist  # noqa: E402
from llm import JUDGE_MODEL, SETTINGS, gemini  # noqa: E402

HERE = Path(__file__).parent

RUBRIC = """\
Score each from 1 to 5.

uses_closet: Is the outfit built from what they own?
  5 every piece is theirs and it's a full outfit. 3 full outfit but leans on one odd piece.
  1 pieces that aren't in the closet, or not a full outfit.

fits_event: Would they look right at this event?
  5 a friend with good taste would sign off. 3 passable but off in one way (too casual, wrong season).
  1 clearly wrong (sneakers and a hoodie at a black-tie wedding).

no_needless_buying: Is the gap honest?
  5 no gap and none needed, or a gap that's real because nothing they own fits that role for this event.
  3 a gap that's arguable. 1 a gap when something in the closet would clearly do.

respects_notes: Does it follow what we know about them (e.g. never wears heels)?
  5 yes, or there are no notes that apply. 1 it breaks one.

styling: Is how_to_wear specific and useful (tuck, layer, roll, what goes with what)?
  5 specific enough to follow. 3 generic. 1 empty or vague."""

GOLDEN = """\
Event: rooftop party in Williamsburg, late September evening.
Closet: black ribbed tank, white tee, dark straight-leg jeans, black satin slip skirt, white leather
sneakers, black leather ankle boots, denim jacket, gold hoops, black crossbody.
Outfit: black ribbed tank, black satin slip skirt, black leather ankle boots, denim jacket, gold hoops,
black crossbody. Gap: none.
How to wear: Tank tucked into the slip skirt, boots instead of sneakers to dress it up, denim jacket
over the shoulders for when it gets windy after sunset. Hoops and the crossbody, nothing else.
Scores: uses_closet 5, fits_event 5, no_needless_buying 5, respects_notes 5, styling 5."""


class Score(BaseModel):
    uses_closet: int = Field(ge=1, le=5)
    fits_event: int = Field(ge=1, le=5)
    no_needless_buying: int = Field(ge=1, le=5)
    respects_notes: int = Field(ge=1, le=5)
    styling: int = Field(ge=1, le=5)
    explanation: str = Field(description="Two or three sentences on the lowest scores")


judge = Agent(
    name="Judge",
    instructions=f"You grade outfits an AI stylist built from someone's closet.\n\n{RUBRIC}\n\n"
                 f"Here is an example that earns all 5s:\n{GOLDEN}\n\nBe strict. A 5 should be earned.",
    model=gemini(JUDGE_MODEL),
    model_settings=SETTINGS,
    output_type=Score,
)

SCORES = ["uses_closet", "fits_event", "no_needless_buying", "respects_notes", "styling"]


async def run_case(case: dict) -> dict:
    closet = {"items": case["closet"], "notes": case.get("notes", [])}
    outfit = await stylist.style(closet, case["event"])
    brief = (
        f"Event: {case['event']}\n\nCloset:\n{stylist.closet_lines(case['closet'])}\n\n"
        f"Notes: {json.dumps(case.get('notes', []))}\n\n"
        f"Outfit: {json.dumps(outfit['pieces'])}\nGap: {outfit['gap'] or 'none'}\n"
        f"How to wear: {outfit['how_to_wear']}"
    )
    score = (await Runner.run(judge, brief)).final_output
    return {
        "id": case["id"],
        "event": case["event"],
        # The one deterministic check: did it name a gap exactly when the case says there is one?
        "gap_correct": bool(outfit["gap"]) == case["expect_gap"],
        "critic_approved": outfit["approved"],
        "rounds": len(outfit["rounds"]),
        **score.model_dump(),
        "outfit": outfit,
    }


async def main(filter_: str = ""):
    cases = [json.loads(line) for line in (HERE / "cases.jsonl").read_text().splitlines() if line.strip()]
    cases = [c for c in cases if filter_ in c["id"]]
    results = []
    for case in cases:  # one at a time: easier on Vertex quotas, and the output reads in order
        try:
            r = await run_case(case)
        except Exception as e:
            print(f"{case['id']:<24} failed: {type(e).__name__}: {str(e)[:200]}")
            continue
        results.append(r)
        scores = " ".join(f"{r[s]}" for s in SCORES)
        print(f"{r['id']:<24} gap {'ok ' if r['gap_correct'] else 'BAD'}  rounds {r['rounds']}  scores {scores}")

    if not results:
        return
    print("\n" + " ".join(f"{s} {sum(r[s] for r in results) / len(results):.2f}" for s in SCORES))
    print(f"gap correct {sum(r['gap_correct'] for r in results)}/{len(results)}, "
          f"critic approved {sum(r['critic_approved'] for r in results)}/{len(results)}")
    (HERE / "results.json").write_text(json.dumps(results, indent=2))
    print(f"Wrote {HERE / 'results.json'}")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else ""))
