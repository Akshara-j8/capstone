"""
tools/refund_tool.py
====================
Checks refund eligibility and processes refunds.
GOVERNANCE: Refunds above $100 always require human approval.
"""

import sys
from pathlib import Path
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config.settings import REFUND_HUMAN_APPROVAL_THRESHOLD
from tools.audit_logger import log_event
from tools.order_lookup import order_lookup


class RefundResult(BaseModel):
    order_id: str
    eligible: bool
    amount: float
    requires_human_approval: bool
    approved: bool  # False until human approves if required
    status: str     # "processed" | "pending_approval" | "ineligible" | "not_found"
    reason: str


def check_and_process_refund(order_id: str, requested_amount: float | None = None) -> RefundResult:
    """
    Check eligibility and process a refund.
    NEVER auto-processes above REFUND_HUMAN_APPROVAL_THRESHOLD.
    """
    order = order_lookup(order_id)

    if not order.found:
        result = RefundResult(
            order_id=order_id, eligible=False, amount=0.0,
            requires_human_approval=False, approved=False,
            status="not_found", reason="Order not found in system."
        )
    elif not order.refund_eligible:
        result = RefundResult(
            order_id=order_id, eligible=False, amount=0.0,
            requires_human_approval=False, approved=False,
            status="ineligible",
            reason="This order is not eligible for a refund per current policy (RF-1)."
        )
    else:
        amount = requested_amount if requested_amount is not None else order.refund_amount
        amount = min(amount, order.refund_amount)  # cap at order value
        needs_approval = amount > REFUND_HUMAN_APPROVAL_THRESHOLD

        if needs_approval:
            result = RefundResult(
                order_id=order_id, eligible=True, amount=amount,
                requires_human_approval=True, approved=False,
                status="pending_approval",
                reason=f"Refund of ${amount:.2f} exceeds ${REFUND_HUMAN_APPROVAL_THRESHOLD:.0f} threshold (RF-3). Human approval required."
            )
        else:
            result = RefundResult(
                order_id=order_id, eligible=True, amount=amount,
                requires_human_approval=False, approved=True,
                status="processed",
                reason=f"Refund of ${amount:.2f} processed automatically per policy (RF-3)."
            )

    log_event({
        "tool": "refund_tool",
        "order_id": order_id,
        "amount": result.amount,
        "status": result.status,
        "requires_human_approval": result.requires_human_approval,
    })
    return result
