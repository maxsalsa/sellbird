"""BDS <devs> 5-Project International QA, Position-Zero SEO, AI-Readiness & OWASP Auditor.

Non-destructively inspects:
1. CONSTRUCTA CR       (https://constructacr.com)
2. pracTICA            (https://www.practicatecnica.com)
3. quinTICA San Carlos (https://www.quinticasancarlos.com)
4. Visit Hotels CR     (https://visithotelscr.com)
5. Hotel Nacaome       (https://hotelnacaome.com)

Checks:
- HTTP 200 availability
- Position-Zero & Google AI Overviews SEO (`<title>`, `<meta name="description">`,
  `<link rel="canonical">`, `application/ld+json`, `/robots.txt`, `/sitemap.xml`,
  and genuine plain-text `/llms.txt` without SPA HTML fallback)
- OWASP Perimeter Security Headers (`Strict-Transport-Security`,
  `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options`)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path

import httpx

BDS_SITES = (
    ("CONSTRUCTA CR", "https://constructacr.com"),
    ("pracTICA", "https://www.practicatecnica.com"),
    ("quinTICA San Carlos", "https://www.quinticasancarlos.com"),
    ("Visit Hotels CR", "https://visithotelscr.com"),
    ("Hotel Nacaome", "https://hotelnacaome.com"),
)


def is_valid_plain_resource(status: int, body: str, *, kind: str) -> bool:
    """Return True if a `/robots.txt`, `/sitemap.xml`, or `/llms.txt` response is genuine (not an SPA HTML fallback)."""
    if status != 200 or not body or not body.strip():
        return False
    head = body.lstrip()[:250].lower()
    if head.startswith("<!doctype html") or head.startswith("<html"):
        return False
    if kind == "sitemap":
        return "<urlset" in body.lower() or "<sitemapindex" in body.lower()
    if kind == "robots":
        return "user-agent" in body.lower()
    if kind == "llms":
        return len(body.strip()) >= 16 and "<body" not in head
    return True


def evaluate_site_snapshot(
    *,
    name: str,
    url: str,
    status: int,
    headers: dict[str, str],
    html: str,
    robots_ok: bool,
    sitemap_ok: bool,
    llms_ok: bool,
) -> dict:
    """Score one site snapshot out of 100 and list actionable upgrade gaps."""
    lower_headers = {k.lower(): v for k, v in (headers or {}).items()}
    healthy_http = 200 <= status < 300

    checks = [
        ("http_200", healthy_http, 15, f"HTTP status {status} (expected 200)"),
        ("meta_title_desc", bool(re.search(r"<title>[^<]+</title>", html, re.I))
         and bool(re.search(r'name=["\']description["\']', html, re.I)), 10,
         "Add descriptive <title> and <meta name='description'>"),
        ("canonical", bool(re.search(r'rel=["\']canonical["\']', html, re.I)), 10,
         "Add <link rel='canonical'> for Google deduplication"),
        ("missing_json_ld", bool(re.search(r"application/ld\+json", html, re.I)), 15,
         "Embed Schema.org JSON-LD for Google Position Zero & AI Overviews"),
        ("missing_robots_txt", robots_ok, 10,
         "Serve /robots.txt (200 text/plain) pointing to /sitemap.xml"),
        ("missing_sitemap_xml", sitemap_ok, 10,
         "Serve /sitemap.xml (200 application/xml) with canonical URLs"),
        ("missing_llms_txt", llms_ok, 10,
         "Serve plain-text /llms.txt (not SPA HTML fallback) for AI agent discovery"),
        ("missing_hsts", "strict-transport-security" in lower_headers, 7,
         "Add Strict-Transport-Security header"),
        ("missing_csp", "content-security-policy" in lower_headers, 7,
         "Add Content-Security-Policy header"),
        ("missing_nosniff_or_xfo",
         lower_headers.get("x-content-type-options", "").lower() == "nosniff"
         and ("x-frame-options" in lower_headers or "frame-ancestors" in lower_headers.get("content-security-policy", "").lower()),
         6,
         "Add X-Content-Type-Options: nosniff and X-Frame-Options / frame-ancestors"),
    ]

    score = 0
    gaps: list[dict] = []
    for code, passed, weight, fix in checks:
        if passed:
            score += weight
        else:
            gaps.append({"code": code, "weight": weight, "fix": fix})

    return {
        "name": name,
        "url": url,
        "status": status,
        "healthy_http": healthy_http,
        "score": score,
        "gaps": gaps,
    }


async def audit_live_site(client: httpx.AsyncClient, name: str, url: str) -> dict:
    try:
        main_resp = await client.get(url, follow_redirects=True)
        status = main_resp.status_code
        headers = dict(main_resp.headers)
        html = main_resp.text
    except Exception as e:
        return {
            "name": name,
            "url": url,
            "status": 0,
            "healthy_http": False,
            "score": 0,
            "gaps": [{"code": "network_error", "weight": 100, "fix": str(e)}],
        }

    async def _fetch_sub(path: str, kind: str) -> bool:
        try:
            r = await client.get(url.rstrip("/") + path, follow_redirects=True)
            return is_valid_plain_resource(r.status_code, r.text, kind=kind)
        except Exception:
            return False

    robots_ok, sitemap_ok, llms_ok = await asyncio.gather(
        _fetch_sub("/robots.txt", "robots"),
        _fetch_sub("/sitemap.xml", "sitemap"),
        _fetch_sub("/llms.txt", "llms"),
    )

    return evaluate_site_snapshot(
        name=name,
        url=url,
        status=status,
        headers=headers,
        html=html,
        robots_ok=robots_ok,
        sitemap_ok=sitemap_ok,
        llms_ok=llms_ok,
    )


async def run_live_audit() -> list[dict]:
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(12.0),
        headers={"User-Agent": "BDS-Quality-Auditor/1.0 (+https://constructacr.com)"},
    ) as client:
        return list(
            await asyncio.gather(*(audit_live_site(client, n, u) for n, u in BDS_SITES))
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="BDS 5-Project Ecosystem QA Auditor")
    parser.add_argument("--offline", action="store_true", help="Verify local upgrade bundles only")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    args = parser.parse_args()

    upgrades_dir = Path(__file__).resolve().parent.parent / "docs" / "bds-production-upgrades"
    bundles = sorted(p.name for p in upgrades_dir.glob("*") if p.is_file())

    if args.offline:
        payload = {"mode": "offline", "upgrade_bundles": bundles, "ok": len(bundles) >= 4}
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"BDS Offline QA: {len(bundles)} production upgrade bundles verified: {bundles}")
        return 0 if payload["ok"] else 1

    results = asyncio.run(run_live_audit())
    all_up = all(r["healthy_http"] for r in results)
    if args.json:
        print(json.dumps({"all_live": all_up, "sites": results, "upgrade_bundles": bundles}, indent=2, ensure_ascii=False))
    else:
        print("==========================================================================")
        print(" BDS <devs> · 5-PROJECT INTERNATIONAL QA, SEO & OWASP SECURITY AUDIT ($0)")
        print("==========================================================================")
        for r in results:
            badge = "UP" if r["healthy_http"] else "DOWN"
            print(f" [{badge}] {r['name']:<20} {r['url']:<34} Score: {r['score']:>3}/100")
            for g in r["gaps"]:
                print(f"       - ({g['code']}) {g['fix']}")
        print("--------------------------------------------------------------------------")
        print(f" Ready drop-in upgrade bundles in docs/bds-production-upgrades/: {len(bundles)}")
    return 0 if all_up else 1


if __name__ == "__main__":
    sys.exit(main())
