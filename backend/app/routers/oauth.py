import os
import json
import hmac
import hashlib
import base64
import logging
from typing import Dict, Any, Optional, Tuple
from datetime import datetime, timezone, timedelta
import httpx
from pydantic import BaseModel
from fastapi import APIRouter, HTTPException, Depends, Request, Query, BackgroundTasks, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session
from sqlalchemy import select, func, or_

from backend.app.config import settings
from backend.app.db.session import get_db
from backend.app.db.base import get_iso_now
from backend.app.db.models.auth import User
from backend.app.db.models.tenancy import Student
from backend.app.db.models.byos import GoogleStorageConnection, PublishedDocumentArchive
from backend.app.db.models.grading import Submission
from backend.app.db.models.academic import Exam
from backend.app.services.auth import (
    get_current_user,
    create_access_token,
    invalidate_user_auth_cache,
    _validate_payload_state,
)
from backend.app.services.session_service import create_user_session
from backend.app.services.google_drive_service import (
    get_google_auth_url,
    exchange_code_for_tokens,
    get_google_user_info,
    encrypt_token,
    revoke_google_token_sync,
)
from backend.app.services.email_service import send_security_link_email

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/oauth/google", tags=["Google OAuth & BYOS"])


def _sanitize_frontend_origin(origin: Optional[str]) -> str:
    """Validate OAuth caller origin against trusted custom domains and local dev."""
    default_origin = settings.FRONTEND_URL.rstrip("/")
    if not origin:
        return default_origin
    candidate = origin.strip().rstrip("/")
    allowed = {
        default_origin,
        "https://www.papergradeai.in",
        "https://papergradeai.in",
        "https://papergrade-ai.vercel.app",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    }
    return candidate if candidate in allowed else default_origin


def _sanitize_return_path(return_to: Optional[str], fallback: str = "/settings") -> str:
    """Ensure return_to is a safe internal relative route."""
    if not return_to:
        return fallback
    clean = return_to.strip()
    if clean.startswith("/") and not clean.startswith("//") and "://" not in clean:
        return clean
    return fallback


def _generate_oauth_state(
    mode: str,
    user_id: Optional[str] = None,
    role: Optional[str] = None,
    origin: Optional[str] = None,
    return_to: Optional[str] = None,
) -> str:
    """Generate a tamper-proof state payload signed with HMAC-SHA256."""
    now = int(datetime.now(timezone.utc).timestamp())
    payload = {
        "mode": mode,  # "login", "link", or "byos"
        "uid": user_id or "",
        "role": role or "",
        "origin": _sanitize_frontend_origin(origin),
        "return_to": _sanitize_return_path(return_to, "/settings") if return_to else "",
        "ts": now,
    }
    raw_json = json.dumps(payload, separators=(",", ":"))
    sig = hmac.new(
        settings.JWT_SECRET.encode("utf-8"),
        raw_json.encode("utf-8"),
        hashlib.sha256
    ).hexdigest()[:16]
    state_str = f"{raw_json}|{sig}"
    return base64.urlsafe_b64encode(state_str.encode("utf-8")).decode("utf-8")


def _verify_oauth_state(state_encoded: str) -> Dict[str, Any]:
    """Verify and parse the signed OAuth state."""
    try:
        raw_bytes = base64.urlsafe_b64decode(state_encoded.encode("utf-8"))
        state_str = raw_bytes.decode("utf-8")
        raw_json, sig = state_str.rsplit("|", 1)
        expected_sig = hmac.new(
            settings.JWT_SECRET.encode("utf-8"),
            raw_json.encode("utf-8"),
            hashlib.sha256
        ).hexdigest()[:16]
        if not hmac.compare_digest(sig, expected_sig):
            raise ValueError("Invalid state signature")

        payload = json.loads(raw_json)
        now = int(datetime.now(timezone.utc).timestamp())
        if now - payload.get("ts", 0) > 900:  # 15 minutes TTL
            raise ValueError("OAuth state expired")
        return payload
    except Exception as e:
        logger.warning(f"OAuth state verification failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired OAuth authorization state. Please try again."
        )


def _authenticate_google_login(
    db: Session,
    google_sub: str,
    google_email: str,
    google_picture: Optional[str],
    refresh_token: Optional[str] = None,
    auth_method: str = "GOOGLE_OAUTH",
    request: Optional[Request] = None,
) -> Tuple[Optional[User], Optional[str], Optional[str]]:
    """
    Resolve an authenticated Google identity to an active PaperGrade User,
    update linked metadata/Drive refresh token if provided, and mint a 7-day JWT.
    Returns (user, jwt_token, error_code).
    """
    now = get_iso_now()
    user = db.scalar(select(User).where(User.google_sub == google_sub).limit(1))
    if not user:
        user = db.scalar(
            select(User).where(
                or_(
                    func.lower(User.email) == google_email,
                    func.lower(User.google_email) == google_email,
                )
            ).limit(1)
        )

    if not user:
        conn_match = db.scalar(
            select(GoogleStorageConnection).where(
                or_(
                    GoogleStorageConnection.google_sub == google_sub,
                    func.lower(GoogleStorageConnection.google_email) == google_email,
                )
            ).limit(1)
        )
        if conn_match and conn_match.user_id:
            user = db.scalar(select(User).where(User.id == conn_match.user_id))

    if not user:
        student = db.scalar(
            select(Student).where(func.lower(Student.email) == google_email).limit(1)
        )
        if student and student.user_id:
            user = db.scalar(select(User).where(User.id == student.user_id))

    if not user:
        return None, None, "unregistered_email"

    if user.is_active != 1:
        return None, None, "account_deactivated"

    # Security check: do not silently hijack a user already bound to a different Google Sub
    if user.google_sub and user.google_sub != google_sub:
        return None, None, "google_account_mismatch"

    # Link identity on first login or refresh profile metadata (email/picture)
    user.google_sub = google_sub
    user.google_email = google_email
    if google_picture:
        user.google_picture = google_picture
    if not user.google_linked_at:
        user.google_linked_at = now
    user.last_login_at = now
    user.updated_at = now

    # Update storage connection if Drive refresh_token was included
    if refresh_token:
        enc_token = encrypt_token(refresh_token)
        conn = db.scalar(select(GoogleStorageConnection).where(GoogleStorageConnection.user_id == user.id))
        if not conn:
            conn = GoogleStorageConnection(
                id=f"gconn_{google_sub[:12]}",
                user_id=user.id,
                google_sub=google_sub,
                google_email=google_email,
                encrypted_refresh_token=enc_token,
                is_active=1,
                created_at=now,
            )
            db.add(conn)
        else:
            conn.google_sub = google_sub
            conn.google_email = google_email
            conn.encrypted_refresh_token = enc_token
            conn.is_active = 1
            conn.error_state = None
            conn.updated_at = now

    sess_row = create_user_session(db=db, user=user, auth_method=auth_method, request=request)
    db.commit()
    invalidate_user_auth_cache(user.id)

    token_payload = {
        "sub": user.id,
        "role": user.role,
        "email": user.email or user.google_email or "",
        "full_name": user.full_name or "User",
        "institute_id": user.institute_id,
        "branch_id": user.branch_id,
        "token_version": getattr(user, "token_version", 1) or 1,
        "sid": sess_row.id,
    }
    if user.role == "STUDENT":
        student_info = db.scalar(
            select(Student)
            .where(Student.user_id == user.id)
            .order_by(Student.claimed_at.desc())
            .limit(1)
        )
        if student_info:
            token_payload["student_id"] = student_info.id
            token_payload["roll_number"] = student_info.roll_number

    token = create_access_token(token_payload)
    return user, token, None


class GoogleIdTokenRequest(BaseModel):
    credential: str


@router.get("/config")
def get_google_client_config():
    """Return public Google OAuth Client ID so the frontend can render Google Identity Services."""
    client_id = (settings.GOOGLE_CLIENT_ID or "").strip()
    return {
        "enabled": bool(client_id),
        "client_id": client_id if client_id else None,
    }


@router.post("/verify-id-token")
async def verify_google_id_token(
    body: GoogleIdTokenRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Verify a Google Identity Services (GIS) ID Token JWT returned by renderButton / One Tap,
    resolve the PaperGrade user account, and mint a 7-day JWT session token in-page.
    """
    credential = (body.credential or "").strip()
    if not credential:
        raise HTTPException(status_code=400, detail="Missing Google ID token credential.")

    client_id = (settings.GOOGLE_CLIENT_ID or "").strip()
    if not client_id:
        raise HTTPException(status_code=503, detail="Google Sign-In is not configured on this server.")

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                "https://oauth2.googleapis.com/tokeninfo",
                params={"id_token": credential},
            )
        if resp.status_code != 200:
            logger.warning(f"Google tokeninfo verification failed: {resp.status_code} {resp.text}")
            raise HTTPException(status_code=401, detail="Invalid or expired Google credential. Please try again.")
        info = resp.json()
    except HTTPException:
        raise
    except Exception as net_err:
        logger.error(f"Google tokeninfo network error: {net_err}")
        raise HTTPException(status_code=502, detail="Could not verify Google credential. Check your network.")

    if info.get("aud") != client_id:
        logger.warning(f"Google ID token audience mismatch: expected {client_id}, got {info.get('aud')}")
        raise HTTPException(status_code=401, detail="Google credential audience mismatch.")

    if info.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
        raise HTTPException(status_code=401, detail="Untrusted Google credential issuer.")

    if str(info.get("email_verified", "")).lower() != "true":
        raise HTTPException(
            status_code=403,
            detail="Your Google account email is not verified. Please use a verified Google account.",
        )

    google_sub = (info.get("sub") or "").strip()
    google_email = (info.get("email") or "").lower().strip()
    google_picture = info.get("picture")
    if not google_sub or not google_email:
        raise HTTPException(status_code=401, detail="Incomplete Google identity payload.")

    user, token, err_code = _authenticate_google_login(
        db=db,
        google_sub=google_sub,
        google_email=google_email,
        google_picture=google_picture,
        auth_method="GOOGLE_GIS",
        request=request,
    )

    if err_code == "unregistered_email":
        raise HTTPException(
            status_code=404,
            detail=f"No account found matching {google_email}. Please activate your account first or link Google inside Account Settings.",
        )
    if err_code == "account_deactivated":
        raise HTTPException(
            status_code=403,
            detail="This account has been deactivated. Please contact your branch administrator.",
        )
    if err_code == "google_account_mismatch":
        raise HTTPException(
            status_code=409,
            detail="This PaperGrade account is already linked to a different Google account. Please sign in with that linked Google account or use your password.",
        )

    if not user or not token:
        raise HTTPException(status_code=500, detail="Could not complete Google authentication.")

    return {
        "status": "success",
        "access_token": token,
        "role": user.role,
        "full_name": user.full_name or "User",
        "branch_id": user.branch_id or "",
        "institute_id": user.institute_id or "",
        "google_email": google_email,
        "google_picture": google_picture or "",
    }


@router.get("/authorize")
def authorize_google(
    request: Request,
    mode: str = Query("login", pattern="^(login|link|byos)$"),
    role: Optional[str] = Query(None),
    user_token: Optional[str] = Query(None),
    origin: Optional[str] = Query(None),
    return_to: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """
    Initiates Google OAuth 2.0 flow.
    - mode='login': 1-click Google Sign-In (openid, email, profile).
    - mode='link': Links Google account & avatar to an existing logged-in user (openid, email, profile).
    - mode='byos': Links Google account AND connects Google Drive (drive.file) for an existing user.
    """
    if not settings.GOOGLE_CLIENT_ID:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google OAuth is not configured on this server. Missing GOOGLE_CLIENT_ID.",
        )

    uid = None
    if mode in ("byos", "link"):
        auth_header = (request.headers.get("authorization") or "").strip()
        bearer_token = (
            auth_header[7:].strip()
            if auth_header.lower().startswith("bearer ")
            else None
        )
        link_token = bearer_token or user_token
        if not link_token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication token required to link your Google account.",
            )
        try:
            from backend.app.services.auth import decode_access_token
            payload = decode_access_token(link_token)
            _validate_payload_state(payload)
            uid = payload.get("sub")
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid session token for Google account linking.",
            )
        if mode == "byos":
            from backend.app.services.institute_settings_service import (
                get_institute_settings,
                resolve_institute_id_for_user,
            )

            inst_id = resolve_institute_id_for_user(db, payload)
            if not get_institute_settings(inst_id, db=db).byos_google_drive_enabled:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Google Drive archival is disabled by your institute.",
                )

    state = _generate_oauth_state(mode=mode, user_id=uid, role=role, origin=origin, return_to=return_to)
    auth_url = get_google_auth_url(state=state, mode=mode)
    return {"status": "success", "authorization_url": auth_url}


@router.get("/callback")
async def google_oauth_callback(
    request: Request,
    background_tasks: BackgroundTasks,
    code: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """
    Receives authorization code from Google OAuth 2.0 consent screen,
    exchanges code for tokens, and routes according to mode ('login', 'link', or 'byos').
    """
    frontend_base = settings.FRONTEND_URL.rstrip("/")

    if state:
        try:
            state_data = _verify_oauth_state(state)
            frontend_base = _sanitize_frontend_origin(state_data.get("origin"))
        except HTTPException:
            state_data = {}
    else:
        state_data = {}

    if error:
        logger.warning(f"Google OAuth consent denied or error: {error}")
        return_path = _sanitize_return_path(state_data.get("return_to"), "/settings") if state_data.get("mode") in ("byos", "link") else "/auth/login"
        err_key = "byos_error" if state_data.get("mode") in ("byos", "link") else "oauth_error"
        return RedirectResponse(url=f"{frontend_base}{return_path}?{err_key}={error}")

    if not code or not state or not state_data:
        return RedirectResponse(url=f"{frontend_base}/auth/login?oauth_error=missing_parameters")

    mode = state_data.get("mode", "login")
    user_id = state_data.get("uid")
    return_to = _sanitize_return_path(state_data.get("return_to"), "/settings")

    try:
        # 1. Exchange code for tokens
        token_data = await exchange_code_for_tokens(code)
        access_token = token_data.get("access_token")
        refresh_token = token_data.get("refresh_token")

        # 2. Get user profile
        user_info = await get_google_user_info(access_token)
        google_sub = user_info.get("sub")
        google_email = (user_info.get("email") or "").strip().lower()
        google_picture = user_info.get("picture")
        email_verified = bool(user_info.get("email_verified"))

        if not google_sub or not google_email:
            return RedirectResponse(url=f"{frontend_base}/auth/login?oauth_error=profile_retrieval_failed")

        if not email_verified:
            target = return_to if mode in ("byos", "link") else "/auth/login"
            err_key = "byos_error" if mode in ("byos", "link") else "oauth_error"
            return RedirectResponse(url=f"{frontend_base}{target}?{err_key}=email_not_verified")

        now = get_iso_now()

        # 3a. Mode: LINK / BYOS (Connect Google Identity or Google Drive for existing user)
        if mode in ("byos", "link"):
            if not user_id:
                return RedirectResponse(url=f"{frontend_base}{return_to}?byos_error=missing_user")

            user = db.scalar(select(User).where(User.id == user_id))
            if not user:
                return RedirectResponse(url=f"{frontend_base}{return_to}?byos_error=user_not_found")

            # Prevent linking a Google account that already belongs to another PaperGrade user
            existing_sub_user = db.scalar(
                select(User).where(
                    or_(
                        User.google_sub == google_sub,
                        func.lower(User.email) == google_email,
                        func.lower(User.google_email) == google_email,
                    ),
                    User.id != user.id,
                )
            )
            if existing_sub_user:
                from urllib.parse import urlencode
                err_params = urlencode({
                    "byos_error": "already_linked_elsewhere",
                    "email": google_email,
                    "existing_role": existing_sub_user.role,
                })
                return RedirectResponse(url=f"{frontend_base}{return_to}?{err_params}")

            # Link Google sub, email & picture to User
            user.google_sub = google_sub
            user.google_email = google_email
            user.google_picture = google_picture
            user.google_linked_at = now
            user.updated_at = now

            if mode == "byos":
                from backend.app.services.institute_settings_service import (
                    get_institute_settings,
                    resolve_institute_id_for_user,
                )

                cb_inst_id = resolve_institute_id_for_user(
                    db,
                    {
                        "sub": user.id,
                        "institute_id": user.institute_id,
                        "branch_id": user.branch_id,
                    },
                )
                if not get_institute_settings(cb_inst_id, db=db).byos_google_drive_enabled:
                    return RedirectResponse(url=f"{frontend_base}{return_to}?byos_error=disabled")
                conn = db.scalar(select(GoogleStorageConnection).where(GoogleStorageConnection.user_id == user.id))
                if refresh_token:
                    enc_token = encrypt_token(refresh_token)
                    if not conn:
                        conn = GoogleStorageConnection(
                            id=f"gconn_{google_sub[:12]}",
                            user_id=user.id,
                            google_sub=google_sub,
                            google_email=google_email,
                            encrypted_refresh_token=enc_token,
                            is_active=1,
                            backfill_pending=1,
                            created_at=now,
                        )
                        db.add(conn)
                    else:
                        conn.google_sub = google_sub
                        conn.google_email = google_email
                        conn.encrypted_refresh_token = enc_token
                        conn.is_active = 1
                        conn.backfill_pending = 1
                        conn.error_state = None
                        conn.updated_at = now
                elif conn and conn.google_sub == google_sub and conn.encrypted_refresh_token:
                    # Google omitted refresh_token on re-consent; reactivate existing vault token
                    conn.google_email = google_email
                    conn.is_active = 1
                    conn.backfill_pending = 1
                    conn.error_state = None
                    conn.updated_at = now
                else:
                    db.commit()
                    invalidate_user_auth_cache(user.id)
                    return RedirectResponse(url=f"{frontend_base}{return_to}?byos_error=missing_refresh_token")

            db.commit()
            invalidate_user_auth_cache(user.id)

            from backend.app.services.institute_settings_service import (
                get_institute_settings,
                resolve_institute_id_for_branch,
            )

            user_inst_id = user.institute_id or resolve_institute_id_for_branch(db, user.branch_id)
            if get_institute_settings(user_inst_id, db=db).transactional_emails_enabled:
                background_tasks.add_task(
                    send_security_link_email,
                    to_email=user.email,
                    recipient_name=user.full_name or "User",
                    linked_google_email=google_email,
                    link_mode=mode,
                )

            query_suffix = "byos=connected" if mode == "byos" else "google_linked=1"
            return RedirectResponse(url=f"{frontend_base}{return_to}?{query_suffix}")

        # 3b. Mode: Login (1-Click Google Sign-In)
        user, token, err_code = _authenticate_google_login(
            db=db,
            google_sub=google_sub,
            google_email=google_email,
            google_picture=google_picture,
            refresh_token=refresh_token,
            auth_method="GOOGLE_OAUTH",
            request=request,
        )

        if err_code == "unregistered_email":
            from urllib.parse import urlencode
            err_params = urlencode({"oauth_error": "unregistered_email", "email": google_email})
            return RedirectResponse(url=f"{frontend_base}/auth/login?{err_params}")

        if err_code == "account_deactivated":
            return RedirectResponse(url=f"{frontend_base}/auth/login?oauth_error=account_deactivated")

        if err_code == "google_account_mismatch":
            from urllib.parse import urlencode
            err_params = urlencode({"oauth_error": "google_account_mismatch", "email": google_email})
            return RedirectResponse(url=f"{frontend_base}/auth/login?{err_params}")

        # Redirect user back to their exact frontend origin with user metadata
        from urllib.parse import urlencode
        query_params = {
            "oauth_token": token,
            "role": user.role,
            "name": user.full_name or "User",
            "branch_id": user.branch_id or "",
            "institute_id": user.institute_id or "",
            "google_email": google_email,
            "google_picture": google_picture or "",
        }
        # Preserve a deep-link destination (e.g. /settings#google-drive) through
        # the full-redirect Google sign-in fallback.
        login_return_to = (state_data.get("return_to") or "").strip()
        if mode == "login" and login_return_to:
            query_params["redirect"] = login_return_to
        return RedirectResponse(
            url=f"{frontend_base}/auth/login?{urlencode(query_params)}"
        )

    except Exception as e:
        logger.error(f"Google OAuth processing error: {e}", exc_info=True)
        return RedirectResponse(url=f"{frontend_base}/auth/login?oauth_error=processing_error")


@router.get("/status")
def get_google_connection_status(
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Returns current user's Google Drive BYOS connection status."""
    uid = current_user.get("sub")
    user = db.scalar(select(User).where(User.id == uid))
    if not user:
        raise HTTPException(status_code=404, detail="User account not found.")

    conn = db.scalar(
        select(GoogleStorageConnection).where(
            GoogleStorageConnection.user_id == uid,
            GoogleStorageConnection.is_active == 1,
        )
    )

    from backend.app.services.institute_settings_service import (
        get_institute_settings,
        resolve_institute_id_for_user,
    )

    inst_id = resolve_institute_id_for_user(db, current_user)
    byos_enabled = get_institute_settings(inst_id, db=db).byos_google_drive_enabled

    return {
        "is_connected": (conn is not None) and byos_enabled,
        "byos_enabled": byos_enabled,
        "google_email": conn.google_email if conn else user.google_email,
        "google_picture": user.google_picture,
        "last_sync_at": conn.last_sync_at if conn else None,
        "error_state": conn.error_state if conn else None,
    }


@router.post("/disconnect")
def disconnect_google_connection(
    unlink_identity: bool = Query(False),
    background_tasks: BackgroundTasks = None,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Disconnects user Google Drive storage (and optionally unlinks Google sign-in identity),
    while revoking the underlying OAuth grant upstream at Google without invalidating the active JWT session.
    """
    uid = current_user.get("sub")
    now = get_iso_now()
    conn = db.scalar(
        select(GoogleStorageConnection).where(GoogleStorageConnection.user_id == uid)
    )
    enc_token_to_revoke = None
    if conn:
        enc_token_to_revoke = conn.encrypted_refresh_token
        if unlink_identity:
            db.delete(conn)
        else:
            conn.encrypted_refresh_token = ""
            conn.is_active = 0
            conn.updated_at = now

    if unlink_identity:
        user = db.scalar(select(User).where(User.id == uid))
        if user:
            user.google_sub = None
            user.google_email = None
            user.google_picture = None
            user.google_linked_at = None
            user.updated_at = now

    db.commit()
    invalidate_user_auth_cache(uid)

    if enc_token_to_revoke:
        if background_tasks is not None:
            background_tasks.add_task(revoke_google_token_sync, enc_token_to_revoke)
        else:
            revoke_google_token_sync(enc_token_to_revoke)

    return {
        "status": "success",
        "message": "Google account unlinked and consent revoked successfully." if unlink_identity else "Google Drive connection removed and consent revoked successfully.",
    }


@router.get("/storage-quota")
async def get_google_storage_quota(
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """Fetches live Google Drive storage quota and near-full status."""
    import asyncio
    from backend.app.db.session import get_session

    uid = current_user.get("sub")

    def _load_conn_creds() -> Tuple[Optional[str], Optional[str], bool]:
        from backend.app.services.institute_settings_service import (
            get_institute_settings,
            resolve_institute_id_for_user,
        )

        with get_session() as session:
            inst_id = resolve_institute_id_for_user(session, current_user)
            if not get_institute_settings(inst_id, db=session).byos_google_drive_enabled:
                return (None, None, True)
            row = session.execute(
                select(GoogleStorageConnection.encrypted_refresh_token, GoogleStorageConnection.google_email).where(
                    GoogleStorageConnection.user_id == uid,
                    GoogleStorageConnection.is_active == 1,
                )
            ).first()
            return (row[0], row[1], False) if row else (None, None, False)

    enc_token, google_email, byos_disabled = await asyncio.to_thread(_load_conn_creds)
    if byos_disabled:
        return {"is_connected": False, "byos_disabled": True}
    if not enc_token:
        return {"is_connected": False}

    try:
        from backend.app.services.google_drive_service import get_google_drive_storage_quota
        quota_data = await get_google_drive_storage_quota(enc_token)
        return {
            "is_connected": True,
            "google_email": google_email,
            **quota_data,
        }
    except Exception as e:
        logger.error(f"Failed to query Google Drive storage quota for user {uid}: {e}")
        return {
            "is_connected": True,
            "google_email": google_email,
            "error": "Failed to fetch storage quota",
        }


@router.post("/sync-submission/{submission_id}")
async def sync_single_submission_to_google_drive(
    submission_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    On-demand manual sync of a graded submission PDF to the student's personal Google Drive.
    1. Validates ownership (student owns submission or staff/admin).
    2. Checks if an exported archive copy already exists.
    3. If not, triggers upload and returns Google Drive web_view_link.
    """
    uid = current_user.get("sub")
    role = current_user.get("role")

    sub = db.scalar(select(Submission).where(Submission.id == submission_id))
    if not sub:
        raise HTTPException(status_code=404, detail="Submission not found.")

    from backend.app.services.institute_settings_service import get_institute_settings

    exam_inst_id = db.scalar(select(Exam.institute_id).where(Exam.id == sub.exam_id))
    if not get_institute_settings(exam_inst_id, db=db).byos_google_drive_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Google Drive archival is disabled by your institute.",
        )

    target_user_id = uid
    if role == "STUDENT":
        student = db.scalar(select(Student).where(Student.id == sub.student_id))
        if not student or student.user_id != uid:
            raise HTTPException(status_code=403, detail="You can only sync your own examination papers.")
        target_user_id = student.user_id
    elif role == "PARENT":
        from backend.app.db.models import ParentStudent
        link = db.scalar(
            select(ParentStudent)
            .where(ParentStudent.parent_user_id == uid)
            .where(ParentStudent.student_id == sub.student_id)
            .where(ParentStudent.is_active == 1)
        )
        if not link:
            raise HTTPException(status_code=403, detail="You can only sync your linked child's examination papers.")
        target_user_id = uid
    else:
        from backend.app.services.authorization import verify_submission_tenancy
        verify_submission_tenancy(submission_id, current_user, db)
        if sub.student_id:
            st = db.scalar(select(Student).where(Student.id == sub.student_id))
            if st and st.user_id:
                target_user_id = st.user_id

    # Check publication status
    exam = db.scalar(select(Exam).where(Exam.id == sub.exam_id))
    is_pub = bool(
        sub.publication_status == "PUBLISHED"
        or (exam and (exam.is_published == 1 or exam.status == "PUBLISHED" or exam.lifecycle_status == "PUBLISHED"))
    )
    if not is_pub:
        raise HTTPException(
            status_code=400,
            detail="This exam evaluation is not yet officially published. Only published results can be archived to Google Drive.",
        )

    # Check if student has connected Google Drive
    conn = db.scalar(
        select(GoogleStorageConnection).where(
            GoogleStorageConnection.user_id == target_user_id,
            GoogleStorageConnection.is_active == 1,
        )
    )
    if not conn:
        raise HTTPException(
            status_code=400,
            detail="Google Drive is not connected. Please connect your Google Drive first from Account Settings.",
        )

    # Perform sync (also verifies existing Drive file is intact and not trashed)
    from backend.app.services.google_drive_service import sync_published_submission_to_google_drive
    try:
        res = await sync_published_submission_to_google_drive(db, submission_id, raise_on_error=True)
        if not res or res.get("status") != "success":
            raise HTTPException(status_code=500, detail="Failed to sync submission to Google Drive.")

        already = bool(res.get("already_exists"))
        return {
            "status": "already_synced" if already else "synced",
            "message": "Exam paper is already backed up to your Google Drive." if already else "Exam paper successfully backed up to Google Drive.",
            "web_view_link": res.get("web_view_link"),
            "archive_status": "EXPORTED",
        }
    except Exception as e:
        err_msg = str(e)
        if "storageQuotaExceeded" in err_msg or "quota" in err_msg.lower():
            raise HTTPException(
                status_code=403,
                detail="Google Drive storage quota exceeded. Please free up space in your Google Drive and try again.",
            )
        if "not enabled" in err_msg or "drive.googleapis.com" in err_msg:
            raise HTTPException(
                status_code=503,
                detail=err_msg,
            )
        if "authorization is missing or expired" in err_msg.lower():
            raise HTTPException(
                status_code=401,
                detail=err_msg,
            )
        logger.error(f"Manual Drive sync error for submission {submission_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to sync to Google Drive: {err_msg}")
