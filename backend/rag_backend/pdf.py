import logging
import os
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)

SCRIPT = Path(__file__).resolve().parents[1] / "extract_pdf.mjs"
DEFAULT_ROOT = Path(__file__).resolve().parents[2]
PDF_PARSE_TIMEOUT_SECONDS = 60


class PdfRuntimeError(RuntimeError):
    pass


def extract_pdf_text(data: bytes) -> str:
    try:
        completed = subprocess.run(
            ["node", str(SCRIPT)],
            input=data,
            cwd=os.environ.get("PDF_PARSE_ROOT", str(DEFAULT_ROOT)),
            capture_output=True,
            check=False,
            timeout=PDF_PARSE_TIMEOUT_SECONDS,
        )
    except FileNotFoundError as error:
        logger.exception("Node is not available for PDF extraction")
        raise PdfRuntimeError("Node is not available for PDF extraction") from error
    except subprocess.TimeoutExpired as error:
        logger.exception("PDF extraction timed out")
        raise RuntimeError("Unable to read text from the PDF") from error

    if completed.returncode != 0:
        stderr = completed.stderr.decode("utf-8", errors="replace")
        if "Cannot find package" in stderr or "ERR_MODULE_NOT_FOUND" in stderr:
            logger.error("pdf-parse is not available for PDF extraction: %s", stderr)
            raise PdfRuntimeError("pdf-parse is not available for PDF extraction")
        raise RuntimeError("Unable to read text from the PDF")
    return completed.stdout.decode("utf-8")
