import os
import time
import json
import logging
import random
import uuid
import threading
from typing import Optional, Dict, Any, Tuple, List, Callable, Union
from pathlib import Path
from google import genai
from google.genai import types

from backend.app.config import REALTIME_ENGINE_AI_GATEWAY, settings
from backend.app.db.session import get_session
from backend.app.db.base import get_iso_now
from backend.app.db.models import ApiUsageEvent
from backend.app.schemas import (
    ExamRubricExtractionResult,
    StudentGradingExtractionResult,
    CompactStudentGradingResult,
    CompactGradedAnswer,
    CompactCriterionScore,
    QwenCompactStudentGradingResult,
    LandscapeOrientationResult,
    RubricQuestion,
    RubricCriterion,
    GradedAnswerItem,
    AnswerRegionItem,
    CriterionScoreItem,
    SingleAnswerReevaluationResult,
)
from backend.app.gemini.pricing import (
    calculate_paid_equivalent_cost,
    realtime_pricing_version,
)
from backend.app.gemini.prompts import (
    RUBRIC_EXTRACTION_SYSTEM_INSTRUCTION,
    STUDENT_GRADING_SYSTEM_INSTRUCTION,
    STUDENT_GRADING_COMPACT_OUTPUT_INSTRUCTION,
    QWEN_GRADING_COMPACT_OUTPUT_INSTRUCTION,
    SECONDARY_REEVALUATION_SYSTEM_INSTRUCTION,
    build_rubric_extraction_prompt,
    build_student_grading_prompt,
    build_secondary_reevaluation_prompt,
)


from backend.app.gemini.ai_gateway import AiGatewayClient


class AllGeminiKeysExhaustedError(RuntimeError):
    """Raised when all configured Gemini API keys have exhausted their quota / rate limits."""
    pass


logger = logging.getLogger(__name__)


def is_rate_or_quota_error(e: Exception) -> bool:
    code = getattr(e, "code", None)
    err_str = str(e).lower()
    if code in (429, 503):
        return True
    if "429" in err_str or "resource_exhausted" in err_str or "quota" in err_str:
        return True
    if "503" in err_str or "unavailable" in err_str or "high demand" in err_str:
        return True
    return False


def is_deadline_or_timeout_error(e: Exception) -> bool:
    """Identify transient provider/transport deadlines that should fail over."""
    code = getattr(e, "code", None)
    err_str = str(e).lower()
    return (
        code == 504
        or "504" in err_str
        or "deadline_exceeded" in err_str
        or "deadline expired" in err_str
        or "timed out" in err_str
        or "timeout" in err_str
    )


def is_auth_or_revoked_key_error(e: Exception) -> bool:
    code = getattr(e, "code", None)
    err_str = str(e).lower()
    if code in (400, 401, 403):
        return any(term in err_str for term in ("leaked", "permission_denied", "api key not valid", "api_key_invalid", "forbidden"))
    return False


class GeminiGradingClient:
    def __init__(self):
        self.candidate_models = self._candidate_models(
            settings.GEMINI_GRADING_MODEL_OVERRIDE,
            settings.GEMINI_MODEL,
            getattr(settings, "GEMINI_FALLBACK_MODEL_1", "gemini-3.6-flash"),
            getattr(settings, "GEMINI_FALLBACK_MODEL_2", "gemini-3.5-flash"),
            settings.ENVIRONMENT,
        )
        self.model_name = self.candidate_models[0]
        self._model_cooldown_until: Dict[str, float] = {}
        self._key_cooldown_until: Dict[Tuple[str, str], float] = {}

        self._keys = settings.configured_api_keys
        self._current_key_idx = 0
        self._key_lock = threading.Lock()
        self._key_offsets: Dict[int, int] = {}
        self._clients: Dict[str, genai.Client] = {}
        self._http_options = types.HttpOptions(timeout=settings.GEMINI_REQUEST_TIMEOUT_MS)
        for k in self._keys:
            try:
                self._clients[k] = genai.Client(api_key=k, http_options=self._http_options)
            except Exception as e:
                print(f"[GeminiClient] Error initializing client for key {k[:6]}...: {e}")

        # Google Cloud Paid Vertex AI Client
        self._gcp_client: Optional[genai.Client] = None
        self._init_gcp_paid_client()
        self._ai_gateway = AiGatewayClient()

    @staticmethod
    def _candidate_models(
        model_override: str,
        primary: str,
        fallback_1: str,
        fallback_2: str,
        environment: str,
    ) -> List[str]:
        if model_override:
            if environment.lower() in ("prod", "production"):
                raise ValueError("GEMINI_GRADING_MODEL_OVERRIDE is only permitted outside production.")
            return [model_override]

        # Canonical Flash Cascade: 3.8 Flash -> 3.6 Flash -> 3.5 Flash
        primary_model = primary if ("lite" not in primary.lower() and "1.5" not in primary) else "gemini-3.8-flash"
        raw_cascade = [
            primary_model,
            fallback_1,
            fallback_2,
            "gemini-3.8-flash",
            "gemini-3.6-flash",
            "gemini-3.5-flash",
        ]
        models = list(
            dict.fromkeys(
                model for model in raw_cascade
                if model and "lite" not in model.lower() and "1.5" not in model
            )
        )
        return models or ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash"]

    def _init_gcp_paid_client(self):
        try:
            from google.oauth2 import service_account
            sa_data = None
            if settings.GCP_SERVICE_ACCOUNT_JSON:
                sa_data = json.loads(settings.GCP_SERVICE_ACCOUNT_JSON)
            elif settings.GCP_SERVICE_ACCOUNT_PATH.exists():
                with open(settings.GCP_SERVICE_ACCOUNT_PATH, "r", encoding="utf-8") as f:
                    sa_data = json.load(f)

            if sa_data:
                creds = service_account.Credentials.from_service_account_info(
                    sa_data,
                    scopes=["https://www.googleapis.com/auth/cloud-platform"]
                )
                self._gcp_client = genai.Client(
                    vertexai=True,
                    project=settings.GCP_PROJECT_ID or sa_data.get("project_id"),
                    location=settings.GCP_LOCATION or "global",
                    credentials=creds,
                    http_options=self._http_options,
                )
                print(f"[GeminiClient] GCP Paid Vertex AI client initialized for project: {sa_data.get('project_id')}")
        except Exception as e:
            print(f"[GeminiClient] Note: GCP Vertex AI paid client init deferred/pending: {e}")

    @property
    def is_gcp_paid_live(self) -> bool:
        return self._gcp_client is not None

    def test_gcp_paid_connection(self, test_all: bool = False) -> Dict[str, Any]:
        """
        Executes an immediate live test ping through the Google Cloud Paid Vertex AI engine.
        Every attempt, duration, token count, and exact error code is logged to the DB ledger and server logs.
        """
        if not self._gcp_client:
            return {
                "success": False,
                "error_code": "NOT_CONFIGURED",
                "http_status": 500,
                "message": "GCP Paid Service Account is not configured or failed to initialize.",
                "duration_ms": 0,
                "event_id": ""
            }

        start_time = time.time()
        candidate_models = list(
            dict.fromkeys([*self.candidate_models, "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash"])
        )
        attempts: List[Dict[str, Any]] = []
        first_success: Optional[Dict[str, Any]] = None
        last_error: Optional[Exception] = None
        last_event_id = ""

        for model_name in candidate_models:
            attempt_start = time.time()
            try:
                response = self._gcp_client.models.generate_content(
                    model=model_name,
                    contents="PaperGrade AI diagnostic ping. Respond with 'GCP Vertex AI Online'."
                )
                attempt_ms = int((time.time() - attempt_start) * 1000)
                in_tok = response.usage_metadata.prompt_token_count if response.usage_metadata else None
                out_tok = response.usage_metadata.candidates_token_count if response.usage_metadata else None
                tot_tok = response.usage_metadata.total_token_count if response.usage_metadata else None

                event_id = self._record_usage_event(
                    exam_id=None,
                    batch_id=None,
                    submission_id=None,
                    request_purpose="GCP_PAID_DIAGNOSTIC_PING",
                    duration_ms=attempt_ms,
                    success=True,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    total_tokens=tot_tok,
                    http_status=200,
                    model_name=model_name,
                    api_key="GCP_PAID"
                )
                result_entry = {
                    "success": True,
                    "message": response.text or "GCP Vertex AI Online",
                    "model_used": model_name,
                    "duration_ms": attempt_ms,
                    "input_tokens": in_tok,
                    "output_tokens": out_tok,
                    "event_id": event_id,
                }
                attempts.append(result_entry)
                if first_success is None:
                    first_success = result_entry
                if not test_all:
                    return {**result_entry, "attempts": attempts}
            except Exception as e:
                last_error = e
                attempt_ms = int((time.time() - attempt_start) * 1000)
                err_code = type(e).__name__
                http_status = getattr(e, "code", 500) if hasattr(e, "code") else 500
                err_msg = str(e)
                last_event_id = self._record_usage_event(
                    exam_id=None,
                    batch_id=None,
                    submission_id=None,
                    request_purpose="GCP_PAID_DIAGNOSTIC_PING",
                    duration_ms=attempt_ms,
                    success=False,
                    http_status=http_status,
                    error_code=f"{err_code}: {err_msg[:120]}",
                    model_name=model_name,
                    api_key="GCP_PAID"
                )
                attempts.append({
                    "success": False,
                    "model_used": model_name,
                    "error_code": err_code,
                    "http_status": http_status,
                    "message": err_msg[:300],
                    "duration_ms": attempt_ms,
                    "event_id": last_event_id,
                })
                continue

        if first_success is not None:
            total_ms = int((time.time() - start_time) * 1000)
            return {**first_success, "total_duration_ms": total_ms, "attempts": attempts}

        duration_ms = int((time.time() - start_time) * 1000)
        err_code = type(last_error).__name__ if last_error else "UnknownError"
        http_status = getattr(last_error, "code", 500) if hasattr(last_error, "code") else 500
        err_msg = str(last_error) if last_error else "Failed to contact Vertex AI"

        return {
            "success": False,
            "error_code": err_code,
            "http_status": http_status,
            "message": err_msg,
            "duration_ms": duration_ms,
            "event_id": last_event_id,
            "attempts": attempts,
        }

    def get_active_models(self) -> List[str]:
        now = time.time()
        with self._key_lock:
            active = [m for m in self.candidate_models if self._model_cooldown_until.get(m, 0) <= now]
            return active if active else self.candidate_models

    def mark_key_exhausted_for_model(self, api_key: str, model_name: str, cooldown_seconds: float = 120.0):
        with self._key_lock:
            self._key_cooldown_until[(api_key, model_name)] = time.time() + cooldown_seconds

    def quarantine_key(self, api_key: str, reason: str = ""):
        with self._key_lock:
            now = time.time()
            for m in self.candidate_models:
                self._key_cooldown_until[(api_key, m)] = now + 86400 * 30  # 30-day quarantine
            print(f"[GeminiClient] CRITICAL: Key {self.mask_key(api_key)} QUARANTINED (revoked/leaked). Reason: {reason}")

    def mark_model_cooldown(self, model_name: str, cooldown_seconds: float = 180.0):
        with self._key_lock:
            self._model_cooldown_until[model_name] = time.time() + cooldown_seconds
            print(f"[GeminiClient] Model '{model_name}' placed on cooldown for {int(cooldown_seconds)}s across all keys.")

    def clear_model_cooldown(self, model_name: str, api_key: Optional[str] = None):
        with self._key_lock:
            self._model_cooldown_until.pop(model_name, None)
            if api_key:
                self._key_cooldown_until.pop((api_key, model_name), None)

    @property
    def is_live(self) -> bool:
        # The AI Gateway is a first-class engine: with the gateway enabled and no
        # Gemini key left in the pool, grading must still run live.
        return (
            len(self._clients) > 0
            or self._gcp_client is not None
            or (settings.AI_GATEWAY_ENABLED and self._ai_gateway.is_configured)
        )

    @property
    def active_key_count(self) -> int:
        return len(self._keys)

    def get_current_client(self, worker_id: int = 0, model_name: Optional[str] = None) -> Tuple[str, genai.Client]:
        if not self._keys:
            raise RuntimeError("No Gemini API keys configured.")
        with self._key_lock:
            offset = self._key_offsets.get(worker_id, 0)
            now = time.time()
            chosen_idx: Optional[int] = None

            if model_name:
                for step in range(len(self._keys)):
                    idx = (worker_id + offset + step) % len(self._keys)
                    k = self._keys[idx]
                    if self._key_cooldown_until.get((k, model_name), 0) <= now:
                        chosen_idx = idx
                        self._key_offsets[worker_id] = (idx - worker_id) % len(self._keys)
                        break
                if chosen_idx is None:
                    raise AllGeminiKeysExhaustedError(
                        f"All {len(self._keys)} configured Gemini API keys are cooled down or quarantined for model '{model_name}'."
                    )
            else:
                chosen_idx = (worker_id + offset) % len(self._keys)

            active_key = self._keys[chosen_idx]
            if active_key not in self._clients:
                self._clients[active_key] = genai.Client(api_key=active_key, http_options=self._http_options)
            return active_key, self._clients[active_key]

    def rotate_to_next_key(self, worker_id: int = 0, reason: str = "") -> str:
        if len(self._keys) <= 1:
            return self._keys[0] if self._keys else ""
        with self._key_lock:
            old_offset = self._key_offsets.get(worker_id, 0)
            self._key_offsets[worker_id] = old_offset + 1
            old_idx = (worker_id + old_offset) % len(self._keys)
            new_idx = (worker_id + old_offset + 1) % len(self._keys)
            new_key = self._keys[new_idx]
            masked_old = self._keys[old_idx][:6] + "..." + self._keys[old_idx][-4:]
            masked_new = new_key[:6] + "..." + new_key[-4:]
            if "Round-robin" not in reason:
                print(f"[GeminiClient] Worker #{worker_id} key failover: #{old_idx + 1} ({masked_old}) -> #{new_idx + 1} ({masked_new}). Reason: {reason}")
            return new_key

    def mask_key(self, api_key: Optional[str]) -> str:
        if not api_key:
            return "default"
        if api_key.startswith("AI_GATEWAY"):
            return "AI Gateway (vercel)"
        if api_key.startswith("GCP_PAID") or api_key == "GCP_PAID":
            proj = settings.GCP_PROJECT_ID
            short_proj = f"{proj[:15]}..." if len(proj) > 15 else proj
            return f"GCP Paid ({short_proj})"
        try:
            key_idx = self._keys.index(api_key) + 1
        except ValueError:
            key_idx = "?"
        masked = f"{api_key[:6]}...{api_key[-4:]}" if len(api_key) > 10 else "***"
        gcp_paid_target = getattr(settings, "GCP_PAID_API_KEY", "")
        if gcp_paid_target and api_key == gcp_paid_target:
            return f"Key #{key_idx} [GCP Paid] ({masked})"
        return f"Key #{key_idx} ({masked})"

    def _record_usage_event(
        self,
        exam_id: Optional[str],
        batch_id: Optional[str],
        submission_id: Optional[str],
        request_purpose: str,
        duration_ms: int,
        success: bool,
        input_tokens: Optional[int] = None,
        output_tokens: Optional[int] = None,
        total_tokens: Optional[int] = None,
        cached_tokens: Optional[int] = None,
        thinking_tokens: Optional[int] = None,
        page_count: Optional[int] = None,
        file_size_bytes: Optional[int] = None,
        http_status: Optional[int] = None,
        error_code: Optional[str] = None,
        retry_attempt: int = 0,
        is_mock: bool = False,
        model_name: Optional[str] = None,
        api_key: Optional[str] = None,
        actual_cost_usd: Optional[float] = None
    ) -> str:
        actual_model = model_name or self.model_name
        masked_key = self.mask_key(api_key) if api_key else "default"
        gcp_paid_key = getattr(settings, "GCP_PAID_API_KEY", "")
        is_paid_tier = 1 if (
            api_key
            and (
                api_key.startswith("GCP_PAID")
                or api_key.startswith("AI_GATEWAY")
                or (gcp_paid_key and api_key == gcp_paid_key)
            )
        ) else 0
        cost = calculate_paid_equivalent_cost(
            input_tokens=input_tokens or 0,
            output_tokens=output_tokens or 0,
            cached_tokens=cached_tokens or 0,
            thinking_tokens=thinking_tokens or 0,
            model_name=actual_model
        )
        if actual_cost_usd is not None:
            # The AI Gateway reports the billed amount per request; trust it over
            # re-deriving a cost from a rate card.
            cost = round(float(actual_cost_usd), 6)
        event_id = str(uuid.uuid4())
        try:
            with get_session() as session:
                event = ApiUsageEvent(
                    id=event_id,
                    timestamp=get_iso_now(),
                    exam_id=exam_id,
                    batch_id=batch_id,
                    submission_id=submission_id,
                    request_purpose=request_purpose,
                    model_name=actual_model,
                    api_key_masked=masked_key,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    total_tokens=total_tokens,
                    thinking_tokens=thinking_tokens,
                    cached_tokens=cached_tokens,
                    duration_ms=duration_ms,
                    page_count=page_count,
                    file_size_bytes=file_size_bytes,
                    success=1 if success else 0,
                    http_status=http_status,
                    error_code=error_code,
                    retry_attempt=retry_attempt,
                    estimated_cost_usd=cost,
                    pricing_version=realtime_pricing_version(actual_model),
                    is_mock=1 if is_mock else 0,
                    is_paid_tier=is_paid_tier,
                )
                session.add(event)
                session.commit()
        except Exception as log_err:
            print(f"[GeminiClient] Warning: Could not record usage event to DB: {log_err}")

        # Console & structured logger telemetry output for developer observability
        status_tag = f"status={http_status}" if http_status else ("SUCCESS" if success else "FAILED")
        telemetry_line = (
            f"[Telemetry] {actual_model} via {masked_key} | {request_purpose} | {status_tag} "
            f"| {duration_ms}ms | tokens: in={input_tokens or 0}, out={output_tokens or 0}"
        )
        logger.info(telemetry_line)
        print(telemetry_line)
        return event_id

    def _execute_with_failover(
        self,
        *,
        models_to_try: List[str],
        response_schema: Any,
        contents: Any,
        config: types.GenerateContentConfig,
        request_purpose: str,
        exam_id: Optional[str],
        batch_id: Optional[str],
        submission_id: Optional[str],
        page_count: Optional[int],
        file_size_bytes: Optional[int],
        response_adapter: Optional[Callable[[Any], Any]] = None,
        worker_id: int = 0,
        backoff_sec: float = 2.0,
        failover_jitter_max: float = 0.5,
        include_thinking_tokens: bool = False,
    ) -> Tuple[Any, str]:
        """Shared key-rotation, GCP Paid fallback, and model-cascade execution loop."""
        num_free_keys = len(self._keys)
        max_free_attempts = max(2, num_free_keys) if num_free_keys > 0 else 0
        last_error: Optional[Exception] = None

        for model_to_use in models_to_try:
            exhausted_keys = set()
            free_exhausted = num_free_keys == 0

            for attempt in range(max_free_attempts):
                start_time = time.time()
                try:
                    active_key, client = self.get_current_client(worker_id=worker_id, model_name=model_to_use)
                    if active_key in exhausted_keys:
                        self.rotate_to_next_key(worker_id=worker_id, reason=f"Key already tried for {model_to_use}")
                        active_key, client = self.get_current_client(worker_id=worker_id, model_name=model_to_use)
                except AllGeminiKeysExhaustedError as cooled_err:
                    last_error = cooled_err
                    free_exhausted = True
                    break

                try:
                    response = client.models.generate_content(
                        model=model_to_use,
                        contents=contents,
                        config=config,
                    )
                    duration_ms = int((time.time() - start_time) * 1000)

                    raw_text = response.text or ""
                    try:
                        parsed = response_schema.model_validate_json(raw_text)
                    except Exception as parse_err:
                        repaired = self._repair_truncated_json(raw_text)
                        if repaired:
                            parsed = response_schema.model_validate_json(repaired)
                        else:
                            raise parse_err

                    if response_adapter is not None:
                        parsed = response_adapter(parsed)

                    usage = response.usage_metadata
                    in_tok = usage.prompt_token_count if usage else None
                    out_tok = usage.candidates_token_count if usage else None
                    tot_tok = usage.total_token_count if usage else None
                    cached_tok = usage.cached_content_token_count if usage else None
                    thk_tok = None
                    if include_thinking_tokens and usage:
                        thk_tok = getattr(usage, "thoughts_token_count", None)
                        if thk_tok is None and tot_tok is not None and in_tok is not None and out_tok is not None:
                            inferred = tot_tok - (in_tok + out_tok)
                            thk_tok = inferred if inferred > 0 else 0

                    event_id = self._record_usage_event(
                        exam_id=exam_id,
                        batch_id=batch_id,
                        submission_id=submission_id,
                        request_purpose=request_purpose,
                        duration_ms=duration_ms,
                        success=True,
                        http_status=200,
                        input_tokens=in_tok,
                        output_tokens=out_tok,
                        total_tokens=tot_tok,
                        thinking_tokens=thk_tok,
                        cached_tokens=cached_tok,
                        page_count=page_count,
                        file_size_bytes=file_size_bytes,
                        retry_attempt=attempt,
                        is_mock=False,
                        model_name=model_to_use,
                        api_key=active_key,
                    )
                    self.clear_model_cooldown(model_to_use, active_key)
                    self.rotate_to_next_key(worker_id=worker_id, reason="Round-robin post-success")
                    return parsed, event_id

                except Exception as e:
                    last_error = e
                    duration_ms = int((time.time() - start_time) * 1000)
                    err_code = type(e).__name__
                    http_status = getattr(e, "code", 500) if hasattr(e, "code") else 500

                    self._record_usage_event(
                        exam_id=exam_id,
                        batch_id=batch_id,
                        submission_id=submission_id,
                        request_purpose=request_purpose,
                        duration_ms=duration_ms,
                        success=False,
                        page_count=page_count,
                        file_size_bytes=file_size_bytes,
                        http_status=http_status,
                        error_code=f"{err_code}: {str(e)[:150]}",
                        retry_attempt=attempt,
                        is_mock=False,
                        model_name=model_to_use,
                        api_key=active_key,
                    )

                    if is_auth_or_revoked_key_error(e):
                        self.quarantine_key(active_key, reason=str(e)[:150])
                        exhausted_keys.add(active_key)
                        if len(exhausted_keys) >= num_free_keys:
                            print(f"[GeminiClient] All {num_free_keys} keys exhausted or quarantined.")
                            free_exhausted = True
                            break
                        self.rotate_to_next_key(worker_id=worker_id, reason="Quarantined revoked/leaked API key")
                        continue

                    if is_deadline_or_timeout_error(e):
                        # A deadline is a provider/model latency failure, not a
                        # key quota failure. Move through the cascade instead
                        # of spending every retry window on the same model.
                        self.mark_model_cooldown(model_to_use, cooldown_seconds=60.0)
                        free_exhausted = True
                        break

                    if is_rate_or_quota_error(e):
                        exhausted_keys.add(active_key)
                        self.mark_key_exhausted_for_model(active_key, model_to_use, cooldown_seconds=120.0)
                        if len(exhausted_keys) >= num_free_keys:
                            print(
                                f"[GeminiClient] All {num_free_keys} keys hit quota limits for '{model_to_use}'. "
                                f"Placing '{model_to_use}' on 180s cooldown and falling back."
                            )
                            self.mark_model_cooldown(model_to_use, cooldown_seconds=180.0)
                            free_exhausted = True
                            break
                        self.rotate_to_next_key(worker_id=worker_id, reason=f"Rate limit / unavailability: {e}")
                        failover_delay = min(10.0, 4.0 + attempt * 0.5) + random.uniform(0.2, 0.8)
                        time.sleep(failover_delay)
                        continue

                    if attempt == max_free_attempts - 1:
                        print(f"[GeminiClient] Non-quota error on model '{model_to_use}' after {max_free_attempts} attempts: {e}. Trying fallback.")
                        free_exhausted = True
                        break

                    sleep_time = backoff_sec * (1.5 ** attempt) + random.uniform(0.1, failover_jitter_max)
                    time.sleep(sleep_time)

            # Fallback to GCP Paid Vertex AI client when configured and free pool is unavailable/exhausted
            if free_exhausted and self._gcp_client is not None:
                start_time = time.time()
                try:
                    response = self._gcp_client.models.generate_content(
                        model=model_to_use,
                        contents=contents,
                        config=config,
                    )
                    duration_ms = int((time.time() - start_time) * 1000)

                    raw_text = response.text or ""
                    try:
                        parsed = response_schema.model_validate_json(raw_text)
                    except Exception as parse_err:
                        repaired = self._repair_truncated_json(raw_text)
                        if repaired:
                            parsed = response_schema.model_validate_json(repaired)
                        else:
                            raise parse_err

                    if response_adapter is not None:
                        parsed = response_adapter(parsed)

                    usage = response.usage_metadata
                    in_tok = usage.prompt_token_count if usage else None
                    out_tok = usage.candidates_token_count if usage else None
                    tot_tok = usage.total_token_count if usage else None
                    cached_tok = usage.cached_content_token_count if usage else None
                    thk_tok = None
                    if include_thinking_tokens and usage:
                        thk_tok = getattr(usage, "thoughts_token_count", None)
                        if thk_tok is None and tot_tok is not None and in_tok is not None and out_tok is not None:
                            inferred = tot_tok - (in_tok + out_tok)
                            thk_tok = inferred if inferred > 0 else 0

                    event_id = self._record_usage_event(
                        exam_id=exam_id,
                        batch_id=batch_id,
                        submission_id=submission_id,
                        request_purpose=request_purpose,
                        duration_ms=duration_ms,
                        success=True,
                        http_status=200,
                        input_tokens=in_tok,
                        output_tokens=out_tok,
                        total_tokens=tot_tok,
                        thinking_tokens=thk_tok,
                        cached_tokens=cached_tok,
                        page_count=page_count,
                        file_size_bytes=file_size_bytes,
                        retry_attempt=max_free_attempts,
                        is_mock=False,
                        model_name=model_to_use,
                        api_key="GCP_PAID",
                    )
                    return parsed, event_id
                except Exception as gcp_err:
                    last_error = gcp_err
                    duration_ms = int((time.time() - start_time) * 1000)
                    err_code = type(gcp_err).__name__
                    http_status = getattr(gcp_err, "code", 500) if hasattr(gcp_err, "code") else 500
                    self._record_usage_event(
                        exam_id=exam_id,
                        batch_id=batch_id,
                        submission_id=submission_id,
                        request_purpose=request_purpose,
                        duration_ms=duration_ms,
                        success=False,
                        page_count=page_count,
                        file_size_bytes=file_size_bytes,
                        http_status=http_status,
                        error_code=f"{err_code}: {str(gcp_err)[:150]}",
                        retry_attempt=max_free_attempts,
                        is_mock=False,
                        model_name=model_to_use,
                        api_key="GCP_PAID",
                    )

        if last_error and not is_rate_or_quota_error(last_error) and not isinstance(last_error, AllGeminiKeysExhaustedError):
            raise last_error

        raise AllGeminiKeysExhaustedError(
            f"All {num_free_keys} Gemini API keys{' and GCP Paid' if self._gcp_client else ''} have exhausted quota across candidate models {models_to_try}: {last_error}"
        )

    def extract_exam_rubric(
        self,
        exam_id: str = "",
        question_paper_path: Optional[Path] = None,
        answer_key_path: Optional[Path] = None,
        extra_notes: str = "",
        *,
        question_paper_pdf: Optional[Path] = None,
        answer_key_pdf: Optional[Path] = None,
        subject: Optional[str] = None,
        worker_id: int = 0,
        **kwargs: Any
    ) -> Tuple[ExamRubricExtractionResult, str]:
        """
        Extracts structured rubric definition from question paper and answer key.
        Supports both canonical Path arguments and keyword aliases.
        """
        exam_id = exam_id or kwargs.get("exam_id", "")
        ak_p = answer_key_path or answer_key_pdf or kwargs.get("answer_key_pdf")
        qp_p = question_paper_path or question_paper_pdf or kwargs.get("question_paper_pdf") or ak_p

        if ak_p is None:
            raise ValueError("An answer key PDF path must be provided.")
        if not ak_p.exists():
            raise FileNotFoundError(f"Answer key not found: {ak_p}")
        if qp_p is None or not qp_p.exists():
            qp_p = ak_p

        notes = extra_notes
        if subject:
            notes = f"Subject: {subject}. {notes}".strip()

        qp_bytes = qp_p.read_bytes()
        ak_bytes = ak_p.read_bytes()
        file_size = len(qp_bytes) + len(ak_bytes)

        if not self.is_live:
            time.sleep(0.5)
            mock_result = ExamRubricExtractionResult(
                exam_title="Physics & Mechanics Midterm (Mock)",
                subject="Physics",
                total_marks=20.0,
                questions=[
                    RubricQuestion(
                        question_id="Q1",
                        question_text="State Newton's Second Law of Motion and write its mathematical equation.",
                        max_marks=4.0,
                        official_answer="Newton's second law states that the rate of change of momentum is directly proportional to applied force. Equation: F = ma.",
                        accepted_alternatives=["F = dp/dt"],
                        criteria=[
                            RubricCriterion(criterion_id="C1", description="Clear statement of Second Law", marks=2.0),
                            RubricCriterion(criterion_id="C2", description="Correct mathematical equation (F=ma or F=dp/dt)", marks=2.0)
                        ],
                        grading_notes="Full marks if principle and formula are both provided."
                    ),
                    RubricQuestion(
                        question_id="Q2",
                        question_text="A 1500 kg automobile accelerates uniformly from rest to 20 m/s in 10 s. Calculate the net force acting on it.",
                        max_marks=6.0,
                        official_answer="Acceleration a = (20 - 0)/10 = 2 m/s^2. Net force F = m*a = 1500 * 2 = 3000 N.",
                        accepted_alternatives=["Using impulse formula F*t = m*v -> F = 15000 * 20 / 10 = 3000 N"],
                        criteria=[
                            RubricCriterion(criterion_id="C1", description="Calculated acceleration a = 2 m/s^2", marks=2.0),
                            RubricCriterion(criterion_id="C2", description="Substituted into F = ma", marks=2.0),
                            RubricCriterion(criterion_id="C3", description="Correct final answer with units (3000 N)", marks=2.0)
                        ],
                        numerical_tolerances="+/- 1% with unit N required",
                        grading_notes="Deduct 1 mark if unit is missing."
                    ),
                    RubricQuestion(
                        question_id="Q3",
                        question_text="Define work and calculate work done when a force of 50 N moves a box 6 m along a frictionless floor.",
                        max_marks=5.0,
                        official_answer="Work is force times displacement in direction of force (W = F * d). W = 50 N * 6 m = 300 Joules.",
                        criteria=[
                            RubricCriterion(criterion_id="C1", description="Definition or formula W = F * d", marks=2.0),
                            RubricCriterion(criterion_id="C2", description="Calculation and answer 300 J with units", marks=3.0)
                        ]
                    ),
                    RubricQuestion(
                        question_id="Q4",
                        question_text="Differentiate between kinetic energy and potential energy with one example each.",
                        max_marks=5.0,
                        official_answer="Kinetic energy is energy possessed by virtue of motion (e.g. rolling ball). Potential energy is energy stored due to position/configuration (e.g. stretched bow).",
                        criteria=[
                            RubricCriterion(criterion_id="C1", description="Definition & example of kinetic energy", marks=2.5),
                            RubricCriterion(criterion_id="C2", description="Definition & example of potential energy", marks=2.5)
                        ]
                    )
                ]
            )
            event_id = self._record_usage_event(
                exam_id=exam_id, batch_id=None, submission_id=None,
                request_purpose="EXAM_SETUP", duration_ms=450, success=True, http_status=200,
                input_tokens=1820, output_tokens=420, total_tokens=2240,
                file_size_bytes=file_size, is_mock=True
            )
            return mock_result, event_id

        # Live Gemini execution with multi-key failover, GCP Paid fallback, and model cascade
        prompt_text = build_rubric_extraction_prompt(notes)
        models_to_try = self.get_active_models()
        contents = [
            types.Part.from_bytes(data=qp_bytes, mime_type="application/pdf"),
            types.Part.from_bytes(data=ak_bytes, mime_type="application/pdf"),
            prompt_text,
        ]
        config = types.GenerateContentConfig(
            system_instruction=RUBRIC_EXTRACTION_SYSTEM_INSTRUCTION,
            response_mime_type="application/json",
            response_schema=ExamRubricExtractionResult,
            temperature=0.1,
            max_output_tokens=65536,
        )
        return self._execute_with_failover(
            models_to_try=models_to_try,
            response_schema=ExamRubricExtractionResult,
            contents=contents,
            config=config,
            request_purpose="EXAM_SETUP",
            exam_id=exam_id,
            batch_id=None,
            submission_id=None,
            page_count=None,
            file_size_bytes=file_size,
            worker_id=worker_id,
            backoff_sec=2.0,
            failover_jitter_max=0.5,
            include_thinking_tokens=False,
        )

    @staticmethod
    def _repair_truncated_json(raw_text: str) -> Optional[str]:
        """Repairs incomplete JSON caused by token cutoff by closing unclosed brackets/braces."""
        if not raw_text or not raw_text.strip():
            return None
        text = raw_text.strip()
        if text.startswith("```"):
            lines = text.split("\n")
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            text = "\n".join(lines).strip()

        stack = []
        in_string = False
        escape_next = False
        for ch in text:
            if escape_next:
                escape_next = False
                continue
            if ch == '\\' and in_string:
                escape_next = True
                continue
            if ch == '"':
                in_string = not in_string
                continue
            if not in_string:
                if ch in ('{', '['):
                    stack.append(ch)
                elif ch in ('}', ']'):
                    if stack:
                        stack.pop()

        if not stack and not in_string:
            return text

        repaired = text
        if in_string:
            repaired += '"'
        repaired = repaired.rstrip(", \n\r\t")
        for open_ch in reversed(stack):
            if open_ch == '{':
                repaired += '}'
            elif open_ch == '[':
                repaired += ']'

        try:
            json.loads(repaired)
            return repaired
        except Exception:
            return None

    def grade_student_submission(
        self,
        exam_id: str,
        batch_id: Optional[str],
        submission_id: str,
        student_pdf_path: Path,
        rubric_json: Dict[str, Any],
        page_count: int,
        worker_id: int = 0,
        realtime_engine: str = "GEMINI_POOL",
    ) -> Tuple[StudentGradingExtractionResult, str]:
        """
        Single-Pass Multimodal Architecture:
        Evaluates student script PDF directly against approved rubric in ONE request.

        ``realtime_engine`` selects the provider for this call: ``GEMINI_POOL``
        uses the multi-key Gemini free pool, ``AI_GATEWAY_QWEN`` uses the single
        Vercel AI Gateway key and never falls back to Gemini.
        """
        pdf_bytes = student_pdf_path.read_bytes()
        file_size = len(pdf_bytes)

        if not self.is_live:
            is_test = bool(os.environ.get("PYTEST_CURRENT_TEST")) or getattr(settings, "ENVIRONMENT", "").lower() == "test"
            if not is_test:
                raise RuntimeError("GeminiGradingClient is offline: no live API keys available in production environment.")
            # High-fidelity mock response ONLY under test runtime
            time.sleep(0.6)
            mock_answers = []
            questions = rubric_json.get("questions", [])
            for idx, q in enumerate(questions):
                qid = q.get("question_id", f"Q{idx+1}")
                max_m = float(q.get("max_marks", 4.0))
                criteria = q.get("criteria", [])
                crit_scores = [
                    CriterionScoreItem(
                        criterion_id=c.get("criterion_id", "C1"),
                        description=c.get("description", ""),
                        max_marks=float(c.get("marks", 2.0)),
                        awarded_marks=float(c.get("marks", 2.0)),
                        evidence="PASS | QUOTE: \"Newton's second law: F = ma.\""
                    ) for c in criteria
                ]
                awarded = sum(c.awarded_marks for c in crit_scores) or max_m
                mock_answers.append(GradedAnswerItem(
                    question_id=qid,
                    page_number=1,
                    extracted_student_answer="Newton's 2nd law states that F = m * a.",
                    regions=[AnswerRegionItem(page_number=1, x=0.08, y=0.12, width=0.84, height=0.18)],
                    max_marks=max_m,
                    criterion_scores=crit_scores,
                    grading_rationale="Statement and formula provided. Full marks awarded.",
                    awarded_marks=awarded,
                    transcription_uncertainty=0.05,
                    grading_uncertainty=0.02,
                    needs_review=False
                ))

            mock_result = StudentGradingExtractionResult(
                submission_identifier=submission_id,
                student_name_detected="Aarav Sharma",
                roll_number_detected="ROLL-101",
                answers=mock_answers
            )
            event_id = self._record_usage_event(
                exam_id=exam_id, batch_id=batch_id, submission_id=submission_id,
                request_purpose="STUDENT_GRADING", duration_ms=850, success=True, http_status=200,
                input_tokens=2450, output_tokens=680, total_tokens=3130,
                page_count=page_count, file_size_bytes=file_size, is_mock=True
            )
            return mock_result, event_id

        # Minified JSON without whitespace tokens to save ~1,000 tokens
        rubric_str = json.dumps(rubric_json, separators=(",", ":"), ensure_ascii=False)
        compact_output = settings.GEMINI_COMPACT_GRADING_OUTPUT
        prompt_text = build_student_grading_prompt(rubric_str, compact_output=compact_output)
        models_to_try = self.get_active_models()
        contents = [
            types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf"),
            prompt_text,
        ]
        response_schema = CompactStudentGradingResult if compact_output else StudentGradingExtractionResult

        if realtime_engine == REALTIME_ENGINE_AI_GATEWAY:
            # Dedicated single-provider engine: no silent fallback to the Gemini
            # key pool, so a comparison run measures exactly one model.
            if not settings.is_ai_gateway_configured:
                raise RuntimeError(
                    "Realtime engine AI_GATEWAY_QWEN is selected but the AI Gateway is "
                    "not configured on this server (AI_GATEWAY_ENABLED/API_KEY/MODEL)."
                )
            gateway_schema = QwenCompactStudentGradingResult if compact_output else StudentGradingExtractionResult
            gateway_grading = self._grade_via_ai_gateway(
                exam_id=exam_id,
                batch_id=batch_id,
                submission_id=submission_id,
                student_pdf_path=student_pdf_path,
                page_count=page_count,
                file_size=file_size,
                prompt_text=prompt_text,
                response_schema=gateway_schema,
                compact_output=compact_output,
                rubric_json=rubric_json,
                strict=True,
            )
            assert gateway_grading is not None
            return gateway_grading
        system_instruction = STUDENT_GRADING_SYSTEM_INSTRUCTION
        if compact_output:
            system_instruction = (
                f"{system_instruction}\n{STUDENT_GRADING_COMPACT_OUTPUT_INSTRUCTION}"
            )
            response_adapter = lambda compact: self._expand_compact_grading_result(
                compact, rubric_json, submission_id
            )
        else:
            response_adapter = None
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=0.0,
            max_output_tokens=65536,
            thinking_config=types.ThinkingConfig(thinking_budget=settings.GEMINI_THINKING_BUDGET),
            response_mime_type="application/json",
            response_schema=response_schema,
        )
        return self._execute_with_failover(
            models_to_try=models_to_try,
            response_schema=response_schema,
            contents=contents,
            config=config,
            request_purpose="STUDENT_GRADING",
            exam_id=exam_id,
            batch_id=batch_id,
            submission_id=submission_id,
            page_count=page_count,
            file_size_bytes=file_size,
            response_adapter=response_adapter,
            worker_id=worker_id,
            backoff_sec=2.0,
            failover_jitter_max=0.5,
            include_thinking_tokens=True,
        )

    @staticmethod
    def _gateway_grading_system_instruction(compact_output: bool) -> str:
        if compact_output:
            return (
                f"{STUDENT_GRADING_SYSTEM_INSTRUCTION}\n{QWEN_GRADING_COMPACT_OUTPUT_INSTRUCTION}"
            )
        return STUDENT_GRADING_SYSTEM_INSTRUCTION

    def _grade_via_ai_gateway(
        self,
        *,
        exam_id: str,
        batch_id: Optional[str],
        submission_id: str,
        student_pdf_path: Path,
        page_count: int,
        file_size: int,
        prompt_text: str,
        response_schema: Any,
        compact_output: bool,
        rubric_json: Dict[str, Any],
        strict: bool = False,
    ) -> Optional[Tuple[Any, str]]:
        """One grading pass on the AI Gateway.

        Returns None on failure so a caller that allows fallback can continue on
        the Gemini pool; ``strict`` re-raises instead.
        """
        started = time.time()
        try:
            parsed, usage, duration_ms = self._ai_gateway.grade_student_submission(
                pdf_path=student_pdf_path,
                submission_id=submission_id,
                system_instruction=self._gateway_grading_system_instruction(compact_output),
                prompt_text=prompt_text,
                response_schema=response_schema,
            )
        except Exception as gateway_error:
            duration_ms = int((time.time() - started) * 1000)
            self._record_usage_event(
                exam_id=exam_id,
                batch_id=batch_id,
                submission_id=submission_id,
                request_purpose="STUDENT_GRADING",
                duration_ms=duration_ms,
                success=False,
                page_count=page_count,
                file_size_bytes=file_size,
                http_status=getattr(gateway_error, "http_status", None),
                error_code=f"{type(gateway_error).__name__}: {str(gateway_error)[:150]}",
                model_name=self._ai_gateway.model,
                api_key="AI_GATEWAY",
            )
            if strict:
                raise
            print(
                f"[AiGateway] {self._ai_gateway.model} failed, falling back to the Gemini pool: "
                f"{gateway_error}"
            )
            return None

        if compact_output:
            parsed = self._repair_missing_answers(
                compact=parsed,
                rubric_json=rubric_json,
                exam_id=exam_id,
                batch_id=batch_id,
                submission_id=submission_id,
                student_pdf_path=student_pdf_path,
                page_count=page_count,
                file_size=file_size,
            )
            parsed = self._expand_compact_grading_result(parsed, rubric_json, submission_id)
        event_id = self._record_usage_event(
            exam_id=exam_id,
            batch_id=batch_id,
            submission_id=submission_id,
            request_purpose="STUDENT_GRADING",
            duration_ms=duration_ms,
            success=True,
            input_tokens=usage.get("input_tokens"),
            output_tokens=usage.get("output_tokens"),
            total_tokens=usage.get("total_tokens"),
            thinking_tokens=usage.get("thinking_tokens"),
            cached_tokens=usage.get("cached_tokens"),
            page_count=usage.get("page_count") or page_count,
            file_size_bytes=file_size,
            http_status=200,
            model_name=usage.get("model_name") or self._ai_gateway.model,
            api_key="AI_GATEWAY",
            actual_cost_usd=usage.get("cost_usd"),
        )
        return parsed, event_id

    # Coverage repair: any omitted rubric entry triggers a targeted re-ask for
    # just those entries. The full paper is never re-graded to recover a partial
    # answer, and the repair call is a normal metered gateway request.
    MAX_COVERAGE_REPAIR_ATTEMPTS = 2

    @staticmethod
    def _rubric_key_index(rubric_json: Dict[str, Any]) -> Dict[Tuple[str, Optional[str]], Dict[str, Any]]:
        by_key: Dict[Tuple[str, Optional[str]], Dict[str, Any]] = {}
        for question in rubric_json.get("questions", []):
            raw_question_id = question.get("question_id")
            if not raw_question_id:
                continue
            qid = str(raw_question_id)
            sub = GeminiGradingClient._normalize_subquestion_token(question.get("subquestion_id"))
            by_key[(qid, sub)] = question
        return by_key

    @staticmethod
    def _covered_rubric_keys(compact: CompactStudentGradingResult, rubric_json: Dict[str, Any]) -> set:
        """Rubric entries the model actually returned, resolved to canonical ids."""
        by_key = GeminiGradingClient._rubric_key_index(rubric_json)
        by_qid: Dict[str, List[Dict[str, Any]]] = {}
        for (qid, _sub), question in by_key.items():
            by_qid.setdefault(qid, []).append(question)
        covered = set()
        for answer in compact.a:
            resolved = GeminiGradingClient._resolve_rubric_question(answer, by_key, by_qid)
            if resolved is None:
                continue
            covered.add((
                str(resolved["question_id"]),
                GeminiGradingClient._normalize_subquestion_token(resolved.get("subquestion_id")),
            ))
        return covered

    @classmethod
    def _missing_rubric_questions(
        cls, compact: CompactStudentGradingResult, rubric_json: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        covered = cls._covered_rubric_keys(compact, rubric_json)
        missing: List[Dict[str, Any]] = []
        for question in rubric_json.get("questions", []):
            raw_question_id = question.get("question_id")
            if not raw_question_id:
                continue
            key = (
                str(raw_question_id),
                cls._normalize_subquestion_token(question.get("subquestion_id")),
            )
            if key not in covered:
                missing.append(question)
        return missing

    @staticmethod
    def _build_coverage_repair_prompt(
        rubric_subset_json: str,
        missing_labels: List[str],
        claimed_regions: Optional[List[str]] = None,
    ) -> str:
        labels = ", ".join(missing_labels)
        claimed_block = ""
        if claimed_regions:
            claimed_lines = "\n".join(claimed_regions)
            claimed_block = f"""

ALREADY-ASSIGNED REGIONS FROM PASS 1 (DO NOT RE-USE OR OVERLAP):
{claimed_lines}
CRITICAL: Every region listed above is already assigned to another question. Do NOT assign any missing question to an already-claimed region or copy its text. If a missing question is genuinely not written elsewhere on the paper, mark `x` as true (`t`: "", `b`: [], `c`: [], `m`: 0)."""
        return f"""You already graded this student answer sheet, but these approved rubric entries were omitted from your response: {labels}

Return ONLY those entries, graded exactly as instructed against this subset of the approved rubric:

{rubric_subset_json}{claimed_block}

Emit exactly one compact answer object per rubric entry listed above, using the same compact response keys. Do not return any other question. Every object must carry all required keys: for an entry the student did not attempt, still return `t` (empty string), `b` (empty list), `c` (empty list), `m` (0) and `g` (short reason), with `x` set to true. Return only the compact JSON required by the response schema."""

    def _repair_missing_answers(
        self,
        *,
        compact: CompactStudentGradingResult,
        rubric_json: Dict[str, Any],
        exam_id: str,
        batch_id: Optional[str],
        submission_id: str,
        student_pdf_path: Path,
        page_count: int,
        file_size: int,
    ) -> CompactStudentGradingResult:
        """Re-ask only the rubric entries the first pass omitted."""
        missing = self._missing_rubric_questions(compact, rubric_json)
        attempt = 0
        while missing and attempt < self.MAX_COVERAGE_REPAIR_ATTEMPTS:
            attempt += 1
            labels = [
                f"{q.get('question_id')}"
                + (f"({q.get('subquestion_id')})" if q.get("subquestion_id") else "")
                for q in missing
            ]
            missing_keys = {
                (
                    str(q.get("question_id")),
                    self._normalize_subquestion_token(q.get("subquestion_id")),
                )
                for q in missing
            }
            subset = {k: v for k, v in rubric_json.items() if k != "questions"}
            subset["questions"] = missing
            claimed_regions: List[str] = []
            for ans in (compact.a or []):
                if getattr(ans, "x", False) or not getattr(ans, "b", None):
                    continue
                ans_label = f"{ans.q}({ans.s})" if getattr(ans, "s", None) else str(ans.q)
                for reg in ans.b:
                    pg = getattr(reg, "p", None)
                    if getattr(reg, "box_2d", None):
                        coords = ",".join(str(v) for v in reg.box_2d)
                    else:
                        coords = (
                            f"x1={getattr(reg, 'x1', 0)},y1={getattr(reg, 'y1', 0)},"
                            f"x2={getattr(reg, 'x2', 0)},y2={getattr(reg, 'y2', 0)}"
                        )
                    claimed_regions.append(f"- Page {pg}: {ans_label} [{coords}]")

            prompt_text = self._build_coverage_repair_prompt(
                json.dumps(subset, separators=(",", ":"), ensure_ascii=False),
                labels,
                claimed_regions=claimed_regions,
            )
            print(
                f"[AiGateway] Coverage repair {attempt}/{self.MAX_COVERAGE_REPAIR_ATTEMPTS}: "
                f"{len(missing)} omitted rubric entr{'y' if len(missing) == 1 else 'ies'} -> {', '.join(labels)}"
            )
            started = time.time()
            try:
                repaired, usage, duration_ms = self._ai_gateway.grade_student_submission(
                    pdf_path=student_pdf_path,
                    submission_id=submission_id,
                    system_instruction=self._gateway_grading_system_instruction(True),
                    prompt_text=prompt_text,
                    response_schema=QwenCompactStudentGradingResult,
                    max_output_tokens=8000,
                )
            except Exception as repair_error:
                duration_ms = int((time.time() - started) * 1000)
                self._record_usage_event(
                    exam_id=exam_id,
                    batch_id=batch_id,
                    submission_id=submission_id,
                    request_purpose="STUDENT_GRADING_REPAIR",
                    duration_ms=duration_ms,
                    success=False,
                    page_count=page_count,
                    file_size_bytes=file_size,
                    http_status=getattr(repair_error, "http_status", None),
                    error_code=f"{type(repair_error).__name__}: {str(repair_error)[:150]}",
                    model_name=self._ai_gateway.model,
                    api_key="AI_GATEWAY",
                )
                # A malformed repair response must not discard the paper: the
                # attempt budget is what bounds this loop, so retry the remaining
                # omitted entries instead of aborting.
                print(f"[AiGateway] Coverage repair failed: {repair_error}")
                continue

            self._record_usage_event(
                exam_id=exam_id,
                batch_id=batch_id,
                submission_id=submission_id,
                request_purpose="STUDENT_GRADING_REPAIR",
                duration_ms=duration_ms,
                success=True,
                input_tokens=usage.get("input_tokens"),
                output_tokens=usage.get("output_tokens"),
                total_tokens=usage.get("total_tokens"),
                thinking_tokens=usage.get("thinking_tokens"),
                cached_tokens=usage.get("cached_tokens"),
                page_count=usage.get("page_count") or page_count,
                file_size_bytes=file_size,
                http_status=200,
                model_name=usage.get("model_name") or self._ai_gateway.model,
                api_key="AI_GATEWAY",
                actual_cost_usd=usage.get("cost_usd"),
            )

            by_key = self._rubric_key_index(rubric_json)
            by_qid: Dict[str, List[Dict[str, Any]]] = {}
            for (qid, _sub), question in by_key.items():
                by_qid.setdefault(qid, []).append(question)
            already = self._covered_rubric_keys(compact, rubric_json)
            merged = list(compact.a)
            for answer in (repaired.a if repaired else []):
                resolved = self._resolve_rubric_question(answer, by_key, by_qid)
                if resolved is None:
                    continue
                key = (
                    str(resolved["question_id"]),
                    self._normalize_subquestion_token(resolved.get("subquestion_id")),
                )
                if key not in missing_keys or key in already:
                    continue
                merged.append(answer)
                already.add(key)
            compact = type(compact)(
                sn=compact.sn or (repaired.sn if repaired else None),
                rn=compact.rn or (repaired.rn if repaired else None),
                a=merged,
            )
            missing = self._missing_rubric_questions(compact, rubric_json)

        if missing:
            print(f"[AiGateway] Coverage repair exhausted: {len(missing)} rubric entries still missing")
        return compact

    @staticmethod
    def _normalize_subquestion_token(value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        token = str(value).strip().lower().strip("()[]{} \t.")
        return token or None

    @staticmethod
    def _split_composite_question_token(token: str) -> Optional[Tuple[str, str]]:
        """Split fused identifiers such as ``Q1.1`` or ``Q1(i)`` into ``("Q1", "1"|"i")``."""
        for separator in (".", "_", "-", " ", "("):
            if separator in token:
                base, _, suffix = token.partition(separator)
                base = base.strip()
                suffix = GeminiGradingClient._normalize_subquestion_token(suffix)
                if base and suffix:
                    return base, suffix
        return None

    @staticmethod
    def _resolve_rubric_question(
        answer: CompactGradedAnswer,
        by_key: Dict[Tuple[str, Optional[str]], Dict[str, Any]],
        by_qid: Dict[str, List[Dict[str, Any]]],
    ) -> Optional[Dict[str, Any]]:
        qid = str(answer.q).strip()
        sub = GeminiGradingClient._normalize_subquestion_token(answer.s)

        found = by_key.get((qid, sub))
        if found is not None:
            return found

        composite = GeminiGradingClient._split_composite_question_token(qid)
        if composite is not None:
            base, sub_token = composite
            candidates = by_qid.get(base)
            if candidates:
                direct = by_key.get((base, sub_token))
                if direct is not None:
                    return direct
                if sub_token.isdigit():
                    index = int(sub_token) - 1
                    if 0 <= index < len(candidates):
                        return candidates[index]

        candidates = by_qid.get(qid)
        if candidates is not None and len(candidates) == 1:
            return candidates[0]
        return None

    @staticmethod
    def _resolve_compact_criterion(
        score: CompactCriterionScore,
        position: int,
        score_count: int,
        rubric_criteria: Dict[str, Dict[str, Any]],
        rubric_criteria_list: List[Dict[str, Any]],
    ) -> Optional[Tuple[str, str]]:
        """Resolve a compact criterion score to ``(criterion_id, evidence)``.

        Models occasionally misplace the short criterion id (``i``), for example
        writing the evidence string there instead. Recover gracefully so a single
        slip does not fail the whole submission.
        """
        declared = str(score.i).strip()
        if declared in rubric_criteria:
            return declared, score.e

        # Model swapped ``i`` and ``e``: the criterion id landed in the evidence field.
        evidence_as_id = str(score.e).strip()
        if evidence_as_id in rubric_criteria:
            return evidence_as_id, score.i

        # One score per rubric criterion: trust the rubric's declared ordering.
        if score_count == len(rubric_criteria_list) and 0 <= position < len(rubric_criteria_list):
            return str(rubric_criteria_list[position]["criterion_id"]), score.e

        return None

    @staticmethod
    def _expand_compact_grading_result(
        compact: CompactStudentGradingResult,
        rubric_json: Dict[str, Any],
        submission_id: str,
    ) -> StudentGradingExtractionResult:
        # Rubric identity is (question_id, subquestion_id): question_id repeats when
        # a question is split into sub-questions, so a question_id-only map would
        # silently collapse duplicates.
        by_key: Dict[Tuple[str, Optional[str]], Dict[str, Any]] = {}
        by_qid: Dict[str, List[Dict[str, Any]]] = {}
        for question in rubric_json.get("questions", []):
            raw_question_id = question.get("question_id")
            if not raw_question_id:
                continue
            qid = str(raw_question_id)
            sub = GeminiGradingClient._normalize_subquestion_token(question.get("subquestion_id"))
            by_key[(qid, sub)] = question
            by_qid.setdefault(qid, []).append(question)

        expanded_answers: List[GradedAnswerItem] = []

        for answer in compact.a:
            rubric_question = GeminiGradingClient._resolve_rubric_question(answer, by_key, by_qid)
            if rubric_question is None:
                raise ValueError(
                    f"Unknown question ID '{answer.q}' is not in the approved rubric."
                )
            question_id = str(rubric_question["question_id"])

            rubric_criteria_list = [
                criterion
                for criterion in rubric_question.get("criteria", [])
                if criterion.get("criterion_id")
            ]
            rubric_criteria = {
                str(criterion["criterion_id"]): criterion
                for criterion in rubric_criteria_list
            }
            criterion_scores: List[CriterionScoreItem] = []
            unresolved_criteria: List[str] = []
            for position, score in enumerate(answer.c):
                resolved = GeminiGradingClient._resolve_compact_criterion(
                    score, position, len(answer.c), rubric_criteria, rubric_criteria_list
                )
                if resolved is None:
                    # Never let one invented criterion id discard the whole paper:
                    # drop the stray score and send the answer to a teacher instead.
                    unresolved_criteria.append(str(score.i))
                    continue
                criterion_id, evidence = resolved
                rubric_criterion = rubric_criteria[criterion_id]

                criterion_scores.append(
                    CriterionScoreItem(
                        criterion_id=criterion_id,
                        description=str(rubric_criterion.get("description", "")),
                        max_marks=float(rubric_criterion.get("marks", 0.0)),
                        evidence=evidence,
                        awarded_marks=score.m,
                    )
                )

            answer_needs_review = bool(answer.n)
            answer_review_reason = answer.w
            if unresolved_criteria:
                answer_needs_review = True
                note = (
                    f"Criterion id(s) {', '.join(unresolved_criteria)} not in the approved "
                    f"rubric for {question_id}; ignored."
                )
                answer_review_reason = (
                    f"{answer_review_reason}; {note}" if answer_review_reason else note
                )
                print(f"[AiGateway] {note}")

            regions: List[AnswerRegionItem] = []
            has_degenerate_region = False
            for region in answer.b:
                item, was_deg = GeminiGradingClient._normalize_region_to_item(region)
                regions.append(item)
                if was_deg:
                    has_degenerate_region = True

            if has_degenerate_region and not answer.x:
                answer_needs_review = True
                deg_note = "Bounding box collapsed or malformed; please verify region."
                answer_review_reason = (
                    f"{answer_review_reason}; {deg_note}" if answer_review_reason else deg_note
                )

            expanded_answers.append(
                GradedAnswerItem(
                    question_id=question_id,
                    subquestion_id=rubric_question.get("subquestion_id"),
                    section_id=rubric_question.get("section_id"),
                    is_extra_attempt=bool(answer.k),
                    page_number=answer.p,
                    is_missing=answer.x,
                    extracted_student_answer=answer.t,
                    regions=regions,
                    max_marks=float(rubric_question.get("max_marks", 0.0)),
                    criterion_scores=criterion_scores,
                    grading_rationale=answer.g,
                    awarded_marks=answer.m,
                    transcription_uncertainty=answer.u,
                    grading_uncertainty=answer.v,
                    needs_review=answer_needs_review,
                    review_reason=answer_review_reason,
                )
            )

        return StudentGradingExtractionResult(
            submission_identifier=submission_id,
            student_name_detected=compact.sn,
            roll_number_detected=compact.rn,
            answers=expanded_answers,
        )

    @staticmethod
    def _normalize_region_to_item(region: Any) -> Tuple[AnswerRegionItem, bool]:
        """Convert Gemini box_2d, Qwen x1/y1/x2/y2, or legacy float x/y/w/h into normalized [0, 1] AnswerRegionItem."""
        p = max(1, int(getattr(region, "p", 1) or 1))
        was_degenerate = False

        if hasattr(region, "box_2d") and getattr(region, "box_2d") is not None:
            coords = list(getattr(region, "box_2d"))
            if len(coords) != 4:
                return AnswerRegionItem(page_number=p, x=0.05, y=0.05, width=0.90, height=0.10), True
            ymin, xmin, ymax, xmax = (max(0.0, min(1000.0, float(v))) for v in coords)
            if xmin > xmax:
                xmin, xmax = xmax, xmin
            if ymin > ymax:
                ymin, ymax = ymax, ymin
            x = xmin / 1000.0
            y = ymin / 1000.0
            raw_w = (xmax - xmin) / 1000.0
            raw_h = (ymax - ymin) / 1000.0
        elif hasattr(region, "x1"):
            x1 = max(0.0, min(1000.0, float(getattr(region, "x1", 0))))
            y1 = max(0.0, min(1000.0, float(getattr(region, "y1", 0))))
            x2 = max(0.0, min(1000.0, float(getattr(region, "x2", 0))))
            y2 = max(0.0, min(1000.0, float(getattr(region, "y2", 0))))
            if x1 > x2:
                x1, x2 = x2, x1
            if y1 > y2:
                y1, y2 = y2, y1
            x = x1 / 1000.0
            y = y1 / 1000.0
            raw_w = (x2 - x1) / 1000.0
            raw_h = (y2 - y1) / 1000.0
        else:
            x = max(0.0, min(1.0, float(getattr(region, "x", 0.0))))
            y = max(0.0, min(1.0, float(getattr(region, "y", 0.0))))
            raw_w = max(0.0, min(1.0 - x, float(getattr(region, "w", 0.0))))
            raw_h = max(0.0, min(1.0 - y, float(getattr(region, "h", 0.0))))

        if raw_w < 0.005 or raw_h < 0.005:
            was_degenerate = True

        x = max(0.0, min(0.98, x))
        y = max(0.0, min(0.985, y))
        w = max(0.02, min(raw_w, 1.0 - x))
        h = max(0.015, min(raw_h, 1.0 - y))
        return AnswerRegionItem(
            page_number=p,
            x=round(x, 4),
            y=round(y, 4),
            width=round(w, 4),
            height=round(h, 4),
        ), was_degenerate

    def detect_landscape_page_orientations(
        self,
        page_thumbnails: List[Tuple[int, bytes]],
        exam_id: Optional[str] = None,
        submission_id: Optional[str] = None,
    ) -> Dict[int, int]:
        """Classify clockwise rotation needed (0/90/270) using one 3-panel visual A/B/C call per page."""
        if not page_thumbnails or not self.is_live:
            return {}

        prompt_text = (
            "This image shows 3 side-by-side panels labeled PANEL A, PANEL B, and PANEL C "
            "of the SAME handwritten exam answer sheet page.\n"
            "Choose the single panel letter (\"A\", \"B\", or \"C\") where the handwriting AND any printed header/logo "
            "are RIGHT-SIDE UP and readable normally from left to right (NOT sideways and NOT upside down).\n"
            "- If PANEL A is already right-side up (including upright cropped half-pages), choose \"A\".\n"
            "- Otherwise, compare PANEL B and PANEL C carefully and choose whichever one is right-side up (NOT upside down).\n"
            "Return exactly one entry with page=1 and your chosen panel letter."
        )

        config = types.GenerateContentConfig(
            temperature=0.0,
            max_output_tokens=128,
            response_mime_type="application/json",
            response_schema=LandscapeOrientationResult,
        )

        primary_model = getattr(settings, "GEMINI_REEVAL_MODEL", "gemini-3.5-flash-lite")
        fallback_model = getattr(settings, "GEMINI_REEVAL_FALLBACK", "gemini-3.5-flash")
        models_to_try = list(dict.fromkeys([primary_model, fallback_model]))
        choice_to_deg = {"A": 0, "B": 90, "C": 270}
        out: Dict[int, int] = {}

        for real_pnum, img_bytes in page_thumbnails:
            try:
                contents: List[Any] = [
                    prompt_text,
                    types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg"),
                ]
                result, _event_id = self._execute_with_failover(
                    models_to_try=models_to_try,
                    response_schema=LandscapeOrientationResult,
                    contents=contents,
                    config=config,
                    request_purpose="ORIENTATION_CHECK",
                    exam_id=exam_id,
                    batch_id=None,
                    submission_id=submission_id,
                    page_count=1,
                    file_size_bytes=len(img_bytes),
                    backoff_sec=1.0,
                    failover_jitter_max=0.25,
                    include_thinking_tokens=False,
                )
                returned = list(getattr(result, "pages", []) or [])
                if returned:
                    choice = str(getattr(returned[0], "choice", "A") or "A").strip().upper()
                    out[int(real_pnum)] = choice_to_deg.get(choice, 0)
            except Exception as exc:
                logging.getLogger(__name__).warning(
                    f"[OrientationCheck] Failed for submission={submission_id} page={real_pnum}: {exc}"
                )
        return out

    def reevaluate_single_answer(
        self,
        crop_image_bytes: bytes,
        crop_mime_type: str,
        question_id: str,
        question_text: str,
        official_solution: str,
        max_marks: float,
        criteria: List[Dict[str, Any]],
        previous_extracted_text: str,
        previous_awarded_marks: float,
        previous_rationale: str,
        teacher_prompt: str = "",
        exam_id: Optional[str] = None,
        submission_id: Optional[str] = None,
        answer_id: Optional[str] = None,
        file_size: Optional[int] = None,
        worker_id: int = 0
    ) -> Tuple[SingleAnswerReevaluationResult, str]:
        """
        Targeted secondary evaluation of a single cropped answer region using Gemini 3.5 Flash Lite.
        Rotates through the 22-key pool with automatic 429 cooldowns and fallback.
        """
        if not self.is_live:
            is_test = bool(os.environ.get("PYTEST_CURRENT_TEST")) or getattr(settings, "ENVIRONMENT", "").lower() == "test"
            if not is_test:
                raise RuntimeError("GeminiGradingClient is offline: no live API keys available in production environment.")
            # Fallback mock ONLY under test runtime
            mock_crit = []
            total_m = 0.0
            for c in criteria:
                cid = c.get("criterion_id", "C1")
                mm = float(c.get("max_marks", 1.0))
                mock_crit.append({
                    "criterion_id": cid,
                    "evidence": f'PASS | QUOTE: "{previous_extracted_text[:40]}"' if previous_extracted_text else "PASS",
                    "awarded_marks": mm,
                })
                total_m += mm
            total_m = min(total_m, max_marks)
            mock_res = SingleAnswerReevaluationResult(
                refined_student_text=previous_extracted_text or "Sample student response",
                criteria_scores=mock_crit,
                total_awarded_marks=total_m,
                updated_rationale=f"Offline mock general reasoning: awarded {total_m}/{max_marks} marks against the approved criteria.",
                guidance_explanation=f"Offline mock guidance note: {teacher_prompt or 'none supplied'}",
                adjustment_summary=f"Re-evaluated via mock: awarded {total_m}/{max_marks} marks."
            )
            event_id = self._record_usage_event(
                exam_id=exam_id, batch_id=None, submission_id=submission_id,
                request_purpose="SECONDARY_REEVALUATION", duration_ms=250, success=True, http_status=200,
                input_tokens=450, output_tokens=180, total_tokens=630,
                page_count=1, file_size_bytes=file_size, is_mock=True
            )
            return mock_res, event_id

        prompt_text = build_secondary_reevaluation_prompt(
            question_id=question_id,
            question_text=question_text,
            official_solution=official_solution,
            max_marks=max_marks,
            criteria=criteria,
            previous_extracted_text=previous_extracted_text,
            previous_awarded_marks=previous_awarded_marks,
            previous_rationale=previous_rationale,
            teacher_prompt=teacher_prompt
        )

        primary_model = getattr(settings, "GEMINI_REEVAL_MODEL", "gemini-3.5-flash-lite")
        fallback_model = getattr(settings, "GEMINI_REEVAL_FALLBACK", "gemini-3.5-flash")
        candidate_models = list(dict.fromkeys([primary_model, fallback_model, "gemini-3.5-flash", "gemini-3.6-flash"]))

        now = time.time()
        active_models = [m for m in candidate_models if self._model_cooldown_until.get(m, 0) <= now]
        models_to_try = active_models if active_models else candidate_models

        contents = [
            types.Part.from_bytes(data=crop_image_bytes, mime_type=crop_mime_type),
            prompt_text,
        ]
        config = types.GenerateContentConfig(
            system_instruction=SECONDARY_REEVALUATION_SYSTEM_INSTRUCTION,
            temperature=0.1,
            max_output_tokens=8192,
            response_mime_type="application/json",
            response_schema=SingleAnswerReevaluationResult,
        )
        return self._execute_with_failover(
            models_to_try=models_to_try,
            response_schema=SingleAnswerReevaluationResult,
            contents=contents,
            config=config,
            request_purpose="SECONDARY_REEVALUATION",
            exam_id=exam_id,
            batch_id=None,
            submission_id=submission_id,
            page_count=1,
            file_size_bytes=file_size,
            worker_id=worker_id,
            backoff_sec=1.0,
            failover_jitter_max=0.4,
            include_thinking_tokens=False,
        )


gemini_client = GeminiGradingClient()
