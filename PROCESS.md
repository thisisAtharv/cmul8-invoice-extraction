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

### Blockers
- `tesseract` and `pdftoppm` are not currently on PATH (Python alternatives such as `pypdfium2`/`pymupdf` and local OCR engines will be evaluated during setup).
- Raw PDF acquisition from UCSF Industry Documents Library is pending.

### Next Steps
- Build and freeze `data/split_manifest.json` with SHA-256 hash and `tests/test_split.py`.
- Commit clean initial repository state.
- Proceed to Step 3: Data Contracts (`DATA_CONTRACTS.md`, JSON Schemas, validator CLI + tests) and Step 4: PDF acquisition.
