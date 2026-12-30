"""TDD tests for $0 Payment Webhook -> Deterministic PDF 1.4 Receipt & Idempotent Ledger (`sellbird/receipts.py`).

Covers:
1. HMAC-SHA256 webhook signature verification (`verify_webhook_signature`) supporting
   raw hex, `sha256=<hex>`, and Stripe-style `t=<ts>,v1=<hex>` headers using constant-time
   `hmac.compare_digest` across SINPE Móvil, Stripe, PayPal, and direct hotel/CAD payments.
2. Deterministic `%PDF-1.4` byte generation (`generate_receipt_pdf`) using Python stdlib
   only ($0/month, zero external binaries), valid xref offsets, `%%EOF`, BDS `<devs>` /
   Costa Rica metadata, CRC/USD formatting, and Zero-PII customer masking option.
3. Idempotent CSV/TSV Google-Sheets-ready ledger (`append_ledger_row`) deduplicating
   by `transaction_id` so webhook retries never double-log or double-charge, plus
   optional `$0` `ntfy` Zero-PII push notification delivery.
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import json

import httpx
import pytest

from sellbird.config import NtfyConfig

EXAMPLE_TEST_HMAC_KEY = "example-only-not-a-secret-key"  # ggignore


def test_verify_webhook_signature_supports_hex_sha256_prefix_and_stripe_v1():
    from sellbird.receipts import verify_webhook_signature

    secret = EXAMPLE_TEST_HMAC_KEY
    payload = json.dumps(
        {
            "transaction_id": "SINPE-20261230-9981",
            "channel": "sinpe_movil",
            "merchant": "Hotel Nacaome",
            "amount": 65000,
            "currency": "CRC",
        }
    ).encode("utf-8")

    raw_sig = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()

    assert verify_webhook_signature(payload, raw_sig, secret) is True
    assert verify_webhook_signature(payload, f"sha256={raw_sig}", secret) is True

    # Stripe-style timestamped header: signed payload is "<timestamp>.<raw_payload>"
    ts = "1798650000"
    stripe_signed = f"{ts}.".encode("utf-8") + payload
    stripe_v1 = hmac.new(secret.encode("utf-8"), stripe_signed, hashlib.sha256).hexdigest()
    assert verify_webhook_signature(payload, f"t={ts},v1={stripe_v1}", secret) is True

    # Reject tampered payload, wrong secret, or empty inputs
    assert verify_webhook_signature(payload + b" ", f"sha256={raw_sig}", secret) is False
    assert verify_webhook_signature(payload, f"sha256={raw_sig}", "wrong-secret") is False
    assert verify_webhook_signature(payload, "", secret) is False
    assert verify_webhook_signature(payload, raw_sig, "") is False


def test_generate_receipt_pdf_is_deterministic_valid_pdf_14_with_bds_metadata():
    from sellbird.receipts import generate_receipt_pdf

    receipt_data = {
        "transaction_id": "SINPE-CR-2026-0042",
        "merchant": "CONSTRUCTA CR · BDS <devs>",
        "project_url": "https://constructacr.com",
        "payment_method": "SINPE Movil",
        "customer_name": "Ingenieria Volcan Arenal S.A.",
        "customer_email": "pagos@arenalingenieria.cr",
        "customer_phone": "+506 8888-1234",
        "description": "Plan Profesional Presupuestos CFIA/APC (Anual)",
        "amount": "49500.00",
        "currency": "CRC",
        "timestamp": "2026-12-30T17:15:00Z",
    }

    pdf_a = generate_receipt_pdf(receipt_data)
    pdf_b = generate_receipt_pdf(receipt_data)

    # Strictly deterministic byte-for-byte output
    assert isinstance(pdf_a, bytes)
    assert pdf_a == pdf_b
    assert pdf_a.startswith(b"%PDF-1.4\n")
    assert pdf_a.endswith(b"%%EOF\n")
    assert b"xref\n" in pdf_a
    assert b"startxref\n" in pdf_a

    # Verify BDS <devs> / Costa Rica invoice fields and masked PII by default
    text_latin = pdf_a.decode("latin-1")
    assert "SINPE-CR-2026-0042" in text_latin
    assert "CONSTRUCTA CR" in text_latin
    assert "CRC 49,500.00" in text_latin
    assert "2026-12-30T17:15:00Z" in text_latin
    # Default redact_pii=True masks raw email local-part and phone digits (Ley 8968)
    assert "pagos@arenalingenieria.cr" not in text_latin
    assert "p***@arenalingenieria.cr" in text_latin
    assert "8888-1234" not in text_latin


def test_append_ledger_row_is_idempotent_on_webhook_retries_and_supports_tsv(tmp_path):
    from sellbird.receipts import append_ledger_row

    csv_ledger = tmp_path / "bds_ledger.csv"
    payment = {
        "transaction_id": "STRIPE-PI-88412",
        "timestamp": "2026-12-30T17:20:00Z",
        "merchant": "Hotel Nacaome",
        "payment_method": "stripe",
        "customer_name": "Reserva Directa Guanacaste",
        "customer_email": "guest@example.org",
        "amount": 185.50,
        "currency": "USD",
        "description": "2 noches Habitación Superior Zona Azul Nicoya",
    }

    first_added = append_ledger_row(csv_ledger, payment)
    retry_added = append_ledger_row(csv_ledger, payment)  # Duplicate webhook delivery!
    second_added = append_ledger_row(
        csv_ledger,
        {
            **payment,
            "transaction_id": "PAYPAL-99103",
            "payment_method": "paypal",
            "amount": 95.00,
        },
    )

    assert first_added is True
    assert retry_added is False
    assert second_added is True

    with csv_ledger.open("r", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 2
    assert [r["transaction_id"] for r in rows] == ["STRIPE-PI-88412", "PAYPAL-99103"]
    assert rows[0]["currency"] == "USD"
    assert rows[0]["amount"] == "185.50"
    # Email is masked in ledger by default for Ley 8968 Zero-PII safety
    assert rows[0]["customer_email"] == "g***@example.org"

    # TSV mode for direct Google Sheets paste / import
    tsv_ledger = tmp_path / "bds_ledger.tsv"
    assert append_ledger_row(tsv_ledger, payment, delimiter="\t") is True
    assert append_ledger_row(tsv_ledger, payment, delimiter="\t") is False
    tsv_lines = tsv_ledger.read_text(encoding="utf-8").splitlines()
    assert len(tsv_lines) == 2
    assert "\t" in tsv_lines[0]


@pytest.mark.asyncio
async def test_process_payment_webhook_end_to_end_with_ntfy_zero_pii_hook(tmp_path):
    from sellbird.receipts import process_payment_webhook

    secret = EXAMPLE_TEST_HMAC_KEY
    payload_dict = {
        "transaction_id": "SINPE-QUINTICA-777",
        "timestamp": "2026-12-30T17:25:00Z",
        "merchant": "quinTICA San Carlos",
        "payment_method": "sinpe_movil",
        "customer_name": "Familia Mora",
        "customer_email": "cmora@costarica.cr",
        "customer_phone": "+506 8765-4321",
        "amount": 125000,
        "currency": "CRC",
        "description": "Reserva directa 2 noches cabaña privada La Fortuna",
    }
    raw = json.dumps(payload_dict).encode("utf-8")
    sig = "sha256=" + hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()

    ntfy_captured = []

    def ntfy_handler(request: httpx.Request) -> httpx.Response:
        ntfy_captured.append(request.content.decode("utf-8"))
        return httpx.Response(200, json={"id": "ntfy_receipt_1"})

    ntfy_cfg = NtfyConfig(enabled=True, topic="bds-payments-cr", priority="high")
    ledger_path = tmp_path / "payments.csv"
    pdf_dir = tmp_path / "receipts"

    result = await process_payment_webhook(
        raw,
        signature_header=sig,
        secret=secret,
        ledger_path=ledger_path,
        receipt_dir=pdf_dir,
        ntfy_config=ntfy_cfg,
        ntfy_transport=httpx.MockTransport(ntfy_handler),
    )
    assert result["verified"] is True
    assert result["duplicate"] is False
    assert result["pdf_bytes"].startswith(b"%PDF-1.4\n")
    assert (pdf_dir / "SINPE-QUINTICA-777.pdf").is_file()
    assert len(ntfy_captured) == 1
    assert "cmora@costarica.cr" not in ntfy_captured[0]
    assert "8765-4321" not in ntfy_captured[0]
    assert "quinTICA San Carlos" in ntfy_captured[0]

    # Second replay of exact same webhook does NOT re-append ledger or spam ntfy
    replay = await process_payment_webhook(
        raw,
        signature_header=sig,
        secret=secret,
        ledger_path=ledger_path,
        receipt_dir=pdf_dir,
        ntfy_config=ntfy_cfg,
        ntfy_transport=httpx.MockTransport(ntfy_handler),
    )
    assert replay["verified"] is True
    assert replay["duplicate"] is True
    assert len(ntfy_captured) == 1


def test_zero_secret_like_prefixes_in_tracked_sellbird_and_tests():
    """Ensure zero Stripe/Google secret-scanner trigger prefixes exist anywhere in tracked sellbird/ or tests/ files."""
    import subprocess
    from sellbird.paths import PROJECT_ROOT

    # Build forbidden token strings dynamically so this test file itself contains zero literal prefixes
    forbidden_prefixes = (
        "wh" + "sec_",
        "sk_" + "live_",
        "AIza" + "Sy",
    )

    proc = subprocess.run(
        ["git", "ls-files", "--", "sellbird", "tests"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    tracked_files = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    assert tracked_files, "Expected git ls-files to return tracked files under sellbird/ and tests/"

    offenders: list[str] = []
    for rel_path in tracked_files:
        full_path = PROJECT_ROOT / rel_path
        if not full_path.is_file():
            continue
        content = full_path.read_text(encoding="utf-8", errors="ignore")
        for prefix in forbidden_prefixes:
            if prefix in content:
                offenders.append(f"{rel_path} contains forbidden secret-scanner prefix {prefix!r}")

    assert offenders == [], f"GitGuardian false-positive hygiene failure: {offenders}"

