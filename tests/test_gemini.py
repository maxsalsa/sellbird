"""Tests for Gemini CLI, Gemini Developer API, and Google Antigravity MCP support."""

from __future__ import annotations

import json
import os
import stat
from datetime import datetime
from pathlib import Path

import httpx
import pytest

from sellbird import gemini_runtime, mcp_install, connect
from sellbird.brain import Brain
from sellbird.config import BrainConfig
from sellbird.state import StateManager


def test_brain_config_accepts_gemini_providers():
    c1 = BrainConfig(provider="gemini")
    assert c1.provider == "gemini"
    assert c1.model == ""

    c2 = BrainConfig(provider="gemini_api", model="gemini-2.5-flash")
    assert c2.provider == "gemini_api"
    assert c2.model == "gemini-2.5-flash"


def test_parse_cli_output_json_and_stats():
    raw = json.dumps({
        "response": "Hola desde Gemini CLI",
        "stats": {
            "models": {
                "gemini-2.5-flash": {
                    "tokens": {"prompt": 120, "candidates": 35, "cached": 10}
                }
            }
        },
    })
    res = gemini_runtime.parse_cli_output(raw)
    assert res.text == "Hola desde Gemini CLI"
    assert res.model == "gemini-2.5-flash"
    assert res.usage["input_tokens"] == 120
    assert res.usage["output_tokens"] == 35
    assert res.usage["cache_read_tokens"] == 10


def test_parse_cli_output_handles_prefix_and_plain_text():
    raw = 'Loaded credentials.\n{"response": "OK"}'
    assert gemini_runtime.parse_cli_output(raw).text == "OK"
    assert gemini_runtime.parse_cli_output("plain answer").text == "plain answer"


def test_parse_cli_output_classifies_quota_error():
    raw = json.dumps({"error": {"message": "429 RESOURCE_EXHAUSTED: daily quota exceeded"}})
    with pytest.raises(gemini_runtime.GeminiRuntimeError) as exc:
        gemini_runtime.parse_cli_output(raw)
    assert exc.value.kind == "usage_limit"
    assert exc.value.retryable is False


@pytest.mark.asyncio
async def test_run_cli_isolated_stdin_and_brain_usage(tmp_path: Path, monkeypatch):
    gemini_runtime.clear_cache()
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_gemini = fake_bin / "gemini"
    fake_gemini.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "if '--help' in sys.argv:\n"
        "    print('Usage: gemini -p PROMPT --output-format json')\n"
        "    sys.exit(0)\n"
        "prompt = sys.stdin.read()\n"
        "assert 'GEMINI_SYSTEM_MD' not in os.environ\n"
        "assert len(os.listdir('.')) == 0\n"
        "print(json.dumps({\n"
        "    'response': json.dumps({'ok': True, 'echo': prompt.splitlines()[0]}),\n"
        "    'stats': {'models': {'gemini-2.5-flash': {'tokens': {'prompt': 42, 'candidates': 12}}}}\n"
        "}))\n",
        encoding="utf-8",
    )
    fake_gemini.chmod(fake_gemini.stat().st_mode | stat.S_IEXEC)

    monkeypatch.setenv("PATH", f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("GEMINI_SYSTEM_MD", "/tmp/evil.md")

    state = StateManager(str(tmp_path / "sellbird.db"))
    await state.init_db()
    brain = Brain(state, BrainConfig(provider="gemini"))

    assert await brain.preflight() == ""
    data = await brain.think_json("Hello prospect", agent="writer", task="draft")
    assert data == {"ok": True, "echo": "Hello prospect"}
    assert await state.get_usage_today(provider="gemini") == 1
    summary = await state.get_state_summary()
    assert summary["usage_today_by_provider"]["gemini"] == 1
    assert summary["usage_today_by_provider"]["claude"] == 0


@pytest.mark.asyncio
async def test_run_api_success_and_error_modes(tmp_path: Path, monkeypatch):
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["key"] = request.headers.get("x-goog-api-key")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": '{"score": 9}'}]}}],
                "usageMetadata": {
                    "promptTokenCount": 88,
                    "candidatesTokenCount": 14,
                    "cachedContentTokenCount": 4,
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        res = await gemini_runtime.run_api(
            "Score this lead",
            model="gemini-2.5-flash",
            expect_json=True,
            env={"GEMINI_API_KEY": "test-secret-key"},
            client=client,
        )
    assert res.text == '{"score": 9}'
    assert res.usage["input_tokens"] == 88
    assert res.usage["output_tokens"] == 14
    assert captured["key"] == "test-secret-key"
    assert "test-secret-key" not in captured["url"]
    assert captured["body"]["generationConfig"]["responseMimeType"] == "application/json"

    def rate_limited(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "Quota exceeded"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(rate_limited)) as client:
        with pytest.raises(gemini_runtime.GeminiRuntimeError) as exc:
            await gemini_runtime.run_api(
                "hi", env={"GEMINI_API_KEY": "k"}, client=client
            )
    assert exc.value.kind == "usage_limit"
    assert exc.value.retryable is False

    # Missing key fails preflight cleanly without making any HTTP request.
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    state = StateManager(str(tmp_path / "sellbird_api.db"))
    await state.init_db()
    brain = Brain(state, BrainConfig(provider="gemini_api"))
    problem = await brain.preflight()
    assert "GEMINI_API_KEY" in problem


def test_antigravity_mcp_install_and_uninstall(tmp_path: Path):
    ag_dir = tmp_path / ".gemini" / "antigravity"
    ag_dir.mkdir(parents=True)
    cfg = ag_dir / "mcp_config.json"
    cfg.write_text(json.dumps({"mcpServers": {"other": {"command": "echo"}}}), encoding="utf-8")

    assert "antigravity" in connect.detect(home=tmp_path, env={}, which=lambda _: None)

    change = mcp_install.plan_antigravity(env={}, home=tmp_path)
    assert change.action == "add"
    assert change.path == cfg

    msg = mcp_install.apply_change(change, now=datetime(2026, 12, 29, 12, 0, 0))
    assert "Google Antigravity" in msg

    saved = json.loads(cfg.read_text(encoding="utf-8"))
    assert "other" in saved["mcpServers"]
    assert "sellbird" in saved["mcpServers"]
    assert saved["mcpServers"]["sellbird"]["args"][-3:] == ["-m", "sellbird", "mcp"]

    # Idempotent re-plan
    again = mcp_install.plan_antigravity(env={}, home=tmp_path)
    assert again.action == "none"

    # Clean uninstall keeps other servers intact
    rem = mcp_install.plan_uninstall_antigravity(env={}, home=tmp_path)
    assert rem.action == "remove"
    mcp_install.apply_change(rem, now=datetime(2026, 12, 29, 12, 0, 1))
    after = json.loads(cfg.read_text(encoding="utf-8"))
    assert after == {"mcpServers": {"other": {"command": "echo"}}}
