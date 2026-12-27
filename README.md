# CMUL8 Invoice Understanding & Extraction

Invoice understanding and extraction system built on the Salesforce **INV-CDIP** labeled dataset (350 documents), featuring a frozen 200/150 dev/test split, grounded bounding-box proposals, Label Studio human-review workflow, and baseline vs. improved evaluation.

> **Status:** Early setup — Step 1 (repo hygiene & config) and Step 2 (frozen 200/150 split). PDF acquisition and modeling are pending.

## Chosen Fields

Initial locked scope: **5 core fields** (see [artifacts/chosen_fields.json](artifacts/chosen_fields.json)):

- `invoice_number`
- `invoice_date`
- `due_date`
- `total_amount`
- `total_tax`

`amount_due` and `purchase_order_number` are excluded for now and will only be added if inspection of the **200-document development split** shows strong ground-truth coverage.

## Repository Organization

```text
cmul8-invoice-extraction/
├── README.md
├── PROCESS.md                # Daily engineering log
├── pyproject.toml            # Python >=3.12 + uv dependencies
├── uv.lock
├── artifacts/
│   └── chosen_fields.json    # Locked target fields & INV-CDIP label map
├── data/
│   └── split_manifest.json   # Frozen 200 dev / 150 test split (committed)
├── src/
│   └── split.py              # Split creation, loading, validation, enforcement
├── tests/
│   └── test_split.py         # Unit tests for frozen split guarantees
├── notebooks/                # Jupytext percent-format .py explorations (TBD)
├── schemas/                  # JSON Schemas (TBD)
├── reports/                  # Evaluation outputs & comparison report (TBD)
├── evidence/                 # Label Studio evidence & DEMO.md (TBD)
└── agent_traces/             # Exported coding-agent JSONL traces (TBD)
```

Raw PDFs and rendered images are stored in `data/raw/` and `data/rendered/`, which are **gitignored** and never committed to public GitHub.

## Setup & Commands

Requires Python 3.12+ and [`uv`](https://docs.astral.sh/uv/).

```bash
# Install locked environment
uv sync --locked

# Run tests
uv run pytest

# Verify frozen split manifest integrity
uv run python -m src.split verify --manifest data/split_manifest.json
```

## Frozen Split Policy

- **Manifest:** `data/split_manifest.json` (200 development / 150 test IDs from `../inv-cdip-source/test_set.txt`).
- **Selection method:** Deterministic grouped stratified split (seed `42`) using only **non-value metadata**:
  - Grouped by 4-character document ID prefix so the duplicate-prefix pair (`nsjj*`) stays in the same split.
  - Stratified by `image_dims` bucket (balancing the most common scan dimensions across dev and test) without reading any annotation field text/values.
- **Enforcement:** Development and evaluation code load `data/split_manifest.json` via `src.split.load_split_ids(...)`, which verifies exact counts (200/150), uniqueness, zero overlap, union = 350, and the manifest's SHA-256 hash.

## Hardware & Compute

- Developed locally on an NVIDIA GeForce RTX 4060 Ti (8 GB VRAM), Python 3.12.16.
- No paid APIs; any models used will be strictly ≤ 4B total parameters.
