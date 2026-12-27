# Test Comparison Report (Frozen Solution `5977c05`)

Final held-out evaluation on the **150 frozen test documents (238 total pages)**.
No code, rules, normalization, or thresholds were modified after freezing commit `5977c05`.

## 1. Run Metadata & Reproducibility

- **Frozen solution commit:** `5977c05` (`5977c051f72a1cfadeb001c2654690d37ed7a2b4`)
- **Frozen split manifest:** [data/split_manifest.json](../data/split_manifest.json)
  - `content_sha256`: `8b5df778abef3134b24eec0ce14ed341bd795160984150b3f86a939d15d29b47`
  - `file_sha256`: `ba515a61eef5d37428e0af908ac95f9d012602e2838a60825198cc3a2494b19f`
- **Model disclosure:** Both approaches use **RapidOCR (`rapidocr-onnxruntime==1.4.4`, PP-OCRv4 ONNX)** — Apache-2.0 license, <10M total parameters (~15 MB), local CPU only, zero paid APIs. Peak GPU memory: **0 MiB** (CPU-only execution).
- **Document counts (both runs):** `attempted=150`, `completed=150`, `failed=0`, `scored=150`
- **Runtime:**
  - Baseline (`rapidocr_ppocrv4_rules_v1`): `868.46s` (238 pages OCR'd + cached)
  - Final (`rapidocr_ppocrv4_improved_v1`): `0.61s` (reusing exact same OCR cache)
- **Schema validation (run *before* scoring):**
  - `data/test/baseline/extractions.jsonl` — VALID (150 records)
  - `data/test/baseline/proposals.jsonl` — VALID (507 proposals)
  - `data/test/final/extractions.jsonl` — VALID (150 records)
  - `data/test/final/proposals.jsonl` — VALID (791 proposals)

## 2. Final Held-Out Test Results (150 Test Docs)

### Micro-Average Summary

| Metric | Baseline | Final | Delta |
| --- | ---: | ---: | ---: |
| **Value-Only Precision** | 0.6667 | 0.6584 | `-0.0083` |
| **Value-Only Recall** | 0.4582 | **0.6335** | **`+0.1753`** |
| **Value-Only F1** | 0.5431 | **0.6457** | **`+0.1026`** |
| Value-Only TP / FP / FN | `230 / 115 / 272` | `318 / 165 / 184` | **`+88 TP`** |
| **Joint (Value + Page + IoU ≥ 0.50) Precision** | 0.5536 | **0.6004** | **`+0.0468`** |
| **Joint (Value + Page + IoU ≥ 0.50) Recall** | 0.3805 | **0.5777** | **`+0.1972`** |
| **Joint (Value + Page + IoU ≥ 0.50) F1** | 0.4510 | **0.5888** | **`+0.1378`** |
| Joint TP / FP / FN | `191 / 154 / 311` | `290 / 193 / 212` | **`+99 TP`** |

### Per-Field Test Breakdown

| Field | Support | Base Val P | Base Val R | Base Val F1 | Final Val P | Final Val R | Final Val F1 | Δ Val F1 | Base Joint F1 | Final Joint F1 | Δ Joint F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `invoice_number` | 142 | 0.5000 | 0.3662 | 0.4228 | 0.5468 | 0.5352 | **0.5409** | `+0.1181` | 0.3415 | **0.4840** | `+0.1425` |
| `invoice_date` | 147 | 0.8515 | 0.5850 | 0.6935 | 0.8603 | 0.7959 | **0.8269** | `+0.1334` | 0.5726 | **0.7633** | `+0.1907` |
| `due_date` | 27 | 0.8333 | 0.5556 | **0.6667** | 0.7895 | 0.5556 | 0.6522 | `-0.0145` | 0.4000 | **0.6087** | `+0.2087` |
| `total_amount` | 96 | 0.6308 | 0.4271 | 0.5093 | 0.6111 | 0.5729 | **0.5914** | `+0.0821` | 0.4472 | **0.5161** | `+0.0689` |
| `total_tax` | 33 | 0.2857 | 0.1212 | 0.1702 | 0.3488 | 0.4545 | **0.3947** | `+0.2245` | 0.1277 | **0.3684** | `+0.2407` |
| `amount_due` | 57 | 0.7442 | 0.5614 | 0.6400 | 0.7143 | 0.7018 | **0.7080** | `+0.0680` | 0.6000 | **0.6726** | `+0.0726` |

## 3. Separate Development vs. Test Summary

| Split | Approach | Micro Value F1 | Micro Joint F1 | Gain vs. Baseline (Val / Joint) |
| --- | --- | ---: | ---: | --- |
| Dev (200 docs) | Baseline | 0.6105 | 0.5614 | — |
| Dev (200 docs) | Final | 0.7314 | 0.6802 | `+0.1209` / `+0.1188` |
| Test (150 docs) | Baseline | 0.5431 | 0.4510 | — |
| Test (150 docs) | Final | 0.6457 | 0.5888 | **`+0.1026` / `+0.1378`** |

The dev-driven improvements generalized strongly to unseen test documents — especially on **Joint (value + page + box IoU ≥ 0.50)**, where the gain was even larger on test (`+0.1378`) than on dev (`+0.1188`).

## 4. What Helped, What Hurt, and Recommendations

- **What helped most:**
  1. Whitespace- & OCR-typo-tolerant key matching (`INVOICEDATE`, `PAYMENIDUEDATE`, `TOTALARIOUNTDUE`) recovered a large share of missed fields without hurting overall value precision (`0.6667 → 0.6584`).
  2. Page-1 preference and tighter inline value sub-boxes dramatically boosted **Joint IoU ≥ 0.50 F1** across **every single field** (e.g., `due_date`: `0.4000 → 0.6087`, `invoice_date`: `0.5726 → 0.7633`, `total_tax`: `0.1277 → 0.3684`).
  3. Wider right-aligned horizontal search and integer `$` matching improved `total_amount` and `amount_due` recall.
- **Honest trade-off:**
  - `due_date` Value F1 dipped slightly (`0.6667 → 0.6522` on small support `n=27`) due to slightly looser key matching producing a few extra false positives — though Joint F1 jumped `+0.2087`.
  - `total_tax` improved massively (`0.1702 → 0.3947` Val F1) but remains noisy on historical scans.
- **Where proposals are useful today:** `invoice_date` (`0.8269` Val F1 / `0.7633` Joint F1) and `amount_due` (`0.7080` Val F1 / `0.6726` Joint F1) are strong pre-annotation candidates that save significant reviewer time.
- **Where manual review remains necessary:** `total_tax` (`0.3947` Val F1), `invoice_number` (`0.5409` Val F1 — frequent OCR misreads / competing header IDs), and `total_amount` (`0.5914` Val F1 — multi-row tables / repeated amounts).
- **What to try next (future work, not run on test):**
  1. A small fine-tuned layout-aware model (≤ 4B params, e.g., LayoutLMv3-base ~125M params or Qwen2.5-VL-3B-Instruct) on the 200 dev docs + Label Studio corrections to reduce `invoice_number` and `total_tax` errors.
  2. Deskewing / adaptive binarization before OCR on low-contrast scans to reduce `near_miss_ocr`.
  3. Confidence calibration so high-confidence `invoice_date` / `amount_due` proposals can be fast-tracked while low-confidence `total_tax` proposals are flagged for review.

## 5. Exact Scoring Commands

```bash
uv run python -m src.evaluate --split test \
  --extractions data/test/baseline/extractions.jsonl \
  --proposals data/test/baseline/proposals.jsonl \
  --out-metrics reports/test_baseline_metrics.json \
  --out-disagreements reports/test_baseline_disagreements.jsonl

uv run python -m src.evaluate --split test \
  --extractions data/test/final/extractions.jsonl \
  --proposals data/test/final/proposals.jsonl \
  --out-metrics reports/test_final_metrics.json \
  --out-disagreements reports/test_final_disagreements.jsonl
```
