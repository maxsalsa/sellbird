"""Tests for the native Google Gemini Interactions API (v1) brain provider.

Ensures:
1. Claude remains the default provider (zero regressions).
2. ``brain.provider: gemini`` defaults to ``gemini-helium`` ($0 Free Tier friendly).
3. Legacy/deprecated Gemini model strings (``gemini-2.5-*``, ``gemini-2.0-*``,
   ``gemini-1.5-*``, ``gemini-4-argon``) are automatically upgraded to
   ``gemini-helium``.
4. Calls use the stable Gemini Interactions API (``POST /v1/interactions``)
   with ``store: false`` and ZERO tools attached (strict text-only isolation).
5. Missing ``GEMINI_API_KEY`` / ``GOOGLE_API_KEY`` pauses cleanly on preflight
   and ``think()`` without crashing.
6. HTTP 429 / RESOURCE_EXHAUSTED triggers Sellbird's usage-limit pause.
7. Usage counters and ``usage_events`` record ``provider="gemini"``.
"""

import json
import os
import tempfile

import httpx
import pytest
import pytest_asyncio
import yaml

from sellbird.brain import BRAIN_STATUS_KEY, Brain, parse_brain_status
from sellbird.config import BrainConfig, SellbirdConfig, load_brain_config
from sellbird.state import StateManager

BASE = {
    "persona": {"name": "Max Salazar", "company": "BDS <devs>", "role": "Founder",
                "email": "maxi.salsa@gmail.com", "linkedin": "", "tone": "warm"},
    "product": {"name": "CONSTRUCTA CR", "description": "Presupuestos de obra",
                "pricing": "$0 trial", "key_benefits": ["IVA 13% auto"],
                "objection_responses": {}},
    "icp": {"industries": ["Construction"], "company_size": "5-100",
            "titles": ["Ingeniero"], "geography": ["Costa Rica"]},
}


@pytest_asyncio.fixture
async def state():
    with tempfile.TemporaryDirectory() as tmpdir:
        sm = StateManager(os.path.join(tmpdir, "test.db"))
        await sm.init_db()
        yield sm


def test_gemini_provider_accepted_while_claude_remains_default(tmp_path):
    assert SellbirdConfig(**BASE).brain.provider == "claude"
    cfg = BrainConfig(provider=" Gemini ", model="gemini-helium")
    assert cfg.provider == "gemini"
    assert cfg.model == "gemini-helium"

    path = tmp_path / "sellbird.yaml"
    path.write_text(yaml.dump({"brain": {"provider": "gemini"}}))
    loaded = load_brain_config(str(path))
    assert loaded.provider == "gemini"
    assert loaded.model == ""


def test_deprecated_gemini_models_normalize_to_gemini_helium():
    from sellbird.gemini import DEFAULT_MODEL, normalize_gemini_model

    assert DEFAULT_MODEL == "gemini-helium"
    assert normalize_gemini_model("") == "gemini-helium"
    assert normalize_gemini_model("gemini-2.5-flash") == "gemini-helium"
    assert normalize_gemini_model("gemini-2.0-flash-exp") == "gemini-helium"
    assert normalize_gemini_model("gemini-1.5-pro") == "gemini-helium"
    assert normalize_gemini_model("gemini-4-argon") == "gemini-helium"
    # Current models stay untouched
    assert normalize_gemini_model("gemini-3.5-flash-lite") == "gemini-3.5-flash-lite"
    assert normalize_gemini_model("gemini-4-neon") == "gemini-4-neon"
    assert normalize_gemini_model("gemini-4-carbon") == "gemini-4-carbon"


@pytest.mark.asyncio
async def test_gemini_preflight_pauses_when_api_key_missing(state, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    brain = Brain(state, BrainConfig(provider="gemini"))
    reason = await brain.preflight()
    assert "GEMINI_API_KEY" in reason
    assert "aistudio.google.com" in reason

    stored = parse_brain_status(await state.get_setting(BRAIN_STATUS_KEY))
    assert stored["provider"] == "gemini"
    assert stored["status"] == "paused"
    assert stored["kind"] == "auth"


@pytest.mark.asyncio
async def test_gemini_brain_calls_v1_interactions_text_only_and_records_usage(state, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key-123")
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "id": "int_bds_001",
                "status": "completed",
                "model": "gemini-helium",
                "steps": [
                    {
                        "type": "model_output",
                        "content": [{"type": "text", "text": '{"score": 95, "ok": true}'}],
                    }
                ],
                "usage": {
                    "input_tokens": 120,
                    "output_tokens": 18,
                    "total_tokens": 138,
                },
            },
        )

    brain = Brain(state, BrainConfig(provider="gemini", model="gemini-2.5-flash"))
    brain.gemini._transport = httpx.MockTransport(handler)

    assert await brain.preflight() == ""
    parsed = await brain.think_json("Evaluate GRA Constructora", agent="scout", task="score")
    assert parsed == {"score": 95, "ok": True}

    # Verify endpoint, auth header, model upgrade, and zero-tools isolation
    assert captured["url"] == "https://generativelanguage.googleapis.com/v1/interactions"
    assert captured["headers"]["x-goog-api-key"] == "test-gemini-key-123"
    assert captured["body"]["model"] == "gemini-helium"
    assert captured["body"]["store"] is False
    assert "tools" not in captured["body"]
    assert "Evaluate GRA Constructora" in captured["body"]["input"]

    # Usage accounting
    assert await state.get_usage_today("gemini") == 1
    assert await state.get_usage_today("claude") == 0
    by_prov = await state.usage_by_provider(days=1)
    assert len(by_prov) == 1
    assert by_prov[0]["provider"] == "gemini"
    assert by_prov[0]["input_tokens"] == 120
    assert by_prov[0]["output_tokens"] == 18
    assert by_prov[0]["cost_usd"] == 0.0


@pytest.mark.asyncio
async def test_gemini_429_triggers_usage_limit_pause(state, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key-123")
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(
            429,
            json={"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
                            "message": "Quota exceeded for free tier"}},
        )

    brain = Brain(state, BrainConfig(provider="gemini"))
    brain.gemini._transport = httpx.MockTransport(handler)

    out = await brain.think("hello", max_retries=2)
    assert out == ""
    assert calls["n"] == 1  # Non-retryable usage limit pauses immediately
    assert "Gemini usage limit reached" in brain.paused_reason

    # Subsequent call while paused skips HTTP completely
    out2 = await brain.think("hello again")
    assert out2 == ""
    assert calls["n"] == 1


@pytest.mark.asyncio
async def test_setup_wizard_checks_gemini_without_claude_cli(monkeypatch):
    import sellbird.setup as setup_mod

    called = {"claude": 0, "codex": 0, "gemini": 0}
    monkeypatch.setattr(
        setup_mod,
        "_ask_brain_config",
        lambda: BrainConfig(provider="gemini", model="gemini-helium"),
    )
    monkeypatch.setattr(setup_mod, "_check_claude_cli", lambda: False)

    wiz = setup_mod.SetupWizard()

    async def fake_check_claude():
        called["claude"] += 1

    async def fake_check_codex():
        called["codex"] += 1

    monkeypatch.setattr(wiz, "_check_claude", fake_check_claude)
    monkeypatch.setattr(wiz, "_check_codex", fake_check_codex)
    monkeypatch.setattr(wiz, "_check_python_packages", lambda: None)
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-setup-key")
    monkeypatch.setattr(setup_mod, "_test_claude", lambda brain: _async_true())

    await wiz._check_prerequisites()
    assert called["claude"] == 0
    assert called["codex"] == 0
    assert wiz.brain_config.provider == "gemini"


async def _async_true():
    return True

