"""
tools/goodwill_tool.py
======================
Issues goodwill credits. Max auto-credit = $10 (GW-2).
Above that: escalates for supervisor approval.
"""

import sys
from pathlib import Path
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config.settings import GOODWILL_CREDIT_MAX_AUTO
from tools.audit_logger import log_event


class GoodwillResult(BaseModel):
    customer_id: str
    amount: float
    requires_approval: bool
    approved: bool
    status: str    # "applied" | "pending_approval"
    reason: str
    credit_ref: str | None = None


def issue_goodwill_credit(customer_id: str, amount: float, reason: str) -> GoodwillResult:
    """
    Issue a goodwill credit.
    Auto-applies up to $10. Above that requires approval (GW-2, GW-3).
    """
    if amount <= GOODWILL_CREDIT_MAX_AUTO:
        import uuid
        ref = f"GW-{uuid.uuid4().hex[:8].upper()}"
        result = GoodwillResult(
            customer_id=customer_id,
            amount=amount,
            requires_approval=False,
            approved=True,
            status="applied",
            reason=f"Goodwill credit of ${amount:.2f} applied automatically. Reason: {reason}",
            credit_ref=ref,
        )
    else:
        result = GoodwillResult(
            customer_id=customer_id,
            amount=amount,
            requires_approval=True,
            approved=False,
            status="pending_approval",
            reason=(
                f"Goodwill credit of ${amount:.2f} exceeds the ${GOODWILL_CREDIT_MAX_AUTO:.0f} "
                f"auto-limit (GW-2). Supervisor approval required per GW-3."
            ),
        )

    log_event({
        "tool": "goodwill_credit",
        "customer_id": customer_id,
        "amount": amount,
        "status": result.status,
        "requires_approval": result.requires_approval,
        "credit_ref": result.credit_ref,
    })
    return result
