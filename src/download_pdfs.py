"""Download INV-CDIP PDFs into gitignored data/raw/ and render pages to PNG.

Reads only ``image_dims`` from reference annotations to check rendered page 1
dimensions against the INV-CDIP coordinate frame (never inspects field values).
"""

from __future__ import annotations

import argparse
import ast
import json
import time
from pathlib import Path
from typing import Any

import httpx
import pypdfium2 as pdfium

from src.split import DEFAULT_MANIFEST_PATH, DEFAULT_SOURCE_DIR, load_split_ids

PDF_URL_ROOT = "https://ucsf-idl-dataset.s3.amazonaws.com"
DOCS_PAGE_ROOT = "https://www.industrydocuments.ucsf.edu/docs"
DEFAULT_RAW_DIR = Path("data/raw")
DEFAULT_RENDERED_DIR = Path("data/rendered")
DEFAULT_DPI = 200


def build_pdf_url(doc_id: str) -> str:
    """Construct the UCSF IDL direct PDF URL matching inv-cdip-source/download_data.py."""
    prefix_path = "/".join(doc_id[:4])
    return f"{PDF_URL_ROOT}/{prefix_path}/{doc_id}/{doc_id}.pdf"


def build_doc_page_url(doc_id: str) -> str:
    return f"{DOCS_PAGE_ROOT}/{doc_id}"


def read_ref_dims(doc_id: str, source_dir: Path = DEFAULT_SOURCE_DIR) -> tuple[int, int] | None:
    """Read only (height, width) from annotation JSON without inspecting field values."""
    anno_path = source_dir / "annotation" / f"{doc_id}.json"
    if not anno_path.exists():
        return None
    raw = json.loads(anno_path.read_text(encoding="utf-8"))
    dims = ast.literal_eval(raw["image_dims"])
    return int(dims[0]), int(dims[1])


def render_pdf_pages(
    pdf_path: Path,
    out_dir: Path,
    dpi: int = DEFAULT_DPI,
) -> list[tuple[int, int]]:
    """Render every page of ``pdf_path`` to PNG and return ``[(height, width), ...]``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    scale = dpi / 72.0
    dims: list[tuple[int, int]] = []
    doc = pdfium.PdfDocument(str(pdf_path))
    try:
        for page_index in range(len(doc)):
            page = doc[page_index]
            bitmap = page.render(scale=scale)
            pil_image = bitmap.to_pil()
            out_path = out_dir / f"page_{page_index + 1:03d}.png"
            pil_image.save(out_path)
            dims.append((pil_image.height, pil_image.width))
            bitmap.close()
            page.close()
    finally:
        doc.close()
    return dims


def fetch_and_render_one(
    client: httpx.Client,
    doc_id: str,
    raw_dir: Path,
    rendered_dir: Path,
    source_dir: Path,
    dpi: int = DEFAULT_DPI,
    skip_existing: bool = True,
) -> dict[str, Any]:
    """Download one PDF (if missing) and render all its pages, returning a log record."""
    url = build_pdf_url(doc_id)
    pdf_path = raw_dir / f"{doc_id}.pdf"
    doc_render_dir = rendered_dir / doc_id
    ref_dims = read_ref_dims(doc_id, source_dir=source_dir)

    record: dict[str, Any] = {
        "doc_id": doc_id,
        "url": url,
        "fileurl": build_doc_page_url(doc_id),
        "pdf_status": None,
        "http_status": None,
        "bytes": 0,
        "page_count": 0,
        "rendered_dims_p1": None,
        "ref_dims": list(ref_dims) if ref_dims else None,
        "dims_match": None,
        "error": None,
    }

    try:
        if skip_existing and pdf_path.exists() and pdf_path.read_bytes()[:5] == b"%PDF-":
            record["pdf_status"] = "cached"
            record["bytes"] = pdf_path.stat().st_size
        else:
            resp = client.get(url)
            record["http_status"] = resp.status_code
            if resp.status_code != 200:
                record["pdf_status"] = "failed"
                record["error"] = f"HTTP {resp.status_code} from {url}"
                return record
            content = resp.content
            if not content.startswith(b"%PDF-"):
                record["pdf_status"] = "failed"
                record["error"] = (
                    f"Response was not a PDF (content-type={resp.headers.get('content-type')}, "
                    f"first_bytes={content[:16]!r})"
                )
                return record
            raw_dir.mkdir(parents=True, exist_ok=True)
            pdf_path.write_bytes(content)
            record["pdf_status"] = "downloaded"
            record["bytes"] = len(content)

        page_dims = render_pdf_pages(pdf_path, doc_render_dir, dpi=dpi)
        record["page_count"] = len(page_dims)
        if page_dims:
            record["rendered_dims_p1"] = list(page_dims[0])
            if ref_dims is not None:
                record["dims_match"] = page_dims[0] == ref_dims
    except Exception as exc:  # noqa: BLE001 — log every failure honestly per doc
        record["pdf_status"] = "failed"
        record["error"] = f"{type(exc).__name__}: {exc}"

    return record


def select_doc_ids(
    split: str,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    limit: int | None = None,
) -> list[str]:
    if split == "dev":
        ids = load_split_ids("dev", manifest_path)
    elif split == "test":
        ids = load_split_ids("test", manifest_path)
    elif split == "all":
        ids = load_split_ids("dev", manifest_path) + load_split_ids("test", manifest_path)
    else:
        raise ValueError(f"split must be 'dev', 'test', or 'all', got {split!r}")
    return ids[:limit] if limit is not None else ids


def main() -> None:
    parser = argparse.ArgumentParser(description="Download INV-CDIP PDFs and render pages.")
    parser.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of docs (smoke test).")
    parser.add_argument("--dpi", type=int, default=DEFAULT_DPI)
    parser.add_argument("--delay", type=float, default=0.5, help="Polite delay between requests (s).")
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    parser.add_argument("--rendered-dir", type=Path, default=DEFAULT_RENDERED_DIR)
    parser.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE_DIR)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    parser.add_argument("--log", type=Path, default=DEFAULT_RAW_DIR / "download_log.jsonl")
    parser.add_argument("--no-skip-existing", action="store_true")
    args = parser.parse_args()

    doc_ids = select_doc_ids(args.split, manifest_path=args.manifest, limit=args.limit)
    args.raw_dir.mkdir(parents=True, exist_ok=True)
    args.rendered_dir.mkdir(parents=True, exist_ok=True)
    args.log.parent.mkdir(parents=True, exist_ok=True)

    headers = {"User-Agent": "cmul8-invoice-extraction-research/0.1 (academic assignment)"}
    ok = 0
    failed = 0
    dims_matched = 0

    with httpx.Client(headers=headers, follow_redirects=True, timeout=30.0) as client, args.log.open(
        "a", encoding="utf-8"
    ) as log_file:
        for i, doc_id in enumerate(doc_ids, start=1):
            rec = fetch_and_render_one(
                client=client,
                doc_id=doc_id,
                raw_dir=args.raw_dir,
                rendered_dir=args.rendered_dir,
                source_dir=args.source_dir,
                dpi=args.dpi,
                skip_existing=not args.no_skip_existing,
            )
            log_file.write(json.dumps(rec) + "\n")
            log_file.flush()

            if rec["pdf_status"] in {"downloaded", "cached"} and rec["error"] is None:
                ok += 1
                if rec["dims_match"] is True:
                    dims_matched += 1
                print(
                    f"[{i}/{len(doc_ids)}] OK {doc_id} status={rec['pdf_status']} "
                    f"http={rec['http_status']} bytes={rec['bytes']} pages={rec['page_count']} "
                    f"p1={rec['rendered_dims_p1']} ref={rec['ref_dims']} dims_match={rec['dims_match']}"
                )
            else:
                failed += 1
                print(
                    f"[{i}/{len(doc_ids)}] FAIL {doc_id} http={rec['http_status']} "
                    f"error={rec['error']}"
                )

            if i < len(doc_ids) and args.delay > 0 and rec["pdf_status"] != "cached":
                time.sleep(args.delay)

    print(
        f"\nSummary: attempted={len(doc_ids)} ok={ok} failed={failed} "
        f"dims_match={dims_matched}/{ok}"
    )


if __name__ == "__main__":
    main()
