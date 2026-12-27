"""Label Studio offline integration: task export & review change-log generator.

Does not bundle Label Studio itself. Converts grounded pixel-coordinate proposals
into Label Studio import tasks (percentage coordinates) and diffs a real reviewed
Label Studio export back into schema-validated ``review_changes.jsonl`` records.
"""

from __future__ import annotations

import argparse
import collections
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.download_pdfs import build_doc_page_url
from src.evaluate import compute_iou, load_jsonl
from src.split import DEFAULT_MANIFEST_PATH, load_split_ids

DEFAULT_PROPOSALS = Path("data/dev/improved_proposals.jsonl")
DEFAULT_EXTRACTIONS = Path("data/dev/improved_extractions.jsonl")
DEFAULT_DISAGREEMENTS = Path("reports/dev_improved_disagreements.jsonl")
DEFAULT_OUT_DIR = Path("evidence/label_studio")
DEFAULT_LOCAL_IMAGE_PREFIX = "/data/local-files/?d=rendered"


def px_box_to_ls_percent(
    box: list[float],
    page_width: int,
    page_height: int,
) -> dict[str, float]:
    """Convert pixel ``[x1, y1, x2, y2]`` to Label Studio ``x, y, width, height`` (%)."""
    x1, y1, x2, y2 = box
    return {
        "x": round((x1 / page_width) * 100.0, 4),
        "y": round((y1 / page_height) * 100.0, 4),
        "width": round(((x2 - x1) / page_width) * 100.0, 4),
        "height": round(((y2 - y1) / page_height) * 100.0, 4),
    }


def ls_percent_to_px_box(
    val: dict[str, Any],
    page_width: int,
    page_height: int,
) -> list[float]:
    """Convert Label Studio percentage box back to pixel ``[x1, y1, x2, y2]``."""
    x1 = (float(val["x"]) / 100.0) * page_width
    y1 = (float(val["y"]) / 100.0) * page_height
    x2 = x1 + (float(val["width"]) / 100.0) * page_width
    y2 = y1 + (float(val["height"]) / 100.0) * page_height
    return [round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)]


def select_varied_dev_subset(
    extractions: list[dict[str, Any]],
    disagreements: list[dict[str, Any]],
    dev_ids: set[str],
    target_count: int = 10,
) -> list[dict[str, Any]]:
    """Deterministically pick a varied dev subset covering all 4 reviewer actions."""
    ext_by_id = {r["id"]: r for r in extractions}
    for doc_id in ext_by_id:
        if doc_id not in dev_ids:
            raise ValueError(f"Split leakage guard: {doc_id!r} is not in frozen dev split.")

    modes_by_doc: dict[str, set[str]] = collections.defaultdict(set)
    fields_by_doc: dict[str, set[str]] = collections.defaultdict(set)
    for d in disagreements:
        modes_by_doc[d["doc_id"]].add(d["mode"])
        fields_by_doc[d["doc_id"]].add(d["field"])

    selected: list[str] = []
    reasons: dict[str, str] = {}

    def _pick(doc_id: str, reason: str) -> None:
        if doc_id not in selected and doc_id in ext_by_id and len(selected) < target_count:
            selected.append(doc_id)
            reasons[doc_id] = reason

    sorted_ids = sorted(ext_by_id)

    # 1. Clean high-agreement doc (demonstrates ACCEPT)
    for doc_id in sorted_ids:
        rec = ext_by_id[doc_id]
        filled = sum(1 for v in rec["fields"].values() if v is not None)
        if not modes_by_doc[doc_id] and filled >= 3:
            _pick(doc_id, "accept: clean prediction with >=3 extracted fields and zero disagreements")
            break

    # 2. Clean doc including amount_due or total_tax (demonstrates ACCEPT)
    for doc_id in sorted_ids:
        rec = ext_by_id[doc_id]
        if (
            not modes_by_doc[doc_id]
            and rec["fields"].get("amount_due") is not None
            and rec["fields"].get("total_amount") is not None
        ):
            _pick(doc_id, "accept: clean total_amount + amount_due pair")
            break

    # 3. wrong_box_only cases (demonstrates EDIT_BOX)
    for doc_id in sorted_ids:
        if "wrong_box_only" in modes_by_doc[doc_id]:
            _pick(doc_id, "edit_box: right value with IoU < 0.50")
            if sum("edit_box" in r for r in reasons.values()) >= 2:
                break

    # 4. near_miss_ocr cases (demonstrates EDIT_VALUE)
    for doc_id in sorted_ids:
        if "near_miss_ocr" in modes_by_doc[doc_id]:
            _pick(doc_id, "edit_value: near-miss OCR text needing manual value fix")
            if sum("edit_value" in r for r in reasons.values()) >= 2:
                break

    # 5. spurious_fp / wrong_value cases (demonstrates REJECT)
    for doc_id in sorted_ids:
        if "spurious_fp" in modes_by_doc[doc_id] or "wrong_value" in modes_by_doc[doc_id]:
            mode_tag = "spurious_fp" if "spurious_fp" in modes_by_doc[doc_id] else "wrong_value"
            _pick(doc_id, f"reject: {mode_tag} proposal to reject/remove")
            if sum("reject" in r for r in reasons.values()) >= 2:
                break

    # 6. missed_fn case (demonstrates ADD missed field)
    for doc_id in sorted_ids:
        if "missed_fn" in modes_by_doc[doc_id]:
            _pick(doc_id, f"add: missed field ({', '.join(sorted(fields_by_doc[doc_id]))})")
            if sum("add:" in r for r in reasons.values()) >= 1:
                break

    # 7. Multi-page invoice (shows page-1 handling on multi-page doc)
    for doc_id in sorted_ids:
        if (ext_by_id[doc_id].get("page_count") or 1) > 1:
            _pick(doc_id, f"multipage: {ext_by_id[doc_id]['page_count']}-page invoice")
            break

    # Fill remaining slots deterministically if needed
    for doc_id in sorted_ids:
        if len(selected) >= target_count:
            break
        if modes_by_doc[doc_id]:
            _pick(doc_id, f"varied: {', '.join(sorted(modes_by_doc[doc_id]))}")

    return [
        {
            "doc_id": doc_id,
            "page_count": ext_by_id[doc_id].get("page_count", 1),
            "reason": reasons[doc_id],
            "disagreement_modes": sorted(modes_by_doc[doc_id]),
            "fields_predicted": ext_by_id[doc_id]["fields"],
        }
        for doc_id in selected
    ]


def build_label_studio_tasks(
    subset_doc_ids: list[str],
    proposals: list[dict[str, Any]],
    image_prefix: str = DEFAULT_LOCAL_IMAGE_PREFIX,
) -> list[dict[str, Any]]:
    """Build import-ready Label Studio tasks (page 1, selected proposals) for ``subset_doc_ids``."""
    props_by_doc: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for p in proposals:
        if p["doc_id"] in subset_doc_ids and p["page"] == 1:
            props_by_doc[p["doc_id"]].append(p)

    tasks: list[dict[str, Any]] = []
    for doc_id in subset_doc_ids:
        doc_props = props_by_doc.get(doc_id, [])
        if not doc_props:
            continue
        pw = int(doc_props[0]["page_width"])
        ph = int(doc_props[0]["page_height"])
        model_version = str(doc_props[0]["model_version"])

        # Include only selected document-level proposals so reviewers see clean predictions
        selected_props = [p for p in doc_props if p.get("selected") is True] or doc_props

        results: list[dict[str, Any]] = []
        for p in selected_props:
            region_id = p["proposal_id"]
            pct = px_box_to_ls_percent(p["box"], pw, ph)
            results.append(
                {
                    "id": region_id,
                    "from_name": "label",
                    "to_name": "image",
                    "type": "rectanglelabels",
                    "original_width": pw,
                    "original_height": ph,
                    "value": {
                        **pct,
                        "rectanglelabels": [p["field"]],
                    },
                }
            )
            results.append(
                {
                    "id": region_id,
                    "from_name": "value",
                    "to_name": "image",
                    "type": "textarea",
                    "original_width": pw,
                    "original_height": ph,
                    "value": {
                        **pct,
                        "text": [p["value"]],
                    },
                }
            )

        confs = [p["confidence"] for p in selected_props if p.get("confidence") is not None]
        avg_score = round(sum(confs) / len(confs), 4) if confs else None

        tasks.append(
            {
                "data": {
                    "doc_id": doc_id,
                    "page": 1,
                    "image": f"{image_prefix}/{doc_id}/page_001.png",
                    "fileurl": build_doc_page_url(doc_id),
                    "page_width": pw,
                    "page_height": ph,
                },
                "predictions": [
                    {
                        "model_version": model_version,
                        "score": avg_score,
                        "result": results,
                    }
                ],
            }
        )
    return tasks


def _extract_regions(
    result_items: list[dict[str, Any]],
    page_width: int,
    page_height: int,
) -> dict[str, dict[str, Any]]:
    """Group paired ``rectanglelabels`` + ``textarea`` items by region ``id``."""
    regions: dict[str, dict[str, Any]] = {}
    for idx, item in enumerate(result_items):
        rid = str(item.get("id") or f"region_{idx}")
        reg = regions.setdefault(rid, {"id": rid, "field": None, "value": None, "box": None})
        val = item.get("value", {})
        if item.get("type") == "rectanglelabels":
            labels = val.get("rectanglelabels") or []
            if labels:
                reg["field"] = str(labels[0])
            if all(k in val for k in ("x", "y", "width", "height")):
                reg["box"] = ls_percent_to_px_box(val, page_width, page_height)
        elif item.get("type") == "textarea":
            texts = val.get("text") or []
            if texts:
                reg["value"] = str(texts[0]).strip()
    return {k: v for k, v in regions.items() if v["field"] is not None}


def diff_review_export(
    import_tasks: list[dict[str, Any]],
    reviewed_export: list[dict[str, Any]],
    iou_match_threshold: float = 0.90,
) -> list[dict[str, Any]]:
    """Compare original import tasks against reviewed Label Studio export.

    Produces schema-validated records for ``review_change.schema.json`` covering:
    ``accept``, ``reject``, ``edit_value``, ``edit_box``, ``edit_both``, and ``add``.
    """
    orig_by_doc_page: dict[tuple[str, int], dict[str, Any]] = {}
    for t in import_tasks:
        key = (t["data"]["doc_id"], int(t["data"]["page"]))
        orig_by_doc_page[key] = t

    changes: list[dict[str, Any]] = []
    now_iso = datetime.now(UTC).isoformat()
    chg_idx = 0

    for task in reviewed_export:
        task_id = task["id"]
        doc_id = task["data"]["doc_id"]
        page = int(task["data"]["page"])
        annotations = task.get("annotations") or []
        if not annotations:
            continue
        latest_ann = annotations[-1]
        if latest_ann.get("was_cancelled"):
            continue

        orig_task = orig_by_doc_page.get((doc_id, page))
        pw = int(task["data"].get("page_width") or (orig_task["data"]["page_width"] if orig_task else 1))
        ph = int(task["data"].get("page_height") or (orig_task["data"]["page_height"] if orig_task else 1))

        orig_result = (
            orig_task["predictions"][0]["result"]
            if orig_task and orig_task.get("predictions")
            else []
        )
        orig_regions = _extract_regions(orig_result, pw, ph)
        rev_regions = _extract_regions(latest_ann.get("result") or [], pw, ph)

        matched_rev_ids: set[str] = set()

        for pid, oreg in orig_regions.items():
            chg_idx += 1
            rreg = rev_regions.get(pid)
            if rreg is None:
                # Try matching by same field with best IoU (in case UI regenerated region id)
                same_field = [
                    (compute_iou(oreg["box"], rr["box"]), rid, rr)
                    for rid, rr in rev_regions.items()
                    if rid not in matched_rev_ids
                    and rr["field"] == oreg["field"]
                    and oreg["box"]
                    and rr["box"]
                ]
                if same_field:
                    same_field.sort(key=lambda x: x[0], reverse=True)
                    _, best_rid, rreg = same_field[0]
                    matched_rev_ids.add(best_rid)
            else:
                matched_rev_ids.add(pid)

            before = {"value": oreg["value"], "box": oreg["box"]}
            if rreg is None:
                action = "reject"
                after = None
            else:
                after = {"value": rreg["value"], "box": rreg["box"]}
                val_same = (oreg["value"] or "") == (rreg["value"] or "")
                iou = (
                    compute_iou(oreg["box"], rreg["box"])
                    if oreg["box"] and rreg["box"]
                    else 0.0
                )
                box_same = iou >= iou_match_threshold
                if val_same and box_same:
                    action = "accept"
                elif not val_same and box_same:
                    action = "edit_value"
                elif val_same and not box_same:
                    action = "edit_box"
                else:
                    action = "edit_both"

            changes.append(
                {
                    "change_id": f"chg_{chg_idx:04d}",
                    "task_id": task_id,
                    "proposal_id": pid,
                    "doc_id": doc_id,
                    "page": page,
                    "field": oreg["field"],
                    "action": action,
                    "before": before,
                    "after": after,
                    "note": None,
                    "timestamp": now_iso,
                }
            )

        # Newly added missed fields (present in review, absent in original predictions)
        for rid, rreg in rev_regions.items():
            if rid in matched_rev_ids:
                continue
            chg_idx += 1
            changes.append(
                {
                    "change_id": f"chg_{chg_idx:04d}",
                    "task_id": task_id,
                    "proposal_id": None,
                    "doc_id": doc_id,
                    "page": page,
                    "field": rreg["field"],
                    "action": "add",
                    "before": None,
                    "after": {"value": rreg["value"], "box": rreg["box"]},
                    "note": None,
                    "timestamp": now_iso,
                }
            )

    return changes


def main() -> None:
    parser = argparse.ArgumentParser(description="Label Studio task export and review diff CLI.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_exp = sub.add_parser("export-tasks", help="Select varied dev subset and export import tasks.")
    p_exp.add_argument("--extractions", type=Path, default=DEFAULT_EXTRACTIONS)
    p_exp.add_argument("--proposals", type=Path, default=DEFAULT_PROPOSALS)
    p_exp.add_argument("--disagreements", type=Path, default=DEFAULT_DISAGREEMENTS)
    p_exp.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    p_exp.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    p_exp.add_argument("--count", type=int, default=10)
    p_exp.add_argument("--image-prefix", type=str, default=DEFAULT_LOCAL_IMAGE_PREFIX)

    p_diff = sub.add_parser("diff-review", help="Diff reviewed export against import tasks.")
    p_diff.add_argument("--import-tasks", type=Path, required=True)
    p_diff.add_argument("--reviewed-export", type=Path, required=True)
    p_diff.add_argument("--out-changes", type=Path, required=True)

    args = parser.parse_args()

    if args.command == "export-tasks":
        dev_ids = set(load_split_ids("dev", args.manifest))
        extractions = load_jsonl(args.extractions)
        proposals = load_jsonl(args.proposals)
        disagreements = load_jsonl(args.disagreements)

        subset = select_varied_dev_subset(
            extractions=extractions,
            disagreements=disagreements,
            dev_ids=dev_ids,
            target_count=args.count,
        )
        subset_ids = [s["doc_id"] for s in subset]
        tasks = build_label_studio_tasks(subset_ids, proposals, image_prefix=args.image_prefix)

        args.out_dir.mkdir(parents=True, exist_ok=True)
        tasks_path = args.out_dir / "tasks_import.json"
        subset_path = args.out_dir / "subset_manifest.json"
        tasks_path.write_text(json.dumps(tasks, indent=2) + "\n", encoding="utf-8")
        subset_path.write_text(json.dumps(subset, indent=2) + "\n", encoding="utf-8")

        print(f"Wrote {len(tasks)} import task(s) to {tasks_path}")
        print(f"Wrote subset rationale to {subset_path}")
        for s in subset:
            print(f"  - {s['doc_id']} (pages={s['page_count']}): {s['reason']}")

    elif args.command == "diff-review":
        import_tasks = json.loads(args.import_tasks.read_text(encoding="utf-8"))
        reviewed_export = json.loads(args.reviewed_export.read_text(encoding="utf-8"))
        changes = diff_review_export(import_tasks, reviewed_export)
        args.out_changes.parent.mkdir(parents=True, exist_ok=True)
        with args.out_changes.open("w", encoding="utf-8") as f:
            for c in changes:
                f.write(json.dumps(c) + "\n")
        action_counts = collections.Counter(c["action"] for c in changes)
        print(f"Wrote {len(changes)} review change record(s) to {args.out_changes}")
        print(f"Actions: {dict(action_counts)}")


if __name__ == "__main__":
    main()
