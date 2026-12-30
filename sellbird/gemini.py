"""Google Gemini Interactions API (v1) runtime for Sellbird's Brain.

Designed for $0 / Free Tier and Google Antigravity workflows:
- Uses the stable Gemini Interactions API (`POST /v1/interactions`) over HTTPS
  via `httpx` (already part of Sellbird — zero extra binary or heavy SDK
  dependencies).
- Defaults to ``gemini-helium`` (1M context, fast, Free Tier friendly).
- Automatically upgrades deprecated Gemini model identifiers
  (``gemini-2.5-*``, ``gemini-2.0-*``, ``gemini-1.5-*``, ``gemini-4-argon``)
  to ``gemini-helium`` so old configs never break.
- Strictly text-only & tool-less: ``store: False`` and no ``tools`` field are
  sent, preserving Sellbird's untrusted-web-content isolation guarantee.
"""

from __future__ import annotations

import hashlib
import logging
import os
import time
from dataclasses import dataclass
from typing import Callable

import httpx

logger = logging.getLogger("sellbird.gemini")

INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1/interactions"
DEFAULT_MODEL = "gemini-helium"
AI_STUDIO_KEYS_URL = "https://aistudio.google.com/app/api-keys"

_DEPRECATED_PREFIXES = (
    "gemini-1.0",
    "gemini-1.5",
    "gemini-2.0",
    "gemini-2.5",
    "gemini-4-argon",
)


def normalize_gemini_model(model: str | None) -> str:
    """Return a current Gemini model ID, upgrading deprecated names to ``gemini-helium``."""
    raw = (model or "").strip()
    if not raw:
        return DEFAULT_MODEL
    lowered = raw.lower()
    if any(lowered.startswith(prefix) for prefix in _DEPRECATED_PREFIXES):
        logger.warning(
            "Deprecated Gemini model %r configured; substituting %r.",
            raw,
            DEFAULT_MODEL,
        )
        return DEFAULT_MODEL
    return raw


def resolve_api_key(explicit: str | None = None) -> str:
    """Read the Gemini API key from explicit config, GEMINI_API_KEY, or GOOGLE_API_KEY."""
    if explicit and explicit.strip():
        return explicit.strip()
    for env_name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        val = os.environ.get(env_name, "").strip()
        if val:
            return val
    return ""


class GeminiError(Exception):
    """Structured error raised by GeminiClient."""

    def __init__(self, message: str, *, kind: str = "transient", retryable: bool = False):
        super().__init__(message)
        self.kind = kind
        self.retryable = retryable


@dataclass(frozen=True)
class GeminiResult:
    text: str
    model: str
    interaction_id: str
    duration_ms: int
    usage: dict


class GeminiQuotaClient:
    """Placeholder quota reader for Gemini API keys (no undocumented OAuth gauge)."""

    async def get_utilization(self):
        return None

    def invalidate(self):
        return None


def _extract_output_text(payload: dict) -> str:
    """Extract the trailing model text from a Gemini Interactions v1 response."""
    direct = payload.get("output_text")
    if isinstance(direct, str) and direct:
        return direct

    steps = payload.get("steps")
    if not isinstance(steps, list):
        return ""

    # Walk trailing model_output steps (matching google-genai's output_text helper).
    collected: list[str] = []
    for step in reversed(steps):
        if not isinstance(step, dict):
            continue
        if step.get("type") != "model_output":
            if collected:
                break
            continue
        parts: list[str] = []
        for item in step.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "text":
                txt = item.get("text")
                if isinstance(txt, str):
                    parts.append(txt)
        if parts:
            collected.append("".join(parts))
    collected.reverse()
    return "".join(collected)


class GeminiClient:
    """Isolated text-only client for the Gemini Interactions v1 endpoint."""

    def __init__(
        self,
        model: str = "",
        *,
        api_key: str | None = None,
        base_url: str = INTERACTIONS_URL,
        transport: httpx.AsyncBaseTransport | httpx.BaseTransport | None = None,
    ):
        self.requested_model = (model or "").strip()
        self.model = normalize_gemini_model(self.requested_model)
        self._explicit_key = api_key
        self.base_url = base_url
        self._transport = transport

    def fingerprint(self) -> tuple[str, str]:
        """Changes whenever the configured model or API key changes (never stores raw key)."""
        key = resolve_api_key(self._explicit_key)
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12] if key else ""
        return (self.model, digest)

    async def preflight(self) -> None:
        """Verify credentials exist locally without consuming tokens."""
        key = resolve_api_key(self._explicit_key)
        if not key:
            raise GeminiError(
                f"GEMINI_API_KEY is not set in .env or environment. "
                f"Get a free key at {AI_STUDIO_KEYS_URL} and add GEMINI_API_KEY=... to .env.",
                kind="auth",
                retryable=False,
            )

    async def run(
        self,
        prompt: str,
        *,
        timeout: float = 300.0,
        expect_json: bool = False,
        skip_if: Callable[[], str] | None = None,
    ) -> GeminiResult:
        if skip_if is not None:
            reason = skip_if()
            if reason:
                raise GeminiError(reason, kind="paused", retryable=False)

        key = resolve_api_key(self._explicit_key)
        if not key:
            raise GeminiError(
                f"GEMINI_API_KEY is not set. Get a free key at {AI_STUDIO_KEYS_URL}.",
                kind="auth",
                retryable=False,
            )

        effective_input = prompt
        if expect_json:
            effective_input = (
                f"{prompt.rstrip()}\n\n"
                "IMPORTANT: Respond ONLY with a single valid JSON value (no prose or markdown commentary)."
            )

        body: dict = {
            "model": self.model,
            "input": effective_input,
            "store": False,
        }

        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": key,
        }

        t0 = time.monotonic()
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(timeout),
                transport=self._transport,
            ) as client:
                resp = await client.post(self.base_url, json=body, headers=headers)
        except httpx.TimeoutException as e:
            raise GeminiError(
                f"Gemini call timed out after {timeout:.0f}s.",
                kind="timeout",
                retryable=True,
            ) from e
        except httpx.HTTPError as e:
            raise GeminiError(
                f"Gemini network error ({type(e).__name__}).",
                kind="network",
                retryable=True,
            ) from e

        duration_ms = int((time.monotonic() - t0) * 1000)

        if resp.status_code == 429:
            raise GeminiError(
                "Gemini rate or quota limit reached (HTTP 429).",
                kind="usage_limit",
                retryable=False,
            )
        if resp.status_code in (401, 403):
            detail = _error_message(resp)
            if "quota" in detail.lower() or "resource_exhausted" in detail.lower():
                raise GeminiError(
                    f"Gemini quota limit reached: {detail}",
                    kind="usage_limit",
                    retryable=False,
                )
            raise GeminiError(
                f"Gemini authentication failed (HTTP {resp.status_code}): {detail or 'check GEMINI_API_KEY'}.",
                kind="auth",
                retryable=False,
            )
        if resp.status_code >= 500:
            raise GeminiError(
                f"Gemini server error (HTTP {resp.status_code}).",
                kind="server",
                retryable=True,
            )
        if resp.status_code >= 400:
            detail = _error_message(resp)
            # Keep graceful single-retry fallback if an endpoint rejects JSON-mode hints
            if expect_json and any(
                tok in detail.lower()
                for tok in ("response_format", "mime_type", "json", "unsupported")
            ):
                return await self.run(prompt, timeout=timeout, expect_json=False, skip_if=skip_if)
            raise GeminiError(
                f"Gemini request rejected (HTTP {resp.status_code}): {detail}",
                kind="setup",
                retryable=False,
            )

        try:
            payload = resp.json()
        except ValueError as e:
            raise GeminiError(
                "Gemini returned invalid JSON response.",
                kind="server",
                retryable=True,
            ) from e

        status = str(payload.get("status") or "completed")
        if status in ("failed", "cancelled"):
            err_obj = payload.get("error") or {}
            msg = err_obj.get("message") if isinstance(err_obj, dict) else str(err_obj)
            raise GeminiError(
                f"Gemini interaction {status}: {msg or 'unknown error'}",
                kind="transient",
                retryable=True,
            )

        raw_usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
        usage = {
            "input_tokens": int(raw_usage.get("input_tokens") or raw_usage.get("prompt_token_count") or 0),
            "output_tokens": int(raw_usage.get("output_tokens") or raw_usage.get("candidates_token_count") or 0),
            "cache_read_tokens": int(raw_usage.get("cached_content_token_count") or raw_usage.get("cache_read_tokens") or 0),
            "cache_creation_tokens": 0,
            "cost_usd": 0.0,
        }
        out_text = _extract_output_text(payload).strip()
        if expect_json:
            out_text = _clean_json_text(out_text)
        return GeminiResult(
            text=out_text,
            model=str(payload.get("model") or self.model),
            interaction_id=str(payload.get("id") or ""),
            duration_ms=duration_ms,
            usage=usage,
        )


def _clean_json_text(raw: str) -> str:
    """Strip surrounding ```json ... ``` fences if present while keeping raw JSON intact."""
    text = (raw or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def _error_message(resp: httpx.Response) -> str:
    try:
        data = resp.json()
        if isinstance(data, dict):
            err = data.get("error")
            if isinstance(err, dict):
                return str(err.get("message") or err.get("status") or "")[:240]
            if err:
                return str(err)[:240]
    except Exception:
        pass
    return (resp.text or "").strip()[:240]
