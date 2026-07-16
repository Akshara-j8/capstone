"""
tools/audit_logger.py
=====================
Appends structured audit events to database/audit_logs.jsonl.
Every agent action — intent, tool calls, decisions, approvals — is logged.
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config.settings import AUDIT_LOG_PATH


def log_event(event: dict[str, Any]) -> None:
    """Append a single audit event (dict) as a JSON line."""
    AUDIT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        **event,
    }
    with AUDIT_LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


def log_agent_turn(
    session_id: str,
    user_message: str,
    intent: str,
    confidence: int,
    retrieved_docs: list[str],
    tool_calls: list[dict],
    decision: str,
    response: str,
    human_approval_required: bool,
    human_approval_status: str | None,
    injection_detected: bool = False,
) -> None:
    """High-level logger for a complete agent turn."""
    log_event(
        {
            "event": "agent_turn",
            "session_id": session_id,
            "user_message": user_message,
            "intent": intent,
            "confidence": confidence,
            "retrieved_docs": retrieved_docs,
            "tool_calls": tool_calls,
            "decision": decision,
            "response_preview": response[:200],
            "human_approval_required": human_approval_required,
            "human_approval_status": human_approval_status,
            "injection_detected": injection_detected,
        }
    )


def load_audit_log(n: int = 50) -> list[dict]:
    """Return the last *n* audit log entries as a list of dicts."""
    if not AUDIT_LOG_PATH.exists():
        return []
    lines = AUDIT_LOG_PATH.read_text(encoding="utf-8").strip().splitlines()
    entries = []
    for line in lines[-n:]:
        line = line.strip()
        if line:
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return list(reversed(entries))  # newest first
