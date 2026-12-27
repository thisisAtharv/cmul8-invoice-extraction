# CMUL8 Invoice Understanding & Extraction

Invoice understanding and extraction system built on the Salesforce **INV-CDIP** labeled dataset (350 documents), featuring a frozen 200/150 dev/test split, grounded pixel bounding-box proposals, Label Studio human-review workflow, and held-out comparison of an OCR baseline vs. an improved extractor.

- **Frozen split manifest:** [data/split_manifest.json](data/split_manifest.json) (`file_sha256: ba515a61eef5d37428e0af908ac95f9d012602e2838a60825198cc3a2494b19f`)
- **Frozen solution commit (pre-test):** **`5977c05`** (`5977c051f72a1cfadeb001c2654690d37ed7a2b4`)

---

## Final Test Results (150 Unseen Test Docs, 238 Pages)

| Metric | Baseline (`rapidocr_ppocrv4_rules_v1`) | Final (`rapidocr_ppocrv4_improved_v1`) | Delta |
| --- | ---: | ---: | ---: |
| **Micro Value-Only P / R / F1** | `0.6667 / 0.4582 / 0.5431` | `0.6584 / 0.6335 / 0.6457` | **`+0.1026 F1`** |
| **Micro Joint (IoU ≥ 0.50) P / R / F1** | `0.5536 / 0.3805 / 0.4510` | `0.6004 / 0.5777 / 0.5888` | **`+0.1378 F1`** |
| Correct Value TPs / Joint TPs | `230 / 191` | `318 / 290` | **`+88 / +99`** |

Full per-field metrics, dev vs. test separation, failure modes, and recommendations are in [reports/TEST_COMPARISON.md](reports/TEST_COMPARISON.md).

---

## Chosen Fields (6)

Locked in [artifacts/chosen_fields.json](artifacts/chosen_fields.json):

- `invoice_number` (INV-CDIP: `Invoice_number`)
- `invoice_date` (INV-CDIP: `Invoice_date`)
- `due_date` (INV-CDIP: `due_date`)
- `total_amount` (INV-CDIP: `total_amount`)
- `total_tax` (INV-CDIP: `total_tax_amount`)
- `amount_due` (INV-CDIP: `amount_due` — added after 200-doc dev exploration showed `90/200 = 45.0%` coverage)

`purchase_order_number` remains excluded (`23.0%` dev coverage).

---

## Deliverables & Key Links

- **Engineering log:** [PROCESS.md](PROCESS.md)
- **Data contracts & schemas:** [DATA_CONTRACTS.md](DATA_CONTRACTS.md) · [schemas/](schemas/) · [src/validate.py](src/validate.py)
- **Jupytext explorations (`.py` with `# %%`):**
  - [notebooks/01_dev_exploration.py](notebooks/01_dev_exploration.py) (7-field coverage, cues, quirks on 200 dev docs)
  - [notebooks/02_dev_error_analysis.py](notebooks/02_dev_error_analysis.py) (recoverability & rule-miss diagnosis)
- **Saved outputs (strictly separated):**
  - Dev baseline: [data/dev/baseline_extractions.jsonl](data/dev/baseline_extractions.jsonl) · [data/dev/baseline_proposals.jsonl](data/dev/baseline_proposals.jsonl)
  - Dev improved: [data/dev/improved_extractions.jsonl](data/dev/improved_extractions.jsonl) · [data/dev/improved_proposals.jsonl](data/dev/improved_proposals.jsonl)
  - Test baseline: [data/test/baseline/extractions.jsonl](data/test/baseline/extractions.jsonl) · [data/test/baseline/proposals.jsonl](data/test/baseline/proposals.jsonl)
  - Test final: [data/test/final/extractions.jsonl](data/test/final/extractions.jsonl) · [data/test/final/proposals.jsonl](data/test/final/proposals.jsonl)
- **Reports & metrics:**
  - [reports/TEST_COMPARISON.md](reports/TEST_COMPARISON.md)
  - [reports/dev_exploration_summary.json](reports/dev_exploration_summary.json) · [reports/dev_error_analysis_summary.json](reports/dev_error_analysis_summary.json)
  - [reports/dev_baseline_metrics.json](reports/dev_baseline_metrics.json) · [reports/dev_improved_metrics.json](reports/dev_improved_metrics.json)
  - [reports/test_baseline_metrics.json](reports/test_baseline_metrics.json) · [reports/test_baseline_disagreements.jsonl](reports/test_baseline_disagreements.jsonl)
  - [reports/test_final_metrics.json](reports/test_final_metrics.json) · [reports/test_final_disagreements.jsonl](reports/test_final_disagreements.jsonl)
- **Label Studio evidence (dev subset):**
  - Config & guide: [evidence/label_studio/label_config.xml](evidence/label_studio/label_config.xml) · [evidence/label_studio/REVIEW_GUIDE.md](evidence/label_studio/REVIEW_GUIDE.md)
  - Subset & import tasks: [evidence/label_studio/subset_manifest.json](evidence/label_studio/subset_manifest.json) · [evidence/label_studio/tasks_import.json](evidence/label_studio/tasks_import.json)
  - Reviewed export & change log: [evidence/label_studio/reviewed_export.json](evidence/label_studio/reviewed_export.json) · [evidence/label_studio/review_changes.jsonl](evidence/label_studio/review_changes.jsonl) (`accept: 12`, `edit_box: 2`, `reject: 1`, `add: 1`)
  - Screenshots (6 captioned PNGs): [evidence/label_studio/screenshots/](evidence/label_studio/screenshots/)
- **Demo outline & recording link:** [evidence/DEMO.md](evidence/DEMO.md)
- **Coding-agent traces (redacted JSONL):** [agent_traces/README.md](agent_traces/README.md) · [agent_traces/session_01_antigravity.jsonl](agent_traces/session_01_antigravity.jsonl)

---

## Setup & Commands

Requires Python 3.12+ and [`uv`](https://docs.astral.sh/uv/). Raw PDFs (`data/raw/`) and rendered PNGs (`data/rendered/`) are **gitignored** and never committed.

```bash
# Install locked environment
uv sync --locked

# Run unit tests & lint
uv run pytest -v
uv run ruff check src tests notebooks

# Verify frozen split manifest integrity (200 dev / 150 test, zero overlap)
uv run python -m src.split verify --manifest data/split_manifest.json

# Validate outputs against JSON Schemas
uv run python -m src.validate extraction data/test/final/extractions.jsonl
uv run python -m src.validate proposals data/test/final/proposals.jsonl
uv run python -m src.validate ls-import evidence/label_studio/tasks_import.json
uv run python -m src.validate ls-export evidence/label_studio/reviewed_export.json
uv run python -m src.validate review-changes evidence/label_studio/review_changes.jsonl

# Re-run scoring without re-running inference
uv run python -m src.evaluate --split test \
  --extractions data/test/final/extractions.jsonl \
  --proposals data/test/final/proposals.jsonl \
  --out-metrics reports/test_final_metrics.json \
  --out-disagreements reports/test_final_disagreements.jsonl
```

## Hardware & Model Disclosure

- Developed locally on Python `3.12.16` (Windows), NVIDIA GeForce RTX 4060 Ti (8 GB VRAM).
- **OCR engine:** `rapidocr-onnxruntime==1.4.4` (PP-OCRv4 ONNX models, Apache-2.0 license, <10M total parameters, ~15 MB, CPU-only, 0 MiB GPU memory).
- **No paid APIs or external LLM credits** were used to process documents.
