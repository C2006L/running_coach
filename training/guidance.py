"""Separate, revisioned decisions and course choices for future training."""

import json

from garmin_export import ExportError

from .records import read_records, record_date, record_status, revise, text_field, write_records
from .store import PROJECT
from .workout_dsl import parse_workout, serialize_workout


FILENAME = "training-guidance.json"
ADJUSTMENTS = ("keep", "conditional", "adjust", "pending")


def guidance_records(store):
    return read_records(store, FILENAME)


def courses(store=None):
    catalog = json.loads((PROJECT / "training-courses.json").read_text(encoding="utf-8"))
    if store is not None:
        catalog.extend(read_records(store, "training-courses.json"))
    seen = set()
    for course in catalog:
        if not isinstance(course, dict):
            raise ExportError("课程须为 JSON 对象")
        key = text_field(course.get("id"), "课程 ID")
        if key in seen:
            raise ExportError(f"课程 ID 重复：{key}")
        seen.add(key)
        course["id"] = key
        course["name"] = text_field(course.get("name"), "课程名称")
        if key != "rest":
            course["workout_dsl"] = serialize_workout(parse_workout(course.get("workout_dsl")))
    return catalog


def save_guidance(store, raw):
    if not isinstance(raw, dict) or raw.get("schema_version") != 1:
        raise ExportError("后续安排须使用 schema_version 1")
    day = record_date(raw.get("guidance_date"), "guidance_date")
    reviewed = record_date(raw.get("review_date"), "review_date")
    status = record_status(raw)
    adjustment = raw.get("adjustment")
    options = raw.get("directions")
    preferred = raw.get("preferred_direction")
    if reviewed < day or adjustment not in ADJUSTMENTS:
        raise ExportError("后续安排的日期或 adjustment 无效")
    if (not isinstance(options, list) or not 1 <= len(options) <= 6
            or type(preferred) is not int or not 0 <= preferred < len(options)):
        raise ExportError("提供 1–6 个方向，preferred_direction 为优先方向的零基索引")
    known = {course["id"] for course in courses(store)}
    directions = []
    for option in options:
        ids = option.get("course_ids") if isinstance(option, dict) else None
        if (not isinstance(ids, list) or not ids
                or any(not isinstance(key, str) or key not in known for key in ids)):
            raise ExportError("每个方向须引用训练课程库中的至少一项课程")
        directions.append({
            "name": text_field(option.get("name"), "方向名称", 45),
            "when_to_choose": text_field(option.get("when_to_choose"), "适用条件"),
            "course_ids": list(dict.fromkeys(ids)),
        })
    replacement = {
        "schema_version": 1, "guidance_date": day.isoformat(), "review_date": reviewed.isoformat(),
        "status": status, "adjustment": adjustment, "preferred_direction": preferred,
        "reason": text_field(raw.get("reason"), "调整依据"),
        "confirmation": text_field(raw.get("confirmation"), "待确认事项"),
        "directions": directions,
    }
    current = {entry["guidance_date"]: entry for entry in guidance_records(store)}
    key = day.isoformat()
    current[key] = revise(current[key], replacement) if key in current else {**replacement, "revisions": []}
    return write_records(store, FILENAME, [current[key] for key in sorted(current, reverse=True)])
