# DATA_CONTRACTS.md

Defines every data format, coordinate convention, schema file, and validation command used in this repository.

## 1. Chosen Fields

Locked in [artifacts/chosen_fields.json](artifacts/chosen_fields.json):

| Canonical Field Name | INV-CDIP Source Label | Description |
| --- | --- | --- |
| `invoice_number` | `Invoice_number` | Invoice identifier string |
| `invoice_date` | `Invoice_date` | Date issued (`YYYY-MM-DD` when normalized) |
| `due_date` | `due_date` | Payment due date (`YYYY-MM-DD` when normalized) |
| `total_amount` | `total_amount` | Invoice total amount (decimal string, e.g. `"110.00"`) |
| `total_tax` | `total_tax_amount` | Total tax amount (decimal string, e.g. `"10.00"`) |
| `amount_due` | `amount_due` | Amount due (decimal string, e.g. `"110.00"`) |

*(Note: `amount_due` was added after 200-doc dev exploration showed 90/200 = 45.0% coverage. `purchase_order_number` remains excluded at 23.0% dev coverage.)*

## 2. Coordinate Conventions

- **Pages:** 1-indexed (`page = 1` for the first page of a PDF).
- **Grounded proposal box:** `[x1, y1, x2, y2]` in **rendered page-image pixels**, where `(0, 0)` is the top-left corner, `0 <= x1 < x2 <= page_width`, and `0 <= y1 < y2 <= page_height`.
- **INV-CDIP reference JSON:** `image_dims` is stored as a string `"[height, width, channels]"`. Each field bbox is `{xmin, ymin, xmax, ymax}` in reference image pixels -> converted directly to `[xmin, ymin, xmax, ymax]`.
- **Scaling when rendered size differs from `image_dims`:**
  - `scale_x = ref_width / rendered_width`
  - `scale_y = ref_height / rendered_height`
  - `[x1 * scale_x, y1 * scale_y, x2 * scale_x, y2 * scale_y]`
- **Label Studio percentage coordinates (for `rectanglelabels`):**
  - `x = (x1 / page_width) * 100`
  - `y = (y1 / page_height) * 100`
  - `width = ((x2 - x1) / page_width) * 100`
  - `height = ((y2 - y1) / page_height) * 100`
  - Inverse conversion multiplies back by `page_width / 100` and `page_height / 100`.

## 3. Schemas & File Formats

| Format | Schema File | Description |
| --- | --- | --- |
| Extraction JSONL | [schemas/extraction_record.schema.json](schemas/extraction_record.schema.json) | One JSON object per line, one record per PDF. Required keys: `id`, `filename`, `fileurl`, `fields`. All 6 chosen fields present as `string` or `null`. Failed documents retained with `status: "failed"` and `error`. |
| Grounded proposals JSONL | [schemas/grounded_proposal.schema.json](schemas/grounded_proposal.schema.json) | Separate file keeping **all** proposed occurrences with unique `proposal_id`, `doc_id`, `field`, `value`, `page` (1-indexed), `box`, `page_width`, `page_height`, and `model_version`. |
| Label Studio import JSON | [schemas/label_studio_task.schema.json](schemas/label_studio_task.schema.json) | Import-ready array of tasks with `data` (`doc_id`, `page`, `image`, `fileurl`, `page_width`, `page_height`) and `predictions`. |
| Label Studio export JSON | [schemas/label_studio_export.schema.json](schemas/label_studio_export.schema.json) | Exported reviewed tasks containing `id`, `data`, and `annotations`. |
| Review change log JSONL | [schemas/review_change.schema.json](schemas/review_change.schema.json) | One audit record per reviewer action (`accept`, `reject`, `edit_value`, `edit_box`, `edit_both`, `add`), linking `task_id`, `proposal_id` (`null` for `add`), `doc_id`, `page`, `field`, `before`, and `after`. |

## 4. Validation Command

Validate any file against its schema via `src/validate.py`:

```bash
uv run python -m src.validate extraction <path/to/extractions.jsonl>
uv run python -m src.validate proposals <path/to/proposals.jsonl>
uv run python -m src.validate ls-import <path/to/tasks.json>
uv run python -m src.validate ls-export <path/to/reviewed_export.json>
uv run python -m src.validate review-changes <path/to/changes.jsonl>
```

Additional semantic checks enforced beyond JSON Schema:
- **Grounded proposals:** `x1 < x2 <= page_width`, `y1 < y2 <= page_height`, and unique `proposal_id` across the file.
- **Extraction records:** unique `id` across the JSONL file.
- **Review changes:** unique `change_id`; `action == "add"` requires `proposal_id is null` and `before is null` and `after is not null`; `action == "reject"` requires `proposal_id is not null` and `after is null`.

## 5. File Separation

Keep outputs strictly separated:
- `data/split_manifest.json` — frozen 200 dev / 150 test split IDs
- `data/raw/` — downloaded raw PDFs (gitignored)
- `data/rendered/` — rendered page PNGs (gitignored)
- `data/dev/` — development extraction records & proposals (TBD)
- `data/test/baseline/` — frozen OCR baseline test predictions (TBD)
- `data/test/final/` — frozen final approach test predictions (TBD)
- `evidence/label_studio/` — Label Studio config, imports, reviewed exports, change log, screenshots (TBD)
- `reports/` — evaluation metrics, disagreements, comparison report (TBD)
