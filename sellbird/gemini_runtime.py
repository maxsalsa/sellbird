"""Gemini runtime for Sellbird — supports two zero-extra-dependency modes:

1. ``brain.provider: gemini`` — runs the official Gemini CLI
   (``@google/gemini-cli``) headless on the operator's Google account (free
   daily tier or Google AI Pro/Ultra, no API key required). Every call runs in
   a fresh empty working directory with the prompt passed over stdin (never in
   argv) so local ``GEMINI.md`` files and workspace context stay out of
   untrusted prospect prompts.

2. ``brain.provider: gemini_api`` — calls the Gemini Developer API directly
   over HTTPS via ``httpx`` using ``GEMINI_API_KEY`` (or ``GOOGLE_API_KEY``),
   sending the key in the ``x-goog-api-key`` header (never in the URL). Ideal
   for headless servers, Docker, or Google AI Studio's free tier.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

import httpx

DEFAULT_API_MODEL = "gemini-2.5-flash"
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
HELP_TIMEOUT_SECONDS = 30

# Strip instruction/session env vars that could inject workspace prompts.
STRIPPED_ENV = (
    "GEMINI_SYSTEM_MD",
    "GEMINI_CLI_SYSTEM_SETTINGS_PATH",
    "OLDPWD",
)

INSTALL_HINT = (
    "Install the Gemini CLI ('npm install -g @google/gemini-cli') and sign in "
    "once by running 'gemini' (free with a Google account, no API key needed). "
    "Or set brain.provider: gemini_api with GEMINI_API_KEY in .env."
)

_AUTH_PATTERNS = (
    "not logged in",
    "login required",
    "unauthenticated",
    "invalid api key",
    "api key not valid",
    "api_key_invalid",
    "authentication failed",
    "unauthorized",
    "please sign in",
)

_LIMIT_PATTERNS = (
    "resource_exhausted",
    "quota exceeded",
    "rate limit",
    "too many requests",
    "daily limit",
    "429",
)

_capable: dict[tuple, bool] = {}
_capable_lock = threading.Lock()


class GeminiRuntimeError(Exception):
    """A Gemini CLI or API failure classified for Brain retry/pause handling."""

    def __init__(self, message: str, *, kind: str = "setup", retryable: bool = False):
        super().__init__(message)
        self.kind = kind
        self.retryable = retryable


@dataclass
class GeminiResult:
    text: str
    model: str = ""
    duration_ms: int = 0
    usage: dict = field(default_factory=lambda: {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "cache_creation_tokens": 0,
        "cost_usd": 0.0,
    })


class GeminiQuotaClient:
    """Placeholder quota reader so Brain falls back to Sellbird's daily call cap."""

    async def get_utilization(self):
        return None


def find_gemini(env: Mapping[str, str] | None = None) -> str | None:
    """Full path of the ``gemini`` CLI on PATH."""
    path = (os.environ if env is None else env).get("PATH")
    return shutil.which("gemini", path=path)


def runtime_env(cwd: str, base: Mapping[str, str] | None = None) -> dict[str, str]:
    """Child environment for isolated Gemini CLI calls."""
    env = dict(os.environ if base is None else base)
    for key in STRIPPED_ENV:
        env.pop(key, None)
    env["PWD"] = cwd
    env["NO_COLOR"] = "1"
    return env


@contextmanager
def isolated_cwd():
    """Fresh empty directory outside the checkout so no local GEMINI.md loads."""
    with tempfile.TemporaryDirectory(
        prefix="sellbird-gemini-", ignore_cleanup_errors=True
    ) as tmp:
        yield str(Path(tmp).resolve())


def _fingerprint(executable: str) -> tuple:
    real = os.path.realpath(executable)
    try:
        st = os.stat(real)
        return (real, st.st_mtime_ns, st.st_size)
    except OSError:
        return (real, None, None)


def fingerprint(env: Mapping[str, str] | None = None) -> tuple:
    """Changes when the installed Gemini CLI changes."""
    exe = find_gemini(env)
    return _fingerprint(exe) if exe else ("", None, None)


def api_key(env: Mapping[str, str] | None = None) -> str:
    """Read GEMINI_API_KEY (or fallback GOOGLE_API_KEY) without logging it."""
    src = os.environ if env is None else env
    return (src.get("GEMINI_API_KEY") or src.get("GOOGLE_API_KEY") or "").strip()


def api_fingerprint(env: Mapping[str, str] | None = None) -> tuple:
    """Opaque presence fingerprint (never exposes the key itself)."""
    key = api_key(env)
    return ("gemini_api", bool(key), len(key))


def check_api_key(env: Mapping[str, str] | None = None) -> str:
    """Ensure a Gemini API key is configured for ``brain.provider: gemini_api``."""
    key = api_key(env)
    if not key:
        raise GeminiRuntimeError(
            "GEMINI_API_KEY is not set. Add GEMINI_API_KEY=... to .env "
            "(free tier available at https://aistudio.google.com/apikey), "
            "or switch to brain.provider: gemini to use Gemini CLI with no API key.",
            kind="auth",
            retryable=False,
        )
    return key


def _probe_help(executable: str) -> str:
    with isolated_cwd() as cwd:
        out = subprocess.run(
            [executable, "--help"],
            cwd=cwd,
            env=runtime_env(cwd),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=HELP_TIMEOUT_SECONDS,
        )
    out.check_returncode()
    return (out.stdout or "") + (out.stderr or "")


def check_cli(env: Mapping[str, str] | None = None) -> str:
    """Verify the Gemini CLI is installed and supports headless prompt mode."""
    exe = find_gemini(env)
    if not exe:
        raise GeminiRuntimeError(
            f"Gemini CLI not found on PATH. {INSTALL_HINT}",
            kind="setup",
            retryable=False,
        )
    key = _fingerprint(exe)
    with _capable_lock:
        if _capable.get(key):
            return exe
    try:
        help_text = _probe_help(exe)
    except (OSError, subprocess.SubprocessError) as e:
        raise GeminiRuntimeError(
            f"Could not run '{exe} --help' to verify Gemini CLI ({type(e).__name__}).",
            kind="setup",
            retryable=False,
        ) from e
    if not re.search(r"(?<![\w-])(-p|--prompt)(?![\w-])", help_text):
        raise GeminiRuntimeError(
            f"This Gemini CLI ({exe}) does not advertise headless prompt mode (-p/--prompt). "
            "Update with 'npm install -g @google/gemini-cli@latest'.",
            kind="setup",
            retryable=False,
        )
    with _capable_lock:
        _capable[key] = True
    return exe


def clear_cache():
    with _capable_lock:
        _capable.clear()


def build_command(executable: str, model: str = "") -> list[str]:
    """argv for one isolated headless Gemini CLI call (prompt travels on stdin)."""
    cmd = [executable, "-p", "", "--output-format", "json"]
    if model:
        cmd += ["-m", model]
    return cmd


def classify_error_text(text: str) -> tuple[str, bool]:
    """Return (kind, retryable) from CLI stderr or API error message."""
    low = (text or "").lower()
    if any(p in low for p in _AUTH_PATTERNS):
        return "auth", False
    if any(p in low for p in _LIMIT_PATTERNS):
        return "usage_limit", False
    return "transient", True


def parse_cli_output(raw: str, default_model: str = "") -> GeminiResult:
    """Parse ``gemini --output-format json`` output, falling back to plain text."""
    stripped = (raw or "").strip()
    if not stripped:
        return GeminiResult(text="", model=default_model)

    # Some CLI versions print notices before the JSON object; extract the JSON object if present.
    candidate = stripped
    if not candidate.startswith("{"):
        idx = candidate.find("{")
        if idx != -1:
            candidate = candidate[idx:]

    try:
        payload = json.loads(candidate)
    except json.JSONDecodeError:
        return GeminiResult(text=stripped, model=default_model)

    if not isinstance(payload, dict):
        return GeminiResult(text=stripped, model=default_model)

    if payload.get("error"):
        err = payload["error"]
        msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
        kind, retryable = classify_error_text(msg)
        raise GeminiRuntimeError(msg[:400], kind=kind, retryable=retryable)

    text = str(payload.get("response") or payload.get("result") or payload.get("text") or "")
    usage = {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "cache_creation_tokens": 0,
        "cost_usd": 0.0,
    }
    used_model = default_model
    stats = payload.get("stats")
    if isinstance(stats, dict):
        models = stats.get("models")
        if isinstance(models, dict) and models:
            used_model = next(iter(models.keys()), default_model)
            for mstats in models.values():
                if not isinstance(mstats, dict):
                    continue
                toks = mstats.get("tokens") or {}
                if isinstance(toks, dict):
                    usage["input_tokens"] += int(toks.get("prompt") or toks.get("input") or 0)
                    usage["output_tokens"] += int(toks.get("candidates") or toks.get("output") or 0)
                    usage["cache_read_tokens"] += int(toks.get("cached") or 0)
    return GeminiResult(text=text.strip(), model=used_model, usage=usage)


async def run_cli(
    prompt: str,
    *,
    model: str = "",
    timeout: float = 300.0,
    env: Mapping[str, str] | None = None,
) -> GeminiResult:
    """Run one isolated Gemini CLI call with prompt on stdin."""
    executable = await asyncio.to_thread(check_cli, env)
    cmd = build_command(executable, model)
    started = time.monotonic()

    with isolated_cwd() as cwd:
        process = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=cwd,
            env=runtime_env(cwd, env),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(prompt.encode("utf-8")),
                timeout=timeout,
            )
        except asyncio.TimeoutError:
            try:
                process.kill()
                await process.wait()
            except ProcessLookupError:
                pass
            raise GeminiRuntimeError(
                f"Gemini CLI timed out after {timeout:.0f}s.",
                kind="transient",
                retryable=True,
            )
        except BaseException:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(process.wait(), timeout=10.0)
            except Exception:
                pass
            raise

    duration_ms = int((time.monotonic() - started) * 1000)
    if process.returncode != 0:
        err_text = (stderr or stdout or b"").decode(errors="replace").strip()
        kind, retryable = classify_error_text(err_text)
        raise GeminiRuntimeError(
            f"Gemini CLI exited with code {process.returncode}: {err_text[:300]}",
            kind=kind,
            retryable=retryable,
        )

    raw = (stdout or b"").decode(errors="replace").strip()
    result = parse_cli_output(raw, default_model=model or "gemini-cli")
    result.duration_ms = duration_ms
    return result


async def run_api(
    prompt: str,
    *,
    model: str = "",
    expect_json: bool = False,
    timeout: float = 120.0,
    env: Mapping[str, str] | None = None,
    client: httpx.AsyncClient | None = None,
) -> GeminiResult:
    """Call Gemini Developer API directly over HTTPS using GEMINI_API_KEY."""
    key = check_api_key(env)
    chosen_model = (model or DEFAULT_API_MODEL).strip()
    url = f"{GEMINI_API_BASE}/{chosen_model}:generateContent"

    body: dict = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
    }
    if expect_json:
        body["generationConfig"] = {"responseMimeType": "application/json"}

    started = time.monotonic()
    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=timeout)
    try:
        resp = await http.post(
            url,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": key,
            },
            json=body,
            timeout=timeout,
        )
    except httpx.TimeoutException as e:
        raise GeminiRuntimeError(
            f"Gemini API request timed out after {timeout:.0f}s.",
            kind="transient",
            retryable=True,
        ) from e
    except httpx.HTTPError as e:
        raise GeminiRuntimeError(
            f"Gemini API network error ({type(e).__name__}).",
            kind="transient",
            retryable=True,
        ) from e
    finally:
        if owns_client:
            await http.aclose()

    duration_ms = int((time.monotonic() - started) * 1000)
    if resp.status_code != 200:
        detail = ""
        try:
            err_json = resp.json()
            detail = str((err_json.get("error") or {}).get("message") or resp.text)
        except Exception:
            detail = resp.text
        if resp.status_code in (401, 403):
            raise GeminiRuntimeError(
                f"Gemini API authentication error (HTTP {resp.status_code}): {detail[:300]}",
                kind="auth",
                retryable=False,
            )
        if resp.status_code == 429:
            raise GeminiRuntimeError(
                f"Gemini API rate/quota limit reached (HTTP 429): {detail[:300]}",
                kind="usage_limit",
                retryable=False,
            )
        retryable = resp.status_code >= 500 or resp.status_code == 408
        raise GeminiRuntimeError(
            f"Gemini API HTTP {resp.status_code}: {detail[:300]}",
            kind="transient" if retryable else "setup",
            retryable=retryable,
        )

    data = resp.json()
    parts: list[str] = []
    for cand in data.get("candidates") or []:
        content = cand.get("content") or {}
        for part in content.get("parts") or []:
            if isinstance(part, dict) and part.get("text"):
                parts.append(str(part["text"]))
        if parts:
            break

    meta = data.get("usageMetadata") or {}
    usage = {
        "input_tokens": int(meta.get("promptTokenCount") or 0),
        "output_tokens": int(meta.get("candidatesTokenCount") or 0),
        "cache_read_tokens": int(meta.get("cachedContentTokenCount") or 0),
        "cache_creation_tokens": 0,
        "cost_usd": 0.0,
    }
    return GeminiResult(
        text="".join(parts).strip(),
        model=chosen_model,
        duration_ms=duration_ms,
        usage=usage,
    )
