"""Read the process identity fields required by the Windows runtime verifier."""

from __future__ import annotations

import json
import subprocess

_INVENTORY_SCRIPT = (
    "$ErrorActionPreference = 'Stop'; "
    "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
    "Get-CimInstance Win32_Process -Property ProcessId,ParentProcessId,CommandLine,CreationDate | "
    "Select-Object ProcessId,ParentProcessId,CommandLine,"
    "@{Name='Created';Expression={if ($_.CreationDate) { $_.CreationDate.ToFileTimeUtc() }}} | "
    "ConvertTo-Json -Compress"
)


def _query(timeout: int) -> str:
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _INVENTORY_SCRIPT],
        capture_output=True,
        encoding="utf-8",
        check=True,
        timeout=timeout,
    )
    return result.stdout


def windows_process_rows() -> list[tuple[int, int, str]]:
    """Get process IDs, parent IDs and command lines with one bounded retry.

    Windows keeps a child's original parent ID after the parent exits, and that ID
    can be reused. A parent ID whose current process started after the child is
    therefore stale and is reported as ``0`` so unrelated processes are not
    mistaken for runtime descendants.
    """
    try:
        output = _query(timeout=15)
    except subprocess.TimeoutExpired:
        # A slow CI runner can stall the first CIM query. Require a complete
        # snapshot from the retry before making any process identity assertions.
        output = _query(timeout=30)

    try:
        raw = json.loads(output.lstrip("\ufeff"))
    except json.JSONDecodeError as error:
        raise RuntimeError("could not decode Windows process inventory") from error
    records = [
        record
        for record in (raw if isinstance(raw, list) else [raw])
        if isinstance(record, dict)
        and isinstance(record.get("ProcessId"), int)
        and isinstance(record.get("ParentProcessId"), int)
    ]
    created = {
        record["ProcessId"]: record["Created"]
        for record in records
        if isinstance(record.get("Created"), int)
    }

    def parent(record: dict) -> int:
        parent_id = record["ParentProcessId"]
        child_created = record.get("Created")
        parent_created = created.get(parent_id)
        if (
            isinstance(child_created, int)
            and parent_created is not None
            and parent_created > child_created
        ):
            return 0
        return parent_id

    return [
        (record["ProcessId"], parent(record), record["CommandLine"])
        for record in records
        if isinstance(record.get("CommandLine"), str)
    ]
