"""
agent/llm.py
============
Initialises the OpenRouter LLM client using the OpenAI-compatible API.
Loads credentials from config/settings.py (never hardcoded).
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from openai import OpenAI
from config.settings import OPENROUTER_API_KEY, OPENROUTER_BASE_URL, OPENROUTER_MODEL


def get_llm_client() -> OpenAI:
    """Return an OpenAI-compatible client pointed at OpenRouter."""
    return OpenAI(
        api_key=OPENROUTER_API_KEY,
        base_url=OPENROUTER_BASE_URL,
    )


def llm_call(prompt: str, system: str = "", temperature: float = 0.2) -> str:
    """
    Make a single LLM call and return the text response.
    Uses the model configured in settings (OPENROUTER_MODEL).
    """
    client = get_llm_client()
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    response = client.chat.completions.create(
        model=OPENROUTER_MODEL,
        messages=messages,
        temperature=temperature,
        max_tokens=1024,
    )
    return response.choices[0].message.content or ""


def llm_json_call(prompt: str, system: str = "") -> dict:
    """
    Make an LLM call expecting a JSON response.
    Parses and returns the dict; falls back to empty dict on parse failure.
    """
    import json, re
    raw = llm_call(prompt, system=system, temperature=0.1)
    # Extract JSON from markdown code fences if present
    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.DOTALL)
    if match:
        raw = match.group(1)
    else:
        # Try to find bare JSON object
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if match:
            raw = match.group(0)
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return {}
