"""
agent/memory.py
===============
In-memory conversation store for multi-turn sessions.

Stores per session_id:
  - history:    list of {"role": "user"|"agent", "content": str}
  - context:    dict with extracted facts (order_id, intent, etc.) that carry
                forward across turns so bare follow-ups like "a4821" or
                "defective" resolve correctly without re-asking.

All operations are thread-safe (uses a lock) so Streamlit reruns don't race.
"""

from __future__ import annotations

import threading
from typing import Any

_lock = threading.Lock()

# { session_id: {"history": [...], "context": {...}} }
_store: dict[str, dict] = {}

_MAX_HISTORY_TURNS = 10   # keep last N user+agent turn pairs (~20 messages)


def get_history(session_id: str) -> list[dict]:
    """Return the conversation history for a session (list of role/content dicts)."""
    with _lock:
        return list(_store.get(session_id, {}).get("history", []))


def get_context(session_id: str) -> dict[str, Any]:
    """Return the extracted context dict (order_id, intent, etc.) for a session."""
    with _lock:
        return dict(_store.get(session_id, {}).get("context", {}))


def add_turn(session_id: str, user_message: str, agent_response: str) -> None:
    """Append a user+agent turn to the session history."""
    with _lock:
        session = _store.setdefault(session_id, {"history": [], "context": {}})
        session["history"].append({"role": "user",  "content": user_message})
        session["history"].append({"role": "agent", "content": agent_response})
        # Trim to last N pairs (2 messages per pair)
        max_msgs = _MAX_HISTORY_TURNS * 2
        if len(session["history"]) > max_msgs:
            session["history"] = session["history"][-max_msgs:]


def update_context(session_id: str, **kwargs: Any) -> None:
    """
    Merge new facts into the session context.
    Only non-None values are written so a missing field doesn't clobber an
    existing one (e.g. order_id stays set across turns even if the new turn
    didn't mention it).
    """
    with _lock:
        session = _store.setdefault(session_id, {"history": [], "context": {}})
        for k, v in kwargs.items():
            if v is not None:
                session["context"][k] = v


def clear_session(session_id: str) -> None:
    """Remove all data for a session (e.g. on chat clear)."""
    with _lock:
        _store.pop(session_id, None)


def format_history_for_prompt(history: list[dict], max_turns: int = 6) -> str:
    """
    Convert the last max_turns of history into a readable string for LLM prompts.
    Returns empty string if history is empty.
    """
    if not history:
        return ""
    # Take last max_turns * 2 messages
    recent = history[-(max_turns * 2):]
    lines = []
    for msg in recent:
        role = "Customer" if msg["role"] == "user" else "Agent"
        # Truncate long agent responses to keep the prompt concise
        content = msg["content"]
        if msg["role"] == "agent" and len(content) > 300:
            content = content[:300] + "…"
        lines.append(f"{role}: {content}")
    return "\n".join(lines)
