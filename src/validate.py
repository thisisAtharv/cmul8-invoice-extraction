"""Schema and semantic validator for all project data contracts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

SCHEMAS_DIR = Path("schemas")

SCHEMA_MAP = {
    "extraction": ("extraction_record.schema.json", "jsonl"),
    "proposals": ("grounded_proposal.schema.json", "jsonl"),
    "ls-import": ("label_studio_task.schema.json", "json_array"),
    "ls-export": ("label_studio_export.schema.json", "json_array"),
    "review-changes": ("review_change.schema.json", "jsonl"),
}


def load_validator(kind: str, schemas_dir: Path = SCHEMAS_DIR) -> Draft202012Validator:
    """Load a Draft 2020-12 JSON Schema validator for the given contract kind."""
    if kind not in SCHEMA_MAP:
        raise ValueError(f"Unknown contract kind {kind!r}. Choose from {sorted(SCHEMA_MAP)}.")
    filename, _ = SCHEMA_MAP[kind]
    schema_path = schemas_dir / filename
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    return Draft202012Validator(schema)


def _load_records(path: Path, fmt: str) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8")
    if fmt == "jsonl":
        records: list[dict[str, Any]] = []
        for line_no, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if not stripped:
                continue
            obj = json.loads(stripped)
            if not isinstance(obj, dict):
                raise TypeError(f"{path}:{line_no}: expected JSON object, got {type(obj).__name__}")
            records.append(obj)
        return records
    data = json.loads(text)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return [data]
    raise TypeError(f"{path}: expected JSON array or object, got {type(data).__name__}")


def validate_records(
    kind: str,
    records: list[dict[str, Any]],
    schemas_dir: Path = SCHEMAS_DIR,
) -> list[str]:
    """Validate records against schema + semantic rules. Return list of error strings."""
    validator = load_validator(kind, schemas_dir=schemas_dir)
    errors: list[str] = []

    seen_ids: set[str] = set()
    for idx, rec in enumerate(records):
        for err in validator.iter_errors(rec):
            loc = ".".join(str(p) for p in err.path) or "<root>"
            errors.append(f"record[{idx}] {loc}: {err.message}")

        if kind == "extraction":
            doc_id = rec.get("id")
            if isinstance(doc_id, str):
                if doc_id in seen_ids:
                    errors.append(f"record[{idx}] id: duplicate document id {doc_id!r}")
                seen_ids.add(doc_id)

        elif kind == "proposals":
            pid = rec.get("proposal_id")
            if isinstance(pid, str):
                if pid in seen_ids:
                    errors.append(f"record[{idx}] proposal_id: duplicate proposal_id {pid!r}")
                seen_ids.add(pid)
            box = rec.get("box")
            pw = rec.get("page_width")
            ph = rec.get("page_height")
            if (
                isinstance(box, list)
                and len(box) == 4
                and isinstance(pw, int)
                and isinstance(ph, int)
            ):
                x1, y1, x2, y2 = box
                if not (x1 < x2 <= pw):
                    errors.append(
                        f"record[{idx}] box: expected x1 < x2 <= page_width ({pw}), "
                        f"got [{x1}, {x2}]"
                    )
                if not (y1 < y2 <= ph):
                    errors.append(
                        f"record[{idx}] box: expected y1 < y2 <= page_height ({ph}), "
                        f"got [{y1}, {y2}]"
                    )

        elif kind == "review-changes":
            cid = rec.get("change_id")
            if isinstance(cid, str):
                if cid in seen_ids:
                    errors.append(f"record[{idx}] change_id: duplicate change_id {cid!r}")
                seen_ids.add(cid)
            action = rec.get("action")
            proposal_id = rec.get("proposal_id")
            before = rec.get("before")
            after = rec.get("after")
            if action == "add":
                if proposal_id is not None:
                    errors.append(f"record[{idx}] proposal_id: must be null when action='add'")
                if before is not None:
                    errors.append(f"record[{idx}] before: must be null when action='add'")
                if after is None:
                    errors.append(f"record[{idx}] after: must not be null when action='add'")
            elif action == "reject":
                if proposal_id is None:
                    errors.append(
                        f"record[{idx}] proposal_id: must not be null when action='reject'"
                    )
                if after is not None:
                    errors.append(f"record[{idx}] after: must be null when action='reject'")

    return errors


def validate_file(kind: str, path: Path, schemas_dir: Path = SCHEMAS_DIR) -> tuple[int, list[str]]:
    """Load and validate a file. Returns ``(record_count, errors)``."""
    _, fmt = SCHEMA_MAP[kind]
    records = _load_records(path, fmt)
    errors = validate_records(kind, records, schemas_dir=schemas_dir)
    return len(records), errors


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate data files against JSON Schemas.")
    parser.add_argument("kind", choices=sorted(SCHEMA_MAP))
    parser.add_argument("path", type=Path)
    parser.add_argument("--schemas-dir", type=Path, default=SCHEMAS_DIR)
    args = parser.parse_args()

    count, errors = validate_file(args.kind, args.path, schemas_dir=args.schemas_dir)
    if errors:
        print(f"INVALID ({len(errors)} error(s) in {count} record(s)):")
        for msg in errors[:20]:
            print(f"  - {msg}")
        raise SystemExit(1)
    print(f"VALID: {args.path} ({count} record(s), kind={args.kind})")


if __name__ == "__main__":
    main()
