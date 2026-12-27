"""Split-enforced evaluation engine for invoice extraction & grounded proposals.

Computes:
  1. Normalized document-level value metrics (Precision, Recall, F1, TP/FP/FN/TN).
  2. Joint value-and-location metrics (correct normalized value AND page == 1
     AND box IoU >= 0.50), matching each reference at most once.
  3. Per-document disagreements and failure-mode categorization.
"""

from __future__ import annotations

import argparse
import ast
import collections
import json
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from src.normalize import normalize_field_value
from src.split import DEFAULT_MANIFEST_PATH, DEFAULT_SOURCE_DIR, load_manifest, load_split_ids

DEFAULT_CHOSEN_FIELDS_PATH = Path("artifacts/chosen_fields.json")
IOU_THRESHOLD = 0.50


def load_chosen_config(path: Path = DEFAULT_CHOSEN_FIELDS_PATH) -> tuple[list[str], dict[str, str]]:
    cfg = json.loads(path.read_text(encoding="utf-8"))
    return list(cfg["chosen_fields"]), dict(cfg["inv_cdip_label_mapping"])


def compute_iou(box_a: list[float] | tuple[float, ...], box_b: list[float] | tuple[float, ...]) -> float:
    """Compute axis-aligned IoU between two ``[x1, y1, x2, y2]`` boxes."""
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b
    ix1 = max(ax1, bx1)
    iy1 = max(ay1, by1)
    ix2 = min(ax2, bx2)
    iy2 = min(ay2, by2)
    iw = max(0.0, ix2 - ix1)
    ih = max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    denom = area_a + area_b - inter
    return inter / denom if denom > 0.0 else 0.0


def scale_box_to_ref(
    box: list[float],
    pred_width: int,
    pred_height: int,
    ref_width: int,
    ref_height: int,
) -> list[float]:
    """Scale ``[x1, y1, x2, y2]`` from predicted image dims to reference image dims."""
    if pred_width <= 0 or pred_height <= 0:
        return list(box)
    sx = ref_width / pred_width
    sy = ref_height / pred_height
    return [box[0] * sx, box[1] * sy, box[2] * sx, box[3] * sy]


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s:
            records.append(json.loads(s))
    return records


def load_reference_doc(
    doc_id: str,
    source_dir: Path,
    label_map: dict[str, str],
    chosen_fields: set[str],
) -> tuple[dict[str, list[dict[str, Any]]], tuple[int, int]]:
    """Load reference fields (grouped by canonical name) and ``(height, width)``."""
    anno_path = source_dir / "annotation" / f"{doc_id}.json"
    raw = json.loads(anno_path.read_text(encoding="utf-8"))
    dims = ast.literal_eval(raw["image_dims"])
    ref_h, ref_w = int(dims[0]), int(dims[1])

    refs: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for entry in raw.get("Fields", []):
        v = entry.get("value", {})
        canonical = label_map.get(v.get("label"))
        if canonical is None or canonical not in chosen_fields:
            continue
        bb = v.get("bbox", {})
        box = [float(bb["xmin"]), float(bb["ymin"]), float(bb["xmax"]), float(bb["ymax"])]
        raw_val = v.get("tag")
        refs[canonical].append(
            {
                "raw_value": raw_val,
                "value": normalize_field_value(canonical, raw_val),
                "page": 1,  # INV-CDIP reference annotations are on page 1
                "box": box,
            }
        )
    return refs, (ref_h, ref_w)


def _prf(tp: int, fp: int, fn: int) -> dict[str, float]:
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    return {
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
    }


def _select_best_proposal(
    proposals: list[dict[str, Any]],
    chosen_value: str | None,
) -> dict[str, Any] | None:
    """Pick the proposal marked ``selected=True``, or matching ``chosen_value``, or highest conf."""
    if not proposals:
        return None
    for p in proposals:
        if p.get("selected") is True:
            return p
    if chosen_value is not None:
        for p in proposals:
            if normalize_field_value(p["field"], p.get("value")) == chosen_value:
                return p
    return max(proposals, key=lambda p: p.get("confidence") or 0.0)


def _categorize_failure(
    field: str,
    pred_val: str | None,
    ref_val: str | None,
    value_ok: bool,
    joint_ok: bool,
    other_ref_values: set[str],
) -> str:
    if ref_val is None and pred_val is None:
        return "correct_absent"
    if ref_val is None and pred_val is not None:
        return "spurious_fp"
    if ref_val is not None and pred_val is None:
        return "missed_fn"
    if joint_ok:
        return "correct_joint"
    if value_ok:
        return "wrong_box_only"
    if pred_val in other_ref_values:
        return "wrong_field_selection"
    sim = SequenceMatcher(None, pred_val or "", ref_val or "").ratio()
    if sim >= 0.65:
        return "near_miss_ocr"
    return "wrong_value"


def evaluate_predictions(
    split: str,
    extractions_path: Path,
    proposals_path: Path | None = None,
    source_dir: Path = DEFAULT_SOURCE_DIR,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    chosen_fields_path: Path = DEFAULT_CHOSEN_FIELDS_PATH,
    iou_threshold: float = IOU_THRESHOLD,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Evaluate extraction JSONL (and optional grounded proposals) against a frozen split."""
    manifest, manifest_file_sha = load_manifest(manifest_path, source_dir=source_dir)
    split_ids = load_split_ids(split, manifest_path)
    split_id_set = set(split_ids)

    chosen_fields, label_map = load_chosen_config(chosen_fields_path)
    chosen_set = set(chosen_fields)

    ext_records = load_jsonl(extractions_path)
    ext_by_id: dict[str, dict[str, Any]] = {}
    for rec in ext_records:
        doc_id = rec["id"]
        if doc_id not in split_id_set:
            raise ValueError(
                f"Split leakage guard: record id {doc_id!r} in {extractions_path} "
                f"is NOT in frozen '{split}' split."
            )
        ext_by_id[doc_id] = rec

    props_by_doc_field: dict[tuple[str, str], list[dict[str, Any]]] = collections.defaultdict(list)
    if proposals_path is not None and proposals_path.exists():
        for p in load_jsonl(proposals_path):
            doc_id = p["doc_id"]
            if doc_id not in split_id_set:
                raise ValueError(
                    f"Split leakage guard: proposal doc_id {doc_id!r} in {proposals_path} "
                    f"is NOT in frozen '{split}' split."
                )
            props_by_doc_field[(doc_id, p["field"])].append(p)

    # Accumulators
    val_counts: dict[str, dict[str, int]] = {
        f: {"tp": 0, "fp": 0, "fn": 0, "tn": 0, "support": 0} for f in chosen_fields
    }
    joint_counts: dict[str, dict[str, int]] = {
        f: {"tp": 0, "fp": 0, "fn": 0, "tn": 0, "support": 0} for f in chosen_fields
    }
    failure_modes: dict[str, collections.Counter[str]] = {
        f: collections.Counter() for f in chosen_fields
    }
    disagreements: list[dict[str, Any]] = []

    attempted = len(ext_by_id)
    failed_docs = sum(1 for r in ext_by_id.values() if r.get("status") == "failed")
    completed_docs = attempted - failed_docs
    scored_docs = 0

    for doc_id in split_ids:
        rec = ext_by_id.get(doc_id)
        if rec is None:
            continue
        scored_docs += 1
        refs_by_field, (ref_h, ref_w) = load_reference_doc(
            doc_id, source_dir, label_map, chosen_set
        )
        all_doc_ref_values: dict[str, set[str]] = {
            f: {r["value"] for r in refs if r["value"] is not None}
            for f, refs in refs_by_field.items()
        }
        pred_fields = rec.get("fields", {})

        for field in chosen_fields:
            refs = refs_by_field.get(field, [])
            raw_pred = pred_fields.get(field)
            pred_val = normalize_field_value(field, raw_pred)
            other_vals = set().union(
                *(v for k, v in all_doc_ref_values.items() if k != field)
            )

            field_props = props_by_doc_field.get((doc_id, field), [])
            best_prop = _select_best_proposal(field_props, pred_val)

            if not refs:
                if pred_val is None:
                    val_counts[field]["tn"] += 1
                    joint_counts[field]["tn"] += 1
                    failure_modes[field]["correct_absent"] += 1
                else:
                    val_counts[field]["fp"] += 1
                    joint_counts[field]["fp"] += 1
                    failure_modes[field]["spurious_fp"] += 1
                    disagreements.append(
                        {
                            "doc_id": doc_id,
                            "field": field,
                            "mode": "spurious_fp",
                            "pred_value": pred_val,
                            "ref_value": None,
                            "pred_page": best_prop["page"] if best_prop else None,
                            "pred_box": best_prop["box"] if best_prop else None,
                            "ref_box": None,
                            "iou": None,
                        }
                    )
                continue

            # One-to-one greedy match: each reference matched at most once
            val_counts[field]["support"] += len(refs)
            joint_counts[field]["support"] += len(refs)

            if pred_val is None:
                val_counts[field]["fn"] += len(refs)
                joint_counts[field]["fn"] += len(refs)
                failure_modes[field]["missed_fn"] += len(refs)
                disagreements.append(
                    {
                        "doc_id": doc_id,
                        "field": field,
                        "mode": "missed_fn",
                        "pred_value": None,
                        "ref_value": refs[0]["value"],
                        "pred_page": None,
                        "pred_box": None,
                        "ref_box": refs[0]["box"],
                        "iou": 0.0,
                    }
                )
                continue

            # Match normalized value (at most one reference)
            matched_val_idx: int | None = None
            for i, ref in enumerate(refs):
                if ref["value"] == pred_val:
                    matched_val_idx = i
                    break

            value_ok = matched_val_idx is not None
            if value_ok:
                val_counts[field]["tp"] += 1
                val_counts[field]["fn"] += len(refs) - 1
            else:
                val_counts[field]["fp"] += 1
                val_counts[field]["fn"] += len(refs)

            # Compute best IoU against matching-value ref (or first ref for diagnostics)
            best_iou = 0.0
            joint_ok = False
            pred_page = best_prop["page"] if best_prop else None
            pred_box_scaled: list[float] | None = None
            diag_ref = refs[matched_val_idx] if matched_val_idx is not None else refs[0]

            if best_prop is not None:
                pred_box_scaled = scale_box_to_ref(
                    best_prop["box"],
                    best_prop["page_width"],
                    best_prop["page_height"],
                    ref_w,
                    ref_h,
                )
                if matched_val_idx is not None and pred_page == diag_ref["page"]:
                    best_iou = compute_iou(pred_box_scaled, diag_ref["box"])
                    joint_ok = best_iou >= iou_threshold
                else:
                    best_iou = compute_iou(pred_box_scaled, diag_ref["box"])

            if joint_ok:
                joint_counts[field]["tp"] += 1
                joint_counts[field]["fn"] += len(refs) - 1
            else:
                joint_counts[field]["fp"] += 1
                joint_counts[field]["fn"] += len(refs)

            mode = _categorize_failure(
                field=field,
                pred_val=pred_val,
                ref_val=diag_ref["value"],
                value_ok=value_ok,
                joint_ok=joint_ok,
                other_ref_values=other_vals,
            )
            failure_modes[field][mode] += 1

            if not joint_ok:
                disagreements.append(
                    {
                        "doc_id": doc_id,
                        "field": field,
                        "mode": mode,
                        "pred_value": pred_val,
                        "ref_value": diag_ref["value"],
                        "pred_page": pred_page,
                        "pred_box": [round(x, 1) for x in pred_box_scaled] if pred_box_scaled else None,
                        "ref_box": diag_ref["box"],
                        "iou": round(best_iou, 4),
                    }
                )

    per_field: dict[str, Any] = {}
    val_tp = val_fp = val_fn = 0
    jnt_tp = jnt_fp = jnt_fn = 0

    for field in chosen_fields:
        vc = val_counts[field]
        jc = joint_counts[field]
        val_tp += vc["tp"]
        val_fp += vc["fp"]
        val_fn += vc["fn"]
        jnt_tp += jc["tp"]
        jnt_fp += jc["fp"]
        jnt_fn += jc["fn"]
        per_field[field] = {
            "support": vc["support"],
            "value_only": {**vc, **_prf(vc["tp"], vc["fp"], vc["fn"])},
            "joint_value_and_box": {**jc, **_prf(jc["tp"], jc["fp"], jc["fn"])},
            "failure_modes": dict(failure_modes[field]),
        }

    report: dict[str, Any] = {
        "split": split,
        "manifest_file_sha256": manifest_file_sha,
        "manifest_content_sha256": manifest["content_sha256"],
        "extractions_path": str(extractions_path),
        "proposals_path": str(proposals_path) if proposals_path else None,
        "iou_threshold": iou_threshold,
        "doc_counts": {
            "split_total": len(split_ids),
            "attempted": attempted,
            "completed": completed_docs,
            "failed": failed_docs,
            "scored": scored_docs,
        },
        "micro_average": {
            "value_only": {"tp": val_tp, "fp": val_fp, "fn": val_fn, **_prf(val_tp, val_fp, val_fn)},
            "joint_value_and_box": {
                "tp": jnt_tp,
                "fp": jnt_fp,
                "fn": jnt_fn,
                **_prf(jnt_tp, jnt_fp, jnt_fn),
            },
        },
        "per_field": per_field,
    }
    return report, disagreements


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate extraction & proposal predictions.")
    parser.add_argument("--split", choices=["dev", "test"], required=True)
    parser.add_argument("--extractions", type=Path, required=True)
    parser.add_argument("--proposals", type=Path, default=None)
    parser.add_argument("--out-metrics", type=Path, required=True)
    parser.add_argument("--out-disagreements", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE_DIR)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    args = parser.parse_args()

    report, disagreements = evaluate_predictions(
        split=args.split,
        extractions_path=args.extractions,
        proposals_path=args.proposals,
        source_dir=args.source_dir,
        manifest_path=args.manifest,
    )
    args.out_metrics.parent.mkdir(parents=True, exist_ok=True)
    args.out_metrics.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    args.out_disagreements.parent.mkdir(parents=True, exist_ok=True)
    with args.out_disagreements.open("w", encoding="utf-8") as f:
        for d in disagreements:
            f.write(json.dumps(d) + "\n")

    mv = report["micro_average"]["value_only"]
    mj = report["micro_average"]["joint_value_and_box"]
    print(f"Split: {report['split']} (scored={report['doc_counts']['scored']}/{report['doc_counts']['split_total']})")
    print(f"Micro Value-Only:  P={mv['precision']:.4f} R={mv['recall']:.4f} F1={mv['f1']:.4f} (TP={mv['tp']} FP={mv['fp']} FN={mv['fn']})")
    print(f"Micro Joint IoU≥.5: P={mj['precision']:.4f} R={mj['recall']:.4f} F1={mj['f1']:.4f} (TP={mj['tp']} FP={mj['fp']} FN={mj['fn']})")
    print(f"\n{'field':20s} {'sup':>4s} {'val_P':>7s} {'val_R':>7s} {'val_F1':>7s} {'jnt_F1':>7s}")
    for field, info in report["per_field"].items():
        vo = info["value_only"]
        jo = info["joint_value_and_box"]
        print(
            f"{field:20s} {info['support']:4d} {vo['precision']:7.4f} {vo['recall']:7.4f} "
            f"{vo['f1']:7.4f} {jo['f1']:7.4f}"
        )


if __name__ == "__main__":
    main()
