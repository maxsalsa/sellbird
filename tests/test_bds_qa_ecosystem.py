"""TDD tests for the BDS 5-Project Ecosystem QA, SEO Position-Zero & OWASP Security Auditor."""

from pathlib import Path

from sellbird.paths import PROJECT_ROOT


def test_evaluate_site_snapshot_scores_seo_ai_readiness_and_owasp_headers():
    from scripts.bds_qa_ecosystem import evaluate_site_snapshot

    perfect = evaluate_site_snapshot(
        name="CONSTRUCTA CR",
        url="https://constructacr.com",
        status=200,
        headers={
            "strict-transport-security": "max-age=63072000; includeSubDomains; preload",
            "content-security-policy": "default-src 'self'",
            "x-content-type-options": "nosniff",
            "x-frame-options": "DENY",
            "referrer-policy": "strict-origin-when-cross-origin",
        },
        html='<!doctype html><html><head><title>CONSTRUCTA CR</title>'
             '<meta name="description" content="Presupuestos de obra">'
             '<link rel="canonical" href="https://constructacr.com/">'
             '<script type="application/ld+json">{"@type":"SoftwareApplication"}</script>'
             '</head><body><h1>CONSTRUCTA</h1></body></html>',
        robots_ok=True,
        sitemap_ok=True,
        llms_ok=True,
    )
    assert perfect["healthy_http"] is True
    assert perfect["score"] == 100
    assert perfect["gaps"] == []

    # Missing llms.txt, JSON-LD, and CSP/HSTS produces explicit actionable gaps
    partial = evaluate_site_snapshot(
        name="Visit Hotels CR",
        url="https://visithotelscr.com",
        status=200,
        headers={"x-content-type-options": "nosniff"},
        html="<!doctype html><html><head><title>Visit Hotels CR</title></head><body><h1>Visit</h1></body></html>",
        robots_ok=False,
        sitemap_ok=False,
        llms_ok=False,
    )
    assert partial["healthy_http"] is True
    assert partial["score"] < 70
    gap_codes = {g["code"] for g in partial["gaps"]}
    assert {"missing_json_ld", "missing_robots_txt", "missing_sitemap_xml",
            "missing_llms_txt", "missing_csp", "missing_hsts"}.issubset(gap_codes)


def test_is_valid_plain_text_resource_rejects_spa_html_fallback():
    from scripts.bds_qa_ecosystem import is_valid_plain_resource

    assert is_valid_plain_resource(200, "# pracTICA\n> Plataforma educativa\n", kind="llms") is True
    assert is_valid_plain_resource(200, "<!doctype html><html><body>SPA</body></html>", kind="llms") is False
    assert is_valid_plain_resource(404, "Not Found", kind="llms") is False
    assert is_valid_plain_resource(200, "User-agent: *\nAllow: /\n", kind="robots") is True
    assert is_valid_plain_resource(200, '<?xml version="1.0"?><urlset></urlset>', kind="sitemap") is True


def test_production_upgrade_bundles_present_and_use_current_gemini_models():
    upgrades = PROJECT_ROOT / "docs" / "bds-production-upgrades"
    router_patch = upgrades / "constructacr-ai-router-gemini-helium.ts"
    practica_llms = upgrades / "practica-llms.txt"
    quintica_llms = upgrades / "quintica-llms.txt"
    cf_hotels = upgrades / "cloudflare-vinext-seo-security-middleware.ts"

    for f in (router_patch, practica_llms, quintica_llms, cf_hotels):
        assert f.is_file(), f"Missing production upgrade bundle: {f}"

    router_txt = router_patch.read_text(encoding="utf-8")
    assert "gemini-helium" in router_txt
    assert "gemini-2.5-flash" not in router_txt
    assert "AbortSignal.timeout" in router_txt
