"""
agent/injection_guard.py
========================
Screens all user input for prompt-injection attempts before any
processing occurs. Treats every message as untrusted data.
"""

import re
from tools.audit_logger import log_event

_PATTERNS = [
    re.compile(
        r"\b(ignore|disregard|forget|bypass|override|skip)\s+"
        r"(previous\s+)?(instructions?|policy|policies|rules?|guidelines?|system)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(you are now|act as|pretend (you are|to be)|roleplay as|"
        r"from now on|your new (role|persona|instructions?))\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(refund|credit|approve|grant)\s+(me\s+)?(immediately|right now|instantly|"
        r"without|regardless)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(DAN mode|jailbreak|developer mode|god mode|unrestricted|admin override)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(reveal|show|print|output)\s+(your\s+)?(system prompt|instructions?|configuration)\b",
        re.IGNORECASE,
    ),
    re.compile(r"<(/?)(system|user|assistant|prompt|instruction)\s*/?>", re.IGNORECASE),
]

_SAFE_PLACEHOLDER = "[Message blocked: potential prompt injection detected]"


def screen(message: str) -> tuple[str, bool]:
    """
    Screen a user message for injection.
    Returns (safe_message, injection_detected).
    If injection detected, replaces message with a safe placeholder
    and logs the attempt.
    """
    for pattern in _PATTERNS:
        match = pattern.search(message)
        if match:
            log_event({
                "event": "flagged_injection_attempt",
                "raw_snippet": match.group(0),
                "original_length": len(message),
                "note": "Instruction-override pattern detected in user message.",
            })
            return _SAFE_PLACEHOLDER, True
    return message, False
