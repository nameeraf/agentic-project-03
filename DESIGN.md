# NOPE v2

## User story

We exist in a world where we are constantly bombarded with advertisements, tailored to us, subtly infiltrating every social and web platform we use encouraging us to constantly consume alongside the ever-changing trend cycle. As one of these consumers, with an abundant professional and social calendar that spans several locations, climates, and occasions, I want an application to combat the temptation to shop for every single event so that I best utilize the pieces I already have in my overflowing wardrobe, while only adding necessary timeless pieces to my closet. 

This is where NOPE comes in with the memory features embedded. With so many applications out there that encourage us to only buy more, we come in to assist users to combat giving into microtrends and overconsumption. With a one time lift to upload your closet, you can now have AI and internet inspired help to utilize the pieces in your closet to their fullest. 

## Design

NOPE is a user facing agentic application that acts as your own personal closet stylist. In the app you can:
- ask and discuss styling needs within a chatbot interface, with responses encouraging avoiding unnecessary shopping.
- view the application's memory, containing what exists in your closet and your fashion rules that you live by (ex. I never wear yellow).

The UI is running a simple html page with access to the backend supplied by Fast API. It contains a sidebar with visualizations of the application's memory and the traditional chatbot, including some sample queries the user can click on. The Fast API endpoint recieves a query which it sends to the OpenAI Agents SDK. From here the SDK takes the query, the model (gemini-3.5-flash-lite) to call upon the agent running 7 tools we created. 

4 of these tools work together to maintain your closet and your set rules. Closet and rules are stored in JSON objects either in the cloud storage of a deployed app or in the disk of a locally deployed app.
- look_in_closet: provides information to the agent about what has been cataloged from your closet and your fashion rules. 
- add_to_closet: takes the description of the item and creates a new piece saved in the closet memory referencing the item.
- remember: creates new notes based in inputted fashion rules the user lives by.
- forget_note: removes a saved fashion rule if the user indicates they changed their mind.
    
Seperate from the tools, there are two functions that process uploaded images of items: tag_photo and add_item that uses gemini to identify the fashion item in the image and add it to the closet. This doesn't require an agentic workflow and is an automatically triggered action.

The other tools:
- style_outfit: uses the application memory, searches for outfit inspo for the event using SerpAPI, creates an outfit that follows your rules. Also runs the critic that grades the outfits using a different model than the stylist (gemini-3.1-flash-lite).
- check_trend: uses the wikipedia microtrend checker (get_item_pageviews) from v1 to assess page view trends for a given item, if they are a sudden burst that will die out soon or a longterm investment piece.
- suggest_secondhand: If there truly is a piece that the stylist finds lacking in your closet, it uses the wikipedia pageviews to decide if it is a needed staple, and then returns secondhand links (poshmark, depop, and ebay) for the item. This needs special human controlled approval to make the user think twice before shopping.


## Evaluation

Through our critic feature described above, we currently run a self contained eval loop within the app itself to check if our agentic stylist creates relevant outfits for the user based on their closet and preferences. The goal: the agent follows the ethos of NOPE to help the user avoid unnesseccary shopping. This is run up to three times when an outfit is suggested. It stops early if the critic likes the outfit or if there is the same judgement in more than one round. If the outfit is never approved, the version suggested by the stylist that follows the most rules/style guidelines is returned. 

We also have a current eval suite that uses gemini-3.5-flash that has 8 examples of closets and events, with golden truth data (if the closet is really missing something). We would ideally expand this with more examples of real users, their closets, and events they would typically go to. We would also add more detailed golden truth data, such as what is missing from each closet and several suggested outfits for each event. The current eval suite uses an AI judge checks if NOPE found outfits that fit the event, are stylish, and did not suggest unnecesary shopping. We had successful results with this version of the application, with the gaps correctly identified in all 8 tests.

## Token cost

## Metrics
The most ideal metric to track is how many purchases NOPE successfully avoids - i.e. how many times it reaches the Outfit: critic approved status.

## Risks
One of the risks to the system is that the stylist and the critic are both Gemini models. Since the the stylist and critic are from the same model family, they are probably trained on similar data, and hence may make the same mistakes and reach similar conclusions. 

Another thing we were not sure of initially was about what the agent will do if its not able to find an outfit from your closet to fit the event. Although the whole point of the agent is to reduce consumption and encourage users to use what's already in their closet, this may end up compromising on quality of the outfit. There's a tradeoff between critic agent's toughness and how many items a user buys. 

