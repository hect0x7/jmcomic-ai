"""Shared CLI formatting, filtering, and export helpers."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path
from typing import Any


def emit_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)


def split_csv(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


def project_fields(item: dict[str, Any], fields: list[str]) -> dict[str, Any]:
    if not fields:
        return item
    return {k: item[k] for k in fields if k in item}


def filter_by_tags(albums: list[dict[str, Any]], required_tags: list[str]) -> list[dict[str, Any]]:
    if not required_tags:
        return albums
    lowered_req = [t.lower() for t in required_tags]
    matched: list[dict[str, Any]] = []
    for album in albums:
        album_tags = [str(t).lower() for t in (album.get("tags") or [])]
        if all(any(req in tag for tag in album_tags) for req in lowered_req):
            matched.append(album)
    return matched


def write_records_output(records: list[dict[str, Any]], output_path: Path) -> Path:
    """Write records to JSON or CSV based on output file extension."""
    resolved = output_path.expanduser().resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    if resolved.suffix.lower() == ".csv":
        fieldnames: list[str] = []
        for row in records:
            for key in row:
                if key not in fieldnames:
                    fieldnames.append(key)
        with resolved.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for row in records:
                flat = {
                    k: (", ".join(str(x) for x in v) if isinstance(v, list) else v)
                    for k, v in row.items()
                }
                writer.writerow(flat)
    else:
        resolved.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    return resolved


def load_json_object(raw_args: str | None, args_file: Path | None) -> dict[str, Any]:
    """Load a JSON object from --args (literal JSON or '-' for stdin) or --args-file."""
    if raw_args is not None and args_file is not None:
        raise ValueError("Pass either --args or --args-file, not both.")
    if args_file is not None:
        text = args_file.expanduser().read_text(encoding="utf-8")
    elif raw_args is None:
        return {}
    elif raw_args.strip() == "-":
        text = sys.stdin.read()
    else:
        text = raw_args

    if not text.strip():
        return {}
    parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError("Arguments payload must be a JSON object (e.g. '{\"album_id\": \"422866\"}').")
    return parsed
