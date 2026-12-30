"""BDS <devs> 5-Project International QA, Position-Zero SEO, `is-agentic` Readiness & OWASP Auditor.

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
- `is-agentic` Readiness (`markdown_negotiation` checking `Accept: text/markdown` +
  `Vary: Accept`, `agent_404` checking Markdown/non-200 404 vs SPA soft-404, and
  `raw_text_ratio` >= 5% HTML visible text-to-markup ratio)
- OWASP Perimeter Security Headers (`Strict-Transport-Security`,
  `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options`)
"""

from __future__ import annotations

import argparse
import asyncio
import html as html_lib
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

_STRIP_NON_VISIBLE_RE = re.compile(
    r"<(script|style|noscript|svg|template)\b[^>]*>.*?</\1>",
    re.I | re.S,
)
_STRIP_COMMENTS_RE = re.compile(r"<!--.*?-->", re.S)
_STRIP_TAGS_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")


def list_upgrade_bundles(upgrades_dir: Path | None = None) -> list[str]:
    """Return sorted drop-in production upgrade bundle filenames, excluding README.md."""
    target_dir = upgrades_dir or (
        Path(__file__).resolve().parent.parent / "docs" / "bds-production-upgrades"
    )
    return sorted(
        p.name
        for p in target_dir.glob("*")
        if p.is_file() and p.name.lower() != "readme.md"
    )


def compute_raw_text_ratio(html: str) -> float:
    """Return visible text bytes / total HTML bytes (0.0 .. 1.0) for `is-agentic` readiness."""
    if not html:
        return 0.0
    total_len = len(html.encode("utf-8"))
    if total_len == 0:
        return 0.0
    cleaned = _STRIP_COMMENTS_RE.sub(" ", html)
    cleaned = _STRIP_NON_VISIBLE_RE.sub(" ", cleaned)
    cleaned = _STRIP_TAGS_RE.sub(" ", cleaned)
    cleaned = html_lib.unescape(cleaned)
    visible = _WHITESPACE_RE.sub(" ", cleaned).strip()
    if not visible:
        return 0.0
    return round(len(visible.encode("utf-8")) / total_len, 4)


def is_valid_markdown_negotiation(status: int, headers: dict[str, str], body: str) -> bool:
    """Return True when `Accept: text/markdown` yields real Markdown with `Vary: Accept`."""
    if status != 200 or not body or not body.strip():
        return False
    lower_headers = {k.lower(): v for k, v in (headers or {}).items()}
    ctype = lower_headers.get("content-type", "").lower()
    vary = lower_headers.get("vary", "").lower()
    head = body.lstrip()[:250].lower()
    if head.startswith("<!doctype html") or head.startswith("<html"):
        return False
    has_markdown_ctype = "text/markdown" in ctype or "text/x-markdown" in ctype
    has_vary_accept = "accept" in vary or vary.strip() == "*"
    return has_markdown_ctype and has_vary_accept


def is_valid_agent_404(status: int, headers: dict[str, str], body: str) -> bool:
    """Return True when an unknown route returns a real 404 (not an HTTP 200 SPA soft-404)."""
    if status == 404:
        return True
    if 400 <= status < 500:
        lower_headers = {k.lower(): v for k, v in (headers or {}).items()}
        ctype = lower_headers.get("content-type", "").lower()
        head = (body or "").lstrip()[:250].lower()
        if "text/markdown" in ctype or "application/problem+json" in ctype or "application/json" in ctype:
            return True
        return not (head.startswith("<!doctype html") or head.startswith("<html"))
    return False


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
    markdown_negotiation_ok: bool | None = None,
    agent_404_ok: bool | None = None,
) -> dict:
    """Score one site snapshot out of 100 and list actionable SEO, OWASP & `is-agentic` upgrade gaps."""
    lower_headers = {k.lower(): v for k, v in (headers or {}).items()}
    healthy_http = 200 <= status < 300
    text_ratio = compute_raw_text_ratio(html)
    raw_text_ok = text_ratio >= 0.05

    # Core 100-point rubric:
    # When explicit `is-agentic` probe results (`markdown_negotiation_ok` / `agent_404_ok`)
    # are supplied, allocate dedicated weights across all 13 checks summing to 100.
    # When omitted (legacy 10-check snapshot callers), preserve backwards-compatible 100-pt total
    # while still exposing `is_agentic` metrics and flagging `raw_text_ratio` if < 5% when probed.
    agentic_probed = markdown_negotiation_ok is not None or agent_404_ok is not None

    if agentic_probed:
        md_ok = bool(markdown_negotiation_ok)
        a404_ok = bool(agent_404_ok)
        checks = [
            ("http_200", healthy_http, 12, f"HTTP status {status} (expected 200)"),
            (
                "meta_title_desc",
                bool(re.search(r"<title>[^<]+</title>", html, re.I))
                and bool(re.search(r'name=["\']description["\']', html, re.I)),
                8,
                "Add descriptive <title> and <meta name='description'>",
            ),
            (
                "canonical",
                bool(re.search(r'rel=["\']canonical["\']', html, re.I)),
                8,
                "Add <link rel='canonical'> for Google deduplication",
            ),
            (
                "missing_json_ld",
                bool(re.search(r"application/ld\+json", html, re.I)),
                12,
                "Embed Schema.org JSON-LD for Google Position Zero & AI Overviews",
            ),
            (
                "missing_robots_txt",
                robots_ok,
                8,
                "Serve /robots.txt (200 text/plain) pointing to /sitemap.xml",
            ),
            (
                "missing_sitemap_xml",
                sitemap_ok,
                8,
                "Serve /sitemap.xml (200 application/xml) with canonical URLs",
            ),
            (
                "missing_llms_txt",
                llms_ok,
                9,
                "Serve plain-text /llms.txt (not SPA HTML fallback) for AI agent discovery",
            ),
            (
                "markdown_negotiation",
                md_ok,
                6,
                "Support Accept: text/markdown content negotiation with Vary: Accept header",
            ),
            (
                "agent_404",
                a404_ok,
                5,
                "Return HTTP 404 (preferably text/markdown) on unknown routes instead of HTTP 200 SPA soft-404",
            ),
            (
                "raw_text_ratio",
                raw_text_ok,
                4,
                f"Increase SSR/static visible HTML text-to-markup ratio >= 5% (got {text_ratio * 100:.1f}%)",
            ),
            (
                "missing_hsts",
                "strict-transport-security" in lower_headers,
                7,
                "Add Strict-Transport-Security header",
            ),
            (
                "missing_csp",
                "content-security-policy" in lower_headers,
                7,
                "Add Content-Security-Policy header",
            ),
            (
                "missing_nosniff_or_xfo",
                lower_headers.get("x-content-type-options", "").lower() == "nosniff"
                and (
                    "x-frame-options" in lower_headers
                    or "frame-ancestors"
                    in lower_headers.get("content-security-policy", "").lower()
                ),
                6,
                "Add X-Content-Type-Options: nosniff and X-Frame-Options / frame-ancestors",
            ),
        ]
    else:
        md_ok = "accept" in lower_headers.get("vary", "").lower()
        a404_ok = True
        checks = [
            ("http_200", healthy_http, 15, f"HTTP status {status} (expected 200)"),
            (
                "meta_title_desc",
                bool(re.search(r"<title>[^<]+</title>", html, re.I))
                and bool(re.search(r'name=["\']description["\']', html, re.I)),
                10,
                "Add descriptive <title> and <meta name='description'>",
            ),
            (
                "canonical",
                bool(re.search(r'rel=["\']canonical["\']', html, re.I)),
                10,
                "Add <link rel='canonical'> for Google deduplication",
            ),
            (
                "missing_json_ld",
                bool(re.search(r"application/ld\+json", html, re.I)),
                15,
                "Embed Schema.org JSON-LD for Google Position Zero & AI Overviews",
            ),
            (
                "missing_robots_txt",
                robots_ok,
                10,
                "Serve /robots.txt (200 text/plain) pointing to /sitemap.xml",
            ),
            (
                "missing_sitemap_xml",
                sitemap_ok,
                10,
                "Serve /sitemap.xml (200 application/xml) with canonical URLs",
            ),
            (
                "missing_llms_txt",
                llms_ok,
                10,
                "Serve plain-text /llms.txt (not SPA HTML fallback) for AI agent discovery",
            ),
            (
                "missing_hsts",
                "strict-transport-security" in lower_headers,
                7,
                "Add Strict-Transport-Security header",
            ),
            (
                "missing_csp",
                "content-security-policy" in lower_headers,
                7,
                "Add Content-Security-Policy header",
            ),
            (
                "missing_nosniff_or_xfo",
                lower_headers.get("x-content-type-options", "").lower() == "nosniff"
                and (
                    "x-frame-options" in lower_headers
                    or "frame-ancestors"
                    in lower_headers.get("content-security-policy", "").lower()
                ),
                6,
                "Add X-Content-Type-Options: nosniff and X-Frame-Options / frame-ancestors",
            ),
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
        "is_agentic": {
            "markdown_negotiation": md_ok,
            "agent_404": a404_ok,
            "raw_text_ratio": text_ratio,
            "raw_text_ratio_ok": raw_text_ok,
        },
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
            "is_agentic": {
                "markdown_negotiation": False,
                "agent_404": False,
                "raw_text_ratio": 0.0,
                "raw_text_ratio_ok": False,
            },
            "gaps": [{"code": "network_error", "weight": 100, "fix": str(e)}],
        }

    async def _fetch_sub(path: str, kind: str) -> bool:
        try:
            r = await client.get(url.rstrip("/") + path, follow_redirects=True)
            return is_valid_plain_resource(r.status_code, r.text, kind=kind)
        except Exception:
            return False

    async def _probe_markdown() -> bool:
        try:
            r = await client.get(
                url,
                headers={"Accept": "text/markdown, text/plain;q=0.9"},
                follow_redirects=True,
            )
            return is_valid_markdown_negotiation(r.status_code, dict(r.headers), r.text)
        except Exception:
            return False

    async def _probe_404() -> bool:
        try:
            r = await client.get(
                url.rstrip("/") + "/__bds_is_agentic_404_probe__",
                headers={"Accept": "text/markdown, text/plain;q=0.9"},
                follow_redirects=True,
            )
            return is_valid_agent_404(r.status_code, dict(r.headers), r.text)
        except Exception:
            return False

    robots_ok, sitemap_ok, llms_ok, md_ok, a404_ok = await asyncio.gather(
        _fetch_sub("/robots.txt", "robots"),
        _fetch_sub("/sitemap.xml", "sitemap"),
        _fetch_sub("/llms.txt", "llms"),
        _probe_markdown(),
        _probe_404(),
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
        markdown_negotiation_ok=md_ok,
        agent_404_ok=a404_ok,
    )


async def run_live_audit() -> list[dict]:
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(12.0),
        headers={"User-Agent": "BDS-Quality-Auditor/2.0 (+https://constructacr.com)"},
    ) as client:
        return list(
            await asyncio.gather(*(audit_live_site(client, n, u) for n, u in BDS_SITES))
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="BDS 5-Project Ecosystem QA Auditor")
    parser.add_argument("--offline", action="store_true", help="Verify local upgrade bundles only")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    args = parser.parse_args()

    bundles = list_upgrade_bundles()

    if args.offline:
        payload = {
            "mode": "offline",
            "upgrade_bundles": bundles,
            "is_agentic_checks": [
                "markdown_negotiation",
                "agent_404",
                "raw_text_ratio",
            ],
            "ok": len(bundles) == 4 and "README.md" not in bundles,
        }
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"BDS Offline QA: {len(bundles)} production upgrade bundles verified: {bundles}")
        return 0 if payload["ok"] else 1

    results = asyncio.run(run_live_audit())
    all_up = all(r["healthy_http"] for r in results)
    if args.json:
        print(
            json.dumps(
                {"all_live": all_up, "sites": results, "upgrade_bundles": bundles},
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        print("==========================================================================")
        print(" BDS <devs> · 5-PROJECT INTERNATIONAL QA, IS-AGENTIC & OWASP AUDIT ($0)")
        print("==========================================================================")
        for r in results:
            badge = "UP" if r["healthy_http"] else "DOWN"
            ratio_pct = r["is_agentic"]["raw_text_ratio"] * 100
            print(
                f" [{badge}] {r['name']:<20} {r['url']:<34} Score: {r['score']:>3}/100 "
                f"(text: {ratio_pct:.1f}%)"
            )
            for g in r["gaps"]:
                print(f"       - ({g['code']}) {g['fix']}")
        print("--------------------------------------------------------------------------")
        print(f" Ready drop-in upgrade bundles in docs/bds-production-upgrades/: {len(bundles)}")
    return 0 if all_up else 1


if __name__ == "__main__":
    sys.exit(main())
