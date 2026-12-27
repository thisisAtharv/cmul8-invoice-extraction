# %% [markdown]
# # 01 — INV-CDIP Development Split Exploration (200 Docs Only)
#
# Jupytext percent-format exploration script analyzing **only** the 200 frozen
# development documents from `data/split_manifest.json`.
#
# Test document IDs and annotations are strictly excluded and never read here.
# Run directly with:
# ```bash
# uv run python notebooks/01_dev_exploration.py
# ```

# %%
from __future__ import annotations

import ast
import collections
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.split import DEFAULT_MANIFEST_PATH, DEFAULT_SOURCE_DIR, load_manifest, load_split_ids

SOURCE_DIR = (ROOT / DEFAULT_SOURCE_DIR).resolve()
ANNO_DIR = SOURCE_DIR / "annotation"
MANIFEST_PATH = ROOT / DEFAULT_MANIFEST_PATH
RENDERED_DIR = ROOT / "data/rendered"
CHOSEN_FIELDS_PATH = ROOT / "artifacts/chosen_fields.json"
SUMMARY_OUT = ROOT / "reports/dev_exploration_summary.json"

chosen_cfg = json.loads(CHOSEN_FIELDS_PATH.read_text(encoding="utf-8"))
LABEL_MAP: dict[str, str] = chosen_cfg["inv_cdip_label_mapping"]
CHOSEN_FIELDS: list[str] = chosen_cfg["chosen_fields"]

manifest, manifest_file_sha = load_manifest(MANIFEST_PATH, source_dir=SOURCE_DIR)
dev_ids = load_split_ids("dev", MANIFEST_PATH)
test_id_set = set(manifest["test"])

assert len(dev_ids) == 200, f"Expected 200 dev IDs, got {len(dev_ids)}"
assert set(dev_ids).isdisjoint(test_id_set), "FATAL: dev and test overlap!"

print(f"Loaded {len(dev_ids)} frozen dev IDs (test split strictly excluded).")
print(f"Manifest file_sha256: {manifest_file_sha}")
print(f"Initial chosen fields ({len(CHOSEN_FIELDS)}): {CHOSEN_FIELDS}")

# %% [markdown]
# ## 1. Load Dev Annotations & Page Counts

# %%
dev_annos: dict[str, dict] = {}
page_counts: dict[str, int] = {}

for doc_id in dev_ids:
    assert doc_id not in test_id_set
    anno_path = ANNO_DIR / f"{doc_id}.json"
    dev_annos[doc_id] = json.loads(anno_path.read_text(encoding="utf-8"))

    doc_render_dir = RENDERED_DIR / doc_id
    if doc_render_dir.exists():
        page_counts[doc_id] = len(list(doc_render_dir.glob("page_*.png")))
    else:
        page_counts[doc_id] = 0

page_dist = collections.Counter(page_counts.values())
multipage_docs = sum(1 for c in page_counts.values() if c > 1)
print("\n=== PAGE COUNT DISTRIBUTION (DEV, 200 docs) ===")
print(f"Single-page docs: {page_dist.get(1, 0)}")
print(f"Multi-page docs:  {multipage_docs}")
print(f"Total dev pages:  {sum(page_counts.values())}")
print(f"By page count:    {sorted(page_dist.items())}")

dims_counter = collections.Counter(
    tuple(ast.literal_eval(a["image_dims"])[:2]) for a in dev_annos.values()
)
print(f"Unique ref image_dims: {len(dims_counter)}, top 5: {dims_counter.most_common(5)}")

# %% [markdown]
# ## 2. Ground-Truth Coverage Across All 7 INV-CDIP Labels

# %%
raw_label_counts: collections.Counter[str] = collections.Counter()
field_doc_presence: dict[str, set[str]] = collections.defaultdict(set)
field_occurrences: collections.Counter[str] = collections.Counter()
field_repeated_docs: dict[str, set[str]] = collections.defaultdict(set)
field_empty_values: collections.Counter[str] = collections.Counter()
field_null_keys: collections.Counter[str] = collections.Counter()
field_key_cues: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
field_values: dict[str, list[tuple[str, str]]] = collections.defaultdict(list)
unmapped_labels: collections.Counter[str] = collections.Counter()
docs_per_field_count: collections.Counter[int] = collections.Counter()
chosen_per_doc_count: collections.Counter[int] = collections.Counter()

for doc_id, anno in dev_annos.items():
    per_doc_occ: collections.Counter[str] = collections.Counter()
    for entry in anno.get("Fields", []):
        val_obj = entry.get("value", {})
        key_obj = entry.get("key", {})
        raw_label = val_obj.get("label")
        raw_label_counts[str(raw_label)] += 1

        canonical = LABEL_MAP.get(raw_label)
        if canonical is None:
            unmapped_labels[str(raw_label)] += 1
            continue

        val_text = val_obj.get("tag")
        key_text = key_obj.get("tag") if isinstance(key_obj, dict) else None

        field_doc_presence[canonical].add(doc_id)
        field_occurrences[canonical] += 1
        per_doc_occ[canonical] += 1

        if val_text is None or not str(val_text).strip():
            field_empty_values[canonical] += 1
        else:
            field_values[canonical].append((doc_id, str(val_text)))

        if key_text is None or not str(key_text).strip():
            field_null_keys[canonical] += 1
        else:
            norm_key = re.sub(r"\s+", " ", str(key_text).strip().upper())
            field_key_cues[canonical][norm_key] += 1

    for canonical, cnt in per_doc_occ.items():
        if cnt > 1:
            field_repeated_docs[canonical].add(doc_id)

    docs_per_field_count[len(per_doc_occ)] += 1
    chosen_per_doc_count[sum(1 for f in CHOSEN_FIELDS if f in per_doc_occ)] += 1

print("\n=== RAW LABEL COUNTS ===")
for lbl, cnt in sorted(raw_label_counts.items()):
    print(f"  {lbl:20s}: {cnt}")
if unmapped_labels:
    print(f"  UNMAPPED LABELS: {dict(unmapped_labels)}")

all_canonical = [
    "invoice_number",
    "invoice_date",
    "due_date",
    "total_amount",
    "total_tax",
    "amount_due",
    "purchase_order_number",
]

print("\n=== 7-FIELD COVERAGE (DEV, 200 docs) ===")
print(
    f"{'field':24s} {'chosen':6s} {'docs':>5s} {'pct':>6s} {'occ':>5s} "
    f"{'rep_docs':>8s} {'empty':>5s} {'null_key':>8s}"
)
coverage_summary: dict[str, dict] = {}
for field in all_canonical:
    n_docs = len(field_doc_presence[field])
    pct = 100.0 * n_docs / len(dev_ids)
    n_occ = field_occurrences[field]
    n_rep = len(field_repeated_docs[field])
    n_empty = field_empty_values[field]
    n_null_key = field_null_keys[field]
    mark = "YES" if field in CHOSEN_FIELDS else "no"
    print(
        f"{field:24s} {mark:6s} {n_docs:5d} {pct:5.1f}% {n_occ:5d} "
        f"{n_rep:8d} {n_empty:5d} {n_null_key:8d}"
    )
    coverage_summary[field] = {
        "chosen": field in CHOSEN_FIELDS,
        "docs": n_docs,
        "pct": round(pct, 1),
        "occurrences": n_occ,
        "repeated_docs": n_rep,
        "empty_values": n_empty,
        "null_keys": n_null_key,
    }

print("\n=== MISSING / ANNOTATED FIELD COUNTS PER DOC ===")
print(f"Distinct labels present per doc (all 7):   {sorted(docs_per_field_count.items())}")
print(f"Distinct labels present per doc (chosen 5): {sorted(chosen_per_doc_count.items())}")

# %% [markdown]
# ## 3. Key Text Cues per Field (Top 10)

# %%
print("\n=== TOP KEY TEXT CUES (UPPERCASE, DEV) ===")
for field in all_canonical:
    top_cues = field_key_cues[field].most_common(10)
    print(f"\n[{field}] (unique keys: {len(field_key_cues[field])})")
    for cue, cnt in top_cues:
        print(f"  {cnt:3d}  {cue!r}")

# %% [markdown]
# ## 4. Date & Amount Formatting Quirks

# %%
DATE_PATTERNS = [
    ("MM/DD/YY", re.compile(r"^\d{1,2}/\d{1,2}/\d{2}$")),
    ("MM/DD/YYYY", re.compile(r"^\d{1,2}/\d{1,2}/\d{4}$")),
    ("MM-DD-YY", re.compile(r"^\d{1,2}-\d{1,2}-\d{2}$")),
    ("MM-DD-YYYY", re.compile(r"^\d{1,2}-\d{1,2}-\d{4}$")),
    ("Month DD, YYYY", re.compile(r"^[A-Za-z]+\.?\s+\d{1,2},?\s+\d{4}$")),
    ("Month DD, YY", re.compile(r"^[A-Za-z]+\.?\s+\d{1,2},?\s+\d{2}$")),
    ("DD Month YYYY", re.compile(r"^\d{1,2}[\s\-]+[A-Za-z]+\.?[\s\-]+\d{2,4}$")),
    ("MM.DD.YY(YY)", re.compile(r"^\d{1,2}\.\d{1,2}\.\d{2,4}$")),
]


def classify_date(val: str) -> str:
    s = val.strip()
    for name, pat in DATE_PATTERNS:
        if pat.match(s):
            return name
    return "other"


print("\n=== DATE FORMAT QUIRKS (DEV) ===")
date_summary: dict[str, dict] = {}
for field in ["invoice_date", "due_date"]:
    counts: collections.Counter[str] = collections.Counter()
    others: list[str] = []
    for _, val in field_values[field]:
        cls = classify_date(val)
        counts[cls] += 1
        if cls == "other":
            others.append(val)
    print(f"\n[{field}] (n={len(field_values[field])})")
    for pat_name, cnt in counts.most_common():
        print(f"  {cnt:3d}  {pat_name}")
    if others:
        print(f"  Sample 'other' values (up to 10): {others[:10]}")
    date_summary[field] = {"patterns": dict(counts), "sample_other": others[:10]}


def classify_amount(val: str) -> str:
    s = val.strip()
    if re.match(r"^\$\s*\d{1,3}(,\d{3})*\.\d{2}$", s):
        return "$#,###.##"
    if re.match(r"^\$\s*\d+\.\d{2}$", s):
        return "$#.##"
    if re.match(r"^\d{1,3}(,\d{3})*\.\d{2}$", s):
        return "#,###.##"
    if re.match(r"^\d+\.\d{2}$", s):
        return "#.##"
    if re.match(r"^\$\s*[\d,]+$", s):
        return "$integer"
    if re.match(r"^[\d,]+$", s):
        return "integer"
    if re.search(r"[,.\d]", s) and ("-" in s or "(" in s or "CR" in s.upper()):
        return "negative_or_credit"
    return "other"


print("\n=== AMOUNT FORMAT QUIRKS (DEV) ===")
amount_summary: dict[str, dict] = {}
for field in ["total_amount", "total_tax", "amount_due"]:
    counts = collections.Counter()
    others = []
    for _, val in field_values[field]:
        cls = classify_amount(val)
        counts[cls] += 1
        if cls == "other":
            others.append(val)
    print(f"\n[{field}] (n={len(field_values[field])})")
    for pat_name, cnt in counts.most_common():
        print(f"  {cnt:3d}  {pat_name}")
    if others:
        print(f"  Sample 'other' values (up to 10): {others[:10]}")
    amount_summary[field] = {"patterns": dict(counts), "sample_other": others[:10]}

# %% [markdown]
# ## 5. Repeated Cross-Field Values & Invoice Number Patterns

# %%
same_value_pairs: collections.Counter[tuple[str, str]] = collections.Counter()
for doc_id, anno in dev_annos.items():
    by_val: dict[str, list[str]] = collections.defaultdict(list)
    for entry in anno.get("Fields", []):
        v = entry.get("value", {})
        c = LABEL_MAP.get(v.get("label"))
        tag = v.get("tag")
        if c and tag and str(tag).strip():
            by_val[str(tag).strip()].append(c)
    for val, fields in by_val.items():
        if len(fields) > 1:
            unique_f = sorted(set(fields))
            for i in range(len(unique_f)):
                for j in range(i + 1, len(unique_f)):
                    same_value_pairs[(unique_f[i], unique_f[j])] += 1

print("\n=== REPEATED EXACT VALUES ACROSS DIFFERENT FIELDS (DEV) ===")
if same_value_pairs:
    for (f1, f2), cnt in same_value_pairs.most_common():
        print(f"  {cnt:3d} docs share exact text: {f1} == {f2}")
else:
    print("  None found.")

inv_nums = [v for _, v in field_values["invoice_number"]]
inv_shapes: collections.Counter[str] = collections.Counter()
for v in inv_nums:
    s = v.strip()
    if re.match(r"^\d+$", s):
        inv_shapes["digits_only"] += 1
    elif re.match(r"^[A-Za-z]+\d+$", s):
        inv_shapes["alpha_prefix_digits"] += 1
    elif re.match(r"^[A-Za-z0-9\-/]+$", s):
        inv_shapes["alphanumeric_with_sep"] += 1
    else:
        inv_shapes["other"] += 1
print(f"\n=== INVOICE NUMBER SHAPES (DEV, n={len(inv_nums)}) ===")
for k, cnt in inv_shapes.most_common():
    print(f"  {cnt:3d}  {k}")

# %% [markdown]
# ## 6. Save Aggregate Dev Exploration Summary

# %%
summary = {
    "split": "dev",
    "doc_count": len(dev_ids),
    "test_values_inspected": False,
    "manifest_file_sha256": manifest_file_sha,
    "page_counts": {
        "single_page_docs": page_dist.get(1, 0),
        "multipage_docs": multipage_docs,
        "total_pages": sum(page_counts.values()),
        "distribution": {str(k): v for k, v in sorted(page_dist.items())},
    },
    "coverage": coverage_summary,
    "top_key_cues": {
        field: [{"cue": cue, "count": cnt} for cue, cnt in field_key_cues[field].most_common(10)]
        for field in all_canonical
    },
    "date_format_quirks": date_summary,
    "amount_format_quirks": amount_summary,
    "cross_field_same_value_pairs": [
        {"fields": [f1, f2], "docs": cnt} for (f1, f2), cnt in same_value_pairs.most_common()
    ],
    "invoice_number_shapes": dict(inv_shapes),
}
SUMMARY_OUT.parent.mkdir(parents=True, exist_ok=True)
SUMMARY_OUT.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
print(f"\nSaved aggregate dev summary to {SUMMARY_OUT}")
