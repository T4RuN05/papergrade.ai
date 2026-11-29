"""Guards for the opt-in Vertex Batch pilot.

There is deliberately no daytime or overnight gating in code. The evaluation
window is an operational practice handled by the people running the pilot, not
by application logic. The coded guards here only protect the production
CATCH 25 institute and keep the pilot scoped to the TEST INSTITUTE when
``VERTEX_BATCH_TEST_INSTITUTE_ONLY`` is enabled.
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
    """CATCH 25 is never eligible for Vertex Batch, even if the pilot flag is relaxed."""
    if is_protected_production_institute(institute_id):
        return False
    if not settings.is_vertex_batch_configured:
        return False
    if settings.VERTEX_BATCH_TEST_INSTITUTE_ONLY:
        return is_test_institute(institute_id)
    return True


def ai_studio_batch_allowed_for_institute(institute_id: Optional[str]) -> bool:
    """CATCH 25 is never eligible for the free AI Studio batch path."""
    if is_protected_production_institute(institute_id):
        return False
    if not settings.is_ai_studio_batch_configured:
        return False
    if settings.AI_STUDIO_BATCH_TEST_INSTITUTE_ONLY:
        return is_test_institute(institute_id)
    return True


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
