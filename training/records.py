"""Shared storage and validation for independently revised coaching records."""

import json
from datetime import date

from garmin_export import ExportError, atomic_open


def read_records(store, filename):
    path = store.directory / filename
    if not path.exists():
        return []
    records = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(records, list):
        raise ExportError(f"{filename} 须为 JSON 数组")
    return records


def write_records(store, filename, records):
    path = store.directory / filename
    with atomic_open(path, "w", encoding="utf-8", newline="\n") as file:
        json.dump(records, file, ensure_ascii=False, indent=2)
        file.write("\n")
    return path


def text_field(value, field, maximum=600):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
        raise ExportError(f"{field} 须为 1–{maximum} 个字符")
    return value.strip()


def record_date(value, field):
    try:
        parsed = date.fromisoformat(text_field(value, field, 10))
    except ValueError as exc:
        raise ExportError(f"{field} 须使用 YYYY-MM-DD") from exc
    if value != parsed.isoformat():
        raise ExportError(f"{field} 须使用 YYYY-MM-DD")
    return parsed


def record_status(record):
    status = record.get("status", "draft")
    if status not in ("draft", "confirmed"):
        raise ExportError("status 须为 draft 或 confirmed")
    return status


def revise(current, replacement, *, keep=()):
    history = list(current.get("revisions", []))
    previous = {key: value for key, value in current.items() if key not in (*keep, "revisions")}
    if previous != replacement:
        history.append(previous)
    return {**replacement, **{key: current[key] for key in keep}, "revisions": history}
