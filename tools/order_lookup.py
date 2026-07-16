"""
tools/order_lookup.py
=====================
Looks up order details from database/orders.json.
Returns shipping status, ETA, carrier, and refund eligibility.
"""

import json
import sys
from pathlib import Path
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config.settings import DATABASE_DIR
from tools.audit_logger import log_event

_ORDERS_PATH = DATABASE_DIR / "orders.json"


class OrderResult(BaseModel):
    found: bool
    order_id: str
    customer: str | None = None
    status: str | None = None
    carrier: str | None = None
    tracking_number: str | None = None
    order_date: str | None = None
    promised_delivery: str | None = None
    eta: str | None = None
    items: list[str] = []
    total: float | None = None
    refund_eligible: bool = False
    refund_amount: float = 0.0
    goodwill_credit: float = 0.0
    issue_type: str | None = None
    error: str | None = None


def order_lookup(order_id: str) -> OrderResult:
    """Look up an order by ID. Returns full order details or a not-found result."""
    order_id = order_id.strip().upper()
    try:
        data: dict = json.loads(_ORDERS_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError) as e:
        result = OrderResult(found=False, order_id=order_id, error=str(e))
        log_event({"tool": "order_lookup", "order_id": order_id, "result": "db_error"})
        return result

    order = data.get(order_id)
    if not order:
        result = OrderResult(found=False, order_id=order_id, error="Order not found")
        log_event({"tool": "order_lookup", "order_id": order_id, "result": "not_found"})
        return result

    result = OrderResult(
        found=True,
        order_id=order_id,
        customer=order.get("customer"),
        status=order.get("status"),
        carrier=order.get("carrier"),
        tracking_number=order.get("tracking_number"),
        order_date=order.get("order_date"),
        promised_delivery=order.get("promised_delivery"),
        eta=order.get("eta"),
        items=order.get("items", []),
        total=order.get("total"),
        refund_eligible=order.get("refund_eligible", False),
        refund_amount=order.get("refund_amount", 0.0),
        goodwill_credit=order.get("goodwill_credit", 0.0),
        issue_type=order.get("issue_type"),
    )
    log_event({"tool": "order_lookup", "order_id": order_id, "result": "found", "status": result.status})
    return result
