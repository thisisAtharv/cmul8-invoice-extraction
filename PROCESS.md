# PROCESS.md

Daily engineering log for the CMUL8 AI Engineer Assignment (Invoice Understanding and Extraction on INV-CDIP).

---

## Day 1 — 2026-12-27

**Time spent:** In progress (~0.5h so far)

### Plan
1. Inspect assignment requirements, workspace layout, and INV-CDIP dataset structure.
2. Fix repository hygiene (`.gitignore`, `uv` dependencies, `pyproject.toml`, initial docs).
3. Lock initial 5 core fields in `artifacts/chosen_fields.json`.
4. Declare, build, and freeze the 200 dev / 150 test split manifest using only non-value metadata (no peeking at test annotation values).
5. Add unit tests for the split manifest and enforcement helpers.
6. Commit clean baseline repository state.

### Achievements
- Audited `CMUL8-AI-Engineering-Assignment.pdf` and captured all requirements (200/150 frozen split, ≥5 fields, ≤4B param local models only, no paid APIs, Jupytext `.py` notebooks, Label Studio review evidence, separate OCR baseline vs improved evaluation, honest logging).
- Verified hardware & environment: Python `3.12.16` (`.venv`), `uv 0.14.0`, `git 2.49.0`, NVIDIA GeForce RTX 4060 Ti (8 GB VRAM).
- Confirmed 350 unique document IDs in `inv-cdip-source/test_set.txt` matching 350 JSON files in `inv-cdip-source/annotation/`.
- Fixed malformed `.gitignore` (previously contained PowerShell here-string wrapper text) and ensured raw PDFs/images, caches, and `.ipynb` files are ignored.
- Installed core packages (`pydantic`, `jsonschema`, `pillow`) and dev tools (`pytest`, `ruff`) via `uv`.
- Locked initial 5 core fields in `artifacts/chosen_fields.json`: `invoice_number`, `invoice_date`, `due_date`, `total_amount`, `total_tax`.

### Observations & Decisions
- **Schema check (single sample `ffcy0002.json` only):** `image_dims` is stored as a string (`"[2100, 1600, 1]"` -> `[height, width, channels]`). `Fields` holds `key`/`value` objects with `label`, `tag`, and `bbox` (`xmin, ymin, xmax, ymax`).
- **Non-value metadata pass over all 350 docs** (without reading any field text/values):
  - 349 unique 4-character ID prefixes; one prefix (`nsjj`) appears twice and will be grouped together in the split.
  - 138 unique `image_dims` values; top 5 cover 150/350 documents (55, 53, 20, 12, 10).
  - Field count per document ranges from 1 to 6 (most have 3 or 4 fields).
- **Split strategy:** Stratified deterministic split grouped by 4-character ID prefix and stratified by `image_dims` bucket (top scan-resolution clusters balanced between 200 dev and 150 test; fixed seed `42`).
- **Field scope:** Starting with 5 core fields for cleaner error analysis and faster Label Studio review; will only add `amount_due` or `purchase_order_number` if 200-doc dev inspection shows strong ground-truth coverage.
- **Note on PDF acquisition:** `inv-cdip-source/download_data.py` contains `URL_root = '<placeholder>'`; PDFs are not yet downloaded. They will be fetched into gitignored `data/raw/`.

- Built and verified frozen split manifest `data/split_manifest.json` (200 dev / 150 test, total 350, `nsjj` pair kept together):
  - `content_sha256`: `8b5df778abef3134b24eec0ce14ed341bd795160984150b3f86a939d15d29b47`
  - `file_sha256`: `ba515a61eef5d37428e0af908ac95f9d012602e2838a60825198cc3a2494b19f`
- Added `tests/test_split.py` (6/6 passing) and verified with `ruff`.

- Created JSON Schemas under `schemas/` (`extraction_record`, `grounded_proposal`, `label_studio_task`, `label_studio_export`, `review_change`), `DATA_CONTRACTS.md`, `src/validate.py`, and `tests/test_contracts.py`.
- Installed `httpx` and `pypdfium2` via `uv`.
- Implemented `src/download_pdfs.py` (downloads PDFs to gitignored `data/raw/`, renders all pages via `pypdfium2` to gitignored `data/rendered/`, checks page 1 dims against `image_dims` without reading field values, logs every attempt to `data/raw/download_log.jsonl`).
- All 11 unit tests pass (`pytest -v`) and `ruff check src tests` is clean.
- Ran 5-doc dev-split smoke test (`ffpm0094`, `ffyb0108`, `fgwd0023`, `fhfy0085`, `fjmp0115`):
  - **Result:** `attempted=5 ok=0 failed=5 dims_match=0/0`
  - **Error on all 5:** `ConnectError: [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: certificate has expired (_ssl.c:1011)` (likely caused by local system clock `2026-12-27` exceeding the server TLS certificate expiry; TLS verification was intentionally **not** disabled).
- Probed alternate official UCSF IDL endpoints (with SSL verification strictly enabled and without modifying the system clock):
  - `http://download.industrydocuments.ucsf.edu/...`: HTTP 403
  - `https://www.industrydocuments.ucsf.edu/docs/<id>`: HTTP 200 (HTML viewer page)
  - `https://ucsf-idl-dataset.s3.amazonaws.com/{a}/{b}/{c}/{d}/{id}/{id}.pdf` (official AWS Open Data mirror): **HTTP 200, `application/pdf`**
- Updated `src/download_pdfs.py` to use `https://ucsf-idl-dataset.s3.amazonaws.com` and re-ran the 5-doc dev smoke test:
  - **Result:** `attempted=5 ok=5 failed=0 dims_match=5/5` (all 5 rendered page-1 PNGs at 200 DPI match INV-CDIP `image_dims` pixel-for-pixel, including 7-page doc `fjmp0115`).
- Completed bulk download & rendering of all 350 PDFs into gitignored `data/raw/` and `data/rendered/` (3m56s, SSL strictly verified):
  - **Result:** `attempted=350 ok=350 failed=0`
  - **Total pages rendered:** `541` (`74` multi-page documents)
  - **Dimension check (page 1 vs INV-CDIP `image_dims`):** `290/350` exact match; remaining `60/350` differ by **at most 1 pixel** (rounding difference between `pypdfium2` and `poppler` at 200 DPI).

- Created and ran Jupytext percent-format dev-only exploration script `notebooks/01_dev_exploration.py` (strictly 200 dev IDs, zero test IDs/annotations accessed; aggregate stats saved to `reports/dev_exploration_summary.json`).
  - **Caught & fixed raw INV-CDIP label mismatch** in `artifacts/chosen_fields.json` and `DATA_CONTRACTS.md`: actual raw labels are `total_amount` (not `Total_amount`), `due_date` (not `Due_date`), and `total_tax_amount` (not `Total_tax`).
  - **Dev coverage (200 docs):** `invoice_date` 196 (98.0%), `invoice_number` 195 (97.5%), `total_amount` 127 (63.5%), `amount_due` 90 (45.0%), `purchase_order_number` 46 (23.0%), `total_tax` 40 (20.0%), `due_date` 28 (14.0%).
  - **Multi-page (dev):** 160 single-page, 40 multi-page (20%), 303 total dev pages (max 13 pages).
  - **Repeated/empty values:** 0 repeated occurrences per field within the same doc; 0 empty annotation values; 15 docs share exact text `amount_due == total_amount`.
  - **Null key labels:** 15 `invoice_date`, 5 `total_amount`, 1 `total_tax` have no explicit key text (pure keyword rules alone will miss some of these).
  - **Formatting quirks:** historical 2-digit years (`MM/DD/YY`: 110/196 `invoice_date`, 14/28 `due_date` — must map to 19xx, not 20xx), OCR-like spacing (`$1, 000.00`, `MAR25/85`), trailing single decimals (`48.1`, `112.0`), tax suffix (`10.00T`), leading dot (`.00`, `$ .00`).
  - Kept the 5 locked fields for now; flagged `amount_due` (45.0% dev coverage) as a potential addition to confirm before Step 6.

- Committed Step 5 (`01d69fd`).
- Evidence-driven field update: added `amount_due` (**6 fields total**) to `artifacts/chosen_fields.json`, `schemas/`, `DATA_CONTRACTS.md`, and `tests/test_contracts.py` based on 90/200 (45.0%) dev coverage.
- Installed `rapidocr-onnxruntime==1.4.4` (PP-OCRv4 ONNX models, Apache-2.0, <10M total params, CPU local) and `numpy`.
- Built `src/normalize.py`, `src/evaluate.py`, `src/ocr_baseline.py`, and `tests/test_evaluate.py` (16/16 tests pass, `ruff` clean).
- Ran **Step 6 OCR baseline** (`rapidocr_ppocrv4_rules_v1`) on **all 200 dev docs (303 pages)** with raw OCR cached in gitignored `data/raw/ocr_cache_rapidocr/`:
  - **Runtime:** `1072.09s` (~17m52s on CPU); `attempted=200 completed=200 failed=0 proposals=617`.
  - **Validation:** `data/dev/baseline_extractions.jsonl` (200 records) and `data/dev/baseline_proposals.jsonl` (617 records) both **VALID**.
  - **Micro Value-Only:** `P=0.7500 R=0.5148 F1=0.6105` (`TP=348 FP=116 FN=328`)
  - **Micro Joint (Value + Page + IoU ≥ 0.50):** `P=0.6897 R=0.4734 F1=0.5614` (`TP=320 FP=144 FN=356`)
  - **Per-field (Val P / R / F1 | Joint F1):**
    - `invoice_number` (195): `0.6818 / 0.5385 / 0.6017 | 0.5330`
    - `invoice_date` (196): `0.8906 / 0.5816 / 0.7037 | 0.6481`
    - `due_date` (28): `0.6190 / 0.4643 / 0.5306 | 0.4490`
    - `total_amount` (127): `0.6625 / 0.4173 / 0.5121 | 0.4734`
    - `total_tax` (40): `0.6000 / 0.3000 / 0.4000 | 0.4000`
    - `amount_due` (90): `0.8361 / 0.5667 / 0.6755 | 0.6623`
  - **Top failure modes (dev baseline):**
    - `missed_fn` dominates: 240 docs/field instances (`invoice_date` 69, `total_amount` 63, `invoice_number` 42, `amount_due` 31, `total_tax` 25, `due_date` 10).
    - `wrong_value`: 53 (`invoice_number` 37, `total_amount` 8).
    - `near_miss_ocr`: 29 (`invoice_number` 11, `invoice_date` 9, `amount_due` 5, `total_amount` 3, `due_date` 1).
    - `wrong_box_only` (IoU < 0.50): 28 (`invoice_number` 12, `invoice_date` 9, `total_amount` 4, `due_date` 2, `amount_due` 1).
    - `spurious_fp`: 28 (`total_amount` 16, `total_tax` 5, `due_date` 3, `amount_due` 2, `invoice_number` 1, `invoice_date` 1).

- Committed Step 6 (`716992d`).
- Created and ran Jupytext error-analysis notebook `notebooks/02_dev_error_analysis.py` (dev split only; saved `reports/dev_error_analysis_summary.json`):
  - **Crucial finding:** **216 / 240 (90.0%)** baseline `missed_fn` errors were actually readable inside RapidOCR's page-1 output (`in_ocr_rule_miss`): `invoice_number` 40/42, `invoice_date` 57/69, `due_date` 9/10, `total_amount` 59/63, `total_tax` 23/25, `amount_due` 28/31.
  - Root causes identified: concatenated/OCR-typo keys (`INVOICEDATE`, `PAYMENIDUEDATE`, `TOTALARIOUNTDUE`, `Amgunt due`), missing integer dollar amounts (`$11,500`), narrow horizontal search for right-aligned totals, unkeyed `invoice_date` headers (13 `<NULL_KEY>` misses), and slight sub-box whitespace slop.
- Built `src/improved_extractor.py` (`rapidocr_ppocrv4_improved_v1`) reusing the exact same RapidOCR (PP-OCRv4 ONNX) detections for a fair apples-to-apples comparison.
- Ran on **all 200 dev docs (303 pages)** in **`0.82s`** (cached OCR; `attempted=200 completed=200 failed=0 proposals=1014`). Both JSONL outputs **VALID**.
  - **Micro Value-Only:** `P=0.7443 R=0.7189 F1=0.7314` (`TP=486 FP=167 FN=190`) — **+0.1209 F1** vs baseline (`0.6105`)!
  - **Micro Joint (Value + Page + IoU ≥ 0.50):** `P=0.6922 R=0.6686 F1=0.6802` (`TP=452 FP=201 FN=224`) — **+0.1188 F1** vs baseline (`0.5614`)!
  - **Per-field deltas (Val F1 / Joint F1):**
    - `invoice_number`: `0.6017 → 0.7177 (+0.1160)` | `0.5330 → 0.6544 (+0.1214)`
    - `invoice_date`: `0.7037 → 0.8435 (+0.1398)` | `0.6481 → 0.8117 (+0.1636)`
    - `due_date`: `0.5306 → 0.6909 (+0.1603)` | `0.4490 → 0.6545 (+0.2055)`
    - `total_amount`: `0.5121 → 0.6381 (+0.1260)` | `0.4734 → 0.5603 (+0.0869)`
    - `total_tax`: `0.4000 → 0.5169 (+0.1169)` | `0.4000 → 0.4494 (+0.0494)` *(precision dropped `0.6000 → 0.4694` while recall nearly doubled `0.3000 → 0.5750`)*
    - `amount_due`: `0.6755 → 0.7791 (+0.1036)` | `0.6623 → 0.7558 (+0.0935)`

- Committed Step 7 (`624de21`).
- Built **Step 8 Label Studio integration** (offline; no Label Studio source bundled):
  - `evidence/label_studio/label_config.xml` (6-field `<RectangleLabels>` + per-region editable `<TextArea>`).
  - `src/label_studio.py` (`export-tasks` and `diff-review` CLIs; pixel ↔ % coordinate conversion) + `tests/test_label_studio.py` (18/18 pytest tests pass, `ruff` clean).
  - Generated `evidence/label_studio/tasks_import.json` (10 varied dev docs covering accept, edit_box, edit_value, reject, add missed field, and multi-page) + `evidence/label_studio/subset_manifest.json` + `evidence/label_studio/REVIEW_GUIDE.md`.
  - Validated: `uv run python -m src.validate ls-import evidence/label_studio/tasks_import.json` → **VALID (10 records)**.
  - Completed human review in Label Studio UI on 5 tasks (`reviewed_export.json`, **VALID**) and generated `evidence/label_studio/review_changes.jsonl` (**16 audit records, VALID**):
    - Reviewer actions: `accept: 12`, `edit_box: 2`, `reject: 1`, `add: 1`
    - 6 captioned screenshots saved under `evidence/label_studio/screenshots/` (`01_fhfy0085_proposals_loaded.png`, `02_fhfy0085_accept.png`, `03_ffpm0094_reject.png`, `04_fgwd0023_edit_box.png`, `05_fspb0030_edit_value.png`, `06_fmjb0108_add_missed.png`).
  - **Solution freeze:** Commit **`5977c05`** (`5977c051f72a1cfadeb001c2654690d37ed7a2b4`) freezes all extraction code, chosen fields (6 fields), model versions, rules, normalization, and scoring code *before* running any command on the 150-document test split.
- Ran **Step 9 final held-out test evaluation (150 test docs, 238 pages, frozen commit `5977c05`)**:
  - Saved raw predictions first (`data/test/baseline/` and `data/test/final/`) and validated all 4 JSONL files (`VALID`) *before* scoring.
  - Runtime: baseline `868.46s` (238 pages OCR'd + cached), final `0.61s` (reusing cache). Both `150/150` completed, `0` failed, `0 MiB` GPU memory (CPU).
  - **Baseline (`rapidocr_ppocrv4_rules_v1`):**
    - Micro Value-Only: `P=0.6667 R=0.4582 F1=0.5431` (`TP=230 FP=115 FN=272`)
    - Micro Joint IoU ≥ 0.50: `P=0.5536 R=0.3805 F1=0.4510` (`TP=191 FP=154 FN=311`)
  - **Final (`rapidocr_ppocrv4_improved_v1`):**
    - Micro Value-Only: `P=0.6584 R=0.6335 F1=0.6457` (`TP=318 FP=165 FN=184`) — **`+0.1026 F1` (+88 TP)**
    - Micro Joint IoU ≥ 0.50: `P=0.6004 R=0.5777 F1=0.5888` (`TP=290 FP=193 FN=212`) — **`+0.1378 F1` (+99 TP)**
  - Wrote `reports/TEST_COMPARISON.md`, `evidence/DEMO.md`, and updated `README.md` with links to all deliverables.
  - Zero code/rule/threshold changes made after commit `5977c05`.

### Blockers
- None. Only remaining manual step for final submission is recording the 15-minute Zoom walkthrough and pasting the link into `evidence/DEMO.md` (and pushing to a public GitHub repo).

### Next Steps
- Record 15-minute Zoom demo (camera + screen visible, unscripted) and add link to `evidence/DEMO.md`.
- Export actual coding-agent session JSONL trace(s) to `agent_traces/` (redacted) if submitting agent traces.
- Push repository to public GitHub (confirming no raw PDFs/images or credentials are included).
