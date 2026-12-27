# %% [markdown]
# # 02 — Dev Failure-Mode Analysis (200 Dev Docs Only)
#
# Diagnoses where the RapidOCR baseline (`rapidocr_ppocrv4_rules_v1`) fails on
# the frozen 200-doc dev split by checking the cached OCR output for page 1.
#
# Crucially separates:
# - **Rule/layout miss** (the ground-truth value *is* readable in OCR, but our
#   baseline rules/spatial window missed it)
# - **OCR misread / missing** (the text is absent or garbled in OCR)
#
# Test document IDs and annotations are strictly excluded.

# %%
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.evaluate import load_chosen_config, load_jsonl, load_reference_doc
from src.normalize import normalize_field_value
from src.split import DEFAULT_MANIFEST_PATH, DEFAULT_SOURCE_DIR, load_split_ids

MANIFEST_PATH = ROOT / DEFAULT_MANIFEST_PATH
SOURCE_DIR = (ROOT / DEFAULT_SOURCE_DIR).resolve()
OCR_CACHE_DIR = ROOT / "data/raw/ocr_cache_rapidocr"
DISAGREEMENTS_PATH = ROOT / "reports/dev_baseline_disagreements.jsonl"
OUT_SUMMARY = ROOT / "reports/dev_error_analysis_summary.json"

dev_ids = set(load_split_ids("dev", MANIFEST_PATH))
chosen_fields, label_map = load_chosen_config(ROOT / "artifacts/chosen_fields.json")
chosen_set = set(chosen_fields)
disagreements = load_jsonl(DISAGREEMENTS_PATH)

# Safety assertion: zero test IDs
assert all(d["doc_id"] in dev_ids for d in disagreements), "FATAL: non-dev ID in disagreements!"
print(f"Loaded {len(disagreements)} dev baseline disagreements across 200 dev docs.")

# %% [markdown]
# ## 1. Separate Rule/Layout Misses from True OCR Misses

# %%
ocr_recoverability: dict[str, collections.Counter[str]] = {
    f: collections.Counter() for f in chosen_fields
}
missed_key_cues: dict[str, collections.Counter[str]] = {
    f: collections.Counter() for f in chosen_fields
}
sample_cases: dict[str, list[dict]] = collections.defaultdict(list)

for d in disagreements:
    doc_id = d["doc_id"]
    field = d["field"]
    mode = d["mode"]

    if mode != "missed_fn":
        if len(sample_cases[f"{field}:{mode}"]) < 4:
            sample_cases[f"{field}:{mode}"].append(d)
        continue

    cache_path = OCR_CACHE_DIR / doc_id / "page_001.json"
    if not cache_path.exists():
        ocr_recoverability[field]["no_cache"] += 1
        continue
    page_data = json.loads(cache_path.read_text(encoding="utf-8"))
    lines = page_data["lines"]

    refs, _ = load_reference_doc(doc_id, SOURCE_DIR, label_map, chosen_set)
    ref_entry = refs[field][0]
    ref_raw = str(ref_entry["raw_value"] or "").strip()
    ref_norm = str(ref_entry["value"] or "").strip()
    ref_box = ref_entry["box"]

    # Check if normalized or compact raw value appears in any OCR line
    compact_raw = ref_raw.replace(" ", "").replace(",", "").replace("$", "").upper()
    compact_norm = ref_norm.replace(" ", "").replace(",", "").replace("$", "").upper()
    found_exact = False
    found_nearby_ocr = False
    rx1, ry1, rx2, ry2 = ref_box
    rcx, rcy = 0.5 * (rx1 + rx2), 0.5 * (ry1 + ry2)

    for ln in lines:
        txt = ln["text"]
        compact_txt = txt.replace(" ", "").replace(",", "").replace("$", "").upper()
        if (compact_norm and compact_norm in compact_txt) or (compact_raw and compact_raw in compact_txt):
            found_exact = True
            break
        # Check normalized match on whole line
        if normalize_field_value(field, txt) == ref_norm:
            found_exact = True
            break
        bx1, by1, bx2, by2 = ln["box"]
        if (min(bx2, rx2) > max(bx1, rx1)) and (min(by2, ry2) > max(by1, ry1)):
            found_nearby_ocr = True

    if found_exact:
        ocr_recoverability[field]["in_ocr_rule_miss"] += 1
    elif found_nearby_ocr:
        ocr_recoverability[field]["ocr_box_overlap_misread"] += 1
    else:
        ocr_recoverability[field]["not_in_ocr"] += 1

    # Record the original annotation key text for rule-miss diagnosis
    anno = json.loads((SOURCE_DIR / "annotation" / f"{doc_id}.json").read_text(encoding="utf-8"))
    for entry in anno.get("Fields", []):
        if label_map.get(entry.get("value", {}).get("label")) == field:
            ktag = entry.get("key", {}).get("tag")
            if ktag:
                missed_key_cues[field][str(ktag).strip().upper()] += 1
            elif found_exact:
                missed_key_cues[field]["<NULL_KEY>"] += 1
            break

    # Find nearest OCR line to the left/above the ref box (what OCR actually saw as key)
    if found_exact and len(sample_cases[f"{field}:rule_miss"]) < 6:
        left_above = []
        for ln in lines:
            bx1, by1, bx2, by2 = ln["box"]
            if (by1 <= rcy <= by2 and bx2 <= rx1 + 10 and rx1 - bx2 < 500) or (
                by2 <= ry1 + 10 and ry1 - by2 < 120 and abs(0.5 * (bx1 + bx2) - rcx) < 250
            ):
                left_above.append(ln["text"])
        sample_cases[f"{field}:rule_miss"].append(
            {"doc_id": doc_id, "ref_raw": ref_raw, "ref_norm": ref_norm, "nearby_ocr": left_above[:3]}
        )

print("\n=== MISSED_FN RECOVERABILITY (DEV, PAGE 1 OCR CACHE) ===")
print(f"{'field':18s} {'in_ocr_rule':>12s} {'overlap_misrd':>14s} {'not_in_ocr':>11s}")
for f in chosen_fields:
    c = ocr_recoverability[f]
    print(
        f"{f:18s} {c['in_ocr_rule_miss']:12d} {c['ocr_box_overlap_misread']:14d} "
        f"{c['not_in_ocr']:11d}"
    )

print("\n=== TOP MISSED ANNOTATION KEY CUES ===")
for f in chosen_fields:
    print(f"\n[{f}] {missed_key_cues[f].most_common(10)}")

print("\n=== SAMPLE RULE-MISSES (VALUE IN OCR, MISSED BY BASELINE) ===")
for k in sorted(sample_cases):
    if k.endswith(":rule_miss"):
        print(f"\n[{k}]")
        for s in sample_cases[k][:5]:
            print(" ", s)

print("\n=== SAMPLE WRONG_BOX_ONLY ===")
for k in sorted(sample_cases):
    if k.endswith(":wrong_box_only"):
        print(f"\n[{k}]")
        for s in sample_cases[k][:3]:
            print(" ", {x: s[x] for x in ("doc_id", "pred_value", "iou", "pred_box", "ref_box")})

summary = {
    "split": "dev",
    "recoverability": {f: dict(ocr_recoverability[f]) for f in chosen_fields},
    "top_missed_key_cues": {
        f: [{"cue": c, "count": n} for c, n in missed_key_cues[f].most_common(12)]
        for f in chosen_fields
    },
}
OUT_SUMMARY.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
print(f"\nSaved {OUT_SUMMARY}")
