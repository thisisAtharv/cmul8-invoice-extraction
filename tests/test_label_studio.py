"""Unit tests for Label Studio coordinate conversion and review change-log diffing."""

from __future__ import annotations

import pytest

from src.label_studio import diff_review_export, ls_percent_to_px_box, px_box_to_ls_percent
from src.validate import validate_records


def test_coordinate_round_trip() -> None:
    orig_box = [200.0, 400.0, 600.0, 480.0]
    pct = px_box_to_ls_percent(orig_box, page_width=1600, page_height=2000)
    assert pct == {"x": 12.5, "y": 20.0, "width": 25.0, "height": 4.0}
    back = ls_percent_to_px_box(pct, page_width=1600, page_height=2000)
    assert back == pytest.approx(orig_box, abs=0.2)


def test_diff_review_covers_all_actions() -> None:
    import_tasks = [
        {
            "data": {"doc_id": "d1", "page": 1, "page_width": 1000, "page_height": 1000},
            "predictions": [
                {
                    "model_version": "v1",
                    "result": [
                        # p1: accepted unchanged
                        {"id": "p1", "from_name": "label", "to_name": "image", "type": "rectanglelabels",
                         "value": {"x": 10, "y": 10, "width": 10, "height": 5, "rectanglelabels": ["invoice_number"]}},
                        {"id": "p1", "from_name": "value", "to_name": "image", "type": "textarea",
                         "value": {"text": ["123"]}},
                        # p2: rejected (removed in review)
                        {"id": "p2", "from_name": "label", "to_name": "image", "type": "rectanglelabels",
                         "value": {"x": 50, "y": 50, "width": 10, "height": 5, "rectanglelabels": ["total_tax"]}},
                        {"id": "p2", "from_name": "value", "to_name": "image", "type": "textarea",
                         "value": {"text": ["9.99"]}},
                        # p3: edit_value
                        {"id": "p3", "from_name": "label", "to_name": "image", "type": "rectanglelabels",
                         "value": {"x": 20, "y": 20, "width": 10, "height": 5, "rectanglelabels": ["invoice_date"]}},
                        {"id": "p3", "from_name": "value", "to_name": "image", "type": "textarea",
                         "value": {"text": ["1988-01-01"]}},
                        # p4: edit_box
                        {"id": "p4", "from_name": "label", "to_name": "image", "type": "rectanglelabels",
                         "value": {"x": 30, "y": 80, "width": 10, "height": 5, "rectanglelabels": ["total_amount"]}},
                        {"id": "p4", "from_name": "value", "to_name": "image", "type": "textarea",
                         "value": {"text": ["100.00"]}},
                    ],
                }
            ],
        }
    ]

    reviewed_export = [
        {
            "id": 42,
            "data": {"doc_id": "d1", "page": 1, "page_width": 1000, "page_height": 1000},
            "annotations": [
                {
                    "id": 100,
                    "result": [
                        # p1 unchanged -> accept
                        {"id": "p1", "from_name": "label", "to_name": "image", "type": "rectanglelabels",
                         "value": {"x": 10, "y": 10, "width": 10, "height": 5, "rectanglelabels": ["invoice_number"]}},
                        {"id": "p1", "from_name": "value", "to_name": "image", "type": "textarea",
                         "value": {"text": ["123"]}},
                        # p3 value changed -> edit_value
                        {"id": "p3", "from_name": "label", "to_name": "image", "type": "rectanglelabels",
                         "value": {"x": 20, "y": 20, "width": 10, "height": 5, "rectanglelabels": ["invoice_date"]}},
                        {"id": "p3", "from_name": "value", "to_name": "image", "type": "textarea",
                         "value": {"text": ["1988-01-02"]}},
                        # p4 box moved -> edit_box
                        {"id": "p4", "from_name": "label", "to_name": "image", "type": "rectanglelabels",
                         "value": {"x": 60, "y": 80, "width": 15, "height": 5, "rectanglelabels": ["total_amount"]}},
                        {"id": "p4", "from_name": "value", "to_name": "image", "type": "textarea",
                         "value": {"text": ["100.00"]}},
                        # new region -> add
                        {"id": "human_1", "from_name": "label", "to_name": "image", "type": "rectanglelabels",
                         "value": {"x": 70, "y": 10, "width": 12, "height": 4, "rectanglelabels": ["due_date"]}},
                        {"id": "human_1", "from_name": "value", "to_name": "image", "type": "textarea",
                         "value": {"text": ["1988-02-01"]}},
                    ],
                }
            ],
        }
    ]

    changes = diff_review_export(import_tasks, reviewed_export)
    assert validate_records("review-changes", changes) == []
    by_action = {c["action"]: c for c in changes}
    assert set(by_action) == {"accept", "reject", "edit_value", "edit_box", "add"}
    assert by_action["add"]["proposal_id"] is None
    assert by_action["reject"]["after"] is None
