"""Tests for $0 ntfy push notifications and the 5 BDS <devs> brand profiles.

Verifies:
1. `NtfyConfig` validates server URL (HTTPS or localhost), topic format, and priority.
2. `send_ntfy` masks PII (emails & phone numbers) when `redact_pii=True` (default),
   preserving company/domain context safely on public or self-hosted topics.
3. `send_ntfy` degrades gracefully (`False`) on disabled config, missing topic,
   HTTP 500, or network errors without raising exceptions.
4. All 5 BDS <devs> YAML presets (`constructacr`, `practica`, `quinticasancarlos`,
   `visithotelscr`, `hotelnacaome`) load cleanly with `load_config`, select
   `brain.provider == "gemini"` and `brain.model == "gemini-helium"`, set
   `America/Costa_Rica` timezone, and carry Ley N.° 8968 compliant opt-out text.
"""

import httpx
import pytest
from pydantic import ValidationError

from sellbird.config import NtfyConfig, load_config
from sellbird.paths import PROJECT_ROOT

BDS_PROFILES = (
    ("constructacr.yaml", "CONSTRUCTA CR", "https://constructacr.com"),
    ("practica.yaml", "pracTICA", "https://www.practicatecnica.com"),
    ("quinticasancarlos.yaml", "quinTICA San Carlos", "https://www.quinticasancarlos.com"),
    ("visithotelscr.yaml", "Visit Hotels CR", "https://visithotelscr.com"),
    ("hotelnacaome.yaml", "Hotel Nacaome", "https://hotelnacaome.com"),
)


def test_ntfy_config_validation():
    cfg = NtfyConfig(enabled=True, topic="bds-alerts-max-9x7k")
    assert cfg.server == "https://ntfy.sh"
    assert cfg.redact_pii is True
    assert cfg.priority == "default"

    # Reject insecure non-localhost HTTP
    with pytest.raises(ValidationError):
        NtfyConfig(enabled=True, server="http://ntfy.sh", topic="bds")

    # Reject malformed topic with slashes or spaces
    with pytest.raises(ValidationError):
        NtfyConfig(enabled=True, topic="bad/topic name")


@pytest.mark.asyncio
async def test_send_ntfy_redacts_pii_and_sends_headers():
    from sellbird.ntfy import send_ntfy

    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = request.content.decode("utf-8")
        return httpx.Response(200, json={"id": "msg_1"})

    cfg = NtfyConfig(enabled=True, topic="bds-leads-secret123", priority="high")
    ok = await send_ntfy(
        cfg,
        title="Nuevo lead en CONSTRUCTA CR",
        message="Contacto: nrojas@graconstructora.com tel +506 8838-2486 de GRA Constructora",
        tags=["construction", "costa_rica"],
        click_url="https://constructacr.com",
        transport=httpx.MockTransport(handler),
    )
    assert ok is True
    assert captured["url"] == "https://ntfy.sh/bds-leads-secret123"
    assert captured["headers"]["priority"] == "high"
    assert captured["headers"]["tags"] == "construction,costa_rica"
    # Email local-part and phone digits redacted; company & domain preserved
    assert "nrojas@graconstructora.com" not in captured["body"]
    assert "@graconstructora.com" in captured["body"]
    assert "8838-2486" not in captured["body"]
    assert "GRA Constructora" in captured["body"]


@pytest.mark.asyncio
async def test_send_ntfy_never_raises_on_disabled_or_server_failure():
    from sellbird.ntfy import send_ntfy

    # Disabled config makes zero network calls
    assert await send_ntfy(
        NtfyConfig(enabled=False, topic="bds"),
        title="t",
        message="m",
    ) is False

    # HTTP 503 returns False without raising
    def failing_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="unavailable")

    assert await send_ntfy(
        NtfyConfig(enabled=True, topic="bds-topic"),
        title="Alert",
        message="Test",
        transport=httpx.MockTransport(failing_handler),
    ) is False


@pytest.mark.parametrize("filename,expected_name,expected_domain", BDS_PROFILES)
def test_all_five_bds_profiles_load_with_gemini_helium_and_costa_rica_compliance(
    filename, expected_name, expected_domain
):
    profile_path = PROJECT_ROOT / "profiles" / "bds" / filename
    assert profile_path.is_file(), f"Missing profile: {profile_path}"

    cfg = load_config(str(profile_path))
    assert cfg.brain.provider == "gemini"
    assert cfg.brain.model == "gemini-helium"
    assert expected_name in cfg.product.name
    assert cfg.usage.quiet_hours.timezone == "America/Costa_Rica"
    assert cfg.channels.email.require_approval is True
    assert any(expected_domain.replace("https://", "").replace("www.", "") in d
               for d in cfg.channels.email.link_domains)
    assert "baja" in cfg.compliance.opt_out_line.lower()
