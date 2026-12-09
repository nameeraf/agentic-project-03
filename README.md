# NOPE v2: the closet that remembers

### Sathya Raman (sr4213) and Nameera Faisal Akhtar (nf2613)

[NOPE v1](https://github.com/SathyaRaman/agentic-project-01) talked you out of buying an outfit for every event and dressed you from what you already own. The catch: you had to type out your whole wardrobe every time, and it forgot it the moment you closed the tab.

v2 remembers. Upload photos of your clothes once (or just mention what you own in chat) and NOPE keeps your closet, and what it's learned about you, between visits. Outfits now go through a stylist and a critic before you see them. The critic's whole job is to catch a "missing piece" that's really an excuse to shop. And NOPE can't send you shopping without asking. If something is truly missing, it asks first, and only ever points you secondhand.

Live: https://agentic-project-03-304914788691.europe-west1.run.app

Watch a demo here: https://youtu.be/QxgmiloH3Ug

## Try it

**1. Memory across sessions**
1. Click **Use a sample closet**. 14 pieces show up on the left, plus two notes: "Lives in New York." and "Doesn't wear heels."
2. Type `I just got a black leather jacket. Also I hate anything yellow.` (or click the **I got a new jacket** chip).
3. You should see the jacket appear in the closet and "hates yellow" appear under *What NOPE remembers*.
4. Reload the page (new conversation) and ask `What do you know about me?` (or click that chip). It should list the jacket and both old and new notes, without you repeating anything.
5. Change a note: click the **×** next to it, or tell NOPE `Actually I wear heels now.` The old "Doesn't wear heels." note is replaced.

**2. Stylist vs. critic**
1. With the sample closet loaded, click the **Rooftop party outfit** chip (it asks `I have a rooftop party in Williamsburg on Friday. What do I wear?`)
2. You should see a *Top Google results* card with three sources (if web search is switched off, a grey note says so), then an outfit card with pieces from the closet, a badge saying which round the critic approved it in, and how to wear it.
3. Open *Stylist vs. critic* on the card to see what the critic sent back in earlier rounds, if anything.
4. If the closet can't meet the event, the badge reads **Best I can do with your closet**, next to the role that's missing.

**3. Asking before shopping**
1. Click **Forget my closet**, then type: `I own a grey hoodie, light wash jeans, a band tee and white sneakers. I'm a wedding guest at a garden wedding in June.`
2. NOPE saves the four pieces and builds the best outfit it can. The badge usually reads **Best I can do with your closet** with the missing role (it varies: a dress, a layer, shoes), a line says what to look for in your closet, and any pieces it left out show as struck-through pills. NOPE asks you to check your closet first.
3. Reply `I checked, I really don't have anything.` A gold-bordered card titled "NOPE is asking first" appears, asking to point you to one piece secondhand.
4. Click **No, I'll make it work**: it should work around it and not bring it up again. Or click **OK, show me**: it checks whether the piece is a staple or a microtrend and gives Poshmark, Depop and eBay links.

Photo upload works too (**Add photos**): Gemini names each piece and tags its role, color, formality and season.

### More sample queries

Load the sample closet first, then try any of these. The first five are the chips under the chat box.

| Try this | What you should see |
|---|---|
| `I have a rooftop party in Williamsburg on Friday. What do I wear?` | An outfit card from your closet, with the critic's round badge |
| `I just got a black leather jacket. Also I hate anything yellow.` | The jacket saved, plus a new note |
| `What do you know about me?` | Your closet and notes, read back from memory |
| `I'm a wedding guest in June, outdoors. Help.` | A best-effort outfit with the missing piece named |
| `Should I buy jeggings?` | A staple vs. microtrend verdict with a pageviews chart |
| `I have a job interview on Monday.` | An outfit card |
| `Please remember: I'm allergic to wool. What should I wear for a cold-weather walk?` | A new note, and an outfit with no wool |
| `I just bought olive cargo pants, add them to my closet.` | The pants added to the closet list |
| `Is quiet luxury a trend or a staple? Should I buy it?` | A pageviews chart and a verdict, no shopping push |
| `Where can I buy a secondhand little black dress?` | NOPE talks you out of it and styles what you own instead. The secondhand card only appears when something is truly missing, as in Task 3 above |
| `What did I tell you about heels?` | It reads your notes back |

## Concepts

Four concepts, from four groups of the concept menu:

- **Memory across sessions** (Memory and Context)
- **Generator/Critic pattern** (Multi-Agent)
- **Human-in-the-loop approval** (Tools and Harnesses)
- **Model-as-a-judge with golden example and rubric** (Evaluation)

Where each one lives:

| Concept | Where |
|---|---|
| Memory across sessions | [`closet.py`](closet.py) stores the closet and notes; the `look_in_closet`, `add_to_closet`, `remember` and `forget_note` tools in [`app.py`](app.py) read and write it |
| Generator/Critic pattern | [`stylist.py`](stylist.py): `stylist` drafts, `check()` applies the hard rules, `critic` judges the rest, up to 3 rounds. It keeps the best draft (not the last), and stops early when a round repeats |
| Human-in-the-loop approval | `suggest_secondhand` in [`app.py`](app.py) (`needs_approval=True`), the `/approve` endpoint, and the approval card in [`index.html`](index.html) |
| Model-as-a-judge | [`evals/judge.py`](evals/judge.py) and [`evals/cases.jsonl`](evals/cases.jsonl) |

## Evals

```bash
uv run evals/judge.py
```

Runs the 8 cases in `evals/cases.jsonl` through the stylist and critic, then a judge model scores each outfit from 1 to 5 on five rubric lines: uses the closet, fits the event, no needless buying, respects the notes, and styling. One check is deterministic: did it name a gap exactly when the case expects one? Results go to `evals/results.json`.

Three different models, so nothing grades its own work: the agent and stylist use `gemini-3.5-flash-lite`, the critic uses `gemini-3.1-flash-lite`, and the judge uses the stronger `gemini-3.5-flash`. Set `CRITIC_MODEL` or `JUDGE_MODEL` to change them.

## Tests

`tests/stress.py` runs 26 checks against a locally running app: bad input, an empty closet, six parallel chats writing to one closet, closet isolation, eight parallel outfit requests, approval edge cases, a failing search, the shared search cache and photo upload. To avoid spending SerpAPI searches, it uses a local stand-in for SerpAPI.

```bash
uv run tests/serp_proxy.py   # the stand-in, on :8002
SERPAPI_URL=http://127.0.0.1:8002/search.json SERPAPI_KEY=test PORT=8001 uv run app.py   # in another terminal
uv run tests/stress.py       # in a third
```

## Run locally

Needs [uv](https://docs.astral.sh/uv/), the [gcloud CLI](https://cloud.google.com/sdk/docs/install), and a GCP project with billing and the Vertex AI API enabled.

```bash
git clone https://github.com/nameeraf/agentic-project-03.git
cd agentic-project-03
gcloud auth application-default login
gcloud config set project YOUR_PROJECT_ID
cp .env.example .env   # optional: add a SERPAPI_KEY for event research
uv run app.py
```

Then open http://localhost:8000. Closets are saved in `closets/`.

## Deploying

Cloud Run with continuous deploy from GitHub, same as v1. On top of that:

- Set `CLOSET_BUCKET` to a Cloud Storage bucket, and give the service account Storage Object User on it. Without it, closets live on the instance's disk and vanish when it restarts.
- Set max instances to 1. A paused purchase question is held in memory, so the "OK" has to reach the same instance.
- Request timeout 300 s. The service account needs the Vertex AI User role.
- Set `SERPAPI_KEY` as an environment variable on the service. Without it, web search is off. Searches are cached for 24 hours in memory, because the free tier is about 100 a month.

## Files

```
app.py              NOPE agent, its tools, the approval flow, and the server
stylist.py          stylist/critic loop
closet.py           closet and notes storage, and photo tagging
tools.py            event research, Wikipedia pageviews, secondhand links (from v1)
llm.py              model config
index.html          the page
data/sample_closet.json
evals/judge.py      LLM judge
evals/cases.jsonl   eval cases
evals/results.json  the last eval run
tests/stress.py     stress test for a running app
tests/serp_proxy.py a stand-in for SerpAPI, so tests spend no searches
```
