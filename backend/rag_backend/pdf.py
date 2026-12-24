from io import BytesIO

from pypdf import PdfReader


def extract_pdf_text(data: bytes) -> str:
    reader = PdfReader(BytesIO(data))
    pages = []
    try:
        for page in reader.pages:
            pages.append(page.extract_text() or "")
    finally:
        stream = getattr(reader, "stream", None)
        if stream is not None:
            stream.close()
    return "\n".join(pages)
