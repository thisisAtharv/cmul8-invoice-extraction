# Label Studio Human-Review Guide (10-Doc Dev Subset)

Offline integration only — do **not** commit Label Studio's source code into this repository.

## 1. Start Label Studio Locally (Serving Rendered Dev PNGs)

Install Label Studio separately (e.g., `uv tool install label-studio` or in a separate venv), then launch it pointing at `data/`:

```powershell
$env:LABEL_STUDIO_LOCAL_FILES_SERVING_ENABLED="true"
$env:LABEL_STUDIO_LOCAL_FILES_DOCUMENT_ROOT="C:\MERN\cmul8-invoice-workspace\cmul8-invoice-extraction\data"
label-studio start
```

## 2. Configure Project & Import Proposals

1. Create a new project in the Label Studio UI (e.g. `CMUL8 Dev Review`).
2. **Settings → Labeling Interface → Code**: paste [label_config.xml](label_config.xml) and click **Save**.
3. **Settings → Cloud Storage → Add Source Storage** (optional check): Local Files pointing to `C:\MERN\cmul8-invoice-workspace\cmul8-invoice-extraction\data\rendered`.
4. Click **Import** and upload [tasks_import.json](tasks_import.json) (10 pre-annotated dev tasks).

## 3. Perform the 4 Required Reviewer Actions & Save Screenshots

Save captioned PNG screenshots under `evidence/label_studio/screenshots/` (allowed by `.gitignore`):

| Action | Suggested Task (`doc_id`) | What to Do in Label Studio | Screenshot Filename |
| --- | --- | --- | --- |
| **Proposals loaded** | `fhfy0085` | Confirm proposals overlay cleanly on the scan | `01_fhfy0085_proposals_loaded.png` |
| **Accept** | `fhfy0085` or `frkk0024` | Verify accurate boxes/values and click **Submit** | `02_fhfy0085_accept.png` |
| **Reject / remove** | `ffpm0094` or `ffyb0108` | Delete the spurious/wrong proposal region, then **Submit** | `03_ffpm0094_reject.png` |
| **Edit value / box** | `fgwd0023` (box) / `fspb0030` (value) | Adjust the box bounds or fix the text in `TextArea`, then **Submit** | `04_fgwd0023_edit_box.png` / `05_fspb0030_edit_value.png` |
| **Add missed field** | `fmjb0108` | Draw a new box for missed `total_amount`/`amount_due`, enter value, **Submit** | `06_fmjb0108_add_missed.png` |

## 4. Export Reviewed Annotations & Generate Change Log

1. In Label Studio, click **Export → JSON** and save the file to:
   `evidence/label_studio/reviewed_export.json`
2. Validate the export and generate `evidence/label_studio/review_changes.jsonl`:

```powershell
uv run python -m src.validate ls-export evidence/label_studio/reviewed_export.json
uv run python -m src.label_studio diff-review `
  --import-tasks evidence/label_studio/tasks_import.json `
  --reviewed-export evidence/label_studio/reviewed_export.json `
  --out-changes evidence/label_studio/review_changes.jsonl
uv run python -m src.validate review-changes evidence/label_studio/review_changes.jsonl
```
