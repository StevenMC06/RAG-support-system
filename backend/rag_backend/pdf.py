import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "extract_pdf.mjs"
DEFAULT_ROOT = Path(__file__).resolve().parents[2]


def extract_pdf_text(data: bytes) -> str:
    completed = subprocess.run(
        ["node", str(SCRIPT)],
        input=data,
        cwd=os.environ.get("PDF_PARSE_ROOT", str(DEFAULT_ROOT)),
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError("Unable to read text from the PDF")
    return completed.stdout.decode("utf-8")
