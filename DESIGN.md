# NOPE v2

## User story

We are constantly bombarded with advertisements, tailored to us, subtly infiltrating every social and web platform we use encouraging us to constantly consume alongside the ever-changing trend cycle. As one of these consumers, with an abundant professional and social calendar that spans several locations, climates, and occasions, I want an application to combat the temptation to shop for every single event so that I best utilize the pieces I already have in my overflowing wardrobe, while only adding necessary timeless pieces to my closet. 

## Design

NOPE acts as your own personal closet stylist.

You can:
- ask and discuss styling needs within a chatbot interface, with responses encouraging avoiding unnecessary shopping.
- view the application's memory, containing what exists in your closet and your rules.

The UI is running html with access to the backend supplied by FastAPI. It has visualizations of the application's memory and a chat interface. The FastAPI endpoint receives a query which it sends to the OpenAI Agents SDK. The SDK takes the query, the model (gemini-3.5-flash-lite) to call the agent running 7 tools. 

4 of these tools work together to maintain your closet and rules, stored in JSON objects either in cloud storage of a hosted app or in the disk of a locally deployed app.
- look_in_closet: provides information to the agent so it can read about what's in your closet and your rules. 
- add_to_closet: takes the description of the item and writes a new piece in the closet memory.
- remember: writes new notes based on inputted rules the user lives by.
- forget_note: removes a saved rule if the user indicates they changed their mind.
    
tag_photo and add_item are methods that use Gemini to identify the fashion item in an image and add it to the closet (non-agentic/automatically triggered action).

The styling tools (used to write back to the user):
- style_outfit: searches for outfit inspo using SerpAPI, creates an outfit from your closet/rules. Runs the critic that grades the outfits using a different model than the stylist (gemini-3.1-flash-lite).
- check_trend: uses the Wikipedia microtrend checker (get_item_pageviews) from v1 to assess page view trends for a given item (ex. sudden burst in popularity or a long-term investment piece).
- suggest_secondhand: uses the Wikipedia pageviews to decide if missing items are a needed staple, and returns secondhand links for the item. This needs human approval, so the user thinks twice before shopping.

![Architecture](docs/architecture.png)

## Evaluation

Through the critic, we currently run a loop within the app to check if our stylist creates relevant outfits based on the user's closet and preferences. The goal: the agent follows the ethos of NOPE to help the user avoid shopping. This is run up to three times for an query. It stops early if the critic likes the outfit or if there is the same judgement in 1+ round. If the outfit's never approved, the look that follows the most rules is returned. 

We also have an eval suite that uses gemini-3.5-flash that has 8 examples of closets and events, with golden truth data (what the closet is missing). We would ideally expand this with examples of real users, their closets, events, and detailed golden truth data (such as what is missing from each closet and several chosen outfits for events). The suite checks if NOPE found outfits that fit the event, are stylish, and didn't suggest unnecessary shopping. We had successful results, with gaps correctly identified in all tests.

## Token cost

- Sample Query: "I'm a wedding guest in June, outdoors. Help." (44 characters) / (4 characters/token) = 11 tokens
- Sample closet JSON: 2495 characters = 623.75 tokens
- Prompt into agent: 1916 characters = 479 tokens
- 7 tool descriptions: 1267 characters = 316.75 tokens
- Estimating a message (response from agent for the above query as proxy) = 1875 characters = 468.75 tokens

output_cost_per_token = 2.5 / 1000000 
input_cost_per_token = 0.3 / 1000000

(https://cloud.google.com/model-garden/pricing)

total_input_cost = (479 + 623.75 + 11 + 316.75) * input_cost_per_token
total_output_cost = 468.75 * output_cost_per_token
Approximate token cost (1 LLM call) = total_input_cost + total_output_cost = $0.0016

Per Task Computation:

total_input_cost * number_LLM_calls + total_output_cost = cost_to_run_per_task

- critic approves in 2 rounds = $0.0042
(Agent actions = check closet + tool + style + critique + restyle + critique + respond = (7 LLM calls (overestimate)))
- critic approves in 1 round (5 LLM calls) = $0.0033
- add to closet/check a trend/check closet (2 LLM calls = tool + reply) = $0.0020
- check secondhand (tool + trend + generate links + reply = 4 calls) = $0.0029

## Metrics
The most ideal metric to track is how many purchases NOPE successfully avoids i.e. how many times it reaches the Outfit: critic approved status. Another metric is the number of successful outfits the user wears the chatbot suggested. Averages across a large user base (money saved and outfit success per user) would make it clear when scaling the usefulness of the tool.

## Risks
One risk is that the stylist and critic are both Gemini models. Since the stylist and critic are from the same model family, they are probably trained on similar data and hence may make the same mistakes and reach similar conclusions. However, NOPE has found the right closet gap using the same model family in the critic and stylist in 8/8 evaluation cases.

Another risk is if there truly is no possible outfit in your closet for the event. Although the whole point of the agent is to reduce consumption and encourage users to use what's already in their closet, this can compromise quality of the outfit. There's a tradeoff between critic's toughness and how many items a user buys. We anticipate most users won't need to buy (based on our large closets / experience with the tool) so it works. However, we do feel limitations with very small closets. 