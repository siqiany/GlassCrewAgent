from pathlib import Path
import sys
from docx import Document


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(
        "MatOptAgent_reorganized_Methods_agent_centric_equations_v2.docx"
    )
    doc = Document(path)
    for index, paragraph in enumerate(doc.paragraphs):
        text = paragraph.text.strip()
        if not text:
            continue
        style = paragraph.style.name if paragraph.style is not None else ""
        print(f"{index:04d}\t{style}\t{text}")


if __name__ == "__main__":
    main()
