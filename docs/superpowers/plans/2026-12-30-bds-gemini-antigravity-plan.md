# BDS Gemini + Antigravity ($0 Cost, Total Quality & QA) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task with strict TDD (Red -> Green -> Refactor) and fresh verification before completion.

**Goal:** Adapt `sellbird` and `reels-5-idiomas-pack` natively to Google Gemini (`gemini-helium` on Interactions API `v1`) and Google Antigravity (`mcp_config.json`, `GEMINI.md`, `.agents/` skills), add `$0` `ntfy` push notifications, 5-brand BDS profiles, deterministic 51-Reel media QA, and live 5-project BDS SEO/OWASP/AI-Router QA & drop-in production upgrade bundles.

**Architecture:** Additive, zero-breakage modular adapters. In `sellbird`, `sellbird/gemini.py` implements the isolated text-only Gemini Interactions `v1` client and quota/usage accounting (`gemini_calls` migration on `usage_log`), `sellbird/mcp_install.py` + `sellbird/connect.py` add `antigravity` (`~/.gemini/config/mcp_config.json`) with atomic backup-and-verify, and `sellbird/ntfy.py` adds Zero-PII `$0` HTTP push alerts. In `reels-5-idiomas-pack`, `scripts/qa_reels.py` verifies all 51 MP4s with `ffprobe` and scaffolds Antigravity's `.agents/rules/video-style.md` + Cinetic/HyperFrames composition templates.

**Tech Stack:** Python 3.12, `httpx`, `pydantic`, `aiosqlite`, `pytest` / `pytest-asyncio`, Gemini Interactions API (`v1`, `gemini-helium`), Antigravity MCP (`~/.gemini/config/mcp_config.json`), `ntfy.sh`, `ffprobe`/`ffmpeg`.

**Spec:** `docs/superpowers/specs/2026-12-30-bds-gemini-antigravity-design.md`

## Global Constraints

- Cost $0.00/month: use `gemini-helium` default (Free Tier compatible), `ntfy.sh` free HTTP topics, zero paid SaaS dependencies.
- Never use deprecated Gemini models (`gemini-2.5-*`, `gemini-2.0-*`, `gemini-1.5-*`); auto-substitute `gemini-helium` with a clear log warning if configured.
- Keep `claude` as the default `BrainConfig.provider` so all 100+ existing Sellbird tests pass with zero regressions.
- Never send tools or workspace files to Gemini during `Brain.think` (text-only `store: False` Interactions `v1` calls, matching Sellbird's strict prompt-injection isolation).
- Zero PII or secrets in logs, git commits, or public `ntfy` payloads.

## Review Focus

1. **Legacy Gemini model configured (`gemini-2.5-flash`)** -> `GeminiClient` normalizes deprecated `gemini-1.5-*` / `gemini-2.0-*` / `gemini-2.5-*` models to `gemini-helium` instead of failing or calling deprecated endpoints.
2. **Missing `GEMINI_API_KEY` and `GOOGLE_API_KEY`** -> `Brain.preflight()` and `Brain.think()` pause cleanly with `kind="auth"` and actionable AI Studio key instructions, without crashing the heartbeat.
3. **HTTP 429 / quota limit on Gemini Free Tier** -> `GeminiError(kind="usage_limit", retryable=False)` triggers `Brain._start_usage_pause()` so Sellbird backs off cleanly.
4. **Existing foreign `sellbird` entry or symlink at `~/.gemini/config/mcp_config.json`** -> `plan_antigravity` refuses to overwrite foreign entries or symlinks and restores backups if verification fails.
5. **Unreachable `ntfy` server or disabled config** -> `notify_ntfy` returns `False` quietly within a short timeout and never blocks email sending or lead capture.

---

### Task 1: Native Gemini Interactions v1 Brain Provider (`sellbird/gemini.py` + `Brain` + `StateManager` + `Config`)

**Files:**
- Create: `sellbird/gemini.py`
- Modify: `sellbird/config.py`, `sellbird/state.py`, `sellbird/brain.py`, `sellbird/cli.py`, `sellbird/setup.py`, `sellbird/web/app.js`
- Test: `tests/test_gemini_brain.py`

**Interfaces:**
- Produces:
  - `sellbird.gemini.DEFAULT_MODEL = "gemini-helium"`
  - `sellbird.gemini.normalize_gemini_model(model: str) -> str`
  - `sellbird.gemini.GeminiError(message: str, *, kind: str = "transient", retryable: bool = False)`
  - `sellbird.gemini.GeminiResult(text: str, model: str, interaction_id: str, duration_ms: int, usage: dict)`
  - `sellbird.gemini.GeminiClient(model: str = "", api_key: str | None = None, transport=None)` with `preflight() -> None`, `fingerprint() -> tuple`, `async run(prompt: str, *, timeout: float, expect_json: bool = False, skip_if=None) -> GeminiResult`
  - `BrainConfig(provider="gemini", model="")` accepted in `BRAIN_PROVIDERS = ("claude", "codex", "gemini")`
  - `StateManager` migration adding `gemini_calls INTEGER DEFAULT 0` to `usage_log`

- [ ] **Step 1: Write failing tests in `tests/test_gemini_brain.py`** covering config validation, deprecated model substitution (`gemini-2.5-flash` -> `gemini-helium`), missing API key preflight pause, successful `v1/interactions` parsing (`output_text` / `steps`), usage ledger recording (`provider="gemini"`), and HTTP 429 usage-limit pause.
- [ ] **Step 2: Run pytest to verify RED** (`~/.local/bin/pytest -q tests/test_gemini_brain.py`).
- [ ] **Step 3: Implement `sellbird/gemini.py` and wire `gemini` into `config.py`, `state.py`, `brain.py`, `cli.py`, `setup.py`, and `web/app.js`**.
- [ ] **Step 4: Run pytest to verify GREEN** (`~/.local/bin/pytest -q tests/test_gemini_brain.py tests/test_brain_provider.py tests/test_brain_no_tools.py`).

---

### Task 2: Native Google Antigravity MCP Installer & Workspace Customization (`mcp_install.py`, `connect.py`, `GEMINI.md`, `.agents/`)

**Files:**
- Modify: `sellbird/mcp_install.py`, `sellbird/connect.py`, `sellbird/cli.py`
- Create: `GEMINI.md`, `.agents/skills/sellbird-bds/SKILL.md`
- Test: `tests/test_antigravity_mcp.py`

**Interfaces:**
- Produces:
  - `mcp_install.antigravity_config_path(*, env, home) -> Path` (`~/.gemini/config/mcp_config.json` or `$ANTIGRAVITY_MCP_CONFIG`)
  - `mcp_install.antigravity_detected(*, which, env, home) -> bool`
  - `mcp_install.plan_antigravity(*, env, home, which)` & `plan_uninstall_antigravity(*, env, home, which)`
  - CLI support: `sellbird mcp install antigravity`, `sellbird mcp uninstall antigravity`, `sellbird connect antigravity`

- [ ] **Step 1: Write failing tests in `tests/test_antigravity_mcp.py`** testing detection (`agy` binary or `~/.gemini` folder), atomic JSON install/uninstall into `~/.gemini/config/mcp_config.json`, foreign entry refusal, symlink refusal, and `sellbird connect` multi-agent detection.
- [ ] **Step 2: Run pytest to verify RED** (`~/.local/bin/pytest -q tests/test_antigravity_mcp.py`).
- [ ] **Step 3: Implement Antigravity support in `mcp_install.py`, `connect.py`, `cli.py`, plus create `GEMINI.md` and `.agents/skills/sellbird-bds/SKILL.md`**.
- [ ] **Step 4: Run pytest to verify GREEN** (`~/.local/bin/pytest -q tests/test_antigravity_mcp.py tests/test_mcp_install.py tests/test_connect.py`).

---

### Task 3: $0 `ntfy` Instant Push Notifications & 5-Brand BDS Costa Rica Presets

**Files:**
- Create: `sellbird/ntfy.py`, `profiles/bds/constructacr.yaml`, `profiles/bds/practica.yaml`, `profiles/bds/quinticasancarlos.yaml`, `profiles/bds/visithotelscr.yaml`, `profiles/bds/hotelnacaome.yaml`
- Modify: `sellbird/config.py`, `sellbird/leads.py`
- Test: `tests/test_ntfy_and_bds_profiles.py`

**Interfaces:**
- Produces:
  - `NtfyConfig(enabled: bool = False, server: str = "https://ntfy.sh", topic: str = "", redact_pii: bool = True, priority: str = "default")` on `SellbirdConfig.notifications`
  - `async send_ntfy(config: NtfyConfig, *, title: str, message: str, tags: list[str] | None = None, click_url: str = "", token: str = "", transport=None) -> bool`
  - Validated `SellbirdConfig` YAML presets for all 5 BDS projects using `brain.provider: gemini`, `model: gemini-helium`, `America/Costa_Rica` send windows, and Costa Rica Ley N.° 8968 opt-out lines.

- [ ] **Step 1: Write failing tests in `tests/test_ntfy_and_bds_profiles.py`** verifying `NtfyConfig` validation, PII email/phone masking when `redact_pii=True`, failure tolerance when `ntfy` returns HTTP 500/timeout, and schema validation of all 5 `profiles/bds/*.yaml` files via `load_config`.
- [ ] **Step 2: Run pytest to verify RED** (`~/.local/bin/pytest -q tests/test_ntfy_and_bds_profiles.py`).
- [ ] **Step 3: Implement `sellbird/ntfy.py`, `NotificationsConfig` in `sellbird/config.py`, optional inbound lead hook, and the 5 `profiles/bds/*.yaml` configs**.
- [ ] **Step 4: Run pytest to verify GREEN** (`~/.local/bin/pytest -q tests/test_ntfy_and_bds_profiles.py`).

---

### Task 4: `reels-5-idiomas-pack` Antigravity + Cinetic/HyperFrames Upgrade & 51-Video FFprobe QA Suite

**Files (in `/home/antigravity/maxsalsa/reels-5-idiomas-pack`):**
- Create: `GEMINI.md`, `.agents/rules/video-style.md`, `scripts/qa_reels.py`, `tests/test_qa_reels.py`, `video-engine/briefs/bds-5-proyectos.json`
- Modify: `README.md`

- [ ] **Step 1: Write failing tests in `tests/test_qa_reels.py`** testing video stream validator rules (9:16 `1080x1920`, H.264 video, AAC stereo audio, duration bounds, non-zero size, contact-sheet PNG header check, and 5-brand brief completeness).
- [ ] **Step 2: Run pytest to verify RED**.
- [ ] **Step 3: Implement `scripts/qa_reels.py`, `.agents/rules/video-style.md` (combining House Style + Cinetic v3 motion-design principles), `GEMINI.md`, and `video-engine/briefs/bds-5-proyectos.json`**.
- [ ] **Step 4: Run `pytest` and execute `python3 scripts/qa_reels.py` across all 51 MP4s & 10 PNG contact sheets to verify 100% GREEN**.

---

### Task 5: 5-Project BDS Live Production QA Auditor & Drop-In Upgrade Kit (CONSTRUCTA CR, pracTICA, quinTICA, Visit Hotels CR, Hotel Nacaome)

**Files (in `/home/antigravity/maxsalsa/sellbird`):**
- Create: `scripts/bds_qa_ecosystem.py`, `tests/test_bds_qa_ecosystem.py`, `docs/bds-production-upgrades/README.md`, `docs/bds-production-upgrades/constructacr-ai-router-gemini-helium.ts`, `docs/bds-production-upgrades/practica-llms.txt`, `docs/bds-production-upgrades/quintica-llms.txt`, `docs/bds-production-upgrades/cloudflare-vinext-seo-security-middleware.ts`

- [ ] **Step 1: Write failing tests in `tests/test_bds_qa_ecosystem.py`** testing HTML/header inspection for Position-Zero SEO (`canonical`, `application/ld+json`, `robots.txt`, `sitemap.xml`, non-HTML-fallback `llms.txt`) and OWASP headers (`Strict-Transport-Security`, `Content-Security-Policy`, `X-Content-Type-Options`, `X-Frame-Options`).
- [ ] **Step 2: Run pytest to verify RED**.
- [ ] **Step 3: Implement `scripts/bds_qa_ecosystem.py` + drop-in upgrade files** (including upgrading CONSTRUCTA CR's `DEFAULT_MODELS.gemini` from `gemini-2.5-flash` to `gemini-helium` with a 25s `AbortSignal.timeout` to eliminate the 300s Vercel `/__server` timeout we found in telemetry, plus `llms.txt` / `robots.txt` / `sitemap.xml` / `JSON-LD` / OWASP headers for `practicatecnica`, `quinticasancarlos`, `visithotelscr`, and `hotelnacaome`).
- [ ] **Step 4: Run pytest + live audit against all 5 production URLs and verify exit & report generation**.
