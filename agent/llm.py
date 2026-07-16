"""
agent/llm.py
============
Initialises the OpenRouter LLM client using the OpenAI-compatible API.
Loads credentials from config/settings.py (never hardcoded).
Includes retry logic and error handling for API failures.
"""

import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from openai import OpenAI, APIError, APIConnectionError, RateLimitError, APITimeoutError
from config.settings import OPENROUTER_API_KEY, OPENROUTER_BASE_URL, OPENROUTER_MODEL

_MAX_RETRIES = 3
_RETRY_DELAY = 2.0  # seconds


def get_llm_client() -> OpenAI:
    """Return an OpenAI-compatible client pointed at OpenRouter."""
    return OpenAI(
        api_key=OPENROUTER_API_KEY,
        base_url=OPENROUTER_BASE_URL,
    )


def llm_call(prompt: str, system: str = "", temperature: float = 0.2) -> str:
    """
    Make a single LLM call and return the text response.
    Retries up to _MAX_RETRIES times on transient errors.
    Returns a safe fallback string on total failure.
    """
    client = get_llm_client()
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    last_error = None
    for attempt in range(_MAX_RETRIES):
        try:
            response = client.chat.completions.create(
                model=OPENROUTER_MODEL,
                messages=messages,
                temperature=temperature,
                max_tokens=1024,
            )
            content = response.choices[0].message.content
            return content if content else ""

        except RateLimitError as e:
            last_error = e
            wait = _RETRY_DELAY * (attempt + 1) * 2  # exponential for rate limits
            time.sleep(wait)

        except (APIConnectionError, APITimeoutError) as e:
            last_error = e
            if attempt < _MAX_RETRIES - 1:
                time.sleep(_RETRY_DELAY * (attempt + 1))

        except APIError as e:
            # 5xx server errors are retryable; 4xx (except 429) are not
            if hasattr(e, "status_code") and e.status_code and e.status_code < 500:
                raise  # Don't retry client errors like 401 (bad key), 400 (bad request)
            last_error = e
            if attempt < _MAX_RETRIES - 1:
                time.sleep(_RETRY_DELAY * (attempt + 1))

        except Exception as e:
            # Unexpected errors — don't retry
            raise

    # All retries exhausted
    raise RuntimeError(
        f"LLM call failed after {_MAX_RETRIES} attempts. Last error: {last_error}"
    )


def llm_json_call(prompt: str, system: str = "") -> dict:
    """
    Make an LLM call expecting a JSON response.
    Parses and returns the dict; falls back to empty dict on parse failure.
    Never raises — always returns a dict (possibly empty).
    """
    try:
        raw = llm_call(prompt, system=system, temperature=0.1)
    except Exception:
        return {}

    if not raw:
        return {}

    # 1. Try to extract JSON from markdown code fences
    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.DOTALL)
    if match:
        raw = match.group(1)
    else:
        # 2. Try to find the first top-level JSON object
        # Handle nested braces properly
        start = raw.find("{")
        if start != -1:
            depth = 0
            end = start
            for i, ch in enumerate(raw[start:], start):
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        end = i + 1
                        break
            raw = raw[start:end]

    try:
        return json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return {}
