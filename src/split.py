"""Deterministic, frozen 200/150 split builder, validator, and loader.

Only reads non-value metadata (document IDs and ``image_dims``) so that test
annotation field values are never inspected when constructing the split.
"""

from __future__ import annotations

import argparse
import ast
import collections
import hashlib
import json
import random
from pathlib import Path
from typing import Any

EXPECTED_TOTAL = 350
EXPECTED_DEV = 200
EXPECTED_TEST = 150
DEFAULT_SEED = 42
DEFAULT_SOURCE_DIR = Path("../inv-cdip-source")
DEFAULT_MANIFEST_PATH = Path("data/split_manifest.json")


def compute_file_sha256(path: Path) -> str:
    """Return hex SHA-256 digest of a file's raw bytes."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compute_split_content_sha256(dev_ids: list[str], test_ids: list[str]) -> str:
    """Return canonical SHA-256 digest of the sorted dev and test ID lists."""
    payload = json.dumps(
        {"dev": sorted(dev_ids), "test": sorted(test_ids)},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _read_doc_ids(source_dir: Path) -> list[str]:
    id_file = source_dir / "test_set.txt"
    if not id_file.exists():
        raise FileNotFoundError(f"Document ID list not found: {id_file}")
    ids = [line.strip() for line in id_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(ids) != EXPECTED_TOTAL or len(set(ids)) != EXPECTED_TOTAL:
        raise ValueError(
            f"Expected {EXPECTED_TOTAL} unique IDs in {id_file}, "
            f"got {len(ids)} total / {len(set(ids))} unique."
        )
    return ids


def _read_image_dims_only(anno_path: Path) -> tuple[int, int]:
    """Extract only (height, width) from an annotation JSON without reading field values."""
    raw = json.loads(anno_path.read_text(encoding="utf-8"))
    dims = ast.literal_eval(raw["image_dims"])
    height, width = int(dims[0]), int(dims[1])
    return (height, width)


def _bucket_name(dims: tuple[int, int], frequent_dims: set[tuple[int, int]]) -> str:
    if dims in frequent_dims:
        return f"{dims[0]}x{dims[1]}"
    orientation = "portrait" if dims[0] >= dims[1] else "landscape"
    return f"other_{orientation}"


def build_split_manifest(
    source_dir: Path = DEFAULT_SOURCE_DIR,
    seed: int = DEFAULT_SEED,
    min_bucket_count: int = 10,
) -> dict[str, Any]:
    """Create a deterministic grouped & stratified 200 dev / 150 test manifest.

    Grouping:
      - Documents sharing the same 4-character ID prefix stay in the same split
        so potential near-duplicates or same-batch documents never leak.
    Stratification:
      - Groups are stratified by ``image_dims`` bucket (dimensions appearing at
        least ``min_bucket_count`` times get their own bucket; rarer ones are
        grouped by orientation). No annotation field values are read.
    """
    ids = _read_doc_ids(source_dir)
    anno_dir = source_dir / "annotation"

    dims_by_id: dict[str, tuple[int, int]] = {}
    dims_counter: collections.Counter[tuple[int, int]] = collections.Counter()
    for doc_id in ids:
        anno_path = anno_dir / f"{doc_id}.json"
        if not anno_path.exists():
            raise FileNotFoundError(f"Missing annotation JSON for {doc_id}: {anno_path}")
        dims = _read_image_dims_only(anno_path)
        dims_by_id[doc_id] = dims
        dims_counter[dims] += 1

    frequent_dims = {d for d, count in dims_counter.items() if count >= min_bucket_count}

    # Group document IDs by 4-character prefix
    prefix_groups: dict[str, list[str]] = collections.defaultdict(list)
    for doc_id in sorted(ids):
        prefix_groups[doc_id[:4]].append(doc_id)

    multi_doc_prefixes = {p: members for p, members in prefix_groups.items() if len(members) > 1}

    # Assign each prefix group to a stratification bucket (using its first member's dims)
    groups_by_bucket: dict[str, list[list[str]]] = collections.defaultdict(list)
    for prefix in sorted(prefix_groups):
        members = sorted(prefix_groups[prefix])
        bucket = _bucket_name(dims_by_id[members[0]], frequent_dims)
        groups_by_bucket[bucket].append(members)

    rng = random.Random(seed)
    dev_groups: list[list[str]] = []
    test_groups: list[list[str]] = []
    bucket_summary: dict[str, dict[str, int]] = {}

    # Proportional allocation within each bucket
    target_ratio = EXPECTED_DEV / EXPECTED_TOTAL
    for bucket in sorted(groups_by_bucket):
        groups = list(groups_by_bucket[bucket])
        rng.shuffle(groups)
        bucket_total = sum(len(g) for g in groups)
        bucket_dev_target = round(bucket_total * target_ratio)

        b_dev: list[list[str]] = []
        b_test: list[list[str]] = []
        dev_count = 0
        for g in groups:
            if dev_count + len(g) <= bucket_dev_target or (
                abs((dev_count + len(g)) - bucket_dev_target)
                < abs(dev_count - bucket_dev_target)
            ):
                b_dev.append(g)
                dev_count += len(g)
            else:
                b_test.append(g)

        dev_groups.extend(b_dev)
        test_groups.extend(b_test)
        bucket_summary[bucket] = {
            "total": bucket_total,
            "dev": sum(len(g) for g in b_dev),
            "test": sum(len(g) for g in b_test),
        }

    # Exact-size adjustment using single-document groups only (never splits a multi-doc group)
    current_dev = sum(len(g) for g in dev_groups)
    while current_dev > EXPECTED_DEV:
        idx = next(i for i, g in enumerate(dev_groups) if len(g) == 1)
        test_groups.append(dev_groups.pop(idx))
        current_dev -= 1
    while current_dev < EXPECTED_DEV:
        idx = next(i for i, g in enumerate(test_groups) if len(g) == 1)
        dev_groups.append(test_groups.pop(idx))
        current_dev += 1

    dev_ids = sorted(doc_id for g in dev_groups for doc_id in g)
    test_ids = sorted(doc_id for g in test_groups for doc_id in g)

    # Recompute final bucket summary after any exact-size adjustment
    dev_set = set(dev_ids)
    final_bucket_summary: dict[str, dict[str, int]] = collections.defaultdict(
        lambda: {"total": 0, "dev": 0, "test": 0}
    )
    for doc_id in ids:
        bucket = _bucket_name(dims_by_id[doc_id], frequent_dims)
        final_bucket_summary[bucket]["total"] += 1
        if doc_id in dev_set:
            final_bucket_summary[bucket]["dev"] += 1
        else:
            final_bucket_summary[bucket]["test"] += 1

    manifest: dict[str, Any] = {
        "schema_version": "1.0",
        "dataset": "Salesforce INV-CDIP (labeled subset, 350 documents)",
        "source_id_list": "inv-cdip-source/test_set.txt",
        "selection_method": "grouped_stratified_random",
        "seed": seed,
        "grouping_key": "4-character document ID prefix (doc_id[:4])",
        "multi_doc_prefix_groups": multi_doc_prefixes,
        "stratification_key": (
            f"image_dims bucket (exact HxW when count >= {min_bucket_count}, "
            "else other_portrait/other_landscape)"
        ),
        "test_values_inspected": False,
        "counts": {
            "total": len(dev_ids) + len(test_ids),
            "dev": len(dev_ids),
            "test": len(test_ids),
        },
        "bucket_summary": dict(sorted(final_bucket_summary.items())),
        "content_sha256": compute_split_content_sha256(dev_ids, test_ids),
        "dev": dev_ids,
        "test": test_ids,
    }
    validate_manifest(manifest, expected_universe=set(ids))
    return manifest


def validate_manifest(
    manifest: dict[str, Any],
    expected_universe: set[str] | None = None,
) -> None:
    """Raise ValueError if the split manifest violates any assignment invariant."""
    dev_ids = manifest.get("dev")
    test_ids = manifest.get("test")
    if not isinstance(dev_ids, list) or not isinstance(test_ids, list):
        raise TypeError("Manifest must contain 'dev' and 'test' lists.")

    if len(dev_ids) != EXPECTED_DEV:
        raise ValueError(f"Expected {EXPECTED_DEV} dev IDs, got {len(dev_ids)}.")
    if len(test_ids) != EXPECTED_TEST:
        raise ValueError(f"Expected {EXPECTED_TEST} test IDs, got {len(test_ids)}.")

    dev_set = set(dev_ids)
    test_set = set(test_ids)
    if len(dev_set) != len(dev_ids):
        raise ValueError("Duplicate document IDs found inside 'dev' split.")
    if len(test_set) != len(test_ids):
        raise ValueError("Duplicate document IDs found inside 'test' split.")

    overlap = dev_set & test_set
    if overlap:
        raise ValueError(f"Overlap between dev and test splits: {sorted(overlap)[:5]}")

    union = dev_set | test_set
    if len(union) != EXPECTED_TOTAL:
        raise ValueError(f"Expected {EXPECTED_TOTAL} total unique IDs, got {len(union)}.")

    if expected_universe is not None and union != expected_universe:
        missing = sorted(expected_universe - union)
        extra = sorted(union - expected_universe)
        raise ValueError(
            f"Manifest IDs do not match expected 350-document universe. "
            f"Missing: {missing[:5]}, Extra: {extra[:5]}"
        )

    expected_hash = manifest.get("content_sha256")
    actual_hash = compute_split_content_sha256(dev_ids, test_ids)
    if expected_hash != actual_hash:
        raise ValueError(
            f"Manifest content_sha256 mismatch: expected {expected_hash}, got {actual_hash}."
        )

    # Verify multi-document prefix groups were never split across dev and test
    for prefix, members in manifest.get("multi_doc_prefix_groups", {}).items():
        in_dev = [m for m in members if m in dev_set]
        in_test = [m for m in members if m in test_set]
        if in_dev and in_test:
            raise ValueError(f"Grouped prefix '{prefix}' was split across dev and test.")


def load_manifest(
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    source_dir: Path | None = None,
) -> tuple[dict[str, Any], str]:
    """Load and validate the frozen manifest, returning ``(manifest, file_sha256)``."""
    if not manifest_path.exists():
        raise FileNotFoundError(f"Split manifest not found: {manifest_path}")
    file_sha256 = compute_file_sha256(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    expected_universe = set(_read_doc_ids(source_dir)) if source_dir is not None else None
    validate_manifest(manifest, expected_universe=expected_universe)
    return manifest, file_sha256


def load_split_ids(
    split: str,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
) -> list[str]:
    """Return validated document IDs for ``'dev'`` or ``'test'`` only."""
    if split not in {"dev", "test"}:
        raise ValueError(f"Split must be 'dev' or 'test', got {split!r}.")
    manifest, _ = load_manifest(manifest_path)
    return list(manifest[split])


def main() -> None:
    parser = argparse.ArgumentParser(description="Build or verify the frozen INV-CDIP split.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build", help="Generate and write the split manifest.")
    p_build.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE_DIR)
    p_build.add_argument("--output", type=Path, default=DEFAULT_MANIFEST_PATH)
    p_build.add_argument("--seed", type=int, default=DEFAULT_SEED)
    p_build.add_argument("--force", action="store_true", help="Overwrite an existing manifest.")

    p_verify = sub.add_parser("verify", help="Verify an existing split manifest.")
    p_verify.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    p_verify.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE_DIR)

    args = parser.parse_args()

    if args.command == "build":
        if args.output.exists() and not args.force:
            raise FileExistsError(
                f"Manifest already exists at {args.output}. "
                "The split is frozen; pass --force only before experimentation begins."
            )
        manifest = build_split_manifest(source_dir=args.source_dir, seed=args.seed)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        file_sha = compute_file_sha256(args.output)
        print(f"Wrote {args.output} ({manifest['counts']['dev']} dev / {manifest['counts']['test']} test)")
        print(f"content_sha256: {manifest['content_sha256']}")
        print(f"file_sha256:    {file_sha}")
    elif args.command == "verify":
        src = args.source_dir if args.source_dir.exists() else None
        manifest, file_sha = load_manifest(args.manifest, source_dir=src)
        print(
            f"OK: {args.manifest} verified "
            f"({manifest['counts']['dev']} dev / {manifest['counts']['test']} test, "
            f"total={manifest['counts']['total']})"
        )
        print(f"content_sha256: {manifest['content_sha256']}")
        print(f"file_sha256:    {file_sha}")


if __name__ == "__main__":
    main()
