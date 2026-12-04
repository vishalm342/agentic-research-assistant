"""Attach pre-authentication sessions to their owner's Firebase account.

Sessions created before authentication existed have no owner. They are given
to exactly one account: the one whose *verified Google* email matches
``ARBOR_LEGACY_OWNER_EMAIL``, and only sessions created before
``ARBOR_LEGACY_CLAIM_BEFORE``. The email is used only for this one-time match;
ownership is stored as the Firebase UID. The client never names sessions.
"""

from __future__ import annotations

import logging
from datetime import timezone

from app.auth.firebase import AuthUser
from app.core.config import settings
from app.persistence.repository import SessionRepository

logger = logging.getLogger(__name__)
_done = False  # the claim is settled for this process; skip the DB check


def eligible(user: AuthUser) -> bool:
    owner = (settings.legacy_owner_email or "").strip().lower()
    return bool(
        owner
        and settings.legacy_claim_before is not None
        and user.email_verified
        and user.sign_in_provider == "google.com"
        and (user.email or "").strip().lower() == owner
    )


async def claim_legacy_sessions(repository: SessionRepository, user: AuthUser) -> None:
    global _done
    if _done or not eligible(user):
        return
    before = settings.legacy_claim_before
    if before.tzinfo is None:  # type: ignore[union-attr]
        before = before.replace(tzinfo=timezone.utc)  # type: ignore[union-attr]
    result = await repository.claim_legacy(user.uid, before)  # type: ignore[arg-type]
    _done = True
    if result.status == "claimed":
        logger.warning(
            "Claimed %d legacy session(s) for the configured owner",
            len(result.session_ids),
        )
    elif result.status == "owned_by_another_account":
        logger.warning("Legacy sessions were already claimed by another account")


def reset() -> None:
    """Test hook."""
    global _done
    _done = False
