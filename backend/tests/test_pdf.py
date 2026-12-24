from unittest.mock import patch

import pytest

from rag_backend.pdf import PdfRuntimeError, extract_pdf_text


def _minimal_pdf(lines: list[str]) -> bytes:
    content_lines = ["BT /F1 12 Tf 72 720 Td"]
    for index, line in enumerate(lines):
        if index:
            content_lines.append("0 -20 Td")
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        content_lines.append(f"({escaped}) Tj")
    content_lines.append("ET")
    stream = "\n".join(content_lines).encode("latin1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    parts = [b"%PDF-1.1\n"]
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(sum(len(part) for part in parts))
        parts.append(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref_at = sum(len(part) for part in parts)
    xref = [b"xref\n0 6\n0000000000 65535 f \n"]
    for offset in offsets[1:]:
        xref.append(f"{offset:010d} 00000 n \n".encode())
    trailer = (
        b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n"
        + str(xref_at).encode()
        + b"\n%%EOF\n"
    )
    return b"".join(parts + xref + [trailer])


def test_missing_node_is_a_runtime_failure() -> None:
    with patch("rag_backend.pdf.subprocess.run", side_effect=FileNotFoundError("node")):
        with pytest.raises(PdfRuntimeError):
            extract_pdf_text(b"%PDF")


def test_extract_pdf_text_adds_pdf_parse_page_markers() -> None:
    text = extract_pdf_text(_minimal_pdf(["Refunds are available within 30 days."]))
    assert "Refunds are available within 30 days." in text
    assert "-- 1 of 1 --" in text


def test_extract_pdf_text_matches_pdf_parse_on_edge_and_table_layouts() -> None:
    edge = extract_pdf_text(
        _minimal_pdf_at(
            [
                (500, 720, "VISIBLE"),
                (700, 720, "OFFPAGE"),
            ]
        )
    )
    table = extract_pdf_text(
        _minimal_pdf_at(
            [
                (72, 720, "Name"),
                (192, 720, "Qty"),
                (72, 700, "Bolt"),
                (192, 700, "4"),
            ]
        )
    )
    assert "VISIBLE" in edge
    assert "OFFPAGE" not in edge
    assert "Name Qty" in table
    assert "Bolt 4" in table


def _minimal_pdf_at(items: list[tuple[int, int, str]]) -> bytes:
    content_lines = ["BT /F1 12 Tf"]
    for x, y, line in items:
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        content_lines.append(f"1 0 0 1 {x} {y} Tm ({escaped}) Tj")
    content_lines.append("ET")
    stream = "\n".join(content_lines).encode("latin1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    parts = [b"%PDF-1.1\n"]
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(sum(len(part) for part in parts))
        parts.append(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref_at = sum(len(part) for part in parts)
    xref = [b"xref\n0 6\n0000000000 65535 f \n"]
    for offset in offsets[1:]:
        xref.append(f"{offset:010d} 00000 n \n".encode())
    trailer = (
        b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n"
        + str(xref_at).encode()
        + b"\n%%EOF\n"
    )
    return b"".join(parts + xref + [trailer])
