"""
Every limit the file checks apply, in one place.

Archive limits stop zip bombs (huge when unpacked, tiny when packed) and keep DataSpace from
being handed something it cannot index. Parse limits keep the runner's memory bounded: a
JSON or XML file over the parse limit is still checked by type, just not parsed in full.
"""

MB = 1024 * 1024

# Formats DataSpace accepts, by file extension.
DATASPACE_FORMATS = {
    "csv": "CSV",
    "json": "JSON",
    "pdf": "PDF",
    "xlsx": "XLSX",
    "xls": "XLS",
    "xml": "XML",
    "zip": "ZIP",
}

MAX_ARCHIVE_MEMBERS = 10_000
MAX_ARCHIVE_UNPACKED_BYTES = 1024 * MB
# Packed members are only judged by their ratio once they unpack to more than this.
ARCHIVE_RATIO_MIN_BYTES = 1 * MB
MAX_ARCHIVE_RATIO = 200

MAX_PARSE_BYTES = 50 * MB
CSV_SNIFF_BYTES = 1 * MB
# A table needs a header row and at least one data row.
MIN_TABLE_ROWS = 2
MAX_SHEETS_TO_SCAN = 50
MAX_ROWS_TO_SCAN = 50
HTML_SNIFF_BYTES = 2048
