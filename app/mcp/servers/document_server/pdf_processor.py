from pathlib import Path

import pymupdf


MAX_PDF_BYTES = 25 * 1024 * 1024


class PdfDocumentError(ValueError):
    pass


def validate_pdf(path: str | Path) -> Path:
    pdf_path = Path(path)
    if not pdf_path.is_absolute():
        project_root = Path(__file__).resolve().parents[4]
        pdf_path = (project_root / pdf_path).resolve()
    if not pdf_path.is_file():
        raise PdfDocumentError(f"PDF document was not found: {pdf_path}")
    if pdf_path.stat().st_size > MAX_PDF_BYTES:
        raise PdfDocumentError("PDF exceeds the 25 MB size limit")
    with pdf_path.open("rb") as handle:
        if handle.read(5) != b"%PDF-":
            raise PdfDocumentError("File is not a valid PDF")
    return pdf_path


def extract_pdf_text(path: str | Path) -> dict:
    pdf_path = validate_pdf(path)
    with pymupdf.open(pdf_path) as document:
        if document.is_encrypted:
            raise PdfDocumentError("Encrypted PDF documents are not supported")
        if document.page_count < 1:
            raise PdfDocumentError("PDF contains no pages")

        pages: list[dict] = []
        full_text: list[str] = []
        for page_number, page in enumerate(document, start=1):
            text = page.get_text("text").strip()
            pages.append({"page": page_number, "text": text})
            if text:
                full_text.append(f"[Page {page_number}]\n{text}")

    text = "\n\n".join(full_text)
    if not text.strip():
        raise PdfDocumentError("PDF contains no extractable text")
    return {
        "document_path": str(pdf_path),
        "page_count": len(pages),
        "text": text,
        "pages": pages,
    }
