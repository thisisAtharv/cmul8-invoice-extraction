# Demonstration Video & Walkthrough Outline

- **Recording link:** https://drive.google.com/file/d/1jvTfjP0zbeHFB9Z3A6ol5-m3E2eMZkRC/view?usp=sharing
- **Duration:** `12:03`
- **Format:** Desktop screen share + webcam visible.
- **Note:** Verify the Google Drive sharing permission is set to **"Anyone with the link can view"** before submitting.

## Timestamped Outline

| Timestamp | Topic | Files / Views Shown |
| --- | --- | --- |
| `00:00 – 01:15` | Introduction and repository overview (`src/`, `data/`, `evidence/`, `reports/`) | `cmul8-invoice-extraction/` explorer |
| `01:15 – 02:45` | 6-field extraction pipeline (`invoice_number`, `invoice_date`, `due_date`, `total_amount`, `total_tax`, `amount_due`): OCR baseline vs. improved extractor & pre-scoring schema validation | `src/ocr_baseline.py`, `src/improved_extractor.py` |
| `02:45 – 06:30` | Label Studio dev review: 6 screenshots (`fhfy0085` loaded & accept, `ffpm0094` reject, `fgwd0023` edit box, `fspb0030` edit value, `fmjb0108` add missed) and 16 validated change records (`12` accept, `2` edit_box, `1` reject, `1` add) across 5 reviewed tasks | `evidence/label_studio/screenshots/`, `reviewed_export.json`, `review_changes.jsonl` |
| `06:30 – 07:45` | Step 8 pre-test solution freeze at commit `5977c05` (no code, rule, schema, or threshold changes after freeze) | `PROCESS.md` |
| `07:45 – 09:45` | Step 9 held-out test comparison on 150 test docs (238 pages, 0 failed) committed at `b6777fe`: Value F1 `0.5431 → 0.6457` (`+0.1026`), Joint IoU ≥ 0.50 F1 `0.4510 → 0.5888` (`+0.1378`), and per-field breakdown including `due_date` trade-off | `reports/TEST_COMPARISON.md` |
| `09:45 – 10:45` | Documentation, links, `ruff`/`pytest` status, and final commit overview | `README.md`, `evidence/DEMO.md` |
| `10:45 – 12:03` | Wrap-up, future improvements (Label Studio inline text binding for newly added boxes, multi-line tax & `due_date` edge cases), and coding-agent use disclosure | `agent_traces/` |

## Coding-Agent Use Disclosure

- **Google Antigravity** assisted with code scaffolding, running validation/scoring commands, and drafting reports/logs.
- **Manual work:** Label Studio human review, capturing the 6 review screenshots, freeze verification, and final review.
- Redacted real session traces are committed under [agent_traces/](../agent_traces/README.md).
