# Sellbird with Gemini & Google Antigravity

This fork adds native support for **Gemini** as Sellbird's thinking engine (both **headless Gemini CLI with no API key** and **Gemini Developer API**) plus one-command **Google Antigravity MCP** integration (`sellbird connect antigravity`).

## Option 1 — Gemini CLI (No API key, Google account login)

Runs `@google/gemini-cli` headless in an isolated empty working directory with prompts passed over `stdin`:

```bash
# 1. Install Gemini CLI and sign in once with your Google account
npm install -g @google/gemini-cli
gemini

# 2. Configure Sellbird (sellbird.local.yaml)
cat <<'EOF' > sellbird.local.yaml
brain:
  provider: gemini
  model: ""   # blank = Gemini CLI default (or e.g. gemini-2.5-flash)
EOF

# 3. Verify without sending any prompt or email
sellbird status --check
```

## Option 2 — Gemini Developer API (`GEMINI_API_KEY`)

Ideal for Docker, headless servers, or Google AI Studio's free tier:

```bash
# Add to .env (get a key at https://aistudio.google.com/apikey)
GEMINI_API_KEY=your_key_here
```

```yaml
# sellbird.local.yaml
brain:
  provider: gemini_api
  model: gemini-2.5-flash
```

Verify with `sellbird status --check`.

## Connecting Sellbird to Google Antigravity (MCP)

Register Sellbird's local MCP server in `~/.gemini/antigravity/mcp_config.json`:

```bash
sellbird connect antigravity
# or non-interactive:
sellbird connect antigravity --yes
```

Then restart/reload Antigravity and ask: *"Open Sellbird"* or *"What drafts are waiting for approval in Sellbird?"*

## Safe Testing Defaults

- By default, **nothing is sent without your explicit approval** (`sending.mode: approve`).
- Pause everything instantly with `sellbird sending pause`.
- Export verified prospects without sending any email using `sellbird export`.
