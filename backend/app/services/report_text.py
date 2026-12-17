"""
Text extraction from uploaded medical reports (Data Collection Agent).

Runs entirely on this server: PDF text layer first, local Tesseract OCR for images and scanned PDFs. Report files
are NEVER sent to an external model -- an image cannot be redacted, so it must not leave the system.

Each page records HOW it was read and, for OCR, Tesseract's mean word confidence.
"""
from __future__ import annotations

import io
from dataclasses import dataclass

MAX_BYTES = 8 * 1024 * 1024
MAX_PAGES = 10
MAX_PIXELS = 30_000_000
MIN_TEXT_LAYER_CHARS = 25


class ReportReadError(ValueError):
    """The file cannot be read. The message is safe to show to the user."""


class OCRUnavailableError(ReportReadError):
    pass


@dataclass
class Page:
    number: int
    text: str
    method: str                      # "pdf_text" | "ocr"
    ocr_confidence: float | None     # 0..1, Tesseract's own estimate; None for a text layer


def sniff_kind(data: bytes) -> str:
    """Decide by content, not by file name."""
    if data[:5] == b"%PDF-":
        return "pdf"
    if data[:8] == b"\x89PNG\r\n\x1a\n" or data[:3] == b"\xff\xd8\xff":
        return "image"
    raise ReportReadError("Only PDF, PNG and JPEG reports are supported.")


def _ocr(image, number: int) -> Page:
    try:
        import pytesseract
        d = pytesseract.image_to_data(image.convert("L"), config="--psm 6", output_type=pytesseract.Output.DICT,
                                      timeout=60)
    except ImportError as exc:
        raise OCRUnavailableError("Image reading is not available on this server (pytesseract is missing).") from exc
    except RuntimeError as exc:
        raise ReportReadError("Reading the image took too long. Try a smaller or clearer scan.") from exc
    except OSError as exc:  # TesseractNotFoundError subclasses EnvironmentError
        raise OCRUnavailableError(
            "Image reading is not available on this server (Tesseract is not installed). "
            "Upload a PDF with selectable text instead.") from exc

    lines: dict[tuple, list[str]] = {}
    confs: list[float] = []
    for i, word in enumerate(d["text"]):
        if not word.strip():
            continue
        lines.setdefault((d["block_num"][i], d["par_num"][i], d["line_num"][i]), []).append(word)
        c = float(d["conf"][i])
        if c >= 0:
            confs.append(c / 100.0)
    text = "\n".join(" ".join(words) for words in lines.values())
    return Page(number, text, "ocr", round(sum(confs) / len(confs), 3) if confs else 0.0)


def _read_image(data: bytes) -> list[Page]:
    from PIL import Image, ImageOps
    try:
        img = Image.open(io.BytesIO(data))
        if img.width * img.height > MAX_PIXELS:
            raise ReportReadError("Image is too large. Use at most 30 megapixels.")
        img = ImageOps.exif_transpose(img)
        img.load()
    except ReportReadError:
        raise
    except Exception as exc:
        raise ReportReadError("The image file is damaged or unreadable.") from exc
    if img.width < 1600:  # small scans OCR badly; upscale before reading
        scale = 1600 / img.width
        if img.width * img.height * scale * scale <= MAX_PIXELS:
            img = img.resize((1600, int(img.height * scale)))
    return [_ocr(img, 1)]


def _read_pdf(data: bytes) -> list[Page]:
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ReportReadError("Password-protected PDFs are not supported.")
        total = len(reader.pages)
    except ReportReadError:
        raise
    except Exception as exc:
        raise ReportReadError("The PDF file is damaged or unreadable.") from exc
    if total > MAX_PAGES:
        raise ReportReadError(f"The PDF has {total} pages; the limit is {MAX_PAGES}.")

    pages: list[Page] = []
    for i, page in enumerate(reader.pages):
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        if len(text.strip()) >= MIN_TEXT_LAYER_CHARS:
            pages.append(Page(i + 1, text, "pdf_text", None))
            continue
        pages.append(_ocr_pdf_page(data, i))
    return pages


def _ocr_pdf_page(data: bytes, index: int) -> Page:
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:
        raise OCRUnavailableError("Scanned PDFs are not supported on this server (pypdfium2 is missing).") from exc
    doc = pdfium.PdfDocument(data)
    try:
        page = doc[index]
        w, h = page.get_size()
        scale = min(3.0, (MAX_PIXELS / max(w * h, 1)) ** 0.5)
        return _ocr(page.render(scale=scale).to_pil(), index + 1)
    finally:
        doc.close()


def read_report(data: bytes) -> list[Page]:
    if not data:
        raise ReportReadError("The file is empty.")
    if len(data) > MAX_BYTES:
        raise ReportReadError("The file is larger than 8 MB.")
    return _read_pdf(data) if sniff_kind(data) == "pdf" else _read_image(data)
