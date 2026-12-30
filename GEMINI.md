# GEMINI.md — Sellbird × BDS `<devs>` (Google Antigravity & Gemini $0 Edition)

> **Arquitectura:** Costo **$0.00/mes** · Calidad Total Internacional · Cero Regresiones

## Reglas del Workspace para Google Antigravity

1. **Proveedor de IA Nativo (`brain.provider: gemini`):**
   - Modelo predeterminado: `gemini-helium` sobre la API estable **Gemini Interactions (`v1`)** (`https://generativelanguage.googleapis.com/v1/interactions`).
   - **Prohibido** usar modelos deprecados (`gemini-2.5-*`, `gemini-2.0-*`, `gemini-1.5-*`) o SDKs retirados (`google-generativeai`). `sellbird.gemini.normalize_gemini_model` migra cualquier identificador antiguo a `gemini-helium` automáticamente.
   - Todas las llamadas de `Brain.think` viajan con `store: false` y **cero herramientas adjuntas** para blindaje total contra prompt-injection desde páginas web externas.

2. **Conexión MCP Nativa con Google Antigravity:**
   - Para registrar el servidor MCP de Sellbird en Antigravity (`~/.gemini/config/mcp_config.json`):
     ```bash
     python3 -m sellbird connect antigravity --yes
     ```
   - Verificar estado del motor:
     ```bash
     python3 -m sellbird status --check
     ```

3. **Perfiles Oficiales BDS `<devs>` (5 Plataformas en Producción):**
   - `profiles/bds/constructacr.yaml` — **CONSTRUCTA CR** (`https://constructacr.com`)
   - `profiles/bds/practica.yaml` — **pracTICA** (`https://www.practicatecnica.com`)
   - `profiles/bds/quinticasancarlos.yaml` — **quinTICA San Carlos** (`https://www.quinticasancarlos.com`)
   - `profiles/bds/visithotelscr.yaml` — **Visit Hotels CR** (`https://visithotelscr.com`)
   - `profiles/bds/hotelnacaome.yaml` — **Hotel Nacaome** (`https://hotelnacaome.com`)

4. **Alertas Push $0 (`ntfy`) y Privacidad (Ley N.° 8968 PRODHAB Costa Rica):**
   - `sellbird/ntfy.py` envía alertas HTTP instantáneas sin costo y enmascara correos/teléfonos por defecto (`redact_pii: true`).
   - Todos los correos salientes mantienen `require_approval: true` y cláusula de baja inmediata (`"baja"` / `"unsubscribe"`).

5. **Puerta Obligatoria de Calidad (QA / TDD):**
   - Antes de cualquier commit o despliegue:
     ```bash
     pytest -q
     python3 scripts/bds_qa_ecosystem.py --offline
     ```
