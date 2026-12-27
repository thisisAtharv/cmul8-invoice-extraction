"""Unit tests for normalization, IoU, scaling, and evaluation scoring."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.evaluate import compute_iou, evaluate_predictions, scale_box_to_ref
from src.normalize import normalize_amount, normalize_date, normalize_invoice_number


def test_normalize_date_variants() -> None:
    assert normalize_date("12/16/88") == "1988-12-16"
    assert normalize_date("01-05-1992") == "1992-01-05"
    assert normalize_date("3 31 80") == "1980-03-31"
    assert normalize_date("MAR25/85") == "1985-03-25"
    assert normalize_date("APR09/85") == "1985-04-09"
    assert normalize_date("October 27. 1977") == "1977-10-27"
    assert normalize_date("01/15/26") == "2026-01-15"
    assert normalize_date(None) is None


def test_normalize_amount_variants() -> None:
    assert normalize_amount("$15,726.56") == "15726.56"
    assert normalize_amount("$1, 000.00") == "1000.00"
    assert normalize_amount("10.00T") == "10.00"
    assert normalize_amount("48.1") == "48.10"
    assert normalize_amount("$3,000.") == "3000.00"
    assert normalize_amount(".00") == "0.00"
    assert normalize_amount("$ .00") == "0.00"
    assert normalize_amount("(125.50)") == "-125.50"
    assert normalize_amount(None) is None


def test_normalize_invoice_number() -> None:
    assert normalize_invoice_number("  inv-1024. ") == "INV-1024"
    assert normalize_invoice_number("# 17795:") == "17795"
    assert normalize_invoice_number("   ") is None


def test_iou_and_scaling() -> None:
    assert compute_iou([0, 0, 10, 10], [0, 0, 10, 10]) == pytest.approx(1.0)
    assert compute_iou([0, 0, 10, 10], [20, 20, 30, 30]) == pytest.approx(0.0)
    # 50% horizontal overlap: inter=50, union=150 -> 1/3
    assert compute_iou([0, 0, 10, 10], [5, 0, 15, 10]) == pytest.approx(1 / 3)
    # Scaling
    assert scale_box_to_ref([10, 20, 30, 40], 100, 200, 200, 400) == [20, 40, 60, 80]


def test_evaluate_predictions_value_and_joint(tmp_path: Path) -> None:
    # Build tiny synthetic source dir + manifest using helper fixture
    doc_dev = "doc_a"
    anno_dir = tmp_path / "src" / "annotation"
    anno_dir.mkdir(parents=True)
    anno = {
        "image_dims": "[1000, 800, 1]",
        "Fields": [
            {
                "key": {"tag": "INVOICE NO", "bbox": {"xmin": 10, "ymin": 10, "xmax": 90, "ymax": 30}},
                "value": {
                    "label": "Invoice_number",
                    "tag": "12345",
                    "bbox": {"xmin": 100, "ymin": 10, "xmax": 200, "ymax": 30},
                },
            },
            {
                "key": {"tag": "TOTAL", "bbox": {"xmin": 10, "ymin": 500, "xmax": 90, "ymax": 520}},
                "value": {
                    "label": "total_amount",
                    "tag": "$1,000.00",
                    "bbox": {"xmin": 100, "ymin": 500, "xmax": 200, "ymax": 520},
                },
            },
        ],
    }
    (anno_dir / f"{doc_dev}.json").write_text(json.dumps(anno), encoding="utf-8")

    # Minimal test_set + manifest with dummy IDs for load_manifest validation
    from src.split import compute_split_content_sha256

    dev_ids = [doc_dev] + [f"d{i:03d}" for i in range(199)]
    test_ids = [f"t{i:03d}" for i in range(150)]
    (tmp_path / "src" / "test_set.txt").write_text("\n".join(dev_ids + test_ids), encoding="utf-8")
    manifest = {
        "content_sha256": compute_split_content_sha256(dev_ids, test_ids),
        "dev": dev_ids,
        "test": test_ids,
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    ext_path = tmp_path / "ext.jsonl"
    ext_path.write_text(
        json.dumps(
            {
                "id": doc_dev,
                "filename": f"{doc_dev}.pdf",
                "fileurl": "https://example.org/a",
                "fields": {
                    "invoice_number": "12345",       # right value + right box
                    "invoice_date": None,
                    "due_date": None,
                    "total_amount": "$1, 000.00",    # right value + WRONG box
                    "total_tax": None,
                    "amount_due": None,
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )

    prop_path = tmp_path / "props.jsonl"
    props = [
        {
            "proposal_id": "p1",
            "doc_id": doc_dev,
            "field": "invoice_number",
            "value": "12345",
            "page": 1,
            "box": [100, 10, 200, 30],  # IoU = 1.0
            "page_width": 800,
            "page_height": 1000,
            "model_version": "test",
            "selected": True,
        },
        {
            "proposal_id": "p2",
            "doc_id": doc_dev,
            "field": "total_amount",
            "value": "1000.00",
            "page": 1,
            "box": [400, 500, 500, 520],  # IoU = 0.0
            "page_width": 800,
            "page_height": 1000,
            "model_version": "test",
            "selected": True,
        },
    ]
    prop_path.write_text("\n".join(json.dumps(p) for p in props) + "\n", encoding="utf-8")

    report, disagreements = evaluate_predictions(
        split="dev",
        extractions_path=ext_path,
        proposals_path=prop_path,
        source_dir=tmp_path / "src",
        manifest_path=manifest_path,
    )
    assert report["doc_counts"]["scored"] == 1
    assert report["per_field"]["invoice_number"]["value_only"]["tp"] == 1
    assert report["per_field"]["invoice_number"]["joint_value_and_box"]["tp"] == 1
    assert report["per_field"]["total_amount"]["value_only"]["tp"] == 1
    assert report["per_field"]["total_amount"]["joint_value_and_box"]["tp"] == 0
    assert len(disagreements) == 1
    assert disagreements[0]["mode"] == "wrong_box_only"
