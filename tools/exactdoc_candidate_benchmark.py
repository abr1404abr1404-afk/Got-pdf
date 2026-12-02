#!/usr/bin/env python3
"""Optional exactdoc benchmark for born-digital PDFs; never changes production routing."""
from __future__ import annotations
import argparse
import json
import re
import subprocess
import tempfile
import unicodedata
from pathlib import Path

import pymupdf
from docx import Document

try:
    from rapidfuzz.distance import Levenshtein
except ImportError:
    Levenshtein = None


def normalize(value: str) -> str:
    value = unicodedata.normalize("NFC", value or "")
    value = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", value)
    return re.sub(r"\s+", "", value)


def cer(reference: str, actual: str) -> float | None:
    left, right = normalize(reference), normalize(actual)
    if not left:
        return None
    if Levenshtein is not None:
        return round(float(Levenshtein.normalized_distance(left, right)), 4)
    # Avoid quadratic memory/time on long documents when the optional fast
    # implementation is unavailable. Short pages still use exact Levenshtein.
    if max(len(left), len(right)) > 5000:
        return None
    previous = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        current = [i]
        for j, b in enumerate(right, 1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (a != b)))
        previous = current
    return round(previous[-1] / len(left), 4)


def docx_text(document: Document) -> str:
    blocks = []
    for child in document.element.body.iterchildren():
        if child.tag.endswith("}p"):
            from docx.text.paragraph import Paragraph
            value = Paragraph(child, document).text.strip()
            if value:
                blocks.append(value)
        elif child.tag.endswith("}tbl"):
            from docx.table import Table
            table = Table(child, document)
            for row in table.rows:
                for cell in row.cells:
                    value = cell.text.strip()
                    if value:
                        blocks.append(value)
    return "\n".join(blocks)


def run(source_path: Path, output_dir: Path) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    report_path = output_dir / "exactdoc-candidate-report.json"
    try:
        from exactdoc import convert
    except ImportError:
        report = {"status": "not_installed", "production_eligible": False}
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report
    source = pymupdf.open(source_path)
    reference = "\n".join(page.get_text("text") or "" for page in source)
    page_count = source.page_count
    if not reference.strip():
        source.close()
        report = {"status": "no_native_text", "production_eligible": False}
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report
    docx_path = output_dir / "exactdoc-candidate.docx"
    try:
        convert(str(source_path), str(docx_path), refine_rounds=0, oracle="none")
        if not docx_path.is_file():
            raise RuntimeError("exactdoc did not create the expected DOCX file")
        document = Document(docx_path)
        extracted = docx_text(document)
        text_error = cer(reference, extracted)
        render_report = {"status": "not_attempted"}
        with tempfile.TemporaryDirectory(prefix="exactdoc-render-") as temp:
            temp_path = Path(temp)
            profile = temp_path / "lo-profile"
            render_dir = temp_path / "rendered"
            render_dir.mkdir()
            result = subprocess.run(
                ["libreoffice", f"-env:UserInstallation={profile.as_uri()}",
                 "--headless", "--convert-to", "pdf", "--outdir", str(render_dir), str(docx_path)],
                capture_output=True, text=True, timeout=120, check=False,
            )
            rendered_path = render_dir / "exactdoc-candidate.pdf"
            if result.returncode == 0 and rendered_path.is_file():
                rendered = pymupdf.open(rendered_path)
                try:
                    render_report = {
                        "status": "rendered",
                        "source_pages": page_count,
                        "output_pages": rendered.page_count,
                        "page_count_match": rendered.page_count == page_count,
                        "first_page_width_pt": round(rendered[0].rect.width, 2) if rendered.page_count else None,
                        "first_page_height_pt": round(rendered[0].rect.height, 2) if rendered.page_count else None,
                    }
                finally:
                    rendered.close()
            else:
                render_report = {"status": "render_failed", "stderr": (result.stderr or result.stdout)[-1000:]}
        report = {
            "status": "candidate_measured",
            "engine": "exactdoc",
            "source_pages": page_count,
            "output_bytes": docx_path.stat().st_size,
            "editable_characters": len(extracted),
            "reading_sequence_cer": text_error,\n            "cer_metric": "rapidfuzz_levenshtein" if Levenshtein is not None else "exact_levenshtein_short_documents_only",
            "render": render_report,
            "production_eligible": False,
            "note": "Experimental only; exactdoc documents partial RTL support and does not process scans.",
        }
    except Exception as exc:
        report = {
            "status": "candidate_failed",
            "error": (type(exc).__name__ + ": " + str(exc))[:1000],
            "production_eligible": False,
        }
    finally:
        source.close()
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, default=Path("tests/e2e/artifacts/exactdoc"))
    args = parser.parse_args()
    if not args.input.is_file():
        raise SystemExit("Input PDF does not exist: " + str(args.input))
    print(json.dumps(run(args.input, args.output_dir), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
