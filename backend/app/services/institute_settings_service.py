"""Multi-tenant Institute Settings resolver, validator, cache, and mutator.

Stores sparse JSON overrides per institute inside ``institute_settings`` so every
existing institute keeps exact current platform defaults until customized, and
new Phase 2/3 settings require zero schema migrations.

Two-tier RBAC:
  - ROOT_ONLY_SETTING_KEYS (9 keys): COGS / plan-gated controls editable ONLY by ROOT_ADMIN.
  - OPERATIONAL_SETTING_KEYS (10 keys): Classroom/academic policy editable by ROOT_ADMIN
    and INSTITUTE_DIRECTOR (scoped to their own institute).
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, FrozenSet, Iterable, List, Literal, Optional, Set, Tuple

from fastapi import HTTPException, status
from pydantic import BaseModel, Field, ValidationError, model_validator
from sqlalchemy import delete, select
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.db.base import get_iso_now
from backend.app.db.models import (
    AuditLog,
    Batch,
    Branch,
    Exam,
    ExamAnalyticsSnapshot,
    Institute,
    InstituteSettings,
    Student,
    User,
)
from backend.app.db.session import get_session
from backend.app.services.auth import BoundedTTLCache
from backend.app.services.portal_cache import PortalStateEpochManager

logger = logging.getLogger(__name__)


class InstituteSettingsConfig(BaseModel):
    """Typed schema for all 19 Phase 1 institute-level configuration settings."""

    # --- Platform / Plan-Gated (ROOT_ADMIN only) ---
    vertex_batch_enabled: Optional[bool] = None  # None = fallback to .env allowlist
    default_evaluation_mode: Literal["REALTIME", "VERTEX_BATCH"] = "REALTIME"
    default_vertex_batch_model: Literal["gemini-3.8-flash", "gemini-3-flash-preview"] = (
        "gemini-3.8-flash"
    )
    submission_retention_days: int = Field(
        default_factory=lambda: settings.SUBMISSION_RETENTION_DAYS, ge=7, le=730
    )
    byos_google_drive_enabled: bool = True
    mark_ai_enabled: bool = True
    kb_enabled: bool = True
    kb_max_documents: int = Field(25, ge=1, le=200)
    kb_max_file_size_mb: int = Field(15, ge=1, le=50)
    parent_portal_enabled: bool = True
    transactional_emails_enabled: bool = True

    # --- Operational Policy (ROOT_ADMIN + INSTITUTE_DIRECTOR) ---
    mark_ai_default_detail_level: Literal["SCORES_ONLY", "CRITERIA", "FULL_RUBRIC"] = "CRITERIA"
    mark_ai_lock_during_exam_window: bool = True
    default_window_duration_minutes: int = Field(
        default_factory=lambda: settings.WINDOW_DURATION_MINUTES, ge=5, le=240
    )
    student_replacement_grace_minutes: int = Field(
        default_factory=lambda: settings.STUDENT_REPLACEMENT_GRACE_MINUTES, ge=0, le=60
    )
    revaluation_enabled: bool = True
    revaluation_window_days: int = Field(
        default_factory=lambda: settings.REVALUATION_WINDOW_DAYS, ge=1, le=60
    )
    pass_percentage: float = Field(40.0, ge=10.0, le=90.0)
    distinction_percentage: float = Field(75.0, ge=50.0, le=100.0)
    student_can_edit_parent_phone: bool = True
    qr_onboarding_enabled: bool = True

    @model_validator(mode="after")
    def _check_thresholds(self) -> "InstituteSettingsConfig":
        if self.distinction_percentage <= self.pass_percentage:
            raise ValueError(
                "distinction_percentage must be strictly greater than pass_percentage."
            )
        return self


ROOT_ONLY_SETTING_KEYS: FrozenSet[str] = frozenset(
    {
        "vertex_batch_enabled",
        "default_evaluation_mode",
        "default_vertex_batch_model",
        "submission_retention_days",
        "byos_google_drive_enabled",
        "mark_ai_enabled",
        "kb_enabled",
        "kb_max_documents",
        "kb_max_file_size_mb",
        "parent_portal_enabled",
        "transactional_emails_enabled",
    }
)

OPERATIONAL_SETTING_KEYS: FrozenSet[str] = frozenset(
    {
        "mark_ai_default_detail_level",
        "mark_ai_lock_during_exam_window",
        "default_window_duration_minutes",
        "student_replacement_grace_minutes",
        "revaluation_enabled",
        "revaluation_window_days",
        "pass_percentage",
        "distinction_percentage",
        "student_can_edit_parent_phone",
        "qr_onboarding_enabled",
    }
)

ALL_SETTING_KEYS: FrozenSet[str] = ROOT_ONLY_SETTING_KEYS | OPERATIONAL_SETTING_KEYS

_settings_cache = BoundedTTLCache(maxsize=512, ttl=60.0)
_vb_overrides_cache = BoundedTTLCache(maxsize=4, ttl=60.0)


def _default_config() -> InstituteSettingsConfig:
    return InstituteSettingsConfig()


def _parse_sparse_json(raw: Optional[str]) -> Dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _is_missing_table_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return (
        "institute_settings" in msg
        and ("no such table" in msg or "does not exist" in msg or "undefinedtable" in msg)
    )


def invalidate_institute_settings_cache(institute_id: Optional[str] = None) -> None:
    if institute_id:
        _settings_cache.invalidate(institute_id)
    else:
        _settings_cache.clear()
    _vb_overrides_cache.clear()


def _load_sparse_overrides(db: Session, institute_id: str) -> Tuple[Optional[InstituteSettings], Dict[str, Any]]:
    try:
        row = db.scalar(
            select(InstituteSettings).where(InstituteSettings.institute_id == institute_id)
        )
    except (OperationalError, ProgrammingError) as exc:
        if _is_missing_table_error(exc):
            return None, {}
        raise
    if not row:
        return None, {}
    return row, _parse_sparse_json(row.config_json)


def _merge_and_validate(raw_overrides: Dict[str, Any]) -> InstituteSettingsConfig:
    clean = {k: v for k, v in raw_overrides.items() if k in ALL_SETTING_KEYS}
    try:
        return InstituteSettingsConfig(**clean)
    except ValidationError:
        # Never crash hot paths if a historical override became out of bounds.
        logger.warning("Invalid stored institute_settings payload; falling back to defaults.")
        return _default_config()


def get_institute_settings(
    institute_id: Optional[str],
    db: Optional[Session] = None,
) -> InstituteSettingsConfig:
    """Resolve effective settings for an institute with 60s in-memory caching."""
    if not institute_id:
        return _default_config()

    cached = _settings_cache.get(institute_id)
    if cached is not None:
        return cached

    if db is not None:
        _, raw = _load_sparse_overrides(db, institute_id)
        cfg = _merge_and_validate(raw)
        _settings_cache.set(institute_id, cfg)
        return cfg

    try:
        with get_session() as session:
            _, raw = _load_sparse_overrides(session, institute_id)
            cfg = _merge_and_validate(raw)
            _settings_cache.set(institute_id, cfg)
            return cfg
    except (OperationalError, ProgrammingError) as exc:
        if _is_missing_table_error(exc):
            return _default_config()
        raise


def get_vertex_batch_db_overrides(
    db: Optional[Session] = None,
) -> Tuple[Set[str], Set[str]]:
    """Return cached (explicitly_enabled_ids, explicitly_disabled_ids) from DB overrides."""
    cached = _vb_overrides_cache.get("all")
    if cached is not None:
        return set(cached[0]), set(cached[1])

    enabled: Set[str] = set()
    disabled: Set[str] = set()

    def _query(session: Session) -> None:
        rows = session.execute(
            select(InstituteSettings.institute_id, InstituteSettings.config_json)
        ).all()
        for inst_id, raw_json in rows:
            data = _parse_sparse_json(raw_json)
            if "vertex_batch_enabled" not in data:
                continue
            val = data["vertex_batch_enabled"]
            if val is True:
                enabled.add(inst_id)
            elif val is False:
                disabled.add(inst_id)

    try:
        if db is not None:
            _query(db)
        else:
            with get_session() as session:
                _query(session)
    except (OperationalError, ProgrammingError) as exc:
        if _is_missing_table_error(exc):
            return set(), set()
        raise
    except Exception:
        logger.debug("Unable to read vertex_batch_enabled overrides; falling back to env allowlist.")
        return set(), set()

    _vb_overrides_cache.set("all", (frozenset(enabled), frozenset(disabled)))
    return enabled, disabled


def resolve_institute_id_for_branch(
    db: Session,
    branch_id: Optional[str],
) -> Optional[str]:
    if not branch_id:
        return None
    return db.scalar(select(Branch.institute_id).where(Branch.id == branch_id))


def resolve_institute_id_for_user(
    db: Session,
    user_dict: Optional[Dict[str, Any]],
) -> Optional[str]:
    if not user_dict:
        return None
    inst_id = user_dict.get("institute_id")
    if inst_id:
        return str(inst_id)
    branch_id = user_dict.get("branch_id")
    if branch_id:
        resolved = resolve_institute_id_for_branch(db, str(branch_id))
        if resolved:
            return resolved
    uid = user_dict.get("sub") or user_dict.get("user_id") or user_dict.get("id")
    if uid:
        u_row = db.execute(
            select(User.institute_id, User.branch_id).where(User.id == str(uid))
        ).first()
        if u_row:
            if u_row[0]:
                return u_row[0]
            if u_row[1]:
                resolved = resolve_institute_id_for_branch(db, u_row[1])
                if resolved:
                    return resolved
        st = db.scalar(
            select(Student.batch_id)
            .where(Student.user_id == str(uid))
            .order_by(Student.claimed_at.desc())
            .limit(1)
        )
        if st:
            b_br = db.scalar(select(Batch.branch_id).where(Batch.id == st))
            if b_br:
                return resolve_institute_id_for_branch(db, b_br)
    return None


def build_effective_capabilities(
    cfg: InstituteSettingsConfig,
    institute_id: Optional[str],
) -> Dict[str, Any]:
    """Safe UI capability subset exposed to authenticated portals."""
    from backend.app.services.batch_pilot import vertex_batch_allowed_for_institute

    return {
        "vertex_batch_available": vertex_batch_allowed_for_institute(institute_id),
        "default_evaluation_mode": cfg.default_evaluation_mode,
        "default_vertex_batch_model": cfg.default_vertex_batch_model,
        "submission_retention_days": cfg.submission_retention_days,
        "byos_google_drive_enabled": cfg.byos_google_drive_enabled,
        "mark_ai_enabled": cfg.mark_ai_enabled,
        "mark_ai_default_detail_level": cfg.mark_ai_default_detail_level,
        "mark_ai_lock_during_exam_window": cfg.mark_ai_lock_during_exam_window,
        "kb_enabled": cfg.kb_enabled,
        "kb_max_documents": cfg.kb_max_documents,
        "kb_max_file_size_mb": cfg.kb_max_file_size_mb,
        "default_window_duration_minutes": cfg.default_window_duration_minutes,
        "student_replacement_grace_minutes": cfg.student_replacement_grace_minutes,
        "revaluation_enabled": cfg.revaluation_enabled,
        "revaluation_window_days": cfg.revaluation_window_days,
        "pass_percentage": cfg.pass_percentage,
        "distinction_percentage": cfg.distinction_percentage,
        "parent_portal_enabled": cfg.parent_portal_enabled,
        "student_can_edit_parent_phone": cfg.student_can_edit_parent_phone,
        "qr_onboarding_enabled": cfg.qr_onboarding_enabled,
        "transactional_emails_enabled": cfg.transactional_emails_enabled,
    }


def assert_parent_portal_enabled(
    db: Session,
    current_user: Optional[Dict[str, Any]],
) -> None:
    """Reject PARENT callers with 403 when their institute disables the Parent Portal."""
    if not current_user or current_user.get("role") != "PARENT":
        return
    inst_id = resolve_institute_id_for_user(db, current_user)
    if not get_institute_settings(inst_id, db=db).parent_portal_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The Parent Portal is currently disabled for your institute.",
        )


def _bump_institute_caches(
    db: Session,
    institute_id: str,
    *,
    clear_analytics_caches: bool = False,
) -> None:
    invalidate_institute_settings_cache(institute_id)
    try:
        from backend.app.services.exam_lock_service import invalidate_branch_lock_cache

        branch_ids = db.scalars(
            select(Branch.id).where(Branch.institute_id == institute_id)
        ).all()
        for bid in branch_ids:
            PortalStateEpochManager.bump_branch(bid)
            invalidate_branch_lock_cache(bid)
        if not branch_ids:
            invalidate_branch_lock_cache(None)
    except Exception:
        pass

    if clear_analytics_caches:
        try:
            from backend.app.services.analytics_service import clear_topic_caches

            clear_topic_caches()
        except Exception:
            logger.debug("Topic cache invalidation skipped (non-fatal).")


def _build_admin_response(db: Session, inst: Institute) -> Dict[str, Any]:
    from backend.app.services.batch_pilot import vertex_batch_allowed_for_institute

    row, raw = _load_sparse_overrides(db, inst.id)
    cfg = _merge_and_validate(raw)
    updated_by_name = None
    if row and row.updated_by:
        updated_by_name = db.scalar(select(User.full_name).where(User.id == row.updated_by))

    return {
        "institute": {
            "id": inst.id,
            "name": inst.name,
            "code": inst.code,
        },
        "settings": cfg.model_dump(),
        "defaults": _default_config().model_dump(),
        "overrides": {k: v for k, v in raw.items() if k in ALL_SETTING_KEYS},
        "root_only_keys": sorted(ROOT_ONLY_SETTING_KEYS),
        "operational_keys": sorted(OPERATIONAL_SETTING_KEYS),
        "effective_vertex_batch_available": vertex_batch_allowed_for_institute(inst.id),
        "vertex_batch_infra_ready": settings.is_vertex_batch_configured,
        "updated_at": row.updated_at if row else None,
        "updated_by": row.updated_by if row else None,
        "updated_by_name": updated_by_name,
    }


def get_institute_settings_response(db: Session, institute_id: str) -> Dict[str, Any]:
    inst = db.scalar(select(Institute).where(Institute.id == institute_id))
    if not inst or getattr(inst, "is_deleted", 0) == 1:
        raise HTTPException(status_code=404, detail="Institute not found.")
    return _build_admin_response(db, inst)


def update_institute_settings(
    db: Session,
    institute_id: str,
    patch_dict: Dict[str, Any],
    actor_user: Dict[str, Any],
) -> Dict[str, Any]:
    if not isinstance(patch_dict, dict):
        raise HTTPException(status_code=400, detail="Settings payload must be an object.")

    unknown_keys = sorted(set(patch_dict.keys()) - ALL_SETTING_KEYS)
    if unknown_keys:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown setting key(s): {', '.join(unknown_keys)}",
        )

    role = actor_user.get("role")
    if role != "ROOT_ADMIN":
        restricted = sorted(set(patch_dict.keys()) & ROOT_ONLY_SETTING_KEYS)
        if restricted:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "Only Root Admin can modify platform/plan-gated settings: "
                    f"{', '.join(restricted)}"
                ),
            )

    inst = db.scalar(select(Institute).where(Institute.id == institute_id))
    if not inst or getattr(inst, "is_deleted", 0) == 1:
        raise HTTPException(status_code=404, detail="Institute not found.")

    row, current_raw = _load_sparse_overrides(db, institute_id)
    old_cfg = _merge_and_validate(current_raw).model_dump()

    merged_raw = dict(current_raw)
    for k, v in patch_dict.items():
        merged_raw[k] = v

    clean_for_validation = {k: v for k, v in merged_raw.items() if k in ALL_SETTING_KEYS}
    try:
        new_cfg = InstituteSettingsConfig(**clean_for_validation)
    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail=exc.errors()[0].get("msg", "Invalid institute setting value."),
        )

    new_dump = new_cfg.model_dump()
    diff: Dict[str, Dict[str, Any]] = {}
    for k in patch_dict.keys():
        if old_cfg.get(k) != new_dump.get(k):
            diff[k] = {"old": old_cfg.get(k), "new": new_dump.get(k)}

    # Keep sparse representation (omit keys matching defaults unless vertex_batch_enabled explicit bool).
    defaults_dump = _default_config().model_dump()
    sparse_to_store: Dict[str, Any] = {}
    for k, v in new_dump.items():
        if k == "vertex_batch_enabled":
            if v is not None:
                sparse_to_store[k] = v
        elif v != defaults_dump.get(k):
            sparse_to_store[k] = v

    now_iso = get_iso_now()
    caller_id = actor_user.get("sub") or actor_user.get("id")
    if row:
        row.config_json = json.dumps(sparse_to_store)
        row.updated_by = caller_id
        row.updated_at = now_iso
    else:
        row = InstituteSettings(
            institute_id=institute_id,
            config_json=json.dumps(sparse_to_store),
            updated_by=caller_id,
            created_at=now_iso,
            updated_at=now_iso,
        )
        db.add(row)

    invalidate_snaps = bool(
        "pass_percentage" in diff or "distinction_percentage" in diff
    )
    if invalidate_snaps:
        exam_ids = db.scalars(
            select(Exam.id).where(Exam.institute_id == institute_id)
        ).all()
        if exam_ids:
            db.execute(
                delete(ExamAnalyticsSnapshot).where(
                    ExamAnalyticsSnapshot.exam_id.in_(list(exam_ids))
                )
            )

    if diff:
        import uuid

        db.add(
            AuditLog(
                id=f"aud_{uuid.uuid4().hex[:12]}",
                user_id=caller_id,
                action="UPDATE_INSTITUTE_SETTINGS",
                resource_type="INSTITUTE",
                resource_id=institute_id,
                details_json=json.dumps({"diff": diff}),
                created_at=now_iso,
            )
        )

    db.commit()
    _bump_institute_caches(db, institute_id, clear_analytics_caches=invalidate_snaps)
    return _build_admin_response(db, inst)


def reset_institute_settings(
    db: Session,
    institute_id: str,
    keys: Optional[Iterable[str]],
    actor_user: Dict[str, Any],
) -> Dict[str, Any]:
    role = actor_user.get("role")
    editable_keys = ALL_SETTING_KEYS if role == "ROOT_ADMIN" else OPERATIONAL_SETTING_KEYS

    if keys is None:
        target_keys = set(editable_keys)
    else:
        req_keys = set(keys)
        unknown = sorted(req_keys - ALL_SETTING_KEYS)
        if unknown:
            raise HTTPException(
                status_code=400,
                detail=f"Unknown setting key(s): {', '.join(unknown)}",
            )
        if role != "ROOT_ADMIN":
            restricted = sorted(req_keys & ROOT_ONLY_SETTING_KEYS)
            if restricted:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=(
                        "Only Root Admin can reset platform/plan-gated settings: "
                        f"{', '.join(restricted)}"
                    ),
                )
        target_keys = req_keys

    inst = db.scalar(select(Institute).where(Institute.id == institute_id))
    if not inst or getattr(inst, "is_deleted", 0) == 1:
        raise HTTPException(status_code=404, detail="Institute not found.")

    row, current_raw = _load_sparse_overrides(db, institute_id)
    old_cfg = _merge_and_validate(current_raw).model_dump()
    next_raw = {k: v for k, v in current_raw.items() if k not in target_keys}
    new_cfg = _merge_and_validate(next_raw).model_dump()

    diff = {
        k: {"old": old_cfg.get(k), "new": new_cfg.get(k)}
        for k in sorted(target_keys)
        if old_cfg.get(k) != new_cfg.get(k)
    }

    now_iso = get_iso_now()
    caller_id = actor_user.get("sub") or actor_user.get("id")
    if row:
        row.config_json = json.dumps(next_raw)
        row.updated_by = caller_id
        row.updated_at = now_iso

    invalidate_snaps = bool(
        "pass_percentage" in diff or "distinction_percentage" in diff
    )
    if invalidate_snaps:
        exam_ids = db.scalars(
            select(Exam.id).where(Exam.institute_id == institute_id)
        ).all()
        if exam_ids:
            db.execute(
                delete(ExamAnalyticsSnapshot).where(
                    ExamAnalyticsSnapshot.exam_id.in_(list(exam_ids))
                )
            )

    if diff:
        import uuid

        db.add(
            AuditLog(
                id=f"aud_{uuid.uuid4().hex[:12]}",
                user_id=caller_id,
                action="RESET_INSTITUTE_SETTINGS",
                resource_type="INSTITUTE",
                resource_id=institute_id,
                details_json=json.dumps({"reset_keys": sorted(target_keys), "diff": diff}),
                created_at=now_iso,
            )
        )

    db.commit()
    _bump_institute_caches(db, institute_id, clear_analytics_caches=invalidate_snaps)
    return _build_admin_response(db, inst)
