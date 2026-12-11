"""Send a prompt to the LLM and get the reply back as a Python dict.

Run from the project root to check it:  python -m src.llm
"""
import json
import os

from dotenv import load_dotenv
from openai import OpenAI

MODEL = "gpt-4o-mini"  # the one place to change the model
TEMPERATURE = 0  # 0 = same answer for the same prompt, best for labels
SYSTEM_MESSAGE = "You are a helpful IT support assistant. Reply with one JSON object only."

load_dotenv()


def get_api_key() -> str:
    """Takes nothing; reads OPENAI_API_KEY from .env or the environment.
    Returns the key, or raises a clear error if it is missing."""
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("OPENAI_API_KEY is missing. Copy .env.example to .env and put your key in it.")
    return key


def call_model(prompt: str) -> str:
    """Takes a prompt; sends it to the model in JSON mode.
    Returns the raw text of the model's reply."""
    client = OpenAI(api_key=get_api_key())
    response = client.chat.completions.create(
        model=MODEL,
        temperature=TEMPERATURE,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": SYSTEM_MESSAGE},
            {"role": "user", "content": prompt},
        ],
    )
    return response.choices[0].message.content or ""


def parse_json(reply: str) -> dict | None:
    """Takes the model's raw reply text.
    Returns it as a dict, or None if it is not a valid JSON object."""
    try:
        parsed = json.loads(reply)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def ask_json(prompt: str) -> dict:
    """Takes a prompt; asks the model and parses the reply as JSON, retrying once if it is broken.
    Returns the reply as a dict, or raises ValueError with the raw reply if both tries fail."""
    reply = call_model(prompt)
    parsed = parse_json(reply)
    if parsed is None:
        reply = call_model(prompt)
        parsed = parse_json(reply)
    if parsed is None:
        raise ValueError(f"The model did not return a JSON object after 2 tries. Last reply: {reply!r}")
    return parsed


if __name__ == "__main__":
    print(ask_json('Reply with {"ok": true}'))
