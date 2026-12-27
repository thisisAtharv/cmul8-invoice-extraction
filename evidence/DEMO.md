# 15-Minute Zoom Demonstration Outline

- **Recording link:** `<PASTE ACCESSIBLE ZOOM RECORDING LINK HERE>`
- **Format reminder:** Record with **both camera and shared screen visible**. Navigate the actual repository, files, and outputs — do **not** read from a prepared script.

## Timestamped Outline

| Timestamp | Topic | Files / Views to Show |
| --- | --- | --- |
| `00:00 – 01:30` | Problem overview, constraints (≤4B params, no paid APIs, local RTX 4060 Ti), and repository layout | `README.md`, `PROCESS.md` |
| `01:30 – 03:00` | Frozen 200 / 150 split manifest, prefix grouping (`nsjj*`), SHA-256 enforcement & unit tests | `data/split_manifest.json`, `src/split.py`, `tests/test_split.py` |
| `03:00 – 04:30` | Data contracts, 6 chosen fields (and why `amount_due` was added after dev exploration), validator CLI | `DATA_CONTRACTS.md`, `artifacts/chosen_fields.json`, `schemas/`, `src/validate.py` |
| `04:30 – 06:30` | Dev exploration & error analysis (216/240 missed baseline fields were readable in OCR!) | `notebooks/01_dev_exploration.py`, `notebooks/02_dev_error_analysis.py`, `reports/dev_error_analysis_summary.json` |
| `06:30 – 08:30` | OCR baseline vs. improved extractor code & dev comparison (`+0.1209` Val F1 / `+0.1188` Joint F1) | `src/ocr_baseline.py`, `src/improved_extractor.py`, `reports/dev_baseline_metrics.json`, `reports/dev_improved_metrics.json` |
| `08:30 – 11:00` | Label Studio workflow: config, import tasks, real review actions (`accept`, `edit_box`, `reject`, `add`), screenshots, and change log | `evidence/label_studio/label_config.xml`, `tasks_import.json`, `reviewed_export.json`, `review_changes.jsonl`, `screenshots/` |
| `11:00 – 13:30` | Frozen commit `5977c05`, final 150-doc test results (`+0.1026` Val F1 / `+0.1378` Joint F1), disagreements, and honest trade-offs (`due_date`, `total_tax`) | `reports/TEST_COMPARISON.md`, `data/test/final/extractions.jsonl`, `reports/test_final_disagreements.jsonl` |
| `13:30 – 15:00` | Coding-agent use, honest limitations, where proposals help vs. manual review, and next steps | `PROCESS.md`, `agent_traces/` (if exported) |
