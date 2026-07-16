"""
tools/password_reset.py
=======================
Generates a password reset link after verifying customer identity.
Requires email verification per PS-2.
"""

import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.audit_logger import log_event


class PasswordResetResult(BaseModel):
    success: bool
    customer_email: str
    reset_link: str | None = None
    expires_at: str | None = None
    status: str    # "link_sent" | "verification_required" | "account_locked"
    message: str


def initiate_password_reset(customer_email: str, verified: bool = False) -> PasswordResetResult:
    """
    Generate a password reset link.
    Requires identity verification (PS-2). If not verified, returns instructions.
    """
    if not verified:
        result = PasswordResetResult(
            success=False,
            customer_email=customer_email,
            status="verification_required",
            message=(
                "To reset your password I need to verify your identity first (Policy PS-2). "
                "Please confirm: (1) your registered email, (2) last 4 digits of your payment "
                "method on file, and (3) your billing zip code."
            ),
        )
    else:
        token = uuid.uuid4().hex
        expires = datetime.now(timezone.utc) + timedelta(hours=24)
        reset_link = f"https://support.company.com/reset?token={token}"
        result = PasswordResetResult(
            success=True,
            customer_email=customer_email,
            reset_link=reset_link,
            expires_at=expires.isoformat(),
            status="link_sent",
            message=(
                f"A password reset link has been sent to {customer_email}. "
                f"The link expires in 24 hours. Check your spam folder if you don't see it."
            ),
        )

    log_event({
        "tool": "password_reset",
        "customer_email": customer_email,
        "verified": verified,
        "status": result.status,
    })
    return result
