"""Tests for Google Antigravity MCP integration (`~/.gemini/config/mcp_config.json`).

Verifies:
1. Detection via `agy` CLI or `~/.gemini` folder.
2. Safe atomic JSON installation into `~/.gemini/config/mcp_config.json`
   preserving other `mcpServers` entries.
3. Refusal on foreign `sellbird` entry or symlinked config file.
4. Clean uninstall restoring `mcp_config.json` without touching sibling servers.
5. `sellbird connect` detects Antigravity alongside Claude/Codex and installs in one step.
6. Workspace `GEMINI.md` and `.agents/skills/sellbird-bds/SKILL.md` exist and follow
   Antigravity progressive-disclosure customization rules.
"""

import json
from pathlib import Path

from sellbird import connect
from sellbird import mcp_install as mi
from sellbird.paths import PROJECT_ROOT


def test_antigravity_detection_by_cli_or_gemini_dir(tmp_path):
    assert not mi.antigravity_detected(
        which=lambda name: None, env={}, home=tmp_path
    )
    assert mi.antigravity_detected(
        which=lambda name: "/usr/bin/agy" if name == "agy" else None,
        env={},
        home=tmp_path,
    )
    (tmp_path / ".gemini").mkdir()
    assert mi.antigravity_detected(
        which=lambda name: None, env={}, home=tmp_path
    )


def test_antigravity_install_preserves_siblings_and_uninstalls_cleanly(tmp_path):
    cfg_dir = tmp_path / ".gemini" / "config"
    cfg_dir.mkdir(parents=True)
    cfg_file = cfg_dir / "mcp_config.json"
    cfg_file.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "cloudflare": {"url": "https://mcp.cloudflare.com/mcp"}
                }
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    out_lines = []
    rc = mi.run_command(
        "install",
        "antigravity",
        yes=True,
        home=tmp_path,
        env={},
        which=lambda _: None,
        out=out_lines.append,
    )
    assert rc == 0
    written = json.loads(cfg_file.read_text(encoding="utf-8"))
    assert written["mcpServers"]["cloudflare"] == {
        "url": "https://mcp.cloudflare.com/mcp"
    }
    assert written["mcpServers"]["sellbird"] == mi.server_entry()

    # Idempotent second install
    change = mi.plan_antigravity(env={}, home=tmp_path, which=lambda _: None)
    assert change.action == "none"

    # Uninstall removes only sellbird
    rc_rm = mi.run_command(
        "uninstall",
        "antigravity",
        yes=True,
        home=tmp_path,
        env={},
        which=lambda _: None,
        out=out_lines.append,
    )
    assert rc_rm == 0
    after_rm = json.loads(cfg_file.read_text(encoding="utf-8"))
    assert "sellbird" not in after_rm.get("mcpServers", {})
    assert after_rm["mcpServers"]["cloudflare"] == {
        "url": "https://mcp.cloudflare.com/mcp"
    }


def test_antigravity_refuses_foreign_entry_and_symlinks(tmp_path):
    cfg_dir = tmp_path / ".gemini" / "config"
    cfg_dir.mkdir(parents=True)
    cfg_file = cfg_dir / "mcp_config.json"
    cfg_file.write_text(
        json.dumps(
            {"mcpServers": {"sellbird": {"command": "node", "args": ["custom.js"]}}}
        ),
        encoding="utf-8",
    )
    refused = mi.plan_antigravity(env={}, home=tmp_path, which=lambda _: None)
    assert refused.action == "refuse"
    assert "already has a Sellbird server" in refused.reason

    # Symlink refusal
    cfg_file.unlink()
    real_target = tmp_path / "real_mcp.json"
    real_target.write_text("{}", encoding="utf-8")
    cfg_file.symlink_to(real_target)
    sym_refused = mi.plan_antigravity(env={}, home=tmp_path, which=lambda _: None)
    assert sym_refused.action == "refuse"
    assert "symlink" in sym_refused.reason


def test_connect_discovers_and_connects_antigravity(tmp_path):
    (tmp_path / ".gemini").mkdir()
    found = connect.detect(
        home=tmp_path, env={}, which=lambda _: None, platform="linux"
    )
    assert "antigravity" in found

    logs = []
    rc = connect.run_command(
        None,
        yes=True,
        home=tmp_path,
        env={},
        which=lambda _: None,
        platform="linux",
        out=logs.append,
    )
    assert rc == 0
    cfg_file = tmp_path / ".gemini" / "config" / "mcp_config.json"
    assert cfg_file.is_file()
    doc = json.loads(cfg_file.read_text(encoding="utf-8"))
    assert doc["mcpServers"]["sellbird"] == mi.server_entry()


def test_antigravity_workspace_customizations_present():
    gemini_md = PROJECT_ROOT / "GEMINI.md"
    skill_md = PROJECT_ROOT / ".agents" / "skills" / "sellbird-bds" / "SKILL.md"
    assert gemini_md.is_file()
    assert "gemini-helium" in gemini_md.read_text(encoding="utf-8")
    assert skill_md.is_file()
    skill_txt = skill_md.read_text(encoding="utf-8")
    assert "name: sellbird-bds" in skill_txt
    assert "CONSTRUCTA CR" in skill_txt


def test_connect_apply_one_antigravity_from_dashboard(tmp_path):
    (tmp_path / ".gemini").mkdir()
    res = connect.apply_one(
        "antigravity",
        "connect",
        home=tmp_path,
        env={},
        which=lambda _: None,
        platform="linux",
    )
    assert res["success"] is True
    assert "Antigravity" in res["next"]

    res_rm = connect.apply_one(
        "antigravity",
        "remove",
        home=tmp_path,
        env={},
        which=lambda _: None,
        platform="linux",
    )
    assert res_rm["success"] is True

