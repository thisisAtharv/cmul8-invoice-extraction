"""Unit tests for JSON Schemas and semantic validation rules."""

from __future__ import annotations

import json
from pathlib import Path

from src.validate import validate_file, validate_records


def _valid_extraction() -> dict:
    return {
        "id": "ffcy0002",
        "filename": "ffcy0002.pdf",
        "fileurl": "https://www.industrydocuments.ucsf.edu/docs/ffcy0002",
        "fields": {
            "invoice_number": "17795",
            "invoice_date": "1988-12-16",
            "due_date": None,
            "total_amount": None,
            "total_tax": None,
            "amount_due": "15726.56",
        },
        "status": "ok",
        "error": None,
    }


def _valid_proposal() -> dict:
    return {
        "proposal_id": "ffcy0002_p1_001",
        "doc_id": "ffcy0002",
        "field": "invoice_number",
        "value": "17795",
        "page": 1,
        "box": [1231, 263, 1323, 306],
        "page_width": 1600,
        "page_height": 2100,
        "model_version": "ocr_baseline_v0",
        "confidence": 0.9,
    }


def test_extraction_record_valid_and_invalid() -> None:
    assert validate_records("extraction", [_valid_extraction()]) == []

    # Missing required field inside fields
    bad = _valid_extraction()
    del bad["fields"]["total_tax"]
    assert validate_records("extraction", [bad])

    # Extra unknown field inside fields
    extra = _valid_extraction()
    extra["fields"]["unknown_field"] = "abc"
    assert validate_records("extraction", [extra])

    # Duplicate doc IDs
    dup = [_valid_extraction(), _valid_extraction()]
    errors = validate_records("extraction", dup)
    assert any("duplicate document id" in e for e in errors)


def test_grounded_proposal_valid_and_semantic_checks() -> None:
    assert validate_records("proposals", [_valid_proposal()]) == []

    # Inverted box (x1 >= x2)
    inverted = _valid_proposal()
    inverted["box"] = [500, 100, 400, 200]
    errors = validate_records("proposals", [inverted])
    assert any("x1 < x2" in e for e in errors)

    # Box exceeding page bounds
    oob = _valid_proposal()
    oob["box"] = [100, 100, 1700, 200]
    errors = validate_records("proposals", [oob])
    assert any("page_width" in e for e in errors)

    # Page 0 rejected (must be 1-indexed)
    zero_page = _valid_proposal()
    zero_page["page"] = 0
    assert validate_records("proposals", [zero_page])

    # Duplicate proposal_id rejected
    errors = validate_records("proposals", [_valid_proposal(), _valid_proposal()])
    assert any("duplicate proposal_id" in e for e in errors)


def test_label_studio_import_and_export() -> None:
    task = {
        "data": {
            "doc_id": "ffcy0002",
            "page": 1,
            "image": "/data/local-files/?d=rendered/ffcy0002/page_001.png",
            "fileurl": "https://www.industrydocuments.ucsf.edu/docs/ffcy0002",
            "page_width": 1600,
            "page_height": 2100,
        },
        "predictions": [
            {
                "model_version": "ocr_baseline_v0",
                "result": [
                    {
                        "id": "r1",
                        "from_name": "label",
                        "to_name": "image",
                        "type": "rectanglelabels",
                        "original_width": 1600,
                        "original_height": 2100,
                        "value": {
                            "x": 76.94,
                            "y": 12.52,
                            "width": 5.75,
                            "height": 2.05,
                            "rectanglelabels": ["invoice_number"],
                        },
                    }
                ],
            }
        ],
    }
    assert validate_records("ls-import", [task]) == []

    exported = {
        "id": 1,
        "data": task["data"],
        "annotations": [{"id": 10, "result": task["predictions"][0]["result"]}],
    }
    assert validate_records("ls-export", [exported]) == []


def test_review_change_rules() -> None:
    add_change = {
        "change_id": "chg_001",
        "task_id": 1,
        "proposal_id": None,
        "doc_id": "ffcy0002",
        "page": 1,
        "field": "total_tax",
        "action": "add",
        "before": None,
        "after": {"value": "10.00", "box": [100, 200, 200, 240]},
    }
    assert validate_records("review-changes", [add_change]) == []

    bad_add = dict(add_change, proposal_id="should_be_null")
    errors = validate_records("review-changes", [bad_add])
    assert any("must be null when action='add'" in e for e in errors)

    reject_change = {
        "change_id": "chg_002",
        "task_id": 1,
        "proposal_id": "ffcy0002_p1_001",
        "doc_id": "ffcy0002",
        "page": 1,
        "field": "invoice_number",
        "action": "reject",
        "before": {"value": "17795", "box": [1231, 263, 1323, 306]},
        "after": None,
    }
    assert validate_records("review-changes", [reject_change]) == []

    bad_reject = dict(reject_change, after={"value": "17795", "box": None})
    errors = validate_records("review-changes", [bad_reject])
    assert any("must be null when action='reject'" in e for e in errors)


def test_validate_file_jsonl(tmp_path: Path) -> None:
    out = tmp_path / "ext.jsonl"
    out.write_text(json.dumps(_valid_extraction()) + "\n", encoding="utf-8")
    count, errors = validate_file("extraction", out)
    assert count == 1
    assert errors == []
