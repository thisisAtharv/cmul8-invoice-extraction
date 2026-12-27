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

### Blockers
- None currently.

### Next Steps
- **Step 5:** Explore the **200 development documents only** in a Jupytext percent-format script (`notebooks/01_dev_exploration.py`): check field coverage for all 7 INV-CDIP labels (to confirm our 5 core fields), date/amount patterns, repeated values, multi-page invoices, and scan quality.
- **Step 6:** Install a local OCR engine (no paid APIs) and build the OCR baseline + evaluation/scoring module (`src/evaluate.py`).
