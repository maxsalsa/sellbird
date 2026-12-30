"""TDD suite for `sellbird/bds_campaign.py` Multichannel Campaign Importer & Bilingual BDS Formatter.

Covers:
1. Canonical 14-column CSV schema (`id,proyecto_bds,url_proyecto,reel_mp4_20s,empresa_destino,
   contacto,cargo,ciudad_pais,email,telefono_whatsapp,web_destino,mx_verificado,angulo_personalizado,asunto_es`)
   AND live 12-column curated Costa Rica campaign CSV (`campana-completa-5-proyectos-cr.csv`).
2. Strict partitioning into `smtp_ready` (valid email + `mx_verificado != RETENIDO`) vs.
   `whatsapp_hold` (`mx_verificado == RETENIDO` or empty/placeholder email with valid
   `telefono_whatsapp`, e.g. FortunaWelcome `+506 8750-7242`), guaranteeing empty/placeholder
   emails are NEVER queued to SMTP.
3. Ley N.° 8968 PRODHAB Costa Rica opt-out enforcement (`"baja"` AND `"unsubscribe"` required).
4. Standard bilingual ES/EN BDS `<devs>` 5-platform portfolio footer (HTML + plain text) and
   Zero-PII redacted `$0` `ntfy` campaign summary.
"""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from sellbird.bds_campaign import (
    BDS_PLATFORMS,
    CANONICAL_CAMPAIGN_COLUMNS,
    assert_ley_8968_opt_out,
    build_redacted_ntfy_campaign_summary,
    format_bilingual_bds_outreach,
    is_valid_email,
    normalize_whatsapp_phone,
    notify_campaign_partition_ntfy,
    parse_bds_campaign_csv,
    render_bds_portfolio_footer_html,
    render_bds_portfolio_footer_text,
    sanitize_csv_cell,
    validate_ley_8968_opt_out,
)
from sellbird.config import NtfyConfig

CANONICAL_14_COL_CSV = """id,proyecto_bds,url_proyecto,reel_mp4_20s,empresa_destino,contacto,cargo,ciudad_pais,email,telefono_whatsapp,web_destino,mx_verificado,angulo_personalizado,asunto_es
1,CONSTRUCTA CR,https://constructacr.com,ES/constructacr/01-adios-excel-obra.mp4,GRA Constructora,N. Rojas,Constructora,"Heredia, Costa Rica",nrojas@graconstructora.com,+506 8838-2486,https://graconstructora.com,SI,"Hola N. Rojas, probá una partida CFIA + IVA 13% en vivo sin Excel.",Presupuestos de obra en CRC/USD con IVA 13% e IA
2,CONSTRUCTA CR,https://constructacr.com,ES/constructacr/04-clientes-lotes-ferreterias.mp4,ConstruExpressStore,Equipo Ventas,Ferretería / Materiales,"Alajuela, Costa Rica",ventas@construexpressstore.com,+506 2442-2021,https://construexpressstore.com,SI,"Conectemos sus 3 sucursales de Alajuela con presupuestos de obra.",Conectá tus 3 sucursales con CONSTRUCTA CR
3,pracTICA,https://www.practicatecnica.com,ES/practica/02-admision-ucr-tec.mp4,Colegio Científico San Carlos,Dirección Académica,Colegio Público SNCCCR,"San Carlos, Costa Rica",ccc.sancarlos@sncccr.ed.cr,+506 2401-3122,https://sncccr.ed.cr,SI,"Plataforma tica 100% libre de anuncios con admisión UCR/TEC y 6 idiomas.",Plataforma tica de ciencias y admisión UCR/TEC
4,Visit Hotels CR,https://visithotelscr.com,ES/visithotelscr/02-duenos-registrar-hotel.mp4,Hotel Arenal Montechiari,Reservaciones,Hotel Independiente,"La Fortuna, San Carlos",reservaciones@hotelarenalmontechiari.com,+506 2479-0079,https://hotelarenalmontechiari.com,SI,"Más reservas directas con 0% comisión OTA para Arenal Montechiari.",Más reservas directas (0% comisión)
5,Hotel Nacaome,https://hotelnacaome.com,ES/hotelnacaome/01-escapada-zona-azul.mp4,TAM Travel Corporation,Equipo de Grupos,Agencia Receptiva ACOT,"Escazú & Guanacaste, CR",meetings@tamtravel.com,+506 4001-6399,https://tamtravel.com,SI,"Alianza directa en Mansión de Nicoya Zona Azul y La Fortuna.",Alianza directa Zona Azul Nicoya y La Fortuna
6,quinTICA San Carlos,https://www.quinticasancarlos.com,ES/quinticasancarlos/01-reserva-celular-cero-comision.mp4,"FortunaWelcome (Willy Ríos, CEO)",Willy Ríos,CEO / Agencia Local,"La Fortuna, San Carlos",(sin correo público - usar WhatsApp),+506 8750-7242 (WhatsApp),https://fortunawelcome.com,RETENIDO,"Hola Willy, cabaña privada para 10 personas con piscina y cascada en Ecoquintas.",Retenido en email — listo para WhatsApp
7,quinTICA San Carlos,https://www.quinticasancarlos.com,ES/quinticasancarlos/02-piscina-cascada-exclusiva.mp4,Operadora Arenal Directo,Coordinación Tours,Agencia Tours,"La Fortuna, San Carlos",,8899-1122,https://arenaldirecto.cr,PENDIENTE,"Cabaña privada en El Tanque con calendario en vivo en 6 idiomas.",Alianza grupos La Fortuna
8,Visit Hotels CR,https://visithotelscr.com,ES/visithotelscr/01-viajero-cero-comisiones.mp4,Lead Sin Contacto,N/A,Desconocido,San José,,sin-telefono,,NO,Sin datos de contacto válidos,Asunto descartado
"""

LIVE_11_LEADS_SAMPLE_CSV = """proyecto,categoria,empresa,ubicacion,contacto,email,telefono,mx_verificado,mx_principal,fit,asunto,borrador,enviado
pracTICA,Colegio Público (SNCCCR),Colegio Científico Costarricense — Sede San Carlos,"Santa Clara, San Carlos (ITCR)",Dirección / Coordinación San Carlos,ccc.sancarlos@sncccr.ed.cr,+506 2401-3122,SI,alt1.aspmx.l.google.com,97,"Plataforma tica de ciencias, admisión UCR/TEC y gestión QR (13 días gratis)","Hola equipo del Colegio Científico de San Carlos, |  | Soy Max Salazar (BDS <devs>). — Si preferís no recibir más mensajes, respondé 'baja' y te retiro de inmediato.",NO (pendiente revisión)
CONSTRUCTA CR,Constructora,GRA Constructora,"Heredia, Costa Rica",N. Rojas,nrojas@graconstructora.com,+506 8838-2486,SI,alt1.aspmx.l.google.com,95,Presupuestos de obra en CRC/USD con IVA 13% e IA,"Hola N. Rojas, probá CONSTRUCTA CR sin Excel.",NO (pendiente revisión)
CONSTRUCTA CR,Ferretería / Materiales,ConstruExpressStore,"Alajuela",Equipo de Ventas,ventas@construexpressstore.com,+506 2442-2021,SI,mail.construexpressstore.com,92,Conectá tus 3 sucursales con CONSTRUCTA CR,"Hola ConstruExpress, conectemos catálogo.",NO (pendiente revisión)
Visit Hotels CR,Hotel Independiente,Hotel Arenal Montechiari,"La Fortuna, San Carlos",Equipo de Reservaciones,reservaciones@hotelarenalmontechiari.com,+506 2479-0079,SI,alt1.aspmx.l.google.com,97,Más reservas directas (0% comisión),"Hola Arenal Montechiari, 0% comisión en visithotelscr.com.",NO (pendiente revisión)
quinTICA & Hotel Nacaome,Agencia Receptiva (ACOT),TAM Travel Corporation,"Escazú & Guanacaste, Costa Rica",Equipo de Grupos,meetings@tamtravel.com,+506 4001-6399,SI,tamtravel-com.mail.protection.outlook.com,94,Alianza directa La Fortuna y Nicoya Zona Azul,"Hola TAM Travel, quinTICA San Carlos y Hotel Nacaome.",NO (pendiente revisión)
quinTICA San Carlos,Agencia Local La Fortuna,"FortunaWelcome (Willy Ríos, CEO)","Centro de La Fortuna, San Carlos",Willy Ríos (CEO) / José Luis Rodríguez (Operaciones),(sin correo público - usar WhatsApp),+506 8750-7242 (WhatsApp),RETENIDO,mx.zoho.com,95,Retenido en email — listo para enviar por WhatsApp (+506 8750-7242),"Hola Willy y equipo de FortunaWelcome, soy Max de quinTICA San Carlos.",NO (pendiente revisión)
"""


def test_canonical_14_column_schema_partitions_smtp_ready_vs_whatsapp_hold():
    assert len(CANONICAL_CAMPAIGN_COLUMNS) == 14
    partition = parse_bds_campaign_csv(CANONICAL_14_COL_CSV)

    # Rows 1..5 have verified email & mx_verificado == SI -> smtp_ready
    assert len(partition.smtp_ready) == 5
    # Row 6 (RETENIDO + FortunaWelcome +506 8750-7242) and Row 7 (empty email + 8899-1122) -> whatsapp_hold
    assert len(partition.whatsapp_hold) == 2
    # Row 8 has neither email nor valid phone -> rejected
    assert len(partition.rejected) == 1

    # CRITICAL INVARIANT: zero empty/placeholder emails or RETENIDO leads in smtp_ready!
    for lead in partition.smtp_ready:
        assert is_valid_email(lead.email) is True
        assert lead.mx_verificado != "RETENIDO"
        assert lead.channel == "smtp_ready"

    fortuna = partition.whatsapp_hold[0]
    assert "FortunaWelcome" in fortuna.empresa_destino
    assert fortuna.email == ""  # Stripped so it can never enter SMTP queue
    assert fortuna.whatsapp_e164 == "+50687507242"
    assert fortuna.mx_verificado == "RETENIDO"
    assert fortuna.channel == "whatsapp_hold"

    empty_email_wa = partition.whatsapp_hold[1]
    assert empty_email_wa.empresa_destino == "Operadora Arenal Directo"
    assert empty_email_wa.email == ""
    assert empty_email_wa.whatsapp_e164 == "+50688991122"


def test_live_campana_csv_compatibility_and_tmp_campana_if_present(tmp_path):
    csv_file = tmp_path / "campana-completa-5-proyectos-cr.csv"
    csv_file.write_text(LIVE_11_LEADS_SAMPLE_CSV, encoding="utf-8")

    partition = parse_bds_campaign_csv(csv_file)
    assert len(partition.smtp_ready) == 5
    assert len(partition.whatsapp_hold) == 1
    assert partition.whatsapp_hold[0].whatsapp_e164 == "+50687507242"
    assert partition.whatsapp_hold[0].email == ""

    # Verify automatic reel mapping for Ferretería vs Constructora
    by_company = {lead.empresa_destino: lead for lead in partition.smtp_ready}
    assert by_company["ConstruExpressStore"].reel_mp4_20s == "ES/constructacr/04-clientes-lotes-ferreterias.mp4"
    assert by_company["GRA Constructora"].reel_mp4_20s == "ES/constructacr/01-adios-excel-obra.mp4"

    # Also test against /tmp/campana.csv directly when mounted in this environment
    tmp_campana = Path("/tmp/campana.csv")
    if tmp_campana.is_file():
        live_part = parse_bds_campaign_csv(tmp_campana)
        assert len(live_part.smtp_ready) == 10
        assert len(live_part.whatsapp_hold) == 1
        assert "FortunaWelcome" in live_part.whatsapp_hold[0].empresa_destino
        assert live_part.whatsapp_hold[0].whatsapp_e164 == "+50687507242"
        assert live_part.whatsapp_hold[0].email == ""


def test_ley_8968_opt_out_validator_enforces_baja_and_unsubscribe():
    ok_both, errs_both = validate_ley_8968_opt_out(
        "Respondé 'baja' para retiro inmediato (Ley 8968) / Reply 'unsubscribe' to opt out."
    )
    assert ok_both is True
    assert errs_both == []

    ok_missing_en, errs_missing_en = validate_ley_8968_opt_out(
        "Si preferís no recibir más mensajes, respondé 'baja'."
    )
    assert ok_missing_en is False
    assert any("unsubscribe" in err for err in errs_missing_en)

    ok_missing_es, errs_missing_es = validate_ley_8968_opt_out(
        "Reply 'unsubscribe' to stop receiving messages."
    )
    assert ok_missing_es is False
    assert any("baja" in err for err in errs_missing_es)

    with pytest.raises(ValueError, match="unsubscribe"):
        assert_ley_8968_opt_out("Solo tiene palabra baja sin inglés.")

    with pytest.raises(ValueError, match="baja"):
        assert_ley_8968_opt_out("Only has unsubscribe without Spanish.")


def test_bilingual_bds_portfolio_footer_and_outreach_formatter_include_all_5_platforms():
    assert len(BDS_PLATFORMS) == 5
    footer_txt = render_bds_portfolio_footer_text()
    footer_html = render_bds_portfolio_footer_html()

    for platform_name, platform_url, _ in BDS_PLATFORMS:
        assert platform_name in footer_txt
        assert platform_url in footer_txt
        assert platform_name in footer_html
        assert platform_url in footer_html

    assert "baja" in footer_txt.lower() and "unsubscribe" in footer_txt.lower()
    assert "baja" in footer_html.lower() and "unsubscribe" in footer_html.lower()
    assert "BDS &lt;devs&gt;" in footer_html

    partition = parse_bds_campaign_csv(CANONICAL_14_COL_CSV)
    msg = format_bilingual_bds_outreach(partition.smtp_ready[0])
    assert msg["to_email"] == "nrojas@graconstructora.com"
    assert msg["channel"] == "smtp_ready"
    assert "[English Summary]" in msg["text"]
    assert "baja" in msg["text"].lower()
    assert "unsubscribe" in msg["text"].lower()
    for _, url, _ in BDS_PLATFORMS:
        assert url in msg["html"]


@pytest.mark.asyncio
async def test_redacted_ntfy_campaign_summary_masks_phone_and_email_pii():
    partition = parse_bds_campaign_csv(CANONICAL_14_COL_CSV)
    summary = build_redacted_ntfy_campaign_summary(partition)

    assert "5 smtp_ready" in summary
    assert "2 whatsapp_hold" in summary
    assert "FortunaWelcome" in summary
    # Raw phone digits from FortunaWelcome (+506 8750-7242) must be redacted by Zero-PII filter
    assert "8750-7242" not in summary
    assert "[tel-redacted]" in summary
    for lead in partition.smtp_ready:
        assert lead.email not in summary

    captured: dict[str, str] = {}

    def mock_ntfy(request: httpx.Request) -> httpx.Response:
        captured["title"] = request.headers.get("Title", "")
        captured["body"] = request.content.decode("utf-8")
        return httpx.Response(200, json={"id": "ntfy_camp_1"})

    cfg = NtfyConfig(enabled=True, topic="bds-campaigns-cr", redact_pii=True)
    sent = await notify_campaign_partition_ntfy(
        cfg,
        partition,
        transport=httpx.MockTransport(mock_ntfy),
    )
    assert sent is True
    assert "5 SMTP + 2 WA" in captured["title"]
    assert "8750-7242" not in captured["body"]


def test_helpers_normalize_whatsapp_and_sanitize_csv_formula_injection():
    assert normalize_whatsapp_phone("+506 8750-7242 (WhatsApp)") == "+50687507242"
    assert normalize_whatsapp_phone("7150-0682") == "+50671500682"
    assert normalize_whatsapp_phone("sncccr.ed.cr") == ""
    assert sanitize_csv_cell("=CMD|' /C calc'!A0") == "'=CMD|' /C calc'!A0"
    assert sanitize_csv_cell("+506 8750-7242") == "'+506 8750-7242"
    assert sanitize_csv_cell("CONSTRUCTA CR") == "CONSTRUCTA CR"
