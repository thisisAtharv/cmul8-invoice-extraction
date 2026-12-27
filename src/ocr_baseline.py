"""Explainable OCR + keyword/regex/proximity baseline using RapidOCR (PP-OCRv4 ONNX).

Model disclosure:
  - Package: ``rapidocr-onnxruntime`` (Apache-2.0)
  - Underlying models: PP-OCRv4 detection + recognition ONNX (~15 MB total, <10M params)
  - Runs locally on CPU with no paid APIs.

Strictly enforces the frozen split manifest via ``load_split_ids(split)``.
"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path
from typing import Any

from PIL import Image
from rapidocr_onnxruntime import RapidOCR

from src.download_pdfs import build_doc_page_url
from src.normalize import normalize_field_value
from src.split import DEFAULT_MANIFEST_PATH, load_split_ids

MODEL_VERSION = "rapidocr_ppocrv4_rules_v1"
DEFAULT_RENDERED_DIR = Path("data/rendered")
DEFAULT_OCR_CACHE_DIR = Path("data/raw/ocr_cache_rapidocr")

CHOSEN_FIELDS = [
    "invoice_number",
    "invoice_date",
    "due_date",
    "total_amount",
    "total_tax",
    "amount_due",
]

# Value regex patterns
DATE_VALUE_RE = re.compile(
    r"(?:"
    r"\b(?:JAN(?:UARY)?|FEB(?:RUARY)?|MAR(?:CH)?|APR(?:IL)?|MAY|JUN(?:E)?|"
    r"JUL(?:Y)?|AUG(?:UST)?|SEP(?:T(?:EMBER)?)?|OCT(?:OBER)?|NOV(?:EMBER)?|DEC(?:EMBER)?)"
    r"\.?\s*[/\-\s]?\s*\d{1,2}[.,/\-\s]+\d{2,4}\b"
    r"|\b\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}\b"
    r"|\b\d{1,2}\s+(?:JAN(?:UARY)?|FEB(?:RUARY)?|MAR(?:CH)?|APR(?:IL)?|MAY|JUN(?:E)?|"
    r"JUL(?:Y)?|AUG(?:UST)?|SEP(?:T(?:EMBER)?)?|OCT(?:OBER)?|NOV(?:EMBER)?|DEC(?:EMBER)?)"
    r"\.?\s+\d{2,4}\b"
    r")",
    re.IGNORECASE,
)

AMOUNT_VALUE_RE = re.compile(
    r"(?:\$\s*)?\d{1,3}(?:,\s?\d{3})*\.\d{2}(?:[Tt])?|\$\s*\d+\.\d{2}|\b\d+\.\d{1,2}\b|\.\d{2}\b"
)

INV_NUM_VALUE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-/]{1,24}")

# Ordered keyword patterns (most specific first) informed by 200-doc dev exploration
KEY_PATTERNS: dict[str, list[re.Pattern[str]]] = {
    "invoice_number": [
        re.compile(r"\bINV(?:OICE)?\.?\s*(?:NO\.?|NUM(?:BER)?|#)\s*:?", re.IGNORECASE),
        re.compile(r"\bINVOICE\s*:", re.IGNORECASE),
    ],
    "invoice_date": [
        re.compile(r"\b(?:DATE\s+OF\s+INV(?:OICE)?|INV(?:OICE)?\s+DATE)\s*(?:\([^)]*\))?\s*:?", re.IGNORECASE),
        re.compile(r"^\s*DATE\s*[.:]*\s*$", re.IGNORECASE),
        re.compile(r"\bDATED?\s*:", re.IGNORECASE),
    ],
    "due_date": [
        re.compile(r"\b(?:PAYMENT\s+)?DUE\s+DATE\s*:?", re.IGNORECASE),
        re.compile(r"\b(?:DATE\s+DUE|REMIT\s+BY|TERMS\s+NET\s*:?\s*DUE|PAYMENT\s+WAS\s+DUE)\s*:?", re.IGNORECASE),
    ],
    "total_tax": [
        re.compile(r"\b(?:SALES?|SALE|DC|TAX)\s+TAX(?:ES)?\s*:?", re.IGNORECASE),
        re.compile(r"\bTAX\s+(?:TOTAL|@\s*[\d.]+%)\s*:?", re.IGNORECASE),
        re.compile(r"\bTAXES?\s*:?", re.IGNORECASE),
    ],
    "amount_due": [
        re.compile(r"\b(?:TOTAL\s+)?AMOUNT\s+DUE(?:\s+UPON\s+RECEIPT)?\s*:?", re.IGNORECASE),
        re.compile(r"\b(?:TOTAL|BALANCE|AMT|NET)\s+DUE\s*:?", re.IGNORECASE),
    ],
    "total_amount": [
        re.compile(r"\b(?:PLEASE\s+)?PAY\s+THIS\s+AMOUNT\s*:?", re.IGNORECASE),
        re.compile(r"\b(?:INVOICE\s+TOTAL|TOTAL\s+INVOICE|GRAND\s+TOTAL|TOTAL\s+COST)\s*:?", re.IGNORECASE),
        re.compile(r"^\s*TOTAL\s*:?\s*$", re.IGNORECASE),
        re.compile(r"\bTOTAL\s*:", re.IGNORECASE),
    ],
}

# Negative guards to reduce obvious false positives in baseline rules
INV_NUM_STOPWORDS = {
    "DATE",
    "NO",
    "NUM",
    "NUMBER",
    "INVOICE",
    "PAGE",
    "TOTAL",
    "AMOUNT",
    "TAX",
    "DUE",
    "TERMS",
    "NET",
    "TO",
    "FOR",
    "OF",
}


def _quad_to_xyxy(quad: list[list[float]], width: int, height: int) -> list[float]:
    xs = [pt[0] for pt in quad]
    ys = [pt[1] for pt in quad]
    x1 = max(0.0, min(float(width - 1), min(xs)))
    y1 = max(0.0, min(float(height - 1), min(ys)))
    x2 = max(x1 + 1.0, min(float(width), max(xs)))
    y2 = max(y1 + 1.0, min(float(height), max(ys)))
    return [round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)]


def run_ocr_on_page(
    engine: RapidOCR,
    image_path: Path,
    cache_path: Path,
) -> tuple[list[dict[str, Any]], int, int]:
    """Run RapidOCR on one PNG page, using a JSON cache under gitignored ``data/raw/``."""
    if cache_path.exists():
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        return data["lines"], int(data["width"]), int(data["height"])

    with Image.open(image_path) as img:
        width, height = img.size

    raw_result, _ = engine(str(image_path))
    lines: list[dict[str, Any]] = []
    if raw_result:
        for item in raw_result:
            quad, text, conf = item[0], item[1], item[2]
            text_clean = str(text).strip()
            if not text_clean:
                continue
            lines.append(
                {
                    "text": text_clean,
                    "box": _quad_to_xyxy(quad, width, height),
                    "conf": round(float(conf), 4),
                }
            )

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps({"width": width, "height": height, "lines": lines}),
        encoding="utf-8",
    )
    return lines, width, height


def _estimate_subbox(
    full_box: list[float],
    full_text: str,
    start: int,
    end: int,
) -> list[float]:
    """Proportional horizontal sub-box for an inline regex span inside an OCR line."""
    n = max(1, len(full_text))
    x1, y1, x2, y2 = full_box
    w = x2 - x1
    sx1 = x1 + w * (start / n)
    sx2 = x1 + w * (end / n)
    if sx2 <= sx1:
        sx2 = sx1 + 1.0
    return [round(sx1, 1), round(y1, 1), round(sx2, 1), round(y2, 1)]


def _extract_value_from_text(field: str, text: str) -> tuple[str, int, int] | None:
    """Return ``(raw_match, start, end)`` for the first valid value inside ``text``."""
    if field in {"invoice_date", "due_date"}:
        m = DATE_VALUE_RE.search(text)
        return (m.group(0), m.start(), m.end()) if m else None
    if field in {"total_amount", "total_tax", "amount_due"}:
        matches = list(AMOUNT_VALUE_RE.finditer(text))
        if not matches:
            return None
        m = matches[-1]
        return (m.group(0), m.start(), m.end())
    if field == "invoice_number":
        for m in INV_NUM_VALUE_RE.finditer(text):
            cand = m.group(0).strip(".:;#")
            if not cand or cand.upper() in INV_NUM_STOPWORDS:
                continue
            if any(ch.isdigit() for ch in cand):
                return (cand, m.start(), m.end())
    return None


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
    """Find grounded candidate proposals for ``field`` on one OCR'd page."""
    candidates: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, int, int]] = set()
    patterns = KEY_PATTERNS[field]

    for idx, line in enumerate(lines):
        text = line["text"]
        key_box = line["box"]
        key_h = max(10.0, key_box[3] - key_box[1])

        matched_end: int | None = None
        specificity_bonus = 0.0
        for p_idx, pat in enumerate(patterns):
            m = pat.search(text)
            if m:
                matched_end = m.end()
                specificity_bonus = max(0.0, 0.15 - 0.03 * p_idx)
                break
        if matched_end is None:
            continue

        # Exclude "AMOUNT DUE" / "BALANCE DUE" from matching total_amount
        if field == "total_amount" and re.search(r"\bDUE\b", text, re.IGNORECASE):
            continue
        # Exclude "DUE DATE" from matching invoice_date
        if field == "invoice_date" and re.search(r"\bDUE\b", text, re.IGNORECASE):
            continue

        # 1. Check same OCR line after the key
        remainder = text[matched_end:]
        inline = _extract_value_from_text(field, remainder)
        if inline is not None:
            raw_val, s_off, e_off = inline
            norm_val = normalize_field_value(field, raw_val)
            if norm_val:
                subbox = _estimate_subbox(key_box, text, matched_end + s_off, matched_end + e_off)
                dedup = (norm_val, int(subbox[0] // 20), int(subbox[1] // 20))
                if dedup not in seen_keys:
                    seen_keys.add(dedup)
                    score = min(0.99, round(0.55 + specificity_bonus + 0.25 * line["conf"], 4))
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

        # 2. Check nearest OCR neighbor to the RIGHT (same row) or BELOW (same column)
        kc_x, kc_y = _box_center(key_box)
        best_neighbor: tuple[float, dict[str, Any], tuple[str, int, int]] | None = None

        for jdx, cand_line in enumerate(lines):
            if jdx == idx:
                continue
            val_match = _extract_value_from_text(field, cand_line["text"])
            if val_match is None:
                continue
            cb = cand_line["box"]
            cc_x, cc_y = _box_center(cb)
            dy = cc_y - kc_y
            dx = cb[0] - key_box[2]

            score_spatial = 0.0
            # Same-line right neighbor
            if abs(dy) <= key_h * 1.1 and -15 <= dx <= width * 0.65:
                dist_norm = max(0.0, dx) / max(1.0, width)
                score_spatial = 0.60 - 0.35 * dist_norm
            # Immediately below neighbor (columnar form box)
            elif 0 < dy <= key_h * 3.8 and abs(cc_x - kc_x) <= max(width * 0.18, (key_box[2] - key_box[0]) * 1.2):
                dist_norm = dy / max(1.0, key_h * 4.0)
                score_spatial = 0.50 - 0.25 * dist_norm
            else:
                continue

            if best_neighbor is None or score_spatial > best_neighbor[0]:
                best_neighbor = (score_spatial, cand_line, val_match)

        if best_neighbor is not None:
            spatial_score, cand_line, (raw_val, s_off, e_off) = best_neighbor
            norm_val = normalize_field_value(field, raw_val)
            if norm_val:
                cb = cand_line["box"]
                subbox = (
                    _estimate_subbox(cb, cand_line["text"], s_off, e_off)
                    if len(cand_line["text"]) > len(raw_val) + 4
                    else cb
                )
                dedup = (norm_val, int(subbox[0] // 20), int(subbox[1] // 20))
                if dedup not in seen_keys:
                    seen_keys.add(dedup)
                    score = min(
                        0.99,
                        round(spatial_score + specificity_bonus + 0.15 * cand_line["conf"], 4),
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

    return candidates


def run_baseline(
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

    engine = RapidOCR()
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
                    lines, w, h = run_ocr_on_page(engine, img_path, cache_path)
                    for field in CHOSEN_FIELDS:
                        by_field[field].extend(
                            _find_candidates_on_page(doc_id, p_idx, lines, w, h, field)
                        )

                # Choose highest-confidence occurrence per field (prefer earlier page on tie)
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

            if i % 25 == 0 or i == len(doc_ids):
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
    parser = argparse.ArgumentParser(description="Run RapidOCR baseline on a frozen split.")
    parser.add_argument("--split", choices=["dev", "test"], required=True)
    parser.add_argument("--out-extractions", type=Path, required=True)
    parser.add_argument("--out-proposals", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--meta-out", type=Path, default=None)
    args = parser.parse_args()

    meta = run_baseline(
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
