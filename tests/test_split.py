"""Unit tests for the frozen 200/150 split manifest and enforcement helpers."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from src.split import (
    DEFAULT_MANIFEST_PATH,
    DEFAULT_SOURCE_DIR,
    EXPECTED_DEV,
    EXPECTED_TEST,
    EXPECTED_TOTAL,
    build_split_manifest,
    load_manifest,
    load_split_ids,
    validate_manifest,
)


def test_committed_manifest_exists_and_valid() -> None:
    src = DEFAULT_SOURCE_DIR if DEFAULT_SOURCE_DIR.exists() else None
    manifest, file_sha = load_manifest(DEFAULT_MANIFEST_PATH, source_dir=src)
    assert len(file_sha) == 64
    assert manifest["counts"] == {
        "total": EXPECTED_TOTAL,
        "dev": EXPECTED_DEV,
        "test": EXPECTED_TEST,
    }
    assert manifest["test_values_inspected"] is False


def test_load_split_ids_enforces_disjoint_sets() -> None:
    dev_ids = load_split_ids("dev", DEFAULT_MANIFEST_PATH)
    test_ids = load_split_ids("test", DEFAULT_MANIFEST_PATH)
    assert len(dev_ids) == EXPECTED_DEV
    assert len(test_ids) == EXPECTED_TEST
    assert len(set(dev_ids)) == EXPECTED_DEV
    assert len(set(test_ids)) == EXPECTED_TEST
    assert set(dev_ids).isdisjoint(set(test_ids))
    assert len(set(dev_ids) | set(test_ids)) == EXPECTED_TOTAL


def test_load_split_ids_rejects_invalid_split_name() -> None:
    with pytest.raises(ValueError, match="Split must be"):
        load_split_ids("validation", DEFAULT_MANIFEST_PATH)


def test_multi_doc_prefix_group_stays_together() -> None:
    manifest, _ = load_manifest(DEFAULT_MANIFEST_PATH)
    dev_set = set(manifest["dev"])
    test_set = set(manifest["test"])
    assert manifest["multi_doc_prefix_groups"], "Expected at least one multi-doc prefix group"
    for prefix, members in manifest["multi_doc_prefix_groups"].items():
        all_in_dev = all(m in dev_set for m in members)
        all_in_test = all(m in test_set for m in members)
        assert all_in_dev or all_in_test, f"Prefix {prefix} split across dev and test"


def test_split_builder_is_deterministic() -> None:
    if not Path(DEFAULT_SOURCE_DIR).exists():
        pytest.skip("inv-cdip-source directory not present")
    m1 = build_split_manifest(DEFAULT_SOURCE_DIR, seed=42)
    m2 = build_split_manifest(DEFAULT_SOURCE_DIR, seed=42)
    assert m1["dev"] == m2["dev"]
    assert m1["test"] == m2["test"]
    assert m1["content_sha256"] == m2["content_sha256"]


def test_validate_manifest_catches_tampering() -> None:
    manifest, _ = load_manifest(DEFAULT_MANIFEST_PATH)

    # Overlap between dev and test
    tampered_overlap = copy.deepcopy(manifest)
    tampered_overlap["test"][0] = tampered_overlap["dev"][0]
    with pytest.raises(ValueError, match="Overlap"):
        validate_manifest(tampered_overlap)

    # Wrong dev count
    tampered_count = copy.deepcopy(manifest)
    tampered_count["dev"].pop()
    with pytest.raises(ValueError, match="Expected 200 dev IDs"):
        validate_manifest(tampered_count)

    # Bad content hash
    tampered_hash = copy.deepcopy(manifest)
    tampered_hash["content_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="content_sha256 mismatch"):
        validate_manifest(tampered_hash)
