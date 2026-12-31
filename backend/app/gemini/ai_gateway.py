"""
Vercel AI Gateway provider path (OpenAI-compatible Chat Completions).

This module is wired *beside* the Gemini SDK, never on top of it:
``AI_GATEWAY_ENABLED=false`` leaves every existing grading path byte-identical,
and when the flag is on but a gateway call fails, the caller falls back to the
Gemini key pool / GCP Paid Vertex client.

Capability constraints measured against the live gateway (2026-12-02):
  * ``alibaba/qwen3.8-flash`` is listed with ``pdf`` input, but the upstream
    provider only accepts image parts and returns
    ``'Only image file parts are supported'`` for every ``file`` / PDF data-URI
    encoding. Pages are therefore rasterized with the local PyMuPDF renderer
    (120 DPI, JPEG quality 80) and reused across calls for one PDF revision.
  * Reasoning tokens are billed inside ``completion_tokens``. The gateway
    reports ``usage.cost`` in USD, so that figure is recorded verbatim instead
    of being re-derived from a rate card.
"""

from __future__ import annotations

import base64
import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

from backend.app.config import settings
from backend.app.services.pdf_service import PDFService

logger = logging.getLogger(__name__)


class AiGatewayError(RuntimeError):
    """Base class for Vercel AI Gateway failures."""

    http_status: Optional[int] = None


class AiGatewayNotConfiguredError(AiGatewayError):
    """No key/model is configured, so the gateway path must be skipped."""


class AiGatewayUnavailableError(AiGatewayError):
    """A non-retryable provider/entitlement error (bad key, no credit, bad model)."""


class AiGatewayTransientError(AiGatewayError):
    """A retryable transport, rate-limit or upstream failure."""


class AiGatewayClient:
    def __init__(self) -> None:
        self.api_key: str = (getattr(settings, "AI_GATEWAY_API_KEY", "") or "").strip()
        self.model: str = (getattr(settings, "AI_GATEWAY_MODEL", "") or "").strip()
        self.base_url: str = (
            getattr(settings, "AI_GATEWAY_BASE_URL", "https://ai-gateway.vercel.sh/v1") or ""
        ).strip().rstrip("/")
        self.timeout_s: float = float(getattr(settings, "AI_GATEWAY_TIMEOUT_S", 600))
        self.max_pages: int = int(getattr(settings, "AI_GATEWAY_MAX_PAGES", 25))
        self.dpi: int = int(getattr(settings, "AI_GATEWAY_DPI", 150))
        # Hidden reasoning is billed as completion tokens. A positive budget caps
        # it via the gateway's `reasoning.max_tokens`; 0 keeps it uncapped.
        self.reasoning_budget: int = int(
            getattr(settings, "AI_GATEWAY_REASONING_BUDGET", 0) or 0
        )

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.model and self.base_url)

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def _request(
        self,
        method: str,
        path: str,
        payload: Optional[Dict[str, Any]] = None,
        timeout_s: Optional[float] = None,
    ) -> Any:
        url = f"{self.base_url}{path}"
        try:
            response = httpx.request(
                method,
                url,
                json=payload,
                headers=self._headers(),
                timeout=timeout_s or self.timeout_s,
            )
        except httpx.HTTPError as exc:
            raise AiGatewayTransientError(f"AI Gateway transport error: {exc}") from exc

        if response.status_code == 200:
            try:
                return response.json()
            except ValueError as exc:
                raise AiGatewayTransientError("AI Gateway returned a non-JSON body") from exc

        message = self._error_message(response)
        error = (
            AiGatewayTransientError
            if response.status_code in (408, 409, 429) or response.status_code >= 500
            else AiGatewayUnavailableError
        )
        raised = error(f"AI Gateway HTTP {response.status_code}: {message}")
        raised.http_status = response.status_code
        raise raised

    @staticmethod
    def _error_message(response: httpx.Response) -> str:
        try:
            body = response.json()
        except ValueError:
            return response.text[:300]
        error = body.get("error") if isinstance(body, dict) else None
        if isinstance(error, dict):
            return str(error.get("message") or error)[:300]
        if error is not None:
            return str(error)[:300]
        return response.text[:300]

    def list_models(self) -> List[Dict[str, Any]]:
        """Raw model catalogue; used by the availability probe."""
        body = self._request("GET", "/models", timeout_s=60)
        data = body.get("data") if isinstance(body, dict) else body
        return data or []

    def get_balance(self) -> Dict[str, Any]:
        """Gateway credit balance (never contains credentials)."""
        return self._request("GET", "/credits", timeout_s=60)

    def ping(self, model_name: Optional[str] = None, max_tokens: int = 64) -> Dict[str, Any]:
        """Minimum-cost liveness call. Returns availability, latency and billed cost."""
        model = (model_name or self.model).strip()
        payload = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": "Reply with exactly: gateway-online"}],
        }
        started = time.time()
        try:
            data = self._request("POST", "/chat/completions", payload, timeout_s=120)
        except AiGatewayError as exc:
            return {
                "success": False,
                "model": model,
                "http_status": exc.http_status,
                "error": str(exc),
                "duration_ms": int((time.time() - started) * 1000),
            }
        choice = (data.get("choices") or [{}])[0]
        content = (choice.get("message") or {}).get("content")
        return {
            "success": True,
            "model": model,
            "http_status": 200,
            "content": self._coerce_text(content)[:200],
            "usage": self._usage_dict(data.get("usage") or {}),
            "duration_ms": int((time.time() - started) * 1000),
        }

    @staticmethod
    def _coerce_text(content: Any) -> str:
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            chunks = []
            for part in content:
                if isinstance(part, str):
                    chunks.append(part)
                elif isinstance(part, dict) and isinstance(part.get("text"), str):
                    chunks.append(part["text"])
            return "".join(chunks)
        return "" if content is None else str(content)

    @staticmethod
    def _usage_dict(usage: Dict[str, Any]) -> Dict[str, Any]:
        details = usage.get("prompt_tokens_details") or {}
        completion_details = usage.get("completion_tokens_details") or {}
        return {
            "input_tokens": usage.get("prompt_tokens"),
            "output_tokens": usage.get("completion_tokens"),
            "total_tokens": usage.get("total_tokens"),
            "thinking_tokens": completion_details.get("reasoning_tokens"),
            "cached_tokens": details.get("cached_tokens"),
            "cost_usd": usage.get("cost"),
        }

    def _image_part(self, image_path: Path) -> Dict[str, Any]:
        encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
        return {
            "type": "image_url",
            "image_url": {"url": f"data:image/jpeg;base64,{encoded}"},
        }

    @staticmethod
    def _strip_fence(text: str) -> str:
        stripped = (text or "").strip()
        if not stripped.startswith("```"):
            return stripped
        lines = stripped.splitlines()
        lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        return "\n".join(lines).strip()

    def _parse_response(self, content: Any, response_schema: Any) -> Any:
        text = self._strip_fence(self._coerce_text(content))
        if not text:
            raise AiGatewayTransientError("AI Gateway returned an empty message body")
        try:
            payload = json.loads(text)
        except ValueError as exc:
            raise AiGatewayTransientError(
                f"AI Gateway returned non-JSON content: {text[:200]}"
            ) from exc
        # Qwen sometimes wraps the single grading object in a one-element array.
        if isinstance(payload, list):
            payload = next((item for item in payload if isinstance(item, dict)), None)
            if payload is None:
                raise AiGatewayTransientError(
                    "AI Gateway returned a JSON array without an object element"
                )
        return response_schema.model_validate(payload)

    def grade_student_submission(
        self,
        *,
        pdf_path: Path,
        submission_id: str,
        system_instruction: str,
        prompt_text: str,
        response_schema: Any,
        model_name: Optional[str] = None,
        max_output_tokens: int = 16000,
        reasoning_budget: Optional[int] = None,
    ) -> Tuple[Any, Dict[str, Any], int]:
        """
        One multimodal grading pass through the gateway.

        Returns ``(parsed_result, usage, duration_ms)`` where ``usage['cost_usd']``
        is the gateway-billed amount for the request.
        """
        model = (model_name or self.model).strip()
        if not self.is_configured:
            raise AiGatewayNotConfiguredError("AI_GATEWAY_API_KEY / AI_GATEWAY_MODEL are not set")

        pages = PDFService.render_pdf_pages_to_images(
            Path(pdf_path), submission_id, dpi=self.dpi, reuse_if_fresh=True
        )
        if not pages:
            raise AiGatewayUnavailableError(f"Could not rasterize pages for {pdf_path}")
        pages = pages[: self.max_pages]

        total_pages = len(pages)
        content: List[Dict[str, Any]] = []
        for idx, page in enumerate(pages, start=1):
            content.append({"type": "text", "text": f"--- PAGE {idx} OF {total_pages} ---"})
            content.append(self._image_part(page))
        content.append({"type": "text", "text": prompt_text})

        payload: Dict[str, Any] = {
            "model": model,
            "temperature": 0,
            "max_tokens": max_output_tokens,
            "messages": [
                {"role": "system", "content": system_instruction},
                {"role": "user", "content": content},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "grading_result",
                    "strict": True,
                    "schema": response_schema.model_json_schema(),
                },
            },
        }

        budget = self.reasoning_budget if reasoning_budget is None else int(reasoning_budget)
        if budget > 0:
            # Omitting `reasoning` leaves the model on its provider default, which
            # was generating 6k-11k thinking tokens per paper.
            payload["reasoning"] = {"max_tokens": budget, "enabled": True}

        started = time.time()
        try:
            data = self._request("POST", "/chat/completions", payload)
        except AiGatewayUnavailableError as exc:
            # Some upstream providers reject a strict JSON schema but still honor
            # plain JSON mode; retry once before giving up on the gateway.
            if "schema" not in str(exc).lower() and "response_format" not in str(exc).lower():
                raise
            payload["response_format"] = {"type": "json_object"}
            data = self._request("POST", "/chat/completions", payload)
        duration_ms = int((time.time() - started) * 1000)

        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        parsed = self._parse_response(message.get("content"), response_schema)
        usage = self._usage_dict(data.get("usage") or {})
        usage["model_name"] = model
        usage["page_count"] = len(pages)
        logger.info(
            "[Telemetry] %s via AI Gateway | STUDENT_GRADING | SUCCESS | %sms | "
            "in=%s, out=%s, reasoning=%s | cost=$%s",
            model,
            duration_ms,
            usage.get("input_tokens"),
            usage.get("output_tokens"),
            usage.get("thinking_tokens"),
            usage.get("cost_usd"),
        )
        return parsed, usage, duration_ms


ai_gateway_client = AiGatewayClient()
