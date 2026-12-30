---
name: sellbird-bds
description: Operate Sellbird natively inside Google Antigravity at $0 cost using Gemini Interactions v1 (gemini-helium), ntfy push notifications, BDS 5-project outreach profiles (CONSTRUCTA CR, pracTICA, quinTICA San Carlos, Visit Hotels CR, Hotel Nacaome), and live ecosystem QA audits.
---

# Sellbird × BDS `<devs>` Antigravity Skill

## 1. Zero-Cost Gemini Setup

1. Ensure `GEMINI_API_KEY` is set in `.env` (free key from `https://aistudio.google.com/app/api-keys`).
2. Select one of the pre-validated BDS profiles or copy it to `sellbird.local.yaml`:
   ```bash
   cp profiles/bds/constructacr.yaml sellbird.local.yaml
   python3 -m sellbird status --check
   ```
3. Register Sellbird's MCP server into Google Antigravity (`~/.gemini/config/mcp_config.json`):
   ```bash
   python3 -m sellbird connect antigravity --yes
   ```

## 2. Supported BDS `<devs>` Production Brands

| Profile | Brand | Production URL | Primary Audience |
|---|---|---|---|
| `profiles/bds/constructacr.yaml` | **CONSTRUCTA CR** | `https://constructacr.com` | Constructoras, ingenieros CFIA, arquitectos y ferreterías |
| `profiles/bds/practica.yaml` | **pracTICA** | `https://www.practicatecnica.com` | Centros educativos MEP/privados, CTP, admisión UCR/TEC y MOPT |
| `profiles/bds/quinticasancarlos.yaml` | **quinTICA San Carlos** | `https://www.quinticasancarlos.com` | Agencias receptivas, familias y grupos en La Fortuna / Arenal |
| `profiles/bds/visithotelscr.yaml` | **Visit Hotels CR** | `https://visithotelscr.com` | Hoteles independientes en Costa Rica (canal directo 0% comisión) |
| `profiles/bds/hotelnacaome.yaml` | **Hotel Nacaome** | `https://hotelnacaome.com` | Turismo Zona Azul Nicoya, agencias y viajeros corporativos/familiares |

## 3. Running Ecosystem QA & Live Site Audits

Run the BDS ecosystem QA suite across all 5 websites (SEO Position Zero, `JSON-LD`, `robots.txt`, `sitemap.xml`, `llms.txt`, OWASP headers):

```bash
python3 scripts/bds_qa_ecosystem.py
```
