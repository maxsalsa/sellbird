"""Wave 2 Kaizen integration tests covering:
- CLI `train --provider gemini` and `status` `Gemini calls today` counter
- Dashboard `_agent_name()` and paused usage banner labeling `"Gemini"`
- `GeminiClient.run(expect_json=True)` strict JSON prompt/output handling without
  unsupported payload fields on `v1/interactions` (while preserving graceful 400 fallback)
- Clean trimmed strings across `profiles/bds/quinticasancarlos.yaml`
- `scripts/bds_qa_ecosystem.py` filtering `README.md` from `upgrade_bundles` and
  evaluating `is-agentic` readiness checks (`markdown_negotiation`, `agent_404`, `raw_text_ratio`)
- Google Antigravity `/theme` pack at `.agents/themes/bds-pura-vida-dark.json` tracked in Git
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import tempfile

import httpx
import pytest
import pytest_asyncio
import yaml
from fastapi.testclient import TestClient

import sellbird.brain as brain_mod
import sellbird.cli as cli
import sellbird.config as config_mod
import sellbird.dashboard as dash
import sellbird.state as state_mod
import sellbird.trainer as trainer_mod
from sellbird.brain import Brain
from sellbird.config import BrainConfig, SellbirdConfig
from sellbird.gemini import GeminiClient
from sellbird.paths import PROJECT_ROOT
from sellbird.state import StateManager


@pytest_asyncio.fixture
async def state():
    with tempfile.TemporaryDirectory() as tmpdir:
        sm = StateManager(os.path.join(tmpdir, "test.db"))
        await sm.init_db()
        yield sm


@pytest.fixture
def dash_client(monkeypatch, tmp_path):
    db = tmp_path / "sellbird.db"
    asyncio.run(StateManager(str(db)).init_db())
    monkeypatch.setattr(dash, "DB_PATH", db)
    monkeypatch.setattr(dash, "_quota_clients", {})
    dash.token_store.configure(tmp_path / "data" / "dashboard-token")
    token = dash.token_store.get()
    with TestClient(
        dash.app,
        base_url="http://127.0.0.1:5555",
        headers={"Authorization": f"Bearer {token}"},
    ) as c:
        c.db_path = db
        yield c


def test_cli_train_parser_accepts_gemini_provider(monkeypatch):
    parser = cli.build_parser()
    parsed = parser.parse_args(["train", "https://constructacr.com", "--provider", "gemini"])
    assert parsed.provider == "gemini"

    seen = {}

    class FakeTrainer:
        def __init__(self, brain_config=None):
            seen["config"] = brain_config

        async def train(self, url, max_pages=100):
            seen["url"] = url

    monkeypatch.setattr(trainer_mod, "Trainer", FakeTrainer)
    monkeypatch.setattr(
        config_mod,
        "load_brain_config",
        lambda: BrainConfig(provider="claude", model="claude-opus-4-8"),
    )
    cli.cmd_train(parsed)
    assert seen["config"] == BrainConfig(provider="gemini")
    assert seen["url"] == "https://constructacr.com"


def test_cli_status_displays_gemini_calls_today(monkeypatch, tmp_path, capsys):
    db = str(tmp_path / "status_gemini.db")

    async def seed():
        sm = StateManager(db)
        await sm.init_db()
        for _ in range(3):
            await sm.increment_usage(provider="gemini")

    asyncio.run(seed())
    monkeypatch.setattr(state_mod, "StateManager", lambda: StateManager(db))
    monkeypatch.setattr(
        config_mod,
        "load_brain_config",
        lambda: BrainConfig(provider="gemini", model="gemini-helium"),
    )
    cli.cmd_status(type("A", (), {"check": False})())
    out = capsys.readouterr().out
    assert "Gemini calls today:   3" in out


def test_dashboard_agent_name_and_paused_banner_show_gemini(dash_client, monkeypatch, tmp_path):
    cfg_path = tmp_path / "sellbird.yaml"
    cfg_data = {
        "persona": {
            "name": "Max Salazar",
            "company": "BDS <devs>",
            "role": "Founder",
            "email": "maxi.salsa@gmail.com",
            "linkedin": "",
            "tone": "warm",
        },
        "brain": {"provider": "gemini", "model": "gemini-helium"},
        "product": {
            "name": "CONSTRUCTA CR",
            "description": "Presupuestos CFIA",
            "pricing": "$0",
            "key_benefits": [],
            "objection_responses": {},
        },
        "icp": {"industries": [], "company_size": "", "titles": [], "geography": []},
    }
    cfg_path.write_text(yaml.safe_dump(cfg_data), encoding="utf-8")
    monkeypatch.setattr(dash, "_resolve_config_file", lambda: cfg_path)
    assert dash._agent_name() == "Gemini"

    asyncio.run(
        StateManager(str(dash_client.db_path)).set_setting(
            brain_mod.BRAIN_STATUS_KEY,
            json.dumps(
                {
                    "provider": "gemini",
                    "status": "paused",
                    "kind": "usage_limit",
                    "reason": "Gemini usage limit reached for this plan.",
                    "since": "2026-12-30T17:00:00Z",
                }
            ),
        )
    )
    monkeypatch.setattr(
        dash, "_active_brain", lambda: BrainConfig(provider="gemini", model="gemini-helium")
    )

    # Check the Today/Home attention banner endpoint (/api/today or /api/home)
    today = dash_client.get("/api/today").json()
    items = today.get("items") or today.get("attention") or []
    paused_items = [it for it in items if it.get("key") == "brain-paused"]
    assert paused_items, f"Expected brain-paused banner in /api/today: {today}"
    assert "Gemini is paused" in paused_items[0]["title"]
    assert "Codex" not in paused_items[0]["title"]


@pytest.mark.asyncio
async def test_gemini_client_expect_json_avoids_unsupported_payload_fields_and_keeps_400_fallback(
    state, monkeypatch
):
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-json-key")
    seen_bodies: list[dict] = []

    def strict_v1_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_bodies.append(body)
        # Strict v1/interactions schema check: reject unknown response_format if sent
        allowed_keys = {"model", "input", "store", "system_instruction", "generation_config"}
        unknown = set(body.keys()) - allowed_keys
        if unknown:
            return httpx.Response(
                400,
                json={
                    "error": {
                        "code": 400,
                        "message": f"Invalid JSON payload received. Unknown name {sorted(unknown)[0]}",
                    }
                },
            )
        return httpx.Response(
            200,
            json={
                "id": "int_clean_json",
                "status": "completed",
                "model": "gemini-helium",
                "steps": [
                    {
                        "type": "model_output",
                        "content": [
                            {
                                "type": "text",
                                "text": '```json\n{"lead": "Hotel Nacaome", "direct": true}\n```',
                            }
                        ],
                    }
                ],
                "usage": {"input_tokens": 50, "output_tokens": 12},
            },
        )

    brain = Brain(state, BrainConfig(provider="gemini", model="gemini-helium"))
    brain.gemini._transport = httpx.MockTransport(strict_v1_handler)

    data = await brain.think_json("Return JSON for Hotel Nacaome")
    assert data == {"lead": "Hotel Nacaome", "direct": True}
    # Must succeed in a SINGLE HTTP round-trip with zero avoidable 400 fallback!
    assert len(seen_bodies) == 1
    assert "response_format" not in seen_bodies[0]
    assert seen_bodies[0]["store"] is False
    assert "JSON" in seen_bodies[0]["input"]

    # Also verify graceful fallback still works if an endpoint rejects an optional instruction/config
    fallback_calls = {"n": 0}

    def fallback_handler(request: httpx.Request) -> httpx.Response:
        fallback_calls["n"] += 1
        if fallback_calls["n"] == 1:
            return httpx.Response(
                400,
                json={"error": {"message": "Unsupported field response_format in interaction"}},
            )
        return httpx.Response(
            200,
            json={"id": "int_fb", "status": "completed", "output_text": '{"ok": 1}'},
        )

    client = GeminiClient(
        model="gemini-helium",
        api_key="test-key",
        transport=httpx.MockTransport(fallback_handler),
    )
    res = await client.run("Give JSON", expect_json=True)
    assert json.loads(res.text) == {"ok": 1}
    assert fallback_calls["n"] == 2


def test_quinticasancarlos_profile_has_no_leading_whitespace_typos():
    path = PROJECT_ROOT / "profiles" / "bds" / "quinticasancarlos.yaml"
    raw = path.read_text(encoding="utf-8")
    doc = yaml.safe_load(raw)
    entry = doc["product"]["offer"]["entry"]
    assert entry == entry.strip(), f"Leading/trailing whitespace in offer.entry: {entry!r}"
    for domain in doc["channels"]["email"]["link_domains"]:
        assert domain == domain.strip()


def test_bds_qa_ecosystem_excludes_readme_and_scores_is_agentic_checks():
    from scripts.bds_qa_ecosystem import (
        compute_raw_text_ratio,
        evaluate_site_snapshot,
        is_valid_agent_404,
        is_valid_markdown_negotiation,
        list_upgrade_bundles,
    )

    bundles = list_upgrade_bundles()
    assert "README.md" not in bundles
    assert len(bundles) == 4

    rich_html = (
        "<!doctype html><html><head><title>Visit Hotels CR</title>"
        '<meta name="description" content="Hoteles directos en Costa Rica">'
        '<link rel="canonical" href="https://visithotelscr.com/">'
        '<script type="application/ld+json">{"@type":"WebSite"}</script>'
        "</head><body><main><h1>Visit Hotels CR — Reserva Directa 0% Comisión</h1>"
        "<p>Descubrí hoteles auténticos en Costa Rica con tarifas directas sin intermediarios "
        "en cinco idiomas: español, inglés, francés, portugués y alemán.</p></main></body></html>"
    )
    assert compute_raw_text_ratio(rich_html) >= 0.05
    assert is_valid_markdown_negotiation(
        200,
        {"content-type": "text/markdown; charset=utf-8", "vary": "Accept"},
        "# Visit Hotels CR\n\nReserva directa 0% comisión.",
    ) is True
    assert is_valid_markdown_negotiation(
        200,
        {"content-type": "text/html; charset=utf-8"},
        "<!doctype html><html></html>",
    ) is False

    # Agent 404: real 404 (especially text/markdown or plain) passes; SPA soft-200 HTML fails
    assert is_valid_agent_404(
        404,
        {"content-type": "text/markdown; charset=utf-8"},
        "# 404 Not Found\n\nResource does not exist.",
    ) is True
    assert is_valid_agent_404(
        200,
        {"content-type": "text/html; charset=utf-8"},
        "<!doctype html><html><body><div id='root'></div></body></html>",
    ) is False

    perfect = evaluate_site_snapshot(
        name="Visit Hotels CR",
        url="https://visithotelscr.com",
        status=200,
        headers={
            "strict-transport-security": "max-age=63072000; includeSubDomains; preload",
            "content-security-policy": "default-src 'self'",
            "x-content-type-options": "nosniff",
            "x-frame-options": "DENY",
            "vary": "Accept",
        },
        html=rich_html,
        robots_ok=True,
        sitemap_ok=True,
        llms_ok=True,
        markdown_negotiation_ok=True,
        agent_404_ok=True,
    )
    assert perfect["score"] == 100
    assert perfect["gaps"] == []
    assert perfect["is_agentic"]["markdown_negotiation"] is True
    assert perfect["is_agentic"]["agent_404"] is True
    assert perfect["is_agentic"]["raw_text_ratio"] >= 0.05

    degraded = evaluate_site_snapshot(
        name="SPA Shell",
        url="https://example.com",
        status=200,
        headers={"x-content-type-options": "nosniff", "x-frame-options": "DENY"},
        html="<!doctype html><html><head>" + ("<meta name='x' content='y'>" * 40) + "</head><body><div id='app'>Hi</div></body></html>",
        robots_ok=True,
        sitemap_ok=True,
        llms_ok=True,
        markdown_negotiation_ok=False,
        agent_404_ok=False,
    )
    gap_codes = {g["code"] for g in degraded["gaps"]}
    assert {"markdown_negotiation", "agent_404", "raw_text_ratio"}.issubset(gap_codes)


def test_antigravity_theme_pack_valid_and_not_gitignored():
    theme_path = PROJECT_ROOT / ".agents" / "themes" / "bds-pura-vida-dark.json"
    assert theme_path.is_file(), f"Missing Antigravity theme file: {theme_path}"

    doc = json.loads(theme_path.read_text(encoding="utf-8"))
    assert doc["name"] == "BDS Pura Vida Dark"
    assert doc["light"] is False
    assert isinstance(doc.get("colors"), dict)
    assert isinstance(doc.get("code"), dict)
    for required_color in ("bg", "fg", "accent", "border", "userFg", "agentFg", "toolFg", "linkFg"):
        assert doc["colors"].get(required_color, "").startswith("#")
    for required_token in ("keyword", "string", "comment", "func", "type", "number"):
        assert doc["code"].get(required_token, "").startswith("#")

    # Ensure git does NOT ignore .agents/themes/bds-pura-vida-dark.json
    proc = subprocess.run(
        ["git", "check-ignore", "-q", ".agents/themes/bds-pura-vida-dark.json"],
        cwd=str(PROJECT_ROOT),
    )
    assert proc.returncode == 1, ".agents/themes/bds-pura-vida-dark.json is still ignored by .gitignore!"
