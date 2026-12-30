# BDS <devs> International Standard — Gemini + Antigravity ($0 Cost, Total Quality & QA)

**Date:** 2026-12-30  
**Owner:** Max Salazar Sánchez · BDS `<devs>` / GICM (Costa Rica — Servicio Nacional e Internacional)  
**Cost Target:** **$0.00/mes** (Gemini API Free Tier `gemini-helium` / `gemini-3.5-flash-lite`, Antigravity workspace native integration, `ntfy.sh` $0 HTTP push notifications, local deterministic video engine + FFmpeg/HyperFrames/Edge TTS, Vercel Hobby & Cloudflare Workers Free).

---

## 1. Intent & Why

Adapt the BDS `<devs>` ecosystem (`sellbird`, `reels-5-idiomas-pack`, and the 5 live production platforms: **CONSTRUCTA CR**, **pracTICA**, **quinTICA San Carlos**, **Visit Hotels CR**, and **Hotel Nacaome**) natively to **Google Gemini** and **Google Antigravity** at **$0 cost** with **strict TDD/QA gates**, preserving 100% of existing identity, data, and working functionality (zero destructive rewrites).

Learnings incorporated from the 9 curated technical Shorts:
1. **Native Gemini + Antigravity Multi-Agent Architecture** (*Gemini 4 / Antigravity / Swarm*): First-class `brain.provider: gemini` in Sellbird using the current **Gemini Interactions API (`v1`)** (`gemini-helium` default, zero legacy `gemini-2.5-*` models), plus native `sellbird mcp install antigravity` & `sellbird connect antigravity` (`~/.gemini/config/mcp_config.json`) and `GEMINI.md` / `.agents/` workspace rules & skills.
2. **Instant $0 Push Alerts via `ntfy`** (*Open Source Projects You Should Know — ntfy.sh*): Lightweight `sellbird.ntfy` client (stdlib/httpx, $0, self-hostable or `https://ntfy.sh`) for instant mobile/desktop alerts on inbound leads, interested replies, and QA health failures—without exposing PII on public topics.
3. **Code-Driven Motion Design & Automated QA** (*Cinetic v3 + Free Open-Source Video Tools*): Deterministic QA audit suite (`ffprobe` resolution `1080x1920`, codec `h264`/`aac`, frame-0 non-empty check, audio stream verification) across all 51 multilingual Reels in `reels-5-idiomas-pack`, plus reusable Antigravity `video-engine/` + `.agents/rules/video-style.md` for all 5 brands.
4. **"What Does Google Show Above Your Page?" (Position Zero + AI Overviews + Security)**: Live non-destructive QA & SEO/Security auditor (`scripts/bds_qa_ecosystem.py`) + ready-to-apply drop-in production bundles (`robots.txt`, `sitemap.xml`, `llms.txt`, `JSON-LD` schemas, OWASP security headers, and `ai-router.server.ts` upgrade from deprecated `gemini-2.5-flash` to `gemini-helium` with abort timeouts) for `constructacr.com`, `practicatecnica.com`, `quinticasancarlos.com`, `visithotelscr.com`, and `hotelnacaome.com`.

---

## 2. Goals, Non-Goals & Anti-Goals

### Goals
- **Backward Compatibility 100%:** Existing Sellbird `claude` (default) and `codex` tests continue passing unchanged.
- **Native Gemini Provider (`brain.provider: gemini`):** Calls Gemini Interactions API (`POST https://generativelanguage.googleapis.com/v1/interactions`) via `httpx` (already in `requirements.txt`, zero heavy new dependencies) using `GEMINI_API_KEY` (or `GOOGLE_API_KEY`), defaulting to `gemini-helium` and auto-upgrading any legacy `gemini-2.5-*` / `gemini-2.0-*` / `gemini-1.5-*` string to `gemini-helium`.
- **Native Antigravity Integration:** `sellbird mcp install antigravity` and `sellbird connect antigravity` safely merge/backup/verify `~/.gemini/config/mcp_config.json`, plus `GEMINI.md` and `.agents/skills/sellbird-bds/SKILL.md` so Antigravity operates Sellbird natively at $0 subscription cost.
- **$0 Push Notifications (`ntfy`):** Opt-in `notifications.ntfy` config in `sellbird.yaml` + `sellbird/ntfy.py` with strict Zero-PII redaction option and non-blocking delivery.
- **5-Brand BDS Profiles:** Ready-to-use Gemini + Costa Rica Ley 8968 compliant presets under `profiles/bds/` for `constructacr`, `practica`, `quinticasancarlos`, `visithotelscr`, and `hotelnacaome`.
- **Reels 5 Idiomas QA & Engine:** `GEMINI.md`, `.agents/rules/video-style.md`, `scripts/qa_reels.py` (verifying all 51 MP4s + 10 contact sheets), and deterministic Cinetic/HyperFrames scene generator for future reels.
- **5-Site Live QA & Patch Kit:** Automated live HTTP/SEO/OWASP/LLMs.txt verifier + drop-in patch artifacts for the 5 production domains.

### Non-Goals & Anti-Goals
- **Anti-Goal:** Never break existing `claude` or `codex` brain paths or force-push to `main` on external repos without verification.
- **Anti-Goal:** Never introduce paid APIs, heavy local 16–32 GB LLM weights, or deprecated Gemini SDKs/models (`google-generativeai`, `gemini-2.5-flash`).
- **Anti-Goal:** Never leak secrets, tokens, or minor/guest PII in logs, `ntfy` topics, or git commits.

---

## 3. Approaches Considered

1. **Selected — Lightweight Native Integration (`httpx` Interactions v1 + Antigravity MCP + Deterministic QA Gates):**
   - Uses `httpx` (already installed in Sellbird) against the official stable `v1/interactions` endpoint (`x-goog-api-key`, `model: "gemini-helium"`), avoiding dependency bloat while supporting optional `google-genai >= 3.8.0` compatibility. Full TDD coverage.
2. **Heavy SDK Replacement (Replacing Claude/Codex with `google-genai` only):**
   - Rejected because it would break upstream Sellbird compatibility and existing tests ("sin quebrar nada").
3. **External SaaS Webhooks (Zapier/Make/Paid Push):**
   - Rejected because it violates the **$0 Costo Cero** rule; `ntfy` + native Python/GitHub Actions/Vercel Hobby costs $0.00/mes.
