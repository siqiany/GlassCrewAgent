from __future__ import annotations

import re
import sys
from pathlib import Path
from zipfile import ZipFile

import pypdfium2 as pdfium
from docx import Document


ROOT = Path(__file__).resolve().parents[1]
DOCX = ROOT / "MatOptAgent_current_hierarchical_CVAE_rewrite_v3.docx"
PDF = ROOT / "rendered_cvae_v3" / "MatOptAgent_current_hierarchical_CVAE_rewrite_v3.pdf"
OUT = ROOT / "rendered_cvae_v3"


def structural_checks():
    doc = Document(DOCX)
    text = "\n".join(p.text for p in doc.paragraphs)
    required = [
        "Composition Generator Agent",
        "Compound representation and leakage-controlled hierarchy",
        "Held-out performance of hierarchical compound generation",
        "Five-seed reproducibility",
        "Interpretation and applicability boundary",
        "GlassNet and VITRIFY",
        "29,684",
        "0.8477 ± 0.0046",
        "94.14%",
        "No dedicated chalcogenide expert",
    ]
    for term in required:
        if term not in text:
            raise AssertionError(f"missing required text: {term}")
    forbidden = [
        "76-element glass compositions",
        "76 element outputs",
        "Tg prediction",
        "automatic imputation",
        "ensures convergence",
        "experimental validation by GlassNet",
    ]
    for term in forbidden:
        if term.lower() in text.lower():
            raise AssertionError(f"obsolete/overclaim text remains: {term}")
    if len(doc.tables) != 5:
        raise AssertionError(f"expected 5 tables, found {len(doc.tables)}")
    with ZipFile(DOCX) as archive:
        document_xml = archive.read("word/document.xml").decode("utf-8")
        equation_count = len(re.findall(r"<m:oMathPara", document_xml))
        drawing_count = len(re.findall(r"<w:drawing", document_xml))
        if equation_count != 8:
            raise AssertionError(f"expected 8 editable equations, found {equation_count}")
        if drawing_count != 3:
            raise AssertionError(f"expected 3 embedded figures, found {drawing_count}")
    return {
        "paragraphs": len(doc.paragraphs),
        "tables": len(doc.tables),
        "equations": equation_count,
        "figures": drawing_count,
    }


def render_pdf():
    OUT.mkdir(parents=True, exist_ok=True)
    pdf = pdfium.PdfDocument(str(PDF))
    paths = []
    for index in range(len(pdf)):
        page = pdf[index]
        bitmap = page.render(scale=2.0)
        image = bitmap.to_pil()
        path = OUT / f"page-{index + 1:02d}.png"
        image.save(path)
        paths.append(path)
    return paths


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    summary = structural_checks()
    paths = render_pdf()
    print({**summary, "rendered_pages": len(paths), "page_files": [p.name for p in paths]})


if __name__ == "__main__":
    main()
