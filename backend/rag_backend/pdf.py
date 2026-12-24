from io import BytesIO

from pypdf import PdfReader


def extract_pdf_text(data: bytes) -> str:
    reader = PdfReader(BytesIO(data))
    pages = []
    try:
        for page in reader.pages:
            pages.append((page.extract_text() or "").rstrip("\n"))
    finally:
        stream = getattr(reader, "stream", None)
        if stream is not None:
            stream.close()

    total = len(pages)
    text = ""
    for index, page_text in enumerate(pages, start=1):
        text += f"{page_text}\n\n-- {index} of {total} --\n\n"
    return text
