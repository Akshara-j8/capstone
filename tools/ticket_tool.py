"""
tools/ticket_tool.py
====================
Creates escalation support tickets and stores them in database/tickets.json.
"""

import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config.settings import DATABASE_DIR
from tools.audit_logger import log_event

_TICKETS_PATH = DATABASE_DIR / "tickets.json"


class TicketResult(BaseModel):
    ticket_id: str
    customer_id: str | None
    order_id: str | None
    subject: str
    category: str
    priority: str
    status: str
    created_at: str
    message: str


def create_ticket(
    subject: str,
    category: str,
    priority: str = "normal",
    customer_id: str | None = None,
    order_id: str | None = None,
    notes: str = "",
) -> TicketResult:
    """Create an escalation ticket and persist it."""
    ticket_id = f"TK-{uuid.uuid4().hex[:6].upper()}"
    now = datetime.now(timezone.utc).isoformat()

    ticket = {
        "ticket_id": ticket_id,
        "customer_id": customer_id,
        "order_id": order_id,
        "subject": subject,
        "category": category,
        "priority": priority,
        "status": "open",
        "notes": notes,
        "created_at": now,
        "resolved_at": None,
        "resolution": None,
        "agent": "AI_AGENT",
    }

    # Load existing tickets and append
    try:
        data: dict = json.loads(_TICKETS_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        data = {}

    data[ticket_id] = ticket
    _TICKETS_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")

    log_event({
        "tool": "create_ticket",
        "ticket_id": ticket_id,
        "category": category,
        "priority": priority,
    })

    return TicketResult(
        ticket_id=ticket_id,
        customer_id=customer_id,
        order_id=order_id,
        subject=subject,
        category=category,
        priority=priority,
        status="open",
        created_at=now,
        message=f"Escalation ticket {ticket_id} created with {priority} priority. A human agent will follow up.",
    )
