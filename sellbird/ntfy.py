"""Zero-cost ($0) instant HTTP push notifications via ntfy (`https://ntfy.sh` or self-hosted).

Features:
- Simple HTTP POST delivery to `<server>/<topic>` with zero paid SaaS dependencies.
- Optional Bearer token via environment variable (`token_env`, default `NTFY_TOKEN`).
- Built-in Zero-PII masking (`redact_pii=True` by default, aligned with Costa Rica
  Ley N.° 8968 PRODHAB): masks email local-parts (`n***@domain.com`) and phone
  numbers while keeping company/domain context readable on mobile notifications.
- Never raises: notification hiccups must never block lead capture or email sending.
"""

from __future__ import annotations

import logging
import os
import re

import httpx

logger = logging.getLogger("sellbird.ntfy")

_EMAIL_MASK_RE = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,63})\b")
_PHONE_MASK_RE = re.compile(r"(?:\+\d{1,3}[\s-]?)?(?:\(?\d{3,4}\)?[\s-]?\d{4}|\d{4}[\s-]\d{4})\b")


def redact_text_pii(text: str) -> str:
    """Mask email local-parts and phone numbers while keeping domain & company names."""
    if not text:
        return ""
    masked = _EMAIL_MASK_RE.sub(r"\1***@\2", text)
    masked = _PHONE_MASK_RE.sub("[tel-redacted]", masked)
    return masked


async def send_ntfy(
    config,
    *,
    title: str,
    message: str,
    tags: list[str] | None = None,
    click_url: str = "",
    token: str = "",
    timeout: float = 5.0,
    transport: httpx.AsyncBaseTransport | httpx.BaseTransport | None = None,
) -> bool:
    """Publish one push alert to ntfy. Returns True on 2xx, False otherwise."""
    if config is None or not getattr(config, "enabled", False):
        return False

    topic = str(getattr(config, "topic", "") or os.environ.get("NTFY_TOPIC", "")).strip()
    if not topic:
        return False

    server = str(getattr(config, "server", "https://ntfy.sh") or "https://ntfy.sh").rstrip("/")
    redact = bool(getattr(config, "redact_pii", True))

    safe_title = redact_text_pii(title) if redact else title
    safe_body = redact_text_pii(message) if redact else message
    safe_title = re.sub(r"[\r\n]+", " ", safe_title).strip()[:160]

    headers: dict[str, str] = {
        "Title": safe_title or "Sellbird Alert",
        "Priority": str(getattr(config, "priority", "default") or "default"),
    }
    if tags:
        clean_tags = [re.sub(r"[^A-Za-z0-9_+-]", "", t) for t in tags if t]
        if clean_tags:
            headers["Tags"] = ",".join(clean_tags[:8])
    if click_url and click_url.startswith(("https://", "http://localhost")):
        headers["Click"] = click_url.strip()

    auth_token = token.strip()
    if not auth_token:
        env_var = str(getattr(config, "token_env", "NTFY_TOKEN") or "").strip()
        if env_var:
            auth_token = os.environ.get(env_var, "").strip()
    if auth_token:
        headers["Authorization"] = f"Bearer {auth_token}"

    url = f"{server}/{topic}"
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(timeout),
            transport=transport,
        ) as client:
            resp = await client.post(
                url,
                content=safe_body.encode("utf-8"),
                headers=headers,
            )
            return 200 <= resp.status_code < 300
    except Exception as e:
        logger.debug("ntfy push delivery skipped (%s)", type(e).__name__)
        return False
