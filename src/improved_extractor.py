"""Evidence-driven improved invoice extractor built on cached RapidOCR outputs.

Model disclosure:
  - Uses the exact same RapidOCR (PP-OCRv4 ONNX, Apache-2.0, <10M params, local CPU)
    detections as the baseline — isolating extraction/layout improvements fairly.
  - Zero paid APIs; strictly enforces the frozen split manifest via ``load_split_ids(split)``.

Key improvements motivated by 200-doc dev error analysis (``notebooks/02_dev_error_analysis.py``):
  1. Whitespace- & OCR-typo-tolerant key matching (handles concatenated OCR text like
     ``INVOICEDATE``, ``INVOICENO.``, ``PAYMENIDUEDATE``, ``TOTALARIOUNTDUE``, ``Amgunt due``).
  2. Expanded dev-evidenced keyword coverage (``INVOICE`` header, ``AMOUNT``, ``BALANCE``,
     ``PAYMENTDUE``, ``TOTAL AMOUNT THIS INVOICE``, ``SALES TAX`` variants).
  3. Integer dollar amount matching (e.g. ``$11,500``) and tighter inline value sub-boxes.
  4. Wider spatial search (full-width right-aligned amount rows; taller header columns).
  5. Layout-aware page-1 fallback for unkeyed ``invoice_date`` (upper 38% of page 1).
  6. Stronger page-1 preference (since INV-CDIP invoices place summary fields on page 1).
"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path
from typing import Any

from rapidocr_onnxruntime import RapidOCR

from src.download_pdfs import build_doc_page_url
from src.normalize import normalize_field_value
from src.ocr_baseline import (
    CHOSEN_FIELDS,
    DATE_VALUE_RE,
    DEFAULT_MANIFEST_PATH,
    DEFAULT_OCR_CACHE_DIR,
    DEFAULT_RENDERED_DIR,
    INV_NUM_STOPWORDS,
    run_ocr_on_page,
)
from src.split import load_split_ids

MODEL_VERSION = "rapidocr_ppocrv4_improved_v1"

# Expanded amount regex (adds integer $ amounts like "$11,500" and trailing "$3,000.")
AMOUNT_VALUE_RE = re.compile(
    r"(?:\$\s*)?\d{1,3}(?:,\s?\d{3})*\.\d{2}(?:[Tt])?"
    r"|\$\s*\d+\.\d{1,2}"
    r"|\$\s*\d{1,3}(?:,\s?\d{3})+\.?"
    r"|\$\s*\d+\.?"
    r"|\b\d+\.\d{1,2}\b"
    r"|\.\d{2}\b"
)

INV_NUM_VALUE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-/]{1,24}")

# Whitespace-collapsed & OCR-typo-tolerant key patterns (evaluated on text with spaces collapsed/removed)
# Format: (pattern_on_spaced_text, pattern_on_compact_text, specificity_bonus)
KEY_RULES: dict[str, list[tuple[re.Pattern[str], re.Pattern[str] | None, float]]] = {
    "invoice_number": [
        (re.compile(r"\bINV[O0]ICE\s*(?:NO\.?|NU[MH]BER|#)\s*:?", re.IGNORECASE),
         re.compile(r"INV[O0]ICE(?:NO\.?|NU[MH]BER|#)", re.IGNORECASE), 0.24),
        (re.compile(r"\bINV\.?\s*(?:NO\.?|NUM|#)\s*:?", re.IGNORECASE),
         re.compile(r"INV\.?(?:NO\.?|NUM|#)", re.IGNORECASE), 0.22),
        (re.compile(r"\bINVOICE\s*:", re.IGNORECASE), re.compile(r"INVOICE:", re.IGNORECASE), 0.16),
        (re.compile(r"^\s*(?:INVOICE|LNVOICE)\s*$", re.IGNORECASE), None, 0.10),
        (re.compile(r"^\s*(?:NO\.?|NUMBER)\s*:?\s*$", re.IGNORECASE), None, 0.06),
    ],
    "invoice_date": [
        (re.compile(r"\b(?:DATE\s+OF\s+INV(?:OICE)?|INV[O0]ICE\s+DATE)\s*(?:\([^)]*\))?\s*:?", re.IGNORECASE),
         re.compile(r"INV[O0]ICEDATE|DATEOFINV", re.IGNORECASE), 0.24),
        (re.compile(r"\bINV\.?\s*DATE\s*:?", re.IGNORECASE), re.compile(r"INV\.?DATE", re.IGNORECASE), 0.22),
        (re.compile(r"^\s*DATE\s*[.:]*\s*$", re.IGNORECASE), None, 0.14),
        (re.compile(r"\bDATE[D]?\s*[.:]+", re.IGNORECASE), None, 0.12),
    ],
    "due_date": [
        (re.compile(r"\b(?:PAYMEN[IT]|PAYMENT)\s*DUE\s*DATE\s*:?", re.IGNORECASE),
         re.compile(r"PAYMEN[IT]DUEDATE", re.IGNORECASE), 0.26),
        (re.compile(r"\b(?:DUE\s*DATE|DATE\s*DUE|REMIT\s*BY|TERMS\s*NET\s*:?\s*DUE|PAYMENT\s*WAS\s*DUE)\s*:?", re.IGNORECASE),
         re.compile(r"DUEDATE|DATEDUE|TERMSNET:?DUE|PAYMENTWASDUE|REMITBY", re.IGNORECASE), 0.22),
    ],
    "total_tax": [
        (re.compile(r"\b(?:SALES?|SALE|LA\s+SALES?|DC|STATE|CITY|TAX)\s*TAX(?:ES)?\s*:?", re.IGNORECASE),
         re.compile(r"SALESTAX|SALETAX|DCTAX|TAXTOTAL", re.IGNORECASE), 0.24),
        (re.compile(r"\bTAX\s*(?:TOTAL|1|@\s*[\d.]+%?)\s*:?", re.IGNORECASE),
         re.compile(r"TAX@\d|TAXTOTAL", re.IGNORECASE), 0.20),
        (re.compile(r"(?:^|[\s\[])TAX(?:ES)?\s*:?(?:\s|$)", re.IGNORECASE), None, 0.12),
    ],
    "amount_due": [
        (re.compile(r"\b(?:TOTAL|NET|BAL(?:ANCE)?|AMT|AM[OGQ]UNT)\s*(?:AMOUNT|AMT|PRICE)?\s*(?:NOW\s+)?DUE(?:\s+(?:FOR\s+PAYMENT|UPON\s+RECEIPT))?\s*:?", re.IGNORECASE),
         re.compile(r"TOTALAR?IOUNTDUE|TOTALAMOUNTDUE|NETAMOUNTDUE|AMOUNTDUE|AMGDUNTDUE|AMTDUE|TOTALDUE|BALANCEDUE|PAYMENTDUE", re.IGNORECASE), 0.24),
        (re.compile(r"\bPAYMENT\s+DUE\s*:?", re.IGNORECASE), re.compile(r"PAYMENTDUE", re.IGNORECASE), 0.20),
        (re.compile(r"^\s*BALANCE\s*:?\s*$", re.IGNORECASE), None, 0.10),
    ],
    "total_amount": [
        (re.compile(r"\b(?:PLEASE\s+)?PAY\s+THIS\s+AMOUNT\s*:?", re.IGNORECASE),
         re.compile(r"PAYTHISAMOUNT", re.IGNORECASE), 0.24),
        (re.compile(r"\b(?:INVOICE\s+TOTAL|TOTAL\s+INVOICE|GRAND\s+TOTAL|TOTAL\s+COST|TOTAL\s+AMOUNT\s+THIS\s+INVOICE|TOTAL\s+FOR\s+CUSTOMER)\s*:?", re.IGNORECASE),
         re.compile(r"INVOICETOTAL|TOTALINVOICE|GRANDTOTAL|TOTALCOST|TOTALAMOUNTTHISINVOICE|TOTALFORCUSTOMER", re.IGNORECASE), 0.22),
        (re.compile(r"^\s*TOTAL\s*:?\s*$", re.IGNORECASE), None, 0.15),
        (re.compile(r"\bTOTAL\s*:", re.IGNORECASE), None, 0.13),
        (re.compile(r"^\s*AMOUNT\s*:?\s*$", re.IGNORECASE), None, 0.08),
        (re.compile(r"\bAMOUNT\s*:", re.IGNORECASE), None, 0.08),
    ],
}

MORE_INV_STOPWORDS = INV_NUM_STOPWORDS | {
    "USD",
    "US",
    "DOLLARS",
    "COPY",
    "CLIENT",
    "REMIT",
    "PAYMENT",
    "CONTRACT",
    "PHONE",
    "TELEPHONE",
    "BOX",
    "ZIP",
    "ST",
    "AVE",
}


def _match_key(field: str, text: str) -> tuple[int, float] | None:
    """Return ``(end_char_offset, bonus)`` if ``text`` matches a key pattern for ``field``."""
    compact = re.sub(r"[^A-Za-z0-9#:.]", "", text).upper()
    # Guard against cross-field key confusion
    if field == "total_amount" and re.search(r"DUE|TAX|SUB\s*-?\s*TOTAL", compact, re.IGNORECASE):
        return None
    if field == "invoice_date" and re.search(r"DUE", compact, re.IGNORECASE):
        return None
    if field == "total_tax" and re.search(r"EXEMPT|ID|NO\.?$|NUMBER", compact, re.IGNORECASE):
        return None

    for pat_spaced, pat_compact, bonus in KEY_RULES[field]:
        m = pat_spaced.search(text)
        if m:
            return m.end(), bonus
        if pat_compact is not None and pat_compact.search(compact):
            # If matched via compact OCR string without spaces, value is usually in a neighbor
            # or after the last alpha sequence.
            m_alpha = re.match(r"^[A-Za-z.\s:#\[\]]+", text)
            return (m_alpha.end() if m_alpha else len(text)), bonus * 0.9
    return None


def _extract_value_from_text(field: str, text: str) -> tuple[str, int, int] | None:
    if field in {"invoice_date", "due_date"}:
        m = DATE_VALUE_RE.search(text)
        return (m.group(0), m.start(), m.end()) if m else None
    if field in {"total_amount", "total_tax", "amount_due"}:
        matches = list(AMOUNT_VALUE_RE.finditer(text))
        if not matches:
            return None
        # Reject bare percentages or phone-like junk; take rightmost amount in row
        for m in reversed(matches):
            raw = m.group(0)
            after = text[m.end() : m.end() + 1]
            if after == "%":
                continue
            return (raw, m.start(), m.end())
        return None
    if field == "invoice_number":
        for m in INV_NUM_VALUE_RE.finditer(text):
            cand = m.group(0).strip(".:;#")
            if not cand or cand.upper() in MORE_INV_STOPWORDS:
                continue
            if len(cand) < 2:
                continue
            # Reject obvious dates masquerading as invoice numbers
            if re.match(r"^\d{1,2}/\d{1,2}/\d{2,4}$", cand):
                continue
            if any(ch.isdigit() for ch in cand):
                return (cand, m.start(), m.end())
    return None


def _estimate_subbox(
    full_box: list[float],
    full_text: str,
    start: int,
    end: int,
) -> list[float]:
    """Slightly tightened proportional sub-box stripping leading/trailing spaces."""
    while start < end and full_text[start].isspace():
        start += 1
    while end > start and full_text[end - 1].isspace():
        end -= 1
    n = max(1, len(full_text))
    x1, y1, x2, y2 = full_box
    w = x2 - x1
    sx1 = x1 + w * (start / n)
    sx2 = x1 + w * (end / n)
    if sx2 <= sx1:
        sx2 = sx1 + 1.0
    return [round(sx1, 1), round(y1, 1), round(sx2, 1), round(y2, 1)]


def _box_center(box: list[float]) -> tuple[float, float]:
    return (0.5 * (box[0] + box[2]), 0.5 * (box[1] + box[3]))


def _find_candidates_on_page(
    doc_id: str,
    page: int,
    lines: list[dict[str, Any]],
    width: int,
    height: int,
    field: str,
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    seen: set[tuple[str, int, int]] = set()
    is_amount = field in {"total_amount", "total_tax", "amount_due"}
    is_header = field in {"invoice_number", "invoice_date", "due_date"}

    for idx, line in enumerate(lines):
        text = line["text"]
        key_box = line["box"]
        key_h = max(10.0, key_box[3] - key_box[1])

        matched = _match_key(field, text)
        if matched is None:
            continue
        matched_end, bonus = matched

        # 1. Inline match after the matched key on the same OCR line
        if matched_end < len(text):
            remainder = text[matched_end:]
            inline = _extract_value_from_text(field, remainder)
            if inline is not None:
                raw_val, s_off, e_off = inline
                norm_val = normalize_field_value(field, raw_val)
                if norm_val:
                    subbox = _estimate_subbox(
                        key_box, text, matched_end + s_off, matched_end + e_off
                    )
                    dedup = (norm_val, int(subbox[0] // 20), int(subbox[1] // 20))
                    if dedup not in seen:
                        seen.add(dedup)
                        page_bonus = 0.08 if page == 1 else 0.0
                        score = min(0.99, round(0.54 + bonus + page_bonus + 0.16 * line["conf"], 4))
                        candidates.append(
                            {
                                "doc_id": doc_id,
                                "field": field,
                                "value": norm_val,
                                "raw_value": raw_val,
                                "page": page,
                                "box": subbox,
                                "page_width": width,
                                "page_height": height,
                                "model_version": MODEL_VERSION,
                                "confidence": score,
                                "selected": False,
                            }
                        )
                    continue

        # 2. Wider spatial neighbor search (right on same row, or below in same column)
        kc_x, kc_y = _box_center(key_box)
        max_dx = width * (0.85 if is_amount else 0.65)
        max_dy_below = key_h * (5.2 if is_header else 3.8)
        best_neighbor: tuple[float, dict[str, Any], tuple[str, int, int]] | None = None

        for jdx, cand_line in enumerate(lines):
            if jdx == idx:
                continue
            cand_text = cand_line["text"]
            val_match = _extract_value_from_text(field, cand_text)
            if val_match is None:
                continue
            cb = cand_line["box"]
            cc_x, cc_y = _box_center(cb)
            dy = cc_y - kc_y
            dx = cb[0] - key_box[2]

            spatial = 0.0
            # Same-line right neighbor (allow slight vertical drift for scanned tilt)
            if abs(dy) <= key_h * 1.25 and -20 <= dx <= max_dx:
                dist_norm = max(0.0, dx) / max(1.0, max_dx)
                spatial = 0.60 - 0.25 * dist_norm
            # Below neighbor (same column)
            elif 0 < dy <= max_dy_below and abs(cc_x - kc_x) <= max(
                width * 0.22, (key_box[2] - key_box[0]) * 1.35
            ):
                dist_norm = dy / max(1.0, max_dy_below)
                spatial = 0.50 - 0.22 * dist_norm
            else:
                continue

            # For header invoice_number / invoice_date, lightly favor upper half of page
            if is_header and cc_y <= height * 0.45:
                spatial += 0.04
            # For totals, lightly favor lower 65% of page
            if is_amount and cc_y >= height * 0.35:
                spatial += 0.04

            if best_neighbor is None or spatial > best_neighbor[0]:
                best_neighbor = (spatial, cand_line, val_match)

        if best_neighbor is not None:
            spatial_score, cand_line, (raw_val, s_off, e_off) = best_neighbor
            norm_val = normalize_field_value(field, raw_val)
            if norm_val:
                cb = cand_line["box"]
                subbox = (
                    _estimate_subbox(cb, cand_line["text"], s_off, e_off)
                    if len(cand_line["text"]) > len(raw_val) + 3
                    else cb
                )
                dedup = (norm_val, int(subbox[0] // 20), int(subbox[1] // 20))
                if dedup not in seen:
                    seen.add(dedup)
                    page_bonus = 0.08 if page == 1 else 0.0
                    score = min(
                        0.99,
                        round(spatial_score + bonus + page_bonus + 0.12 * cand_line["conf"], 4),
                    )
                    candidates.append(
                        {
                            "doc_id": doc_id,
                            "field": field,
                            "value": norm_val,
                            "raw_value": raw_val,
                            "page": page,
                            "box": subbox,
                            "page_width": width,
                            "page_height": height,
                            "model_version": MODEL_VERSION,
                            "confidence": score,
                            "selected": False,
                        }
                    )

    # 3. Unkeyed page-1 fallback for invoice_date (dev analysis showed 13 <NULL_KEY> misses)
    if page == 1 and field == "invoice_date" and not candidates:
        date_hits: list[tuple[float, dict[str, Any]]] = []
        for ln in lines:
            cy = 0.5 * (ln["box"][1] + ln["box"][3])
            if cy > height * 0.38:
                continue
            vm = _extract_value_from_text("invoice_date", ln["text"])
            if vm is None:
                continue
            raw_val, s_off, e_off = vm
            norm_val = normalize_field_value("invoice_date", raw_val)
            if not norm_val or not re.match(r"^\d{4}-\d{2}-\d{2}$", norm_val):
                continue
            cb = ln["box"]
            subbox = (
                _estimate_subbox(cb, ln["text"], s_off, e_off)
                if len(ln["text"]) > len(raw_val) + 3
                else cb
            )
            date_hits.append(
                (
                    cy,
                    {
                        "doc_id": doc_id,
                        "field": "invoice_date",
                        "value": norm_val,
                        "raw_value": raw_val,
                        "page": 1,
                        "box": subbox,
                        "page_width": width,
                        "page_height": height,
                        "model_version": MODEL_VERSION,
                        "confidence": 0.42,
                        "selected": False,
                    },
                )
            )
        if date_hits:
            date_hits.sort(key=lambda x: x[0])
            candidates.append(date_hits[0][1])

    return candidates


def run_improved(
    split: str,
    out_extractions: Path,
    out_proposals: Path,
    rendered_dir: Path = DEFAULT_RENDERED_DIR,
    cache_dir: Path = DEFAULT_OCR_CACHE_DIR,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    limit: int | None = None,
) -> dict[str, Any]:
    doc_ids = load_split_ids(split, manifest_path)
    if limit is not None:
        doc_ids = doc_ids[:limit]

    engine: RapidOCR | None = None
    t0 = time.perf_counter()

    out_extractions.parent.mkdir(parents=True, exist_ok=True)
    out_proposals.parent.mkdir(parents=True, exist_ok=True)

    completed = 0
    failed = 0
    total_pages = 0
    total_proposals = 0

    with out_extractions.open("w", encoding="utf-8") as ext_f, out_proposals.open(
        "w", encoding="utf-8"
    ) as prop_f:
        for i, doc_id in enumerate(doc_ids, start=1):
            doc_dir = rendered_dir / doc_id
            page_files = sorted(doc_dir.glob("page_*.png"))
            fields_out: dict[str, str | None] = {f: None for f in CHOSEN_FIELDS}
            doc_proposals: list[dict[str, Any]] = []

            try:
                if not page_files:
                    raise FileNotFoundError(f"No rendered PNG pages found in {doc_dir}")

                by_field: dict[str, list[dict[str, Any]]] = {f: [] for f in CHOSEN_FIELDS}
                for p_idx, img_path in enumerate(page_files, start=1):
                    total_pages += 1
                    cache_path = cache_dir / doc_id / f"page_{p_idx:03d}.json"
                    if not cache_path.exists() and engine is None:
                        engine = RapidOCR()
                    lines, w, h = run_ocr_on_page(engine, img_path, cache_path)  # type: ignore[arg-type]
                    for field in CHOSEN_FIELDS:
                        by_field[field].extend(
                            _find_candidates_on_page(doc_id, p_idx, lines, w, h, field)
                        )

                prop_counter = 0
                for field in CHOSEN_FIELDS:
                    cands = by_field[field]
                    if cands:
                        best = max(cands, key=lambda c: (c["confidence"] or 0.0, -c["page"]))
                        best["selected"] = True
                        fields_out[field] = best["value"]
                    for c in cands:
                        prop_counter += 1
                        c["proposal_id"] = f"{doc_id}_{field}_{prop_counter:03d}"
                        doc_proposals.append(c)

                record = {
                    "id": doc_id,
                    "filename": f"{doc_id}.pdf",
                    "fileurl": build_doc_page_url(doc_id),
                    "fields": fields_out,
                    "status": "ok",
                    "error": None,
                    "page_count": len(page_files),
                    "model_version": MODEL_VERSION,
                }
                completed += 1
            except Exception as exc:  # noqa: BLE001 — retain failed doc records honestly
                record = {
                    "id": doc_id,
                    "filename": f"{doc_id}.pdf",
                    "fileurl": build_doc_page_url(doc_id),
                    "fields": fields_out,
                    "status": "failed",
                    "error": f"{type(exc).__name__}: {exc}",
                    "model_version": MODEL_VERSION,
                }
                failed += 1

            ext_f.write(json.dumps(record) + "\n")
            for p in doc_proposals:
                prop_f.write(json.dumps(p) + "\n")
            total_proposals += len(doc_proposals)

            if i % 50 == 0 or i == len(doc_ids):
                elapsed = time.perf_counter() - t0
                print(
                    f"[{i}/{len(doc_ids)}] completed={completed} failed={failed} "
                    f"pages={total_pages} proposals={total_proposals} elapsed={elapsed:.1f}s"
                )

    elapsed_total = time.perf_counter() - t0
    return {
        "model_version": MODEL_VERSION,
        "split": split,
        "attempted": len(doc_ids),
        "completed": completed,
        "failed": failed,
        "total_pages": total_pages,
        "total_proposals": total_proposals,
        "elapsed_seconds": round(elapsed_total, 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run improved extractor on a frozen split.")
    parser.add_argument("--split", choices=["dev", "test"], required=True)
    parser.add_argument("--out-extractions", type=Path, required=True)
    parser.add_argument("--out-proposals", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--meta-out", type=Path, default=None)
    args = parser.parse_args()

    meta = run_improved(
        split=args.split,
        out_extractions=args.out_extractions,
        out_proposals=args.out_proposals,
        limit=args.limit,
    )
    if args.meta_out is not None:
        args.meta_out.parent.mkdir(parents=True, exist_ok=True)
        args.meta_out.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
