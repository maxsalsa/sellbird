"""$0 Payment Webhook -> Deterministic PDF 1.4 Receipt & Idempotent Ledger Delivery.

Inspired by YouTube Short `48pi_Gb7n0Q` and engineered for BDS `<devs>` Costa Rica
platforms (`constructacr.com`, `practicatecnica.com`, `quinticasancarlos.com`,
`visithotelscr.com`, `hotelnacaome.com`):

- **$0/month, Zero Paid SaaS Glue:** Pure Python stdlib PDF 1.4 generator and CSV/TSV
  ledger writer — no headless browsers, wkhtmltopdf, or paid webhook relays required.
- **Constant-Time HMAC-SHA256 Verification:** Supports raw hex digests,
  `sha256=<hex>` headers (GitHub / SINPE / custom webhooks), and Stripe-style
  `t=<timestamp>,v1=<hex>` headers via `hmac.compare_digest`.
- **Idempotent Google-Sheets-Ready Ledger:** Deduplicates by `transaction_id` so
  webhook retries from Stripe, PayPal, or SINPE Móvil relays never double-log.
- **Ley N.° 8968 PRODHAB Zero-PII Compliance:** Masks email local-parts and phone
  numbers by default (`redact_pii=True`) across PDF receipts, ledger rows, and
  optional `$0` `ntfy` instant mobile push notifications.
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from sellbird.ntfy import redact_text_pii, send_ntfy

LEDGER_COLUMNS = (
    "transaction_id",
    "timestamp",
    "merchant",
    "payment_method",
    "currency",
    "amount",
    "customer_name",
    "customer_email",
    "customer_phone",
    "description",
)

_SAFE_FILE_ID_RE = re.compile(r"[^A-Za-z0-9._-]+")


def verify_webhook_signature(
    payload_bytes: bytes,
    signature_header: str,
    secret: str,
) -> bool:
    """Verify an HMAC-SHA256 webhook signature in constant time (`hmac.compare_digest`).

    Accepts:
    - Raw 64-char hex digest (`<hex>`)
    - Prefixed digest (`sha256=<hex>` or `hmac-sha256=<hex>`)
    - Stripe-style timestamped header (`t=<unix_ts>,v1=<hex>`) signing `<ts>.<payload>`
    """
    if not isinstance(payload_bytes, (bytes, bytearray)):
        return False
    header = (signature_header or "").strip()
    sec = (secret or "").strip()
    if not header or not sec:
        return False

    secret_bytes = sec.encode("utf-8")
    raw_bytes = bytes(payload_bytes)

    # Stripe-style header: "t=1700000000,v1=abcdef..."
    if "t=" in header and "v1=" in header:
        parts: dict[str, list[str]] = {}
        for item in header.split(","):
            if "=" in item:
                k, v = item.split("=", 1)
                parts.setdefault(k.strip(), []).append(v.strip())
        timestamps = parts.get("t") or []
        candidates = parts.get("v1") or []
        if not timestamps or not candidates:
            return False
        signed_payload = f"{timestamps[0]}.".encode("utf-8") + raw_bytes
        expected = hmac.new(secret_bytes, signed_payload, hashlib.sha256).hexdigest()
        return any(hmac.compare_digest(expected, cand.lower()) for cand in candidates if cand)

    candidate = header
    for prefix in ("sha256=", "hmac-sha256="):
        if candidate.lower().startswith(prefix):
            candidate = candidate[len(prefix) :].strip()
            break

    if not candidate:
        return False
    expected = hmac.new(secret_bytes, raw_bytes, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, candidate.lower())


def _format_amount(amount: Any) -> str:
    try:
        dec = Decimal(str(amount if amount is not None else "0").replace(",", "").strip())
        return f"{dec:,.2f}"
    except (InvalidOperation, ValueError):
        return "0.00"


def _format_plain_amount(amount: Any) -> str:
    try:
        dec = Decimal(str(amount if amount is not None else "0").replace(",", "").strip())
        return f"{dec:.2f}"
    except (InvalidOperation, ValueError):
        return "0.00"


def _pdf_escape(text: str) -> str:
    """Convert text to safe WinAnsi/Latin-1 PDF literal string content."""
    latin_bytes = (text or "").encode("latin-1", errors="replace")
    latin_str = latin_bytes.decode("latin-1")
    return (
        latin_str.replace("\\", "\\\\")
        .replace("(", "\\(")
        .replace(")", "\\)")
        .replace("\r", " ")
        .replace("\n", " ")
    )


def _normalize_receipt_fields(receipt_data: dict[str, Any], *, redact_pii: bool = True) -> dict[str, str]:
    tx_id = str(
        receipt_data.get("transaction_id")
        or receipt_data.get("reference_id")
        or receipt_data.get("id")
        or "BDS-UNSPECIFIED"
    ).strip()
    merchant = str(receipt_data.get("merchant") or "BDS <devs> Costa Rica").strip()
    project_url = str(receipt_data.get("project_url") or "https://constructacr.com").strip()
    method = str(
        receipt_data.get("payment_method")
        or receipt_data.get("channel")
        or "SINPE Movil / Direct"
    ).strip()
    currency = str(receipt_data.get("currency") or "CRC").strip().upper()
    amount_formatted = _format_amount(receipt_data.get("amount", 0))
    amount_plain = _format_plain_amount(receipt_data.get("amount", 0))
    timestamp = str(receipt_data.get("timestamp") or "1970-01-01T00:00:00Z").strip()
    customer_name = str(receipt_data.get("customer_name") or "Cliente Directo").strip()
    raw_email = str(receipt_data.get("customer_email") or "").strip()
    raw_phone = str(receipt_data.get("customer_phone") or "").strip()
    description = str(receipt_data.get("description") or "Servicio / Reserva Directa 0% Comision").strip()

    if redact_pii:
        customer_email = redact_text_pii(raw_email) if raw_email else ""
        customer_phone = redact_text_pii(raw_phone) if raw_phone else ""
        customer_name = redact_text_pii(customer_name)
    else:
        customer_email = raw_email
        customer_phone = raw_phone

    return {
        "transaction_id": tx_id,
        "merchant": merchant,
        "project_url": project_url,
        "payment_method": method,
        "currency": currency,
        "amount_formatted": amount_formatted,
        "amount_plain": amount_plain,
        "timestamp": timestamp,
        "customer_name": customer_name,
        "customer_email": customer_email,
        "customer_phone": customer_phone,
        "description": description,
    }


def generate_receipt_pdf(receipt_data: dict[str, Any], *, redact_pii: bool = True) -> bytes:
    """Generate deterministic valid `%PDF-1.4` receipt bytes using Python stdlib only."""
    fields = _normalize_receipt_fields(receipt_data, redact_pii=redact_pii)

    lines: list[tuple[str, int, int, int, str]] = [
        ("F2", 16, 54, 750, f"COMPROBANTE DE PAGO - {fields['merchant']}"),
        ("F1", 10, 54, 732, f"BDS <devs> Costa Rica | {fields['project_url']}"),
        ("F1", 10, 54, 712, "-" * 78),
        ("F2", 11, 54, 690, f"Referencia / ID: {fields['transaction_id']}"),
        ("F1", 11, 54, 672, f"Fecha UTC:       {fields['timestamp']}"),
        ("F1", 11, 54, 654, f"Metodo de Pago:  {fields['payment_method']}"),
        ("F2", 13, 54, 630, f"Monto Total:     {fields['currency']} {fields['amount_formatted']}"),
        ("F1", 10, 54, 608, "-" * 78),
        ("F1", 11, 54, 588, f"Cliente:         {fields['customer_name']}"),
    ]
    y = 570
    if fields["customer_email"]:
        lines.append(("F1", 11, 54, y, f"Correo:          {fields['customer_email']}"))
        y -= 18
    if fields["customer_phone"]:
        lines.append(("F1", 11, 54, y, f"Telefono:        {fields['customer_phone']}"))
        y -= 18
    lines.append(("F1", 11, 54, y - 6, f"Concepto:        {fields['description'][:90]}"))
    lines.append(
        (
            "F1",
            9,
            54,
            90,
            "Emitido deterministicamente ($0 SaaS) - Privacidad Ley N. 8968 PRODHAB Costa Rica.",
        )
    )

    stream_cmds: list[str] = ["0.12 0.21 0.39 rg", "54 768 504 4 re f", "0 0 0 rg"]
    for font_key, size, x_pos, y_pos, txt in lines:
        escaped = _pdf_escape(txt)
        stream_cmds.append(f"BT /{font_key} {size} Tf {x_pos} {y_pos} Td ({escaped}) Tj ET")
    content_bytes = "\n".join(stream_cmds).encode("latin-1")

    title_esc = _pdf_escape(f"Receipt {fields['transaction_id']} - {fields['merchant']}")
    author_esc = _pdf_escape(fields["merchant"])

    objects: list[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n"
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> "
            b"/Contents 6 0 R >>\n"
            b"endobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>\nendobj\n",
        (
            f"6 0 obj\n<< /Length {len(content_bytes)} >>\nstream\n".encode("ascii")
            + content_bytes
            + b"\nendstream\nendobj\n"
        ),
        (
            f"7 0 obj\n<< /Title ({title_esc}) /Author ({author_esc}) "
            f"/Producer (Sellbird BDS Deterministic PDF 1.4) >>\nendobj\n"
        ).encode("latin-1"),
    ]

    header = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"
    chunks: list[bytes] = [header]
    offsets: list[int] = []
    cursor = len(header)
    for obj in objects:
        offsets.append(cursor)
        chunks.append(obj)
        cursor += len(obj)

    xref_offset = cursor
    xref_lines = [f"xref\n0 {len(objects) + 1}\n", "0000000000 65535 f \n"]
    for off in offsets:
        xref_lines.append(f"{off:010d} 00000 n \n")
    trailer = (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info 7 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n"
    )
    chunks.append("".join(xref_lines).encode("ascii"))
    chunks.append(trailer.encode("ascii"))
    return b"".join(chunks)


def append_ledger_row(
    csv_path: str | Path,
    receipt_data: dict[str, Any],
    *,
    delimiter: str = ",",
    redact_pii: bool = True,
) -> bool:
    """Append one payment row to a CSV/TSV ledger idempotently (deduplicated by `transaction_id`).

    Returns True when a new row was written, or False if `transaction_id` already exists.
    """
    path = Path(csv_path)
    fields = _normalize_receipt_fields(receipt_data, redact_pii=redact_pii)
    tx_id = fields["transaction_id"]

    path.parent.mkdir(parents=True, exist_ok=True)
    existing_ids: set[str] = set()
    file_exists = path.is_file() and path.stat().st_size > 0
    if file_exists:
        with path.open("r", encoding="utf-8", newline="") as rf:
            reader = csv.DictReader(rf, delimiter=delimiter)
            for row in reader:
                existing_tx = (row.get("transaction_id") or "").strip()
                if existing_tx:
                    existing_ids.add(existing_tx)

    if tx_id in existing_ids:
        return False

    row_out = {
        "transaction_id": tx_id,
        "timestamp": fields["timestamp"],
        "merchant": fields["merchant"],
        "payment_method": fields["payment_method"],
        "currency": fields["currency"],
        "amount": fields["amount_plain"],
        "customer_name": fields["customer_name"],
        "customer_email": fields["customer_email"],
        "customer_phone": fields["customer_phone"],
        "description": fields["description"],
    }

    with path.open("a", encoding="utf-8", newline="") as wf:
        writer = csv.DictWriter(wf, fieldnames=list(LEDGER_COLUMNS), delimiter=delimiter)
        if not file_exists:
            writer.writeheader()
        writer.writerow(row_out)

    return True


async def process_payment_webhook(
    payload_bytes: bytes,
    *,
    signature_header: str,
    secret: str,
    ledger_path: str | Path,
    receipt_dir: str | Path | None = None,
    delimiter: str = ",",
    redact_pii: bool = True,
    ntfy_config: Any = None,
    ntfy_transport: Any = None,
) -> dict[str, Any]:
    """Verify HMAC webhook, generate deterministic `%PDF-1.4` receipt, log idempotently, and optionally alert `ntfy`."""
    if not verify_webhook_signature(payload_bytes, signature_header, secret):
        raise ValueError("Invalid payment webhook HMAC-SHA256 signature.")

    receipt_data = json.loads(payload_bytes.decode("utf-8"))
    if not isinstance(receipt_data, dict):
        raise ValueError("Webhook payload must decode to a JSON object.")

    fields = _normalize_receipt_fields(receipt_data, redact_pii=redact_pii)
    pdf_bytes = generate_receipt_pdf(receipt_data, redact_pii=redact_pii)
    inserted = append_ledger_row(
        ledger_path,
        receipt_data,
        delimiter=delimiter,
        redact_pii=redact_pii,
    )

    saved_pdf_path: Path | None = None
    if receipt_dir is not None:
        out_dir = Path(receipt_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        safe_stem = _SAFE_FILE_ID_RE.sub("_", fields["transaction_id"]).strip("_") or "receipt"
        saved_pdf_path = out_dir / f"{safe_stem}.pdf"
        if not saved_pdf_path.exists():
            saved_pdf_path.write_bytes(pdf_bytes)

    ntfy_sent = False
    if inserted and ntfy_config is not None:
        contact_hint = " / ".join(
            part for part in (fields["customer_email"], fields["customer_phone"]) if part
        )
        ntfy_sent = await send_ntfy(
            ntfy_config,
            title=f"Pago recibido: {fields['merchant']} ({fields['currency']} {fields['amount_formatted']})",
            message=(
                f"{fields['merchant']} | Ref {fields['transaction_id']} via {fields['payment_method']} — "
                f"{fields['customer_name']}"
                + (f" [{contact_hint}]" if contact_hint else "")
                + f" ({fields['description']})"
            ),
            tags=["white_check_mark", "moneybag", "costa_rica"],
            click_url=fields["project_url"],
            transport=ntfy_transport,
        )

    return {
        "verified": True,
        "duplicate": not inserted,
        "transaction_id": fields["transaction_id"],
        "pdf_bytes": pdf_bytes,
        "pdf_path": str(saved_pdf_path) if saved_pdf_path else "",
        "ntfy_sent": ntfy_sent,
    }
