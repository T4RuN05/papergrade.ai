"""Portal State Epoch Manager for sub-millisecond ETag / 304 caching.

Maintains RAM-based version vectors for institute branches, submission windows,
and student user states. Allows student polling requests to be validated in <0.2ms
with zero database queries when state has not modified.

OPERATIONAL INVARIANT:
The production service is pinned to single-worker mode (`uvicorn --workers 1`)
to ensure memory-speed synchronization of state epochs. To safeguard against
multi-worker horizontal configurations or unexpected restarts, ETags incorporate
a 60-second coarse time-bucket, ensuring that any desynchronized worker forces
a complete state refresh within at most 60 seconds.
"""

import time
import uuid
import threading
from collections import OrderedDict
from typing import Callable, List, Optional


_window_cache_invalidators: List[Callable[[], None]] = []


def register_window_cache_invalidator(fn: Callable[[], None]) -> None:
    if fn not in _window_cache_invalidators:
        _window_cache_invalidators.append(fn)


def _invalidate_window_caches() -> None:
    for fn in list(_window_cache_invalidators):
        try:
            fn()
        except Exception:
            pass


class PortalStateEpochManager:
    _lock = threading.Lock()
    _branch_epochs: OrderedDict[str, int] = OrderedDict()
    _user_epochs: OrderedDict[str, int] = OrderedDict()
    _global_epoch: int = 1
    _boot_nonce: str = uuid.uuid4().hex[:8]
    _MAX_BRANCH_CACHE_SIZE: int = 500
    _MAX_USER_CACHE_SIZE: int = 10000
    # 0 disables the coarse bucket (safe for uvicorn --workers 1, the documented
    # production mode). Multi-worker deployments must set
    # PORTAL_ETAG_SYNC_BUCKET_SECONDS=60 so desynchronised workers converge.
    _sync_bucket_seconds: int = 0

    @classmethod
    def configure_sync_bucket(cls, seconds: int) -> None:
        cls._sync_bucket_seconds = max(0, int(seconds or 0))

    @classmethod
    def get_etag(
        cls,
        branch_id: Optional[str] = None,
        user_id: Optional[str] = None,
        scope_suffix: Optional[str] = None,
    ) -> str:
        """Return a weak ETag for the composite state.

        When `_sync_bucket_seconds` is 0 (default) the validator changes only
        when an epoch is bumped, so an idle portal keeps returning 304 instead
        of re-downloading the whole state every minute.
        """
        bucket = (
            int(time.time() // cls._sync_bucket_seconds)
            if cls._sync_bucket_seconds > 0
            else 0
        )
        with cls._lock:
            g = cls._global_epoch
            b_key = branch_id or "all"
            if b_key in cls._branch_epochs:
                cls._branch_epochs.move_to_end(b_key)
                b = cls._branch_epochs[b_key]
            else:
                b = 1
            if user_id and user_id in cls._user_epochs:
                cls._user_epochs.move_to_end(user_id)
                u = cls._user_epochs[user_id]
            else:
                u = 1
            suffix = f"-{scope_suffix}" if scope_suffix else ""
            return f'W/"{cls._boot_nonce}-{g}-{b}-{u}-{bucket}{suffix}"'

    @classmethod
    def bump_branch(cls, branch_id: Optional[str] = None) -> None:
        """Bumps ONLY the affected branch epoch (never cross-tenant global epoch) and clears window caches."""
        with cls._lock:
            b_key = branch_id or "all"
            if b_key in cls._branch_epochs:
                cls._branch_epochs.move_to_end(b_key)
                cls._branch_epochs[b_key] += 1
            else:
                if len(cls._branch_epochs) >= cls._MAX_BRANCH_CACHE_SIZE:
                    cls._branch_epochs.popitem(last=False)
                cls._branch_epochs[b_key] = 2
        _invalidate_window_caches()

    @classmethod
    def bump_user(cls, user_id: Optional[str] = None) -> None:
        """Bumps epoch when a specific student submits, cancels, or requests revaluation."""
        if not user_id:
            return
        with cls._lock:
            if user_id in cls._user_epochs:
                cls._user_epochs.move_to_end(user_id)
                cls._user_epochs[user_id] += 1
            else:
                if len(cls._user_epochs) >= cls._MAX_USER_CACHE_SIZE:
                    cls._user_epochs.popitem(last=False)
                cls._user_epochs[user_id] = 2

    @classmethod
    def bump_all(cls) -> None:
        """Bumps global epoch invalidating all cached student portal responses and window caches."""
        with cls._lock:
            cls._global_epoch += 1
        _invalidate_window_caches()


from backend.app.config import settings  # noqa: E402

PortalStateEpochManager.configure_sync_bucket(settings.PORTAL_ETAG_SYNC_BUCKET_SECONDS)


