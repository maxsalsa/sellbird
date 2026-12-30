"""Multichannel Campaign Importer & Bilingual BDS `<devs>` Formatter ($0 Edition).

Designed for Costa Rica B2B outreach across the 5 official BDS `<devs>` / GICM platforms:
1. CONSTRUCTA CR       (`https://constructacr.com`)
2. pracTICA            (`https://www.practicatecnica.com`)
3. quinTICA San Carlos (`https://www.quinticasancarlos.com`)
4. Visit Hotels CR     (`https://visithotelscr.com`)
5. Hotel Nacaome       (`https://hotelnacaome.com`)

Capabilities:
- Parses and validates multichannel CSV campaigns in both:
  * Canonical 14-column B2B schema (`id,proyecto_bds,url_proyecto,reel_mp4_20s,empresa_destino,contacto,cargo,ciudad_pais,email,telefono_whatsapp,web_destino,mx_verificado,angulo_personalizado,asunto_es`), and
  * Live curated 12-column schema (`campana-completa-5-proyectos-cr.csv`: `proyecto,categoria,empresa,ubicacion,contacto,email,telefono,mx_verificado,mx_principal,fit,asunto,borrador,enviado`).
- Partitions leads deterministically into:
  * `smtp_ready`: valid RFC-safe email AND `mx_verificado != "RETENIDO"`.
  * `whatsapp_hold`: `mx_verificado == "RETENIDO"` OR missing/placeholder email with a valid Costa Rica / international WhatsApp phone number (e.g. FortunaWelcome `+506 8750-7242`) so empty or placeholder emails are NEVER queued to SMTP.
  * `rejected`: rows lacking both a valid email and a usable WhatsApp number, or failing validation.
- Enforces Ley N.° 8968 PRODHAB Costa Rica opt-out compliance (`"baja"` AND `"unsubscribe"` present).
- Generates standard bilingual ES/EN BDS `<devs>` HTML & plain-text portfolio footers (all 5 platforms + bilingual opt-out) and Zero-PII redacted `ntfy` campaign summaries.
"""

from __future__ import annotations

import csv
import html as html_lib
import io
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from sellbird.ntfy import redact_text_pii, send_ntfy

BDS_PLATFORMS: tuple[tuple[str, str, str], ...] = (
    (
        "CONSTRUCTA CR",
        "https://constructacr.com",
        "Presupuestos CFIA/APC, CAD 2D/3D & Licitaciones IA / Construction Budgets & CAD",
    ),
    (
        "pracTICA",
        "https://www.practicatecnica.com",
        "Educación 100% sin anuncios, Admisión UCR/TEC & Vial MOPT / Ad-Free EdTech",
    ),
    (
        "quinTICA San Carlos",
        "https://www.quinticasancarlos.com",
        "Cabaña privada con piscina y cascada en La Fortuna (0% comisión) / Private Cabin Arenal",
    ),
    (
        "Visit Hotels CR",
        "https://visithotelscr.com",
        "Portal directo de hoteles en Costa Rica (0% comisión OTA) / Direct Hotel Portal",
    ),
    (
        "Hotel Nacaome",
        "https://hotelnacaome.com",
        "Descanso en Mansión de Nicoya, Zona Azul de Guanacaste / Nicoya Blue Zone Hotel",
    ),
)

DEFAULT_PROJECT_URLS: dict[str, str] = {
    "constructacr": "https://constructacr.com",
    "constructa cr": "https://constructacr.com",
    "practica": "https://www.practicatecnica.com",
    "practicatecnica": "https://www.practicatecnica.com",
    "quintica san carlos": "https://www.quinticasancarlos.com",
    "quinticasancarlos": "https://www.quinticasancarlos.com",
    "quintica & hotel nacaome": "https://www.quinticasancarlos.com",
    "visit hotels cr": "https://visithotelscr.com",
    "visithotelscr": "https://visithotelscr.com",
    "hotel nacaome": "https://hotelnacaome.com",
    "hotelnacaome": "https://hotelnacaome.com",
}

DEFAULT_PROJECT_REELS: dict[str, str] = {
    "constructacr": "ES/constructacr/01-adios-excel-obra.mp4",
    "constructa cr": "ES/constructacr/01-adios-excel-obra.mp4",
    "practica": "ES/practica/02-admision-ucr-tec.mp4",
    "quintica san carlos": "ES/quinticasancarlos/01-reserva-celular-cero-comision.mp4",
    "quinticasancarlos": "ES/quinticasancarlos/01-reserva-celular-cero-comision.mp4",
    "quintica & hotel nacaome": "ES/quinticasancarlos/02-piscina-cascada-exclusiva.mp4",
    "visit hotels cr": "ES/visithotelscr/02-duenos-registrar-hotel.mp4",
    "visithotelscr": "ES/visithotelscr/02-duenos-registrar-hotel.mp4",
    "hotel nacaome": "ES/hotelnacaome/01-escapada-zona-azul.mp4",
    "hotelnacaome": "ES/hotelnacaome/01-escapada-zona-azul.mp4",
}

CANONICAL_CAMPAIGN_COLUMNS: tuple[str, ...] = (
    "id",
    "proyecto_bds",
    "url_proyecto",
    "reel_mp4_20s",
    "empresa_destino",
    "contacto",
    "cargo",
    "ciudad_pais",
    "email",
    "telefono_whatsapp",
    "web_destino",
    "mx_verificado",
    "angulo_personalizado",
    "asunto_es",
)

_HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "id": ("id", "leadid", "rowid"),
    "proyecto_bds": ("proyectobds", "proyecto", "project", "brand"),
    "url_proyecto": ("urlproyecto", "projecturl", "bdsurl"),
    "reel_mp4_20s": ("reelmp420s", "reel", "reelmp4", "video20s"),
    "empresa_destino": ("empresadestino", "empresa", "company", "organization"),
    "contacto": ("contacto", "contact", "nombre", "name"),
    "cargo": ("cargo", "categoria", "role", "title", "segmento"),
    "ciudad_pais": ("ciudadpais", "ubicacion", "ciudad", "location"),
    "email": ("email", "correo", "emailaddress"),
    "telefono_whatsapp": ("telefonowhatsapp", "telefono", "whatsapp", "phone", "mobile"),
    "web_destino": ("webdestino", "website", "sitio", "mxprincipal"),
    "mx_verificado": ("mxverificado", "mxstatus", "mx"),
    "angulo_personalizado": ("angulopersonalizado", "borrador", "angulo", "mensaje", "pitch"),
    "asunto_es": ("asuntoes", "asunto", "subject"),
}

_EMAIL_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
)
_PHONE_DIGITS_RE = re.compile(r"\d")
_FORMULA_LEADING_CHARS = ("=", "+", "-", "@", "\t", "\r")

BILINGUAL_OPT_OUT_ES = (
    "Si preferís no recibir más mensajes, respondé 'baja' y te retiro de inmediato "
    "(Ley N.° 8968 PRODHAB, Costa Rica)."
)
BILINGUAL_OPT_OUT_EN = (
    "If you prefer not to receive future messages, reply 'unsubscribe' and you will be "
    "removed immediately (Costa Rica Data Protection Law No. 8968)."
)


def _norm_header(name: str) -> str:
    return re.sub(r"[\s_\-]+", "", str(name or "").strip().lower())


def _clean_text(val: Any, max_len: int = 4000) -> str:
    text = str(val if val is not None else "").strip()
    text = re.sub(r"[\r\n]+", " ", text)
    return text[:max_len]


def sanitize_csv_cell(value: Any) -> str:
    """Neutralize spreadsheet formula-injection prefixes (`=`, `+`, `-`, `@`, `\\t`, `\\r`)."""
    text = str(value if value is not None else "")
    if text.startswith(_FORMULA_LEADING_CHARS):
        return "'" + text
    return text


def is_valid_email(email: str) -> bool:
    """Return True only for syntactic, non-placeholder RFC email addresses."""
    candidate = (email or "").strip().lower()
    if not candidate or " " in candidate or "(" in candidate or ")" in candidate:
        return False
    if candidate.startswith(("sin correo", "no email", "n/a", "none", "pendiente")):
        return False
    return bool(_EMAIL_RE.match(candidate))


def normalize_whatsapp_phone(raw_phone: str, *, default_country_code: str = "506") -> str:
    """Extract primary WhatsApp-capable E.164 phone (`+506...`) or return `""` if invalid.

    Handles annotations like `"+506 8750-7242 (WhatsApp)"` or `"+506 2227-2141 / 8806-4168"`,
    while rejecting domain strings like `"sncccr.ed.cr"`.
    """
    if not raw_phone:
        return ""
    primary_segment = str(raw_phone).split("/")[0].strip()
    digits = "".join(_PHONE_DIGITS_RE.findall(primary_segment))
    if len(digits) < 8 or len(digits) > 15:
        return ""
    if len(digits) == 8 and default_country_code:
        digits = f"{default_country_code}{digits}"
    return f"+{digits}"


@dataclass(frozen=True)
class CampaignLead:
    """Normalized multichannel BDS campaign row."""

    id: str
    proyecto_bds: str
    url_proyecto: str
    reel_mp4_20s: str
    empresa_destino: str
    contacto: str
    cargo: str
    ciudad_pais: str
    email: str
    telefono_whatsapp: str
    whatsapp_e164: str
    web_destino: str
    mx_verificado: str
    angulo_personalizado: str
    asunto_es: str
    channel: str  # "smtp_ready" | "whatsapp_hold"

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass
class CampaignPartition:
    """Validated campaign partition separating SMTP-ready leads from WhatsApp-hold leads."""

    smtp_ready: list[CampaignLead] = field(default_factory=list)
    whatsapp_hold: list[CampaignLead] = field(default_factory=list)
    rejected: list[dict[str, Any]] = field(default_factory=list)

    @property
    def total_valid(self) -> int:
        return len(self.smtp_ready) + len(self.whatsapp_hold)

    def counts_by_project(self) -> dict[str, dict[str, int]]:
        summary: dict[str, dict[str, int]] = {}
        for lead in self.smtp_ready:
            bucket = summary.setdefault(lead.proyecto_bds, {"smtp_ready": 0, "whatsapp_hold": 0})
            bucket["smtp_ready"] += 1
        for lead in self.whatsapp_hold:
            bucket = summary.setdefault(lead.proyecto_bds, {"smtp_ready": 0, "whatsapp_hold": 0})
            bucket["whatsapp_hold"] += 1
        return summary


def _resolve_project_url(proyecto_bds: str, explicit_url: str) -> str:
    if explicit_url and explicit_url.startswith(("https://", "http://")):
        return explicit_url
    key = proyecto_bds.strip().lower()
    if key in DEFAULT_PROJECT_URLS:
        return DEFAULT_PROJECT_URLS[key]
    for candidate_key, url in DEFAULT_PROJECT_URLS.items():
        if candidate_key in key:
            return url
    return "https://constructacr.com"


def _resolve_project_reel(proyecto_bds: str, cargo: str, explicit_reel: str) -> str:
    if explicit_reel:
        return explicit_reel
    key = proyecto_bds.strip().lower()
    cargo_lower = cargo.strip().lower()
    if "constructa" in key and ("ferreter" in cargo_lower or "material" in cargo_lower):
        return "ES/constructacr/04-clientes-lotes-ferreterias.mp4"
    if key in DEFAULT_PROJECT_REELS:
        return DEFAULT_PROJECT_REELS[key]
    for candidate_key, reel in DEFAULT_PROJECT_REELS.items():
        if candidate_key in key:
            return reel
    return "ES/constructacr/01-adios-excel-obra.mp4"


def parse_bds_campaign_csv(csv_input: str | Path) -> CampaignPartition:
    """Parse & validate a BDS multichannel CSV file or CSV text string.

    Guarantees:
    - Empty/placeholder emails or `mx_verificado == RETENIDO` are NEVER placed in `smtp_ready`.
    - Leads with `mx_verificado == RETENIDO` or empty email + valid `telefono_whatsapp`
      route cleanly to `whatsapp_hold`.
    - Duplicate SMTP email addresses are deduplicated deterministically.
    """
    if isinstance(csv_input, Path):
        raw_text = csv_input.read_text(encoding="utf-8")
    else:
        text_str = str(csv_input)
        if "\n" not in text_str and "\r" not in text_str and len(text_str) < 260 and Path(text_str).is_file():
            raw_text = Path(text_str).read_text(encoding="utf-8")
        else:
            raw_text = text_str

    cleaned_csv = raw_text.lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(cleaned_csv))
    partition = CampaignPartition()

    if not reader.fieldnames:
        partition.rejected.append({"row": 1, "reason": "empty_csv_headers"})
        return partition

    col_map: dict[str, str] = {}
    for raw_header in reader.fieldnames:
        norm = _norm_header(raw_header)
        for canonical, aliases in _HEADER_ALIASES.items():
            if norm in aliases and canonical not in col_map:
                col_map[canonical] = raw_header

    required_any = ("proyecto_bds", "empresa_destino")
    missing = [req for req in required_any if req not in col_map]
    if missing or ("email" not in col_map and "telefono_whatsapp" not in col_map):
        raise ValueError(
            f"Unsupported BDS campaign CSV schema. Missing required mapped columns: {missing or ['email/telefono_whatsapp']}"
        )

    seen_emails: set[str] = set()
    seen_whatsapp_only: set[str] = set()

    for idx, row in enumerate(reader, start=1):
        row_num = idx + 1

        def _get(field_name: str, limit: int = 2000) -> str:
            header = col_map.get(field_name)
            return _clean_text(row.get(header, ""), max_len=limit) if header else ""

        lead_id = _get("id", 64) or f"BDS-{idx:03d}"
        proyecto_bds = _get("proyecto_bds", 120)
        empresa = _get("empresa_destino", 200)
        contacto = _get("contacto", 200)
        cargo = _get("cargo", 160)
        ciudad_pais = _get("ciudad_pais", 200)
        raw_email = _get("email", 254)
        raw_phone = _get("telefono_whatsapp", 120)
        web_destino = _get("web_destino", 255)
        mx_status = _get("mx_verificado", 40).upper()
        angulo = _get("angulo_personalizado", 4000)
        asunto = _get("asunto_es", 300)

        if not proyecto_bds and not empresa and not raw_email and not raw_phone:
            continue

        if not proyecto_bds or not empresa:
            partition.rejected.append(
                {"row": row_num, "id": lead_id, "reason": "missing_project_or_company"}
            )
            continue

        url_proyecto = _resolve_project_url(proyecto_bds, _get("url_proyecto", 300))
        reel_mp4 = _resolve_project_reel(proyecto_bds, cargo, _get("reel_mp4_20s", 300))
        email_ok = is_valid_email(raw_email)
        clean_email = raw_email.strip().lower() if email_ok else ""
        whatsapp_e164 = normalize_whatsapp_phone(raw_phone)
        is_held = mx_status == "RETENIDO"

        if is_held or not email_ok:
            if whatsapp_e164:
                dedup_key = f"{empresa.lower()}::{whatsapp_e164}"
                if dedup_key in seen_whatsapp_only:
                    partition.rejected.append(
                        {"row": row_num, "id": lead_id, "reason": "duplicate_whatsapp_lead"}
                    )
                    continue
                seen_whatsapp_only.add(dedup_key)
                partition.whatsapp_hold.append(
                    CampaignLead(
                        id=lead_id,
                        proyecto_bds=proyecto_bds,
                        url_proyecto=url_proyecto,
                        reel_mp4_20s=reel_mp4,
                        empresa_destino=empresa,
                        contacto=contacto,
                        cargo=cargo,
                        ciudad_pais=ciudad_pais,
                        email="",  # Strictly empty so downstream SMTP queues can never send to placeholder strings
                        telefono_whatsapp=raw_phone,
                        whatsapp_e164=whatsapp_e164,
                        web_destino=web_destino,
                        mx_verificado=mx_status or "RETENIDO",
                        angulo_personalizado=angulo,
                        asunto_es=asunto,
                        channel="whatsapp_hold",
                    )
                )
            else:
                partition.rejected.append(
                    {
                        "row": row_num,
                        "id": lead_id,
                        "empresa": empresa,
                        "reason": "no_valid_email_or_whatsapp",
                    }
                )
            continue

        # Valid email and mx_verificado != RETENIDO -> smtp_ready
        if mx_status in {"NO", "INVALID", "BOUNCE"}:
            if whatsapp_e164:
                partition.whatsapp_hold.append(
                    CampaignLead(
                        id=lead_id,
                        proyecto_bds=proyecto_bds,
                        url_proyecto=url_proyecto,
                        reel_mp4_20s=reel_mp4,
                        empresa_destino=empresa,
                        contacto=contacto,
                        cargo=cargo,
                        ciudad_pais=ciudad_pais,
                        email="",
                        telefono_whatsapp=raw_phone,
                        whatsapp_e164=whatsapp_e164,
                        web_destino=web_destino,
                        mx_verificado=mx_status,
                        angulo_personalizado=angulo,
                        asunto_es=asunto,
                        channel="whatsapp_hold",
                    )
                )
            else:
                partition.rejected.append(
                    {"row": row_num, "id": lead_id, "empresa": empresa, "reason": f"mx_{mx_status.lower()}"}
                )
            continue

        if clean_email in seen_emails:
            partition.rejected.append(
                {"row": row_num, "id": lead_id, "empresa": empresa, "reason": "duplicate_email"}
            )
            continue
        seen_emails.add(clean_email)

        partition.smtp_ready.append(
            CampaignLead(
                id=lead_id,
                proyecto_bds=proyecto_bds,
                url_proyecto=url_proyecto,
                reel_mp4_20s=reel_mp4,
                empresa_destino=empresa,
                contacto=contacto,
                cargo=cargo,
                ciudad_pais=ciudad_pais,
                email=clean_email,
                telefono_whatsapp=raw_phone,
                whatsapp_e164=whatsapp_e164,
                web_destino=web_destino,
                mx_verificado=mx_status or "SI",
                angulo_personalizado=angulo,
                asunto_es=asunto,
                channel="smtp_ready",
            )
        )

    return partition


def validate_ley_8968_opt_out(content: str, *, require_bilingual: bool = True) -> tuple[bool, list[str]]:
    """Validate Costa Rica Ley N.° 8968 PRODHAB opt-out compliance.

    Requires `"baja"` (Spanish) and, when `require_bilingual=True` (default for
    international BDS `<devs>` templates), `"unsubscribe"` (English).
    """
    lowered = (content or "").lower()
    errors: list[str] = []
    if not re.search(r"\bbaja\b", lowered):
        errors.append("Missing mandatory Spanish opt-out keyword 'baja' (Ley N.° 8968 PRODHAB Costa Rica).")
    if require_bilingual and not re.search(r"\bunsubscribe\b", lowered):
        errors.append("Missing mandatory English opt-out keyword 'unsubscribe' for bilingual BDS outreach.")
    return (len(errors) == 0, errors)


def assert_ley_8968_opt_out(content: str, *, require_bilingual: bool = True) -> None:
    """Raise `ValueError` if outgoing message content lacks mandatory Ley N.° 8968 opt-out keywords."""
    ok, errors = validate_ley_8968_opt_out(content, require_bilingual=require_bilingual)
    if not ok:
        raise ValueError(" ".join(errors))


def render_bds_portfolio_footer_text(
    *,
    sender_name: str = "Max Salazar",
    sender_email: str = "maxi.salsa@gmail.com",
    whatsapp: str = "+506 7150-0682",
) -> str:
    """Render plain-text bilingual ES/EN BDS `<devs>` portfolio signature with all 5 platforms & Ley 8968 opt-out."""
    lines = [
        "—",
        f"{sender_name} · BDS <devs> / GICM (Costa Rica)",
        f"Email: {sender_email} · WhatsApp: {whatsapp}",
        "Portafolio en producción / Live Production Portfolio:",
    ]
    for name, url, desc in BDS_PLATFORMS:
        lines.append(f"  • {name}: {url} — {desc}")
    lines.append("")
    lines.append(f"ES: {BILINGUAL_OPT_OUT_ES}")
    lines.append(f"EN: {BILINGUAL_OPT_OUT_EN}")
    footer = "\n".join(lines)
    assert_ley_8968_opt_out(footer, require_bilingual=True)
    return footer


def render_bds_portfolio_footer_html(
    *,
    sender_name: str = "Max Salazar",
    sender_email: str = "maxi.salsa@gmail.com",
    whatsapp: str = "+506 7150-0682",
) -> str:
    """Render accessible, email-client-safe HTML bilingual ES/EN BDS `<devs>` portfolio footer."""
    esc_name = html_lib.escape(sender_name)
    esc_email = html_lib.escape(sender_email)
    esc_wa = html_lib.escape(whatsapp)

    items_html = []
    for name, url, desc in BDS_PLATFORMS:
        items_html.append(
            f'<li style="margin:4px 0;">'
            f'<a href="{html_lib.escape(url)}" style="color:#0F766E;font-weight:700;text-decoration:none;">'
            f"{html_lib.escape(name)}</a> — "
            f'<span style="color:#475569;">{html_lib.escape(desc)}</span>'
            f"</li>"
        )

    html_block = (
        '<hr style="border:none;border-top:1px solid #E2E8F0;margin:20px 0 14px 0;" />'
        '<div style="font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;font-size:13px;line-height:1.5;color:#1E293B;">'
        f'<p style="margin:0 0 6px 0;"><strong>{esc_name}</strong> · BDS &lt;devs&gt; / GICM · Costa Rica<br />'
        f'<a href="mailto:{esc_email}" style="color:#0F766E;text-decoration:none;">{esc_email}</a> · '
        f"WhatsApp: {esc_wa}</p>"
        '<p style="margin:8px 0 4px 0;font-weight:600;color:#0F172A;">'
        "Portafolio Oficial en Producción / Official Live Portfolio (5 Plataformas):</p>"
        f'<ul style="margin:4px 0 12px 18px;padding:0;">{"".join(items_html)}</ul>'
        '<p style="margin:10px 0 0 0;font-size:12px;color:#64748B;">'
        f"<strong>ES:</strong> {html_lib.escape(BILINGUAL_OPT_OUT_ES)}<br />"
        f"<strong>EN:</strong> {html_lib.escape(BILINGUAL_OPT_OUT_EN)}"
        "</p>"
        "</div>"
    )
    assert_ley_8968_opt_out(html_block, require_bilingual=True)
    return html_block


def format_bilingual_bds_outreach(
    lead: CampaignLead,
    *,
    body_en: str = "",
    sender_name: str = "Max Salazar",
    sender_email: str = "maxi.salsa@gmail.com",
) -> dict[str, str]:
    """Build complete bilingual ES + EN plain-text and HTML email message for a `CampaignLead`.

    Automatically normalizes pipe-separated drafts (`" | "`) from `campana.csv`, appends an English
    executive summary block, attaches the 5-platform BDS `<devs>` signature, and enforces Ley 8968
    bilingual opt-out (`"baja"` + `"unsubscribe"`).
    """
    raw_es = (lead.angulo_personalizado or "").replace(" | ", "\n").strip()
    # Strip trailing inline single-language opt-out line if already present in draft so footer stays clean
    raw_es = re.sub(
        r"\n*—?\s*Si preferís no recibir más mensajes, respondé ['\"]baja['\"].*$",
        "",
        raw_es,
        flags=re.IGNORECASE | re.DOTALL,
    ).strip()

    if not raw_es:
        greeting_target = lead.contacto or lead.empresa_destino
        raw_es = (
            f"Hola {greeting_target},\n\n"
            f"Soy {sender_name}, desarrollador full-stack en Costa Rica (BDS <devs>). "
            f"Les comparto {lead.proyecto_bds} ({lead.url_proyecto}) junto con nuestro Reel de 20s "
            f"({lead.reel_mp4_20s}) pensado para {lead.empresa_destino}."
        )

    english_section = body_en.strip() or (
        f"[English Summary] Hi {lead.contacto or lead.empresa_destino} team — I'm {sender_name} from "
        f"BDS <devs> in Costa Rica. We built {lead.proyecto_bds} ({lead.url_proyecto}) to help "
        f"{lead.empresa_destino} grow with zero friction and tailored web/AI engineering. "
        f"20s Reel preview: {lead.reel_mp4_20s}."
    )

    footer_txt = render_bds_portfolio_footer_text(sender_name=sender_name, sender_email=sender_email)
    footer_html = render_bds_portfolio_footer_html(sender_name=sender_name, sender_email=sender_email)

    full_text = f"{raw_es}\n\n---\n{english_section}\n\n{footer_txt}"
    assert_ley_8968_opt_out(full_text, require_bilingual=True)

    es_paragraphs = "".join(
        f'<p style="margin:0 0 10px 0;">{html_lib.escape(p.strip())}</p>'
        for p in raw_es.split("\n")
        if p.strip()
    )
    en_paragraphs = "".join(
        f'<p style="margin:0 0 10px 0;color:#334155;">{html_lib.escape(p.strip())}</p>'
        for p in english_section.split("\n")
        if p.strip()
    )
    full_html = (
        '<div style="font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;font-size:15px;line-height:1.55;color:#0F172A;">'
        f"{es_paragraphs}"
        '<hr style="border:none;border-top:1px dashed #CBD5E1;margin:16px 0;" />'
        f"{en_paragraphs}"
        f"{footer_html}"
        "</div>"
    )
    assert_ley_8968_opt_out(full_html, require_bilingual=True)

    subject = lead.asunto_es or f"{lead.proyecto_bds} · Propuesta para {lead.empresa_destino}"
    return {
        "lead_id": lead.id,
        "channel": lead.channel,
        "to_email": lead.email,
        "whatsapp_e164": lead.whatsapp_e164,
        "subject": subject,
        "reel_mp4_20s": lead.reel_mp4_20s,
        "text": full_text,
        "html": full_html,
    }


def build_redacted_ntfy_campaign_summary(partition: CampaignPartition) -> str:
    """Build a Zero-PII (Ley N.° 8968) campaign partition summary ready for `$0` `ntfy` alerts.

    Any accidental email local-part or phone number is masked via `redact_text_pii`, while
    preserving project counts, company names, and channel split (`smtp_ready` vs `whatsapp_hold`).
    """
    by_proj = partition.counts_by_project()
    proj_lines = [
        f"• {proj}: {counts['smtp_ready']} SMTP / {counts['whatsapp_hold']} WhatsApp-Hold"
        for proj, counts in sorted(by_proj.items())
    ]
    hold_companies = [
        f"{lead.empresa_destino} ({lead.telefono_whatsapp or lead.whatsapp_e164})"
        for lead in partition.whatsapp_hold
    ]
    raw_summary = (
        f"BDS <devs> Campaign Loaded: {partition.total_valid} valid leads "
        f"({len(partition.smtp_ready)} smtp_ready, {len(partition.whatsapp_hold)} whatsapp_hold, "
        f"{len(partition.rejected)} rejected).\n"
        + "\n".join(proj_lines)
    )
    if hold_companies:
        raw_summary += "\nWhatsApp Hold Queue: " + ", ".join(hold_companies)

    return redact_text_pii(raw_summary)


async def notify_campaign_partition_ntfy(
    ntfy_config: Any,
    partition: CampaignPartition,
    *,
    transport: Any = None,
) -> bool:
    """Send the Zero-PII redacted campaign summary via `$0` `ntfy`."""
    summary = build_redacted_ntfy_campaign_summary(partition)
    return await send_ntfy(
        ntfy_config,
        title=f"BDS Campaign: {len(partition.smtp_ready)} SMTP + {len(partition.whatsapp_hold)} WA",
        message=summary,
        tags=["bds", "campaign", "costa_rica"],
        click_url="https://constructacr.com",
        transport=transport,
    )
