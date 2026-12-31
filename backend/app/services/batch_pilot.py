"""Guards for the opt-in Vertex Batch pilot.

There is deliberately no daytime or overnight gating in code. The evaluation
window is an operational practice handled by the people running the pilot, not
by application logic.

Batch eligibility is controlled by an explicit institute allowlist
(``VERTEX_BATCH_ALLOWED_INSTITUTE_IDS``). ``VERTEX_BATCH_TEST_INSTITUTE_ONLY``
still wins when true, so the pilot stays test-only unless an operator both adds
an institute to the allowlist and disables that switch.
"""

from datetime import datetime, timedelta, timezone
from typing import Optional

from backend.app.config import settings

PROD_CATCH25_INSTITUTE_ID = "inst_e1eeda3473c3"
TEST_INSTITUTE_ID = "inst_test_institute"


def is_protected_production_institute(institute_id: Optional[str]) -> bool:
    return institute_id == PROD_CATCH25_INSTITUTE_ID


def is_test_institute(institute_id: Optional[str]) -> bool:
    return institute_id == TEST_INSTITUTE_ID


def vertex_batch_allowed_for_institute(institute_id: Optional[str]) -> bool:
    """Return True if Vertex Batch is allowed for ``institute_id``.

    Server-level infrastructure guards (``VERTEX_BATCH_ENABLED``, credentials,
    and ``VERTEX_BATCH_TEST_INSTITUTE_ONLY``) always win. Otherwise an explicit
    DB override in ``institute_settings.vertex_batch_enabled`` takes precedence
    over ``.env``'s ``VERTEX_BATCH_ALLOWED_INSTITUTE_IDS`` allowlist.
    """
    if not institute_id:
        return False
    if not settings.is_vertex_batch_configured:
        return False
    if settings.VERTEX_BATCH_TEST_INSTITUTE_ONLY:
        return is_test_institute(institute_id)

    try:
        from backend.app.services.institute_settings_service import (
            get_vertex_batch_db_overrides,
        )

        enabled_ids, disabled_ids = get_vertex_batch_db_overrides()
        if institute_id in disabled_ids:
            return False
        if institute_id in enabled_ids:
            return True
    except Exception:
        pass

    return institute_id in settings.vertex_batch_allowed_institute_ids


def unknown_run_has_expired(updated_at: Optional[str], now: Optional[datetime] = None) -> bool:
    """Expire an unresolved submission outcome after the configured hold period."""
    if not updated_at:
        return True
    try:
        stamped = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return True
    if stamped.tzinfo is None:
        stamped = stamped.replace(tzinfo=timezone.utc)
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    grace = timedelta(hours=max(0, int(settings.VERTEX_BATCH_UNKNOWN_GRACE_HOURS)))
    return stamped <= current - grace
