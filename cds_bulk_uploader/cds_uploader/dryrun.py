"""
Dry run: write the planned calls, in order and with their variables, instead of sending
them — to dataspace-ops.json in the run folder and into the report. The live uploader sends
exactly these operations, so what reviewers read is what DataSpace will receive; a data
dictionary's CSV is written out in full. Describing columns reads DataSpace's row ids just
before sending, so those calls show the descriptions by column name.
"""

import json
from pathlib import Path
from typing import Any

from cds_uploader.operations import Operation, Ref


def describe_operations(operations: list[Operation]) -> list[dict[str, Any]]:
    """The operations as plain JSON: mutation, purpose, variables, and the file to upload."""
    described = []
    for number, op in enumerate(operations, start=1):
        entry: dict[str, Any] = {
            "step": number,
            "dataset": op.dataset_key,
            "operation": op.operation,
            "purpose": op.purpose,
            "variables": _printable(op.variables),
        }
        if op.upload is not None:
            entry["file"] = {
                "name": op.upload.file_name,
                "bytes": op.upload.size,
                "sha256": op.upload.sha256,
                "into": op.file_variable,
            }
        if op.dictionary is not None:
            entry["file"] = {
                "name": op.dictionary.file_name,
                "bytes": op.dictionary.size,
                "sha256": op.dictionary.sha256,
                "into": op.file_variable,
                "content": op.dictionary.content,
            }
        described.append(entry)
    return described


def write_operations(path: Path, operations: list[Operation]) -> None:
    text = json.dumps(describe_operations(operations), indent=2, ensure_ascii=False)
    path.write_text(text + "\n", encoding="utf-8")


def _printable(value: Any) -> Any:
    if isinstance(value, Ref):
        return str(value)
    if isinstance(value, dict):
        return {key: _printable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_printable(item) for item in value]
    return value
