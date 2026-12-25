import os
import time
import uuid
import json
import logging
import threading
from typing import Optional, List, Dict, Any
from sqlalchemy.orm import Session
from sqlalchemy import select, or_, and_, func

from backend.app.config import settings
from backend.app.services.auth import BoundedTTLCache
from backend.app.db.session import get_session
from backend.app.db.base import get_iso_now
from backend.app.db.models import (
    Notification,
    PushSubscription,
    User,
    Student,
    Batch,
    Branch,
    Exam,
    ExamBatch,
    Submission,
    ParentStudent,
)

logger = logging.getLogger(__name__)

PROD_INSTITUTE_ID = "inst_e1eeda3473c3"
PROD_BRANCH_ID = "br_c25_acbdd4d8"

_prune_lock = threading.Lock()
_last_prune_ts = 0.0
_PRUNE_MIN_INTERVAL_SECONDS = 60.0

_bm_cache_lock = threading.Lock()
_bm_branch_cache: Dict[str, tuple[float, List[str]]] = {}
_BM_CACHE_TTL_SECONDS = 30.0

_NOTIF_LIST_CACHE = BoundedTTLCache(maxsize=1000, ttl=300.0)


def invalidate_notification_cache(user_id: Optional[str] = None) -> None:
    if user_id:
        _NOTIF_LIST_CACHE.invalidate(user_id)
    else:
        _NOTIF_LIST_CACHE.clear()
    try:
        from backend.app.services.banner_service import invalidate_banner_cache

        invalidate_banner_cache(user_id)
    except Exception:
        pass


def _is_test_runtime() -> bool:
    """Detect pytest or explicit test environment so production institute users are never notified by tests."""
    return bool(os.environ.get("PYTEST_CURRENT_TEST")) or getattr(settings, "ENVIRONMENT", "").lower() == "test"


def _is_prod_c25_scope_in_test(
    cursor,
    branch_id: Optional[str] = None,
    exam_id: Optional[str] = None,
    institute_id: Optional[str] = None,
) -> bool:
    """Return True if running in test mode and the target branch/exam/institute belongs to production CATCH 25."""
    if not _is_test_runtime():
        return False
    if institute_id == PROD_INSTITUTE_ID or branch_id == PROD_BRANCH_ID:
        return True
    if exam_id and cursor is not None:
        try:
            if isinstance(cursor, Session):
                ex = cursor.scalar(select(Exam.institute_id, Exam.branch_id).where(Exam.id == exam_id))
                if ex and (ex[0] == PROD_INSTITUTE_ID or ex[1] == PROD_BRANCH_ID):
                    return True
            else:
                cursor.execute("SELECT institute_id, branch_id FROM exams WHERE id = ?", (exam_id,))
                row = cursor.fetchone()
                if row and (row["institute_id"] == PROD_INSTITUTE_ID or row["branch_id"] == PROD_BRANCH_ID):
                    return True
        except Exception:
            pass
    if branch_id and cursor is not None:
        try:
            if isinstance(cursor, Session):
                inst_id = cursor.scalar(select(Branch.institute_id).where(Branch.id == branch_id))
                if inst_id == PROD_INSTITUTE_ID:
                    return True
            else:
                cursor.execute("SELECT institute_id FROM branches WHERE id = ?", (branch_id,))
                row = cursor.fetchone()
                if row and row["institute_id"] == PROD_INSTITUTE_ID:
                    return True
        except Exception:
            pass
    return False


def _filter_non_c25_users_in_test(cursor, user_ids: List[str]) -> List[str]:
    """Strip any user belonging to production CATCH 25 when executing under test/pytest."""
    clean_uids = [str(u).strip() for u in user_ids if u and str(u).strip()]
    if not clean_uids or not _is_test_runtime():
        return clean_uids
    try:
        if isinstance(cursor, Session):
            prod_uids = set(cursor.scalars(
                select(User.id).where(
                    User.id.in_(clean_uids),
                    or_(User.institute_id == PROD_INSTITUTE_ID, User.branch_id == PROD_BRANCH_ID)
                )
            ).all())
        elif cursor is not None:
            placeholders = ",".join("?" for _ in clean_uids)
            cursor.execute(
                f"SELECT id FROM users WHERE id IN ({placeholders}) AND (institute_id = ? OR branch_id = ?)",
                (*clean_uids, PROD_INSTITUTE_ID, PROD_BRANCH_ID),
            )
            prod_uids = {r["id"] for r in cursor.fetchall()}
        else:
            with get_session() as session:
                prod_uids = set(session.scalars(
                    select(User.id).where(
                        User.id.in_(clean_uids),
                        or_(User.institute_id == PROD_INSTITUTE_ID, User.branch_id == PROD_BRANCH_ID)
                    )
                ).all())
        if prod_uids:
            logger.warning("Blocked %d test-mode notification(s) targeting production CATCH 25 users.", len(prod_uids))
            return [u for u in clean_uids if u not in prod_uids]
    except Exception as exc:
        logger.warning("Test-mode CATCH 25 user filter check error: %s", exc)
    return clean_uids


def _is_test_institute_scope(
    cursor,
    branch_id: Optional[str] = None,
    exam_id: Optional[str] = None,
    institute_id: Optional[str] = None,
) -> bool:
    """Return True when a notification target belongs to the TEST INSTITUTE pilot."""
    if not getattr(settings, "SUPPRESS_TEST_INSTITUTE_NOTIFICATIONS", False):
        return False
    test_institute_id = "inst_test_institute"
    if institute_id == test_institute_id:
        return True
    try:
        if exam_id and cursor is not None:
            if isinstance(cursor, Session):
                ex = cursor.scalar(select(Exam.institute_id).where(Exam.id == exam_id))
                if ex == test_institute_id:
                    return True
            else:
                cursor.execute("SELECT institute_id FROM exams WHERE id = ?", (exam_id,))
                row = cursor.fetchone()
                if row and row["institute_id"] == test_institute_id:
                    return True
        if branch_id and cursor is not None:
            if isinstance(cursor, Session):
                inst_id = cursor.scalar(select(Branch.institute_id).where(Branch.id == branch_id))
                if inst_id == test_institute_id:
                    return True
            else:
                cursor.execute("SELECT institute_id FROM branches WHERE id = ?", (branch_id,))
                row = cursor.fetchone()
                if row and row["institute_id"] == test_institute_id:
                    return True
    except Exception as exc:
        logger.warning("Test-institute notification scope check failed: %s", exc)
    return False


def _send_single_webpush(sub_id: str, endpoint: str, p256dh: str, auth: str, payload_str: str) -> Optional[str]:
    """Deliver a Web Push encrypted packet to Google FCM / Apple APNs / Mozilla push servers.
    Returns sub_id if expired (HTTP 404 or 410 Gone) for bulk cleanup."""
    try:
        from pywebpush import webpush
        webpush(
            subscription_info={
                "endpoint": endpoint,
                "keys": {
                    "p256dh": p256dh,
                    "auth": auth,
                },
            },
            data=payload_str,
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            vapid_claims={
                "sub": settings.VAPID_CLAIMS_EMAIL,
            },
            ttl=86400,  # 24 hours delivery window if device is currently offline
            timeout=5.0,
        )
        return None
    except Exception as ex:
        # Check if subscription has expired or unsubscribed (HTTP 404 or 410 Gone)
        response = getattr(ex, "response", None)
        status_code = getattr(response, "status_code", None)
        if status_code in (404, 410):
            return sub_id
        else:
            logger.debug("WebPush delivery notice: %s", ex)
            return None


def dispatch_webpush_for_users(user_ids: List[str], title: str, message: str, link_url: Optional[str] = None, image: Optional[str] = None):
    """Batch-fetch push subscriptions in 1 single DB query and dispatch in background with bounded concurrency."""
    if not settings.VAPID_PRIVATE_KEY or not user_ids:
        return

    clean_uids = list({str(u).strip() for u in user_ids if u and str(u).strip()})
    if not clean_uids:
        return

    def _worker():
        try:
            target_uids = _filter_non_c25_users_in_test(None, clean_uids)
            if not target_uids:
                return
            with get_session() as session:
                subs = session.scalars(
                    select(PushSubscription).where(PushSubscription.user_id.in_(target_uids))
                ).all()

                if not subs:
                    return

                payload_data = {
                    "title": title,
                    "body": message,
                    "url": link_url or "/overview",
                }
                if image:
                    payload_data["image"] = image
                payload = json.dumps(payload_data)

                sub_data = [(s.id, s.endpoint, s.p256dh, s.auth) for s in subs]

            from concurrent.futures import ThreadPoolExecutor, as_completed
            from sqlalchemy import delete
            expired_sub_ids = []
            max_workers = min(8, len(sub_data))
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = {
                    executor.submit(_send_single_webpush, s_id, ep, p256, auth, payload): s_id
                    for (s_id, ep, p256, auth) in sub_data
                }
                for future in as_completed(futures):
                    try:
                        expired_id = future.result()
                        if expired_id:
                            expired_sub_ids.append(expired_id)
                    except Exception as exc:
                        logger.debug("Error delivering webpush: %s", exc)

            if expired_sub_ids:
                try:
                    with get_session() as session:
                        session.execute(
                            delete(PushSubscription).where(PushSubscription.id.in_(expired_sub_ids))
                        )
                        session.commit()
                        logger.info("Pruned %d expired WebPush subscriptions (404/410)", len(expired_sub_ids))
                except Exception as del_err:
                    logger.debug("Failed to prune expired push subscriptions: %s", del_err)
        except Exception as err:
            logger.debug("Failed in dispatch_webpush_for_users: %s", err)

    threading.Thread(target=_worker, daemon=True).start()


def dispatch_webpush_for_user(user_id: str, title: str, message: str, link_url: Optional[str] = None, image: Optional[str] = None):
    """Trigger webpush for a single user."""
    if user_id:
        dispatch_webpush_for_users([user_id], title, message, link_url, image=image)


def _send_single_webpush_result(endpoint: str, p256dh: str, auth: str, payload_str: str) -> str:
    """Blocking single delivery that distinguishes success from a dead endpoint.

    Returns 'sent', 'expired' (404/410 -> prune), or 'failed' (retryable/network).
    """
    try:
        from pywebpush import webpush
        webpush(
            subscription_info={"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}},
            data=payload_str,
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            vapid_claims={"sub": settings.VAPID_CLAIMS_EMAIL},
            ttl=86400,
            timeout=5.0,
        )
        return "sent"
    except Exception as ex:
        response = getattr(ex, "response", None)
        status_code = getattr(response, "status_code", None)
        if status_code in (404, 410):
            return "expired"
        logger.debug("Campaign WebPush delivery failed: %s", ex)
        return "failed"


def dispatch_webpush_for_campaign(
    user_ids: List[str],
    title: str,
    message: str,
    link_url: Optional[str] = None,
    image: Optional[str] = None,
    max_workers: int = 8,
) -> Dict[str, Any]:
    """Synchronous, batched webpush for a campaign chunk.

    Unlike the fire-and-forget transactional path, this returns real delivery
    counts so the campaign ledger can record sent / failed / pruned per chunk.
    Intended to be called from the campaign worker thread, never per-user.
    """
    stats: Dict[str, Any] = {"targeted": 0, "sent": 0, "failed": 0, "expired": 0, "no_subscription": 0, "per_user": {}}
    if not settings.VAPID_PRIVATE_KEY or not user_ids:
        return stats

    clean_uids = list({str(u).strip() for u in user_ids if u and str(u).strip()})
    if not clean_uids:
        return stats

    target_uids = _filter_non_c25_users_in_test(None, clean_uids)
    if not target_uids:
        return stats
    stats["targeted"] = len(target_uids)

    with get_session() as session:
        subs = session.scalars(
            select(PushSubscription).where(PushSubscription.user_id.in_(target_uids))
        ).all()

    if not subs:
        stats["no_subscription"] = len(target_uids)
        return stats

    payload_data: Dict[str, Any] = {"title": title, "body": message, "url": link_url or "/overview"}
    if image:
        payload_data["image"] = image
    payload = json.dumps(payload_data)

    sub_data = [(s.id, s.user_id, s.endpoint, s.p256dh, s.auth) for s in subs]
    stats["no_subscription"] = max(0, len(target_uids) - len({s.user_id for s in subs}))
    expired_sub_ids: List[str] = []
    per_user: Dict[str, str] = {uid: "failed" for uid in target_uids}

    from concurrent.futures import ThreadPoolExecutor, as_completed

    with ThreadPoolExecutor(max_workers=min(max_workers, len(sub_data))) as executor:
        futures = {
            executor.submit(_send_single_webpush_result, ep, p256, auth, payload): (s_id, user_id)
            for (s_id, user_id, ep, p256, auth) in sub_data
        }
        for future in as_completed(futures):
            s_id, user_id = futures[future]
            try:
                result = future.result()
            except Exception:
                result = "failed"
            if result == "sent":
                stats["sent"] += 1
                per_user[user_id] = "sent"
            elif result == "expired":
                stats["expired"] += 1
                expired_sub_ids.append(s_id)
                if per_user.get(user_id) != "sent":
                    per_user[user_id] = "expired"
            else:
                stats["failed"] += 1

    stats["per_user"] = per_user

    if expired_sub_ids:
        try:
            from sqlalchemy import delete
            with get_session() as session:
                session.execute(delete(PushSubscription).where(PushSubscription.id.in_(expired_sub_ids)))
                session.commit()
            logger.info("Pruned %d expired campaign push subscriptions (404/410)", len(expired_sub_ids))
        except Exception as del_err:
            logger.debug("Failed to prune expired campaign subscriptions: %s", del_err)

    return stats


def prune_user_notifications(cursor_or_session, user_id: str, keep_limit: int = 50) -> int:
    """Ensure a user retains at most keep_limit latest notifications, deleting older ones."""
    if not user_id:
        return 0
    try:
        from sqlalchemy import text
        prune_sql = """
            DELETE FROM notifications
            WHERE id IN (
                SELECT id FROM (
                    SELECT id, ROW_NUMBER() OVER (
                        PARTITION BY user_id ORDER BY created_at DESC, id DESC
                    ) AS rn
                    FROM notifications
                    WHERE user_id = :user_id
                ) ranked
                WHERE ranked.rn > :keep_limit
            )
        """
        if isinstance(cursor_or_session, Session):
            res = cursor_or_session.execute(text(prune_sql), {"user_id": user_id, "keep_limit": keep_limit})
            return res.rowcount if res and res.rowcount else 0
        else:
            from backend.app.db.session import is_postgres
            param = "%s" if is_postgres() else "?"
            sql = f"""
                DELETE FROM notifications
                WHERE id IN (
                    SELECT id FROM (
                        SELECT id, ROW_NUMBER() OVER (
                            PARTITION BY user_id ORDER BY created_at DESC, id DESC
                        ) AS rn
                        FROM notifications
                        WHERE user_id = {param}
                    ) ranked
                    WHERE ranked.rn > {param}
                )
            """
            cursor_or_session.execute(sql, (user_id, keep_limit))
            return getattr(cursor_or_session, "rowcount", 0)
    except Exception as e:
        logger.warning(f"Failed to prune notifications for user {user_id}: {e}")
        return 0


def prune_all_notifications(cursor_or_session=None, keep_limit: int = 50) -> int:
    """
    Deletes all notifications older than keep_limit latest for each user across the entire database.
    Operates seamlessly across PostgreSQL and SQLite.
    """
    prune_sql = """
        DELETE FROM notifications
        WHERE id IN (
            SELECT id FROM (
                SELECT id, ROW_NUMBER() OVER (
                    PARTITION BY user_id ORDER BY created_at DESC, id DESC
                ) AS rn
                FROM notifications
            ) ranked
            WHERE ranked.rn > :keep_limit
        )
    """
    try:
        if cursor_or_session is None:
            with get_session() as session:
                from sqlalchemy import text
                res = session.execute(text(prune_sql), {"keep_limit": keep_limit})
                session.commit()
                deleted = res.rowcount if res and res.rowcount else 0
                if deleted > 0:
                    logger.info(f"Pruned {deleted} old notifications across all users (limit={keep_limit}).")
                return deleted
        elif isinstance(cursor_or_session, Session):
            from sqlalchemy import text
            res = cursor_or_session.execute(text(prune_sql), {"keep_limit": keep_limit})
            deleted = res.rowcount if res and res.rowcount else 0
            return deleted
        else:
            from backend.app.db.session import is_postgres
            param = "%s" if is_postgres() else "?"
            sql = f"""
                DELETE FROM notifications
                WHERE id IN (
                    SELECT id FROM (
                        SELECT id, ROW_NUMBER() OVER (
                            PARTITION BY user_id ORDER BY created_at DESC, id DESC
                        ) AS rn
                        FROM notifications
                    ) ranked
                    WHERE ranked.rn > {param}
                )
            """
            cursor_or_session.execute(sql, (keep_limit,))
            return getattr(cursor_or_session, "rowcount", 0)
    except Exception as e:
        logger.warning(f"Failed to prune all notifications: {e}")
        return 0


def dispatch_async_prune_all(keep_limit: int = 50):
    """Offload full-table notification pruning to at most one debounced background thread per interval."""
    global _last_prune_ts
    now = time.monotonic()
    with _prune_lock:
        if now - _last_prune_ts < _PRUNE_MIN_INTERVAL_SECONDS:
            return
        _last_prune_ts = now

    def _worker():
        try:
            with get_session() as session:
                prune_all_notifications(session, keep_limit=keep_limit)
                session.commit()
        except Exception as e:
            logger.debug("Background bulk notification pruning notice: %s", e)

    threading.Thread(target=_worker, daemon=True).start()


def send_notification(
    cursor,
    user_id: str,
    notif_type: str,
    title: str,
    message: str,
    link_url: Optional[str] = None,
    image: Optional[str] = None,
    dispatch_push: bool = True,
) -> str:
    """Insert a single notification into notifications table using active cursor or ORM session and optionally dispatch WebPush."""
    if not user_id:
        return ""
    if not _filter_non_c25_users_in_test(cursor, [user_id]):
        return ""
    notif_id = f"notif_{uuid.uuid4().hex[:12]}"
    now = get_iso_now()
    if isinstance(cursor, Session):
        notif = Notification(
            id=notif_id,
            user_id=user_id,
            type=notif_type,
            title=title,
            message=message,
            link_url=link_url,
            is_read=0,
            created_at=now,
        )
        cursor.add(notif)
    else:
        cursor.execute("""
            INSERT INTO notifications (id, user_id, type, title, message, link_url, is_read, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 0, ?)
        """, (notif_id, user_id, notif_type, title, message, link_url, now))

    # Offload table pruning via debounced global cleanup so upload bursts never spawn DB prune storms
    dispatch_async_prune_all(keep_limit=50)
    invalidate_notification_cache(user_id)

    if dispatch_push:
        dispatch_webpush_for_user(user_id, title, message, link_url, image=image)
    return notif_id


def notify_user_direct(
    user_id: str,
    notif_type: str,
    title: str,
    message: str,
    link_url: Optional[str] = None,
    image: Optional[str] = None
) -> str:
    """Send a notification in an isolated DB connection."""
    with get_session() as session:
        notif_id = send_notification(session, user_id, notif_type, title, message, link_url, image=image)
        session.commit()
        return notif_id


def notify_branch_students(
    cursor,
    branch_id: Optional[str],
    notif_type: str,
    title: str,
    message: str,
    link_url: Optional[str] = None,
    exam_id: Optional[str] = None,
    batch_ids: Optional[List[str]] = None,
    image: Optional[str] = None,
    unsubmitted_only: bool = False,
) -> int:
    """
    Dispatch notifications strictly to students enrolled in a specific branch, exam, or batch(es).
    Supports both SQLAlchemy Session and DBAPI cursor.
    """
    if _is_prod_c25_scope_in_test(cursor, branch_id=branch_id, exam_id=exam_id):
        logger.warning("Blocked test-mode student notification targeting production CATCH 25.")
        return 0
    if _is_test_institute_scope(cursor, branch_id=branch_id, exam_id=exam_id):
        logger.info("Suppressed TEST INSTITUTE student notification during the batch pilot.")
        return 0
    scoped_batch_ids: List[str] = []
    if batch_ids:
        scoped_batch_ids = [str(b).strip() for b in batch_ids if str(b).strip()]

    if isinstance(cursor, Session):
        if not scoped_batch_ids and exam_id:
            ex = cursor.scalar(select(Exam).where(Exam.id == exam_id))
            if ex and ex.batch_scope in ("SPECIFIC", "BATCHES"):
                scoped_batch_ids = cursor.scalars(
                    select(ExamBatch.batch_id).where(ExamBatch.exam_id == exam_id)
                ).all()
                if not scoped_batch_ids and ex.batch_ids:
                    try:
                        parsed = json.loads(ex.batch_ids)
                        if isinstance(parsed, list):
                            scoped_batch_ids = [str(x).strip() for x in parsed if str(x).strip()]
                    except Exception:
                        scoped_batch_ids = [b.strip() for b in ex.batch_ids.split(",") if b.strip()]

        uids = []
        if scoped_batch_ids:
            uids = cursor.scalars(
                select(Student.user_id)
                .where(Student.batch_id.in_(scoped_batch_ids), Student.user_id.isnot(None))
                .distinct()
            ).all()
        elif branch_id or exam_id:
            student_conds = []
            if branch_id:
                student_conds.append(Batch.branch_id == branch_id)
            if exam_id:
                student_conds.append(Batch.exam_id == exam_id)

            stu_uids = cursor.scalars(
                select(Student.user_id)
                .join(Batch, Student.batch_id == Batch.id)
                .where(or_(*student_conds), Student.user_id.isnot(None))
                .distinct()
            ).all()

            user_stmt = select(User.id).where(User.role == "STUDENT", User.is_active == 1)
            if branch_id:
                user_stmt = user_stmt.where(User.branch_id == branch_id)
            branch_uids = cursor.scalars(user_stmt).all()

            uids = list(set(stu_uids) | set(branch_uids))
        else:
            uids = cursor.scalars(
                select(User.id).where(User.role == "STUDENT", User.is_active == 1)
            ).all()

        uids = _filter_non_c25_users_in_test(cursor, [uid for uid in uids if uid])

        if unsubmitted_only and exam_id and uids:
            sub_rows = cursor.execute(
                select(Submission.student_id, func.upper(Submission.roll_number)).where(
                    Submission.exam_id == exam_id,
                    Submission.submission_status == "SUBMITTED",
                )
            ).all()
            submitted_ids = {r[0] for r in sub_rows if r[0]}
            submitted_rolls = {r[1] for r in sub_rows if r[1]}
            excluded_uids = set(submitted_ids)
            if submitted_ids or submitted_rolls:
                stu_match = []
                if submitted_ids:
                    stu_match.append(Student.id.in_(list(submitted_ids)))
                if submitted_rolls:
                    stu_match.append(func.upper(Student.roll_number).in_(list(submitted_rolls)))
                resolved_uids = cursor.scalars(
                    select(Student.user_id).where(
                        or_(*stu_match),
                        Student.user_id.isnot(None),
                    )
                ).all()
                excluded_uids.update(u for u in resolved_uids if u)
            if excluded_uids:
                uids = [uid for uid in uids if uid not in excluded_uids]

        if not uids:
            return 0

        now = get_iso_now()
        for uid in uids:
            cursor.add(Notification(
                id=f"notif_{uuid.uuid4().hex[:12]}",
                user_id=uid,
                type=notif_type,
                title=title,
                message=message,
                link_url=link_url,
                is_read=0,
                created_at=now,
            ))

        dispatch_async_prune_all(keep_limit=50)
        for uid in uids:
            invalidate_notification_cache(uid)
        dispatch_webpush_for_users(uids, title, message, link_url, image=image)
        return len(uids)

    # Legacy raw cursor fallback
    if not scoped_batch_ids and exam_id:
        try:
            cursor.execute("SELECT batch_scope, batch_ids FROM exams WHERE id = ?", (exam_id,))
            ex_row = cursor.fetchone()
            if ex_row and ex_row["batch_scope"] in ("SPECIFIC", "BATCHES"):
                cursor.execute("SELECT batch_id FROM exam_batches WHERE exam_id = ?", (exam_id,))
                scoped_batch_ids = [r["batch_id"] for r in cursor.fetchall() if r["batch_id"]]
                if not scoped_batch_ids and ex_row["batch_ids"]:
                    try:
                        parsed = json.loads(ex_row["batch_ids"])
                        if isinstance(parsed, list):
                            scoped_batch_ids = [str(x).strip() for x in parsed if str(x).strip()]
                    except Exception:
                        scoped_batch_ids = [b.strip() for b in ex_row["batch_ids"].split(",") if b.strip()]
        except Exception as e:
            logger.warning(f"Failed to check exam batch scope in notify_branch_students: {e}")

    if scoped_batch_ids:
        placeholders = ",".join(["?"] * len(scoped_batch_ids))
        cursor.execute(f"""
            SELECT DISTINCT s.user_id 
            FROM students s 
            WHERE s.batch_id IN ({placeholders}) AND s.user_id IS NOT NULL
        """, tuple(scoped_batch_ids))
    elif branch_id or exam_id:
        conditions = []
        params = []
        if branch_id:
            conditions.append("b.branch_id = ?")
            params.append(branch_id)
        if exam_id:
            conditions.append("b.exam_id = ?")
            params.append(exam_id)
        batch_cond = " OR ".join(conditions)

        user_cond = "branch_id = ?" if branch_id else "1=1"
        user_params = [branch_id] if branch_id else []

        cursor.execute(f"""
            SELECT DISTINCT user_id FROM (
                SELECT s.user_id 
                FROM students s 
                JOIN batches b ON s.batch_id = b.id 
                WHERE ({batch_cond}) AND s.user_id IS NOT NULL
                UNION
                SELECT id as user_id 
                FROM users 
                WHERE role = 'STUDENT' AND {user_cond} AND is_active = 1
            )
        """, tuple(params + user_params))
    else:
        cursor.execute("SELECT id as user_id FROM users WHERE role = 'STUDENT' AND is_active = 1")

    rows = cursor.fetchall()
    uids = list({r["user_id"] for r in rows if r and r["user_id"]})
    if not uids:
        return 0

    now = get_iso_now()
    records = [
        (f"notif_{uuid.uuid4().hex[:12]}", uid, notif_type, title, message, link_url, 0, now)
        for uid in uids
    ]
    cursor.executemany("""
        INSERT INTO notifications (id, user_id, type, title, message, link_url, is_read, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, records)

    prune_all_notifications(cursor, keep_limit=50)
    dispatch_webpush_for_users(uids, title, message, link_url, image=image)
    return len(uids)


def notify_branch_managers(
    cursor,
    branch_id: Optional[str],
    notif_type: str,
    title: str,
    message: str,
    link_url: Optional[str] = None,
    exclude_user_id: Optional[str] = None
) -> int:
    """Dispatch notifications to branch managers using bulk SQL insertion or ORM session."""
    if _is_prod_c25_scope_in_test(cursor, branch_id=branch_id):
        logger.warning("Blocked test-mode branch manager notification targeting production CATCH 25.")
        return 0
    if _is_test_institute_scope(cursor, branch_id=branch_id):
        logger.info("Suppressed TEST INSTITUTE branch manager notification during the batch pilot.")
        return 0
    now = get_iso_now()
    if isinstance(cursor, Session):
        cache_key = branch_id or "__all__"
        now_mono = time.monotonic()
        raw_uids: Optional[List[str]] = None
        if not _is_test_runtime():
            with _bm_cache_lock:
                entry = _bm_branch_cache.get(cache_key)
                if entry and (now_mono - entry[0]) < _BM_CACHE_TTL_SECONDS:
                    raw_uids = list(entry[1])

        if raw_uids is None:
            stmt = select(User.id).where(User.role == "BRANCH_MANAGER", User.is_active == 1)
            if branch_id:
                stmt = stmt.where(User.branch_id == branch_id)
            raw_uids = [uid for uid in cursor.scalars(stmt).all() if uid]
            if not _is_test_runtime():
                with _bm_cache_lock:
                    _bm_branch_cache[cache_key] = (now_mono, list(raw_uids))

        uids = _filter_non_c25_users_in_test(
            cursor, [uid for uid in raw_uids if uid != exclude_user_id]
        )
        if not uids:
            return 0
        for uid in uids:
            cursor.add(Notification(
                id=f"notif_{uuid.uuid4().hex[:12]}",
                user_id=uid,
                type=notif_type,
                title=title,
                message=message,
                link_url=link_url,
                is_read=0,
                created_at=now,
            ))
        dispatch_async_prune_all(keep_limit=50)
        for uid in uids:
            invalidate_notification_cache(uid)
        dispatch_webpush_for_users(uids, title, message, link_url)
        return len(uids)

    if branch_id:
        cursor.execute("""
            SELECT id FROM users 
            WHERE role = 'BRANCH_MANAGER' AND branch_id = ? AND is_active = 1
        """, (branch_id,))
    else:
        cursor.execute("""
            SELECT id FROM users 
            WHERE role = 'BRANCH_MANAGER' AND is_active = 1
        """)

    rows = cursor.fetchall()
    uids = [r["id"] for r in rows if r["id"] and r["id"] != exclude_user_id]
    if not uids:
        return 0

    records = [
        (f"notif_{uuid.uuid4().hex[:12]}", uid, notif_type, title, message, link_url, 0, now)
        for uid in uids
    ]
    cursor.executemany("""
        INSERT INTO notifications (id, user_id, type, title, message, link_url, is_read, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, records)

    dispatch_webpush_for_users(uids, title, message, link_url)
    return len(uids)


def notify_institute_directors(
    cursor,
    institute_id: Optional[str],
    notif_type: str,
    title: str,
    message: str,
    link_url: Optional[str] = None,
    exclude_user_id: Optional[str] = None,
) -> int:
    """Dispatch notifications to all active Institute Directors for an institute."""
    if not institute_id:
        return 0
    if _is_prod_c25_scope_in_test(cursor, institute_id=institute_id):
        logger.warning("Blocked test-mode institute director notification targeting production CATCH 25.")
        return 0
    if _is_test_institute_scope(cursor, institute_id=institute_id):
        logger.info("Suppressed TEST INSTITUTE director notification during the batch pilot.")
        return 0
    now = get_iso_now()
    if isinstance(cursor, Session):
        stmt = select(User.id).where(
            User.role == "INSTITUTE_DIRECTOR",
            User.institute_id == institute_id,
            User.is_active == 1,
        )
        uids = _filter_non_c25_users_in_test(
            cursor, [uid for uid in cursor.scalars(stmt).all() if uid and uid != exclude_user_id]
        )
        if not uids:
            return 0
        for uid in uids:
            cursor.add(Notification(
                id=f"notif_{uuid.uuid4().hex[:12]}",
                user_id=uid,
                type=notif_type,
                title=title,
                message=message,
                link_url=link_url,
                is_read=0,
                created_at=now,
            ))
        for uid in uids:
            invalidate_notification_cache(uid)
        dispatch_webpush_for_users(uids, title, message, link_url)
        return len(uids)
    return 0


def notify_root_admins(
    cursor,
    notif_type: str,
    title: str,
    message: str,
    link_url: Optional[str] = None,
    exclude_user_id: Optional[str] = None
) -> int:
    """Dispatch notifications to all active Root Admins."""
    now = get_iso_now()
    if isinstance(cursor, Session):
        stmt = select(User.id).where(User.role == "ROOT_ADMIN", User.is_active == 1)
        uids = _filter_non_c25_users_in_test(
            cursor, [uid for uid in cursor.scalars(stmt).all() if uid and uid != exclude_user_id]
        )
        if not uids:
            return 0
        for uid in uids:
            cursor.add(Notification(
                id=f"notif_{uuid.uuid4().hex[:12]}",
                user_id=uid,
                type=notif_type,
                title=title,
                message=message,
                link_url=link_url,
                is_read=0,
                created_at=now,
            ))
        dispatch_async_prune_all(keep_limit=50)
        for uid in uids:
            invalidate_notification_cache(uid)
        dispatch_webpush_for_users(uids, title, message, link_url)
        return len(uids)

    cursor.execute("""
        SELECT id FROM users 
        WHERE role = 'ROOT_ADMIN' AND is_active = 1
    """)
    rows = cursor.fetchall()
    uids = [r["id"] for r in rows if r["id"] and r["id"] != exclude_user_id]
    if not uids:
        return 0

    records = [
        (f"notif_{uuid.uuid4().hex[:12]}", uid, notif_type, title, message, link_url, 0, now)
        for uid in uids
    ]
    cursor.executemany("""
        INSERT INTO notifications (id, user_id, type, title, message, link_url, is_read, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, records)

    dispatch_webpush_for_users(uids, title, message, link_url)
    return len(uids)


def get_branch_name(cursor, branch_id: Optional[str]) -> str:
    """Fetch human readable branch name or 'Main Campus' default."""
    if not branch_id:
        return "All Branches"
    if isinstance(cursor, Session):
        br = cursor.scalar(select(Branch).where(Branch.id == branch_id))
        return br.name if br and br.name else "Branch"

    cursor.execute("SELECT name FROM branches WHERE id = ?", (branch_id,))
    row = cursor.fetchone()
    return row["name"] if row and row["name"] else "Branch"


def background_dispatch_exam_created(
    exam_id: str,
    title: str,
    subject: str,
    branch_id: Optional[str],
    batch_scope: str,
    batch_ids: Optional[List[str]],
    creator_id: str,
    creator_role: str
):
    """
    FastAPI BackgroundTask: Asynchronously notifies students, branch managers,
    and root admins after the exam creation HTTP response has already returned.
    """
    try:
        with get_session() as session:
            if _is_prod_c25_scope_in_test(session, branch_id=branch_id, exam_id=exam_id):
                logger.warning("Blocked test-mode exam_created dispatch targeting production CATCH 25.")
                return
            scope_msg = "your batch" if batch_scope == "SPECIFIC" else "your branch"
            notify_branch_students(
                cursor=session,
                branch_id=branch_id,
                notif_type="EXAM_CREATED",
                title="New Exam Scheduled",
                message=f"A new examination '{title}' ({subject}) has been scheduled for {scope_msg}.",
                link_url="/student/portal",
                exam_id=exam_id,
                batch_ids=batch_ids if batch_scope == "SPECIFIC" else None
            )

            if creator_role == "BRANCH_MANAGER" and branch_id:
                branch_name = get_branch_name(session, branch_id)
                notify_root_admins(
                    cursor=session,
                    notif_type="EXAM_CREATED",
                    title="Branch Exam Created",
                    message=f"Branch '{branch_name}' created exam '{title}' ({subject}). Awaiting answer key upload.",
                    link_url=f"/exams/{exam_id}",
                    exclude_user_id=creator_id
                )
            elif creator_role == "ROOT_ADMIN" and branch_id:
                notify_branch_managers(
                    cursor=session,
                    branch_id=branch_id,
                    notif_type="EXAM_CREATED",
                    title="New Exam Scheduled",
                    message=f"Exam '{title}' ({subject}) was created for your branch by Root Admin.",
                    link_url=f"/exams/{exam_id}"
                )
    except Exception as e:
        logger.error(f"Failed in background_dispatch_exam_created: {e}", exc_info=True)


def background_dispatch_window_event(
    exam_id: str,
    exam_title: str,
    branch_id: Optional[str],
    duration: int,
    opened_by_role: str,
    opened_by_id: str,
    action: str = "OPEN",
    reason: Optional[str] = None,
    reopen_scope: Optional[str] = None,
):
    """FastAPI BackgroundTask: Dispatches submission window open/reopen/close alerts asynchronously."""
    try:
        with get_session() as session:
            if _is_prod_c25_scope_in_test(session, branch_id=branch_id, exam_id=exam_id):
                logger.warning("Blocked test-mode window_event dispatch targeting production CATCH 25.")
                return
            clean_reason = (reason or "").strip()
            reason_part = f" Reason: {clean_reason}." if clean_reason else ""

            if action == "REOPEN":
                notif_type = "WINDOW_REOPENED"
                title = "Submission Window Reopened"
                student_msg = f"The submission window for '{exam_title}' has been reopened for {duration} min.{reason_part}"
                manager_title = "Submission Window Reopened"
                manager_msg = f"Submission window for '{exam_title}' was reopened by Root Admin ({duration} min).{reason_part}"
                manager_link = f"/exams/{exam_id}"
            elif action == "EXTEND":
                notif_type = "WINDOW_EXTENDED"
                title = "Submission Window Extended"
                student_msg = f"The submission window for '{exam_title}' has been extended by {duration} min.{reason_part}"
                manager_title = "Submission Window Extended"
                manager_msg = f"Submission window for '{exam_title}' was extended by Root Admin (+{duration} min).{reason_part}"
                manager_link = f"/exams/{exam_id}"
            elif action == "CLOSE":
                notif_type = "WINDOW_CLOSED"
                title = "Submission Window Closed"
                student_msg = f"The submission window for '{exam_title}' has been closed.{reason_part}"
                manager_title = "Submission Window Closed Early"
                manager_msg = f"Submission window for '{exam_title}' was closed early by Root Admin.{reason_part}"
                manager_link = f"/exams/{exam_id}"
            else:  # OPEN
                notif_type = "WINDOW_OPENED"
                title = "Submission Window Open"
                student_msg = f"The {duration}-minute submission window for '{exam_title}' is now open! Upload your answer sheet before the deadline."
                manager_title = "Submission Window Activated"
                manager_msg = f"Submission window for '{exam_title}' was opened by Root Administration ({duration} min)."
                manager_link = f"/exams/{exam_id}"

            is_unsubmitted_only = (reopen_scope or "").strip().upper() == "UNSUBMITTED_ONLY"
            notify_branch_students(
                cursor=session,
                branch_id=branch_id,
                notif_type=notif_type,
                title=title,
                message=student_msg,
                link_url="/student/portal",
                exam_id=exam_id,
                unsubmitted_only=is_unsubmitted_only,
            )

            if action == "CLOSE":
                _notify_parents_of_missed_exam(session, exam_id, exam_title, branch_id)
                session.commit()

            if opened_by_role == "ROOT_ADMIN" and branch_id:
                notify_branch_managers(
                    cursor=session,
                    branch_id=branch_id,
                    notif_type=notif_type,
                    title=manager_title,
                    message=manager_msg,
                    link_url=manager_link,
                    exclude_user_id=opened_by_id
                )
    except Exception as e:
        logger.error(f"Failed in background_dispatch_window_event ({action}): {e}", exc_info=True)


def background_dispatch_window_opened(
    exam_id: str,
    exam_title: str,
    branch_id: Optional[str],
    duration: int,
    opened_by_role: str,
    opened_by_id: str
):
    """Backwards-compatible wrapper for opening a window."""
    background_dispatch_window_event(
        exam_id=exam_id,
        exam_title=exam_title,
        branch_id=branch_id,
        duration=duration,
        opened_by_role=opened_by_role,
        opened_by_id=opened_by_id,
        action="OPEN"
    )


def _parent_user_ids_by_student(session, student_ids: List[str]) -> Dict[str, List[str]]:
    """Active parent-user ids keyed by linked student id (bulk, no N+1)."""
    if not student_ids:
        return {}
    rows = session.execute(
        select(ParentStudent.student_id, ParentStudent.parent_user_id).where(
            ParentStudent.student_id.in_(student_ids),
            ParentStudent.is_active == 1,
        )
    ).all()
    result: Dict[str, List[str]] = {}
    for student_id, parent_user_id in rows:
        result.setdefault(student_id, []).append(parent_user_id)
    return result


def _batch_dispatch_webpush(
    session: Session,
    push_payload_by_uid: Dict[str, Dict[str, str]],
    default_title: str = "Notification",
    default_body: str = "",
    default_url: str = "/overview",
) -> None:
    """Send WebPush alerts via 1 subscription query and a bounded 8-worker pool."""
    if not settings.VAPID_PRIVATE_KEY or not push_payload_by_uid:
        return
    subs = session.scalars(
        select(PushSubscription).where(PushSubscription.user_id.in_(list(push_payload_by_uid.keys())))
    ).all()
    if not subs:
        return
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from sqlalchemy import delete

    tasks = [
        (
            s.id,
            s.endpoint,
            s.p256dh,
            s.auth,
            json.dumps(
                push_payload_by_uid.get(
                    s.user_id,
                    {"title": default_title, "body": default_body, "url": default_url},
                )
            ),
        )
        for s in subs
    ]
    expired_sub_ids: List[str] = []
    with ThreadPoolExecutor(max_workers=min(8, len(tasks))) as executor:
        futs = [executor.submit(_send_single_webpush, *t) for t in tasks]
        for fut in as_completed(futs):
            try:
                exp_id = fut.result()
                if exp_id:
                    expired_sub_ids.append(exp_id)
            except Exception:
                pass
    if expired_sub_ids:
        session.execute(delete(PushSubscription).where(PushSubscription.id.in_(expired_sub_ids)))
        session.commit()


def _notify_parents_of_missed_exam(session, exam_id: str, exam_title: str, branch_id: Optional[str]) -> None:
    """Alert parents whose child was enrolled but never submitted this exam."""
    if not branch_id:
        return
    enrolled = session.execute(
        select(Student.id, Student.full_name, Student.roll_number)
        .join(Batch, Student.batch_id == Batch.id)
        .where(Batch.branch_id == branch_id)
    ).all()
    if not enrolled:
        return

    submitted_rows = session.execute(
        select(Submission.student_id, func.upper(Submission.roll_number)).where(Submission.exam_id == exam_id)
    ).all()
    submitted_ids = {row[0] for row in submitted_rows if row[0]}
    submitted_rolls = {row[1] for row in submitted_rows if row[1]}

    missed = [row for row in enrolled if row[0] not in submitted_ids and (row[2] or "").upper() not in submitted_rolls]
    if not missed:
        return

    links = _parent_user_ids_by_student(session, [row[0] for row in missed])
    now = get_iso_now()
    push_payload_by_uid: Dict[str, Dict[str, str]] = {}
    notified_uids: List[str] = []
    for student_id, student_name, _roll in missed:
        msg = f"The upload window for '{exam_title}' closed without a submission from {student_name}."
        for parent_user_id in links.get(student_id, []):
            session.add(Notification(
                id=f"notif_{uuid.uuid4().hex[:12]}",
                user_id=parent_user_id,
                type="SUBMISSION_MISSED",
                title="Submission Missed",
                message=msg,
                link_url="/parent/portal",
                is_read=0,
                created_at=now,
            ))
            push_payload_by_uid[parent_user_id] = {
                "title": "Submission Missed",
                "body": msg,
                "url": "/parent/portal",
            }
            notified_uids.append(parent_user_id)
    if notified_uids:
        session.commit()
        for uid in set(notified_uids):
            invalidate_notification_cache(uid)
        _batch_dispatch_webpush(
            session,
            push_payload_by_uid,
            default_title="Submission Missed",
            default_url="/parent/portal",
        )


def _format_score_num(val: Optional[float]) -> str:
    if val is None:
        return "0"
    rounded = round(float(val), 2)
    return str(int(rounded)) if rounded == int(rounded) else f"{rounded:g}"


def background_dispatch_results_published(
    exam_id: str,
    exam_title: str,
    branch_id: Optional[str],
    published_subs_count: int,
    publisher_role: str,
    publisher_id: str,
    target_submission_ids: Optional[List[str]] = None,
):
    """FastAPI BackgroundTask: Dispatches RESULT_PUBLISHED & re-evaluation notifications using ORM."""
    drive_sub_ids: List[str] = []
    try:
        with get_session() as session:
            if _is_prod_c25_scope_in_test(session, branch_id=branch_id, exam_id=exam_id):
                logger.warning("Blocked test-mode results_published dispatch targeting production CATCH 25.")
                return
            if target_submission_ids is not None and len(target_submission_ids) == 0:
                return
            effective_branch_id = branch_id or session.scalar(select(Exam.branch_id).where(Exam.id == exam_id))
            id_join_cond = Submission.student_id == Student.id
            roll_join_cond = (
                func.upper(Submission.roll_number) == func.upper(Student.roll_number)
                if effective_branch_id
                else None
            )
            student_join_cond = (
                or_(id_join_cond, roll_join_cond)
                if roll_join_cond is not None
                else id_join_cond
            )
            branch_scope_cond = (
                or_(id_join_cond, Batch.branch_id == effective_branch_id)
                if effective_branch_id
                else None
            )
            stmt = (
                select(
                    Submission.id.label("submission_id"),
                    Student.user_id,
                    Submission.needs_republish_notification,
                    Submission.previous_published_marks,
                    Submission.previous_published_max_marks,
                    Submission.total_awarded_marks,
                    Submission.max_marks,
                )
                .join(Student, student_join_cond)
                .outerjoin(Batch, Student.batch_id == Batch.id)
                .where(
                    Submission.exam_id == exam_id,
                    Student.user_id.isnot(None),
                    Submission.publication_status == "PUBLISHED"
                )
                .distinct()
            )
            if branch_scope_cond is not None:
                stmt = stmt.where(branch_scope_cond)
            if target_submission_ids is not None:
                stmt = stmt.where(Submission.id.in_(target_submission_ids))
            raw_rows = session.execute(stmt).all()
            allowed_uids = set(
                _filter_non_c25_users_in_test(session, [r.user_id for r in raw_rows if r.user_id])
            )
            students_to_notify = [r for r in raw_rows if r.user_id in allowed_uids]

            if students_to_notify:
                drive_sub_ids = list(dict.fromkeys(r.submission_id for r in students_to_notify if r.submission_id))
                now = get_iso_now()
                default_msg = f"Results for '{exam_title}' have been officially published. Tap to view your score breakdown."
                push_payload_by_uid: Dict[str, Dict[str, str]] = {}
                republished_sub_ids: List[str] = []

                for row in students_to_notify:
                    u_id = row.user_id
                    sub_id = row.submission_id
                    if not u_id:
                        continue
                    link = f"/student/submissions/{sub_id}"
                    is_reeval = bool(row.needs_republish_notification) and row.previous_published_marks is not None
                    if is_reeval:
                        prev_max = row.previous_published_max_marks if row.previous_published_max_marks is not None else row.max_marks
                        before_str = f"{_format_score_num(row.previous_published_marks)}/{_format_score_num(prev_max)}"
                        after_str = f"{_format_score_num(row.total_awarded_marks)}/{_format_score_num(row.max_marks)}"
                        n_title = "Paper Re-evaluated"
                        n_msg = f"Your paper for '{exam_title}' has been re-evaluated. Revised marks: {before_str} -> {after_str}."
                        republished_sub_ids.append(sub_id)
                    else:
                        n_title = "Results Published"
                        n_msg = default_msg

                    session.add(Notification(
                        id=f"notif_{uuid.uuid4().hex[:12]}",
                        user_id=u_id,
                        type="RESULT_PUBLISHED",
                        title=n_title,
                        message=n_msg,
                        link_url=link,
                        is_read=0,
                        created_at=now,
                    ))
                    push_payload_by_uid[u_id] = {
                        "title": n_title,
                        "body": n_msg,
                        "url": link,
                    }

                if republished_sub_ids:
                    from sqlalchemy import update as sql_update
                    session.execute(
                        sql_update(Submission)
                        .where(Submission.id.in_(republished_sub_ids))
                        .values(needs_republish_notification=0)
                    )

                # Commit notifications to database first
                session.commit()
                for row in students_to_notify:
                    invalidate_notification_cache(row.user_id)

                # Dispatch WebPush using 1 single subscription query + bounded 8-worker pool
                _batch_dispatch_webpush(
                    session,
                    push_payload_by_uid,
                    default_title="Results Published",
                    default_body=default_msg,
                    default_url="/overview",
                )

                # Fan out a read-only portal alert to every linked parent (batched, no thread storm).
                try:
                    sub_rows = session.execute(
                        select(
                            Submission.id,
                            Submission.student_id,
                            Submission.roll_number,
                            Submission.student_name,
                            Submission.total_awarded_marks,
                            Submission.max_marks,
                            Submission.percentage,
                        ).where(Submission.id.in_(drive_sub_ids))
                    ).all()
                    roll_list = [(r[2] or "").upper() for r in sub_rows if r[2]]
                    student_id_by_roll: Dict[str, str] = {}
                    if sub_rows and roll_list and effective_branch_id:
                        student_id_by_roll = {
                            (row[1] or "").upper(): row[0]
                            for row in session.execute(
                                select(Student.id, Student.roll_number)
                                .join(Batch, Student.batch_id == Batch.id)
                                .where(
                                    Batch.branch_id == effective_branch_id,
                                    func.upper(Student.roll_number).in_(roll_list),
                                )
                            ).all()
                        }
                    link_map = _parent_user_ids_by_student(
                        session,
                        [r[1] for r in sub_rows if r[1]] + list(student_id_by_roll.values()),
                    )
                    parent_push_payloads: Dict[str, Dict[str, str]] = {}
                    parent_uids_notified: List[str] = []
                    parent_now = get_iso_now()
                    for sub_id, student_row_id, roll, student_name, awarded, max_marks, pct in sub_rows:
                        resolved_student_id = student_row_id or student_id_by_roll.get((roll or "").upper())
                        for parent_user_id in link_map.get(resolved_student_id, []):
                            score_part = (
                                f"scored {awarded}/{max_marks} ({round(float(pct), 1)}%)"
                                if pct is not None
                                else "results are ready"
                            )
                            p_msg = (
                                f"Results Published: {student_name} {score_part} in {exam_title}. "
                                "Tap to view the checked answer sheet."
                            )
                            p_link = f"/parent/submissions/{sub_id}"
                            session.add(Notification(
                                id=f"notif_{uuid.uuid4().hex[:12]}",
                                user_id=parent_user_id,
                                type="RESULT_PUBLISHED",
                                title="Results Published",
                                message=p_msg,
                                link_url=p_link,
                                is_read=0,
                                created_at=parent_now,
                            ))
                            parent_push_payloads[parent_user_id] = {
                                "title": "Results Published",
                                "body": p_msg,
                                "url": p_link,
                            }
                            parent_uids_notified.append(parent_user_id)
                    if parent_uids_notified:
                        session.commit()
                        for p_uid in set(parent_uids_notified):
                            invalidate_notification_cache(p_uid)
                        _batch_dispatch_webpush(
                            session,
                            parent_push_payloads,
                            default_title="Results Published",
                            default_url="/parent/portal",
                        )
                except Exception as parent_err:
                    logger.warning(f"Parent result fan-out skipped: {parent_err}")

            # Notify Root Admin, Branch Manager, and Institute Directors BEFORE Drive sync
            branch_name = get_branch_name(session, branch_id)
            if branch_id and publisher_role == "ROOT_ADMIN":
                notify_branch_managers(
                    cursor=session,
                    branch_id=branch_id,
                    notif_type="RESULT_PUBLISHED",
                    title="Results Published",
                    message=f"Results for '{exam_title}' ({branch_name}) were officially published by Root Admin ({published_subs_count} papers).",
                    link_url=f"/exams/{exam_id}"
                )
            elif branch_id and publisher_role == "BRANCH_MANAGER":
                notify_root_admins(
                    cursor=session,
                    notif_type="RESULT_PUBLISHED",
                    title="Branch Results Published",
                    message=f"Branch '{branch_name}' published results for '{exam_title}' ({published_subs_count} papers).",
                    link_url=f"/exams/{exam_id}",
                    exclude_user_id=publisher_id
                )

            # Notify Institute Directors (single exam-level notification across the institute)
            exam_inst_id = session.scalar(select(Exam.institute_id).where(Exam.id == exam_id))
            if exam_inst_id:
                notify_institute_directors(
                    cursor=session,
                    institute_id=exam_inst_id,
                    notif_type="RESULT_PUBLISHED",
                    title="Exam Results Published",
                    message=f"Results for '{exam_title}' ({branch_name}) have been published ({published_subs_count} papers).",
                    link_url=f"/exams/{exam_id}",
                    exclude_user_id=publisher_id,
                )

        # DB session is now CLOSED before running slow BYOS Google Drive uploads
        if drive_sub_ids:
            try:
                import asyncio
                from backend.app.services.google_drive_service import sync_published_submission_to_google_drive
                for sub_id in drive_sub_ids:
                    try:
                        with get_session() as drive_session:
                            asyncio.run(sync_published_submission_to_google_drive(drive_session, sub_id))
                    except Exception as sync_err:
                        logger.warning(f"BYOS sync skipped for submission {sub_id}: {sync_err}")
            except Exception as byos_err:
                logger.warning(f"BYOS Google Drive archive dispatch encountered an error: {byos_err}")
    except Exception as e:
        logger.error(f"Failed in background_dispatch_results_published: {e}", exc_info=True)
