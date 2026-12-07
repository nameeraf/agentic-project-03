import os

from agents import ModelSettings, set_tracing_disabled
from agents.extensions.models.litellm_model import LitellmModel
from dotenv import load_dotenv

load_dotenv()

# Traces upload to OpenAI by default, which needs an OpenAI key. We're on Gemini.
set_tracing_disabled(True)

MODEL = os.getenv("NOPE_MODEL", "vertex_ai/gemini-3.5-flash-lite")
# The judge should be at least as strong as what it grades, and not the same model, or it grades its own
# work generously. Set JUDGE_MODEL to try another one.
JUDGE_MODEL = os.getenv("JUDGE_MODEL", "vertex_ai/gemini-3.5-flash")


def gemini(model: str = MODEL) -> LitellmModel:
    # api_key is unused: Vertex AI authenticates with your gcloud credentials.
    return LitellmModel(model=model, api_key="unused")


SETTINGS = ModelSettings(extra_args={"vertex_location": "global"})
