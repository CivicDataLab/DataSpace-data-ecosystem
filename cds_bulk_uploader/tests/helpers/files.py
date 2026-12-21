"""Small real files for tests: spreadsheets, archives and pages built on the fly."""

import io
import zipfile
from pathlib import Path

from openpyxl import Workbook


def xlsx_bytes(rows: list[list[object]]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def write_xlsx(path: Path, rows: list[list[object]]) -> Path:
    path.write_bytes(xlsx_bytes(rows))
    return path


def zip_bytes(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return buffer.getvalue()


CPI_ROWS: list[list[object]] = [
    ["Group", "Rural", "Urban", "Combined"],
    ["Food and beverages", 190.1, 195.3, 192.0],
    ["Housing", None, 180.2, 180.2],
]


def password_flagged_zip_bytes() -> bytes:
    """A ZIP whose member is marked password-protected (Python's zipfile cannot write one)."""
    data = bytearray(zip_bytes({"secret.csv": b"a,b\n1,2\n"}))
    for signature, flag_offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        start = data.index(signature)
        data[start + flag_offset] |= 0x1
    return bytes(data)


def xls_bytes(rows: list[list[object]]) -> bytes:
    """An old-style Excel (BIFF) workbook, the format many Indian government sites still use."""
    import xlwt

    workbook = xlwt.Workbook()
    sheet = workbook.add_sheet("Sheet1")
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            if value is not None:
                sheet.write(r, c, value)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
