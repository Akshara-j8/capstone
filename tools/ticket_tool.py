"""
tools/ticket_tool.py
====================
Creates escalation support tickets and stores them in database/tickets.json.
Auto-links customer_id from the order when not explicitly provided.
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
_ORDERS_PATH  = DATABASE_DIR / "orders.json"


def _lookup_customer_id(order_id: str | None) -> str | None:
    """Try to resolve customer_id from orders.json given an order_id."""
    if not order_id:
        return None
    try:
        orders = json.loads(_ORDERS_PATH.read_text(encoding="utf-8"))
        return orders.get(order_id.upper(), {}).get("customer_id")
    except Exception:
        return None


class TicketResult(BaseModel):
    ticket_id: str
    customer_id: str | None
    order_id: str | None
    subject: str
    category: str
    priority: str
    status: str
    escalation_reason: str | None
    created_at: str
    message: str


def create_ticket(
    subject: str,
    category: str,
    priority: str = "normal",
    customer_id: str | None = None,
    order_id: str | None = None,
    escalation_reason: str | None = None,
    notes: str = "",
) -> TicketResult:
    """
    Create an escalation ticket and persist it to tickets.json.
    customer_id is resolved from the order automatically if not supplied.
    """
    ticket_id = f"TK-{uuid.uuid4().hex[:6].upper()}"
    now = datetime.now(timezone.utc).isoformat()

    # Auto-link customer from order if not provided
    resolved_customer_id = customer_id or _lookup_customer_id(order_id)

    ticket = {
        "ticket_id": ticket_id,
        "customer_id": resolved_customer_id,
        "order_id": order_id,
        "subject": subject,
        "category": category,
        "priority": priority,
        "status": "open",
        "escalation_reason": escalation_reason or "Human review required",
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
        "escalation_reason": escalation_reason,
    })

    return TicketResult(
        ticket_id=ticket_id,
        customer_id=resolved_customer_id,
        order_id=order_id,
        subject=subject,
        category=category,
        priority=priority,
        status="open",
        escalation_reason=escalation_reason,
        created_at=now,
        message=f"Ticket {ticket_id} created. An assistant will be assigned to your case shortly.",
    )


# ── Ticket management helpers ─────────────────────────────────────────────

def load_all_tickets() -> dict:
    """Load and return all tickets from tickets.json. Returns empty dict if missing."""
    try:
        return json.loads(_TICKETS_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def get_tickets_requiring_human_approval() -> list[dict]:
    """
    Return tickets that are open AND have an escalation_reason set —
    i.e. they need a human agent to approve or reject.
    """
    data = load_all_tickets()
    return [
        t for t in data.values()
        if t.get("status") == "open" and t.get("escalation_reason")
    ]


def update_ticket_status(
    ticket_id: str,
    status: str,
    resolution: str | None = None,
    resolved_by: str = "human_agent",
) -> dict:
    """
    Update the status of a ticket (e.g. 'open' → 'approved' | 'rejected' | 'resolved').
    Stamps resolved_at when status is not 'open'.
    Returns the updated ticket dict, or raises KeyError if ticket not found.
    """
    data = load_all_tickets()
    if ticket_id not in data:
        raise KeyError(f"Ticket {ticket_id} not found")

    now = datetime.now(timezone.utc).isoformat()
    ticket = data[ticket_id]
    ticket["status"] = status
    ticket["resolved_by"] = resolved_by

    if status != "open":
        ticket["resolved_at"] = now

    if resolution:
        ticket["resolution"] = resolution

    data[ticket_id] = ticket
    _TICKETS_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")

    log_event({
        "tool": "update_ticket_status",
        "ticket_id": ticket_id,
        "new_status": status,
        "resolved_by": resolved_by,
    })

    return ticket


def resolve_ticket(
    ticket_id: str,
    resolution: str,
    resolved_by: str = "human_agent",
) -> dict:
    """Convenience wrapper: mark a ticket as 'resolved' with a resolution note."""
    return update_ticket_status(
        ticket_id=ticket_id,
        status="resolved",
        resolution=resolution,
        resolved_by=resolved_by,
    )
