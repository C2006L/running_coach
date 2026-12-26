"""Session evaluations and the athlete's replies to their questions."""

from datetime import date

from garmin_export import ExportError

from .records import read_records, record_date, record_status, revise, text_field, write_records


FILENAME = "session-reviews.json"
SCHEMA_VERSION = 2
FIELDS = (
    "plan_match", "session_assessment", "feel_check", "plan_impact",
    "future_adjustment_reason",
)
LEGACY_FIELDS = ("planned_purpose", "actual_effect", "feel_check", "goal_impact")
ADJUSTMENTS = {"keep", "conditional", "adjust", "pending"}


def session_reviews(store):
    return read_records(store, FILENAME)


def normalize_session(store, raw):
    if not isinstance(raw, dict) or raw.get("schema_version") not in (1, SCHEMA_VERSION):
        raise ExportError("每条训练评价须使用 schema_version 1 或 2")
    version = raw["schema_version"]
    if version == SCHEMA_VERSION:
        adjustment = raw.get("future_adjustment_status")
        if not isinstance(adjustment, str) or adjustment not in ADJUSTMENTS:
            raise ExportError("future_adjustment_status 须为 keep、conditional、adjust 或 pending")
        fields = FIELDS
    else:
        fields = LEGACY_FIELDS
    key = raw.get("session_id")
    ids = raw.get("activity_ids")
    if (type(key) is not int or not isinstance(ids, list) or not 1 <= len(ids) <= 12
            or any(type(i) is not int or not 0 < i < 2**63 for i in ids)
            or len(set(ids)) != len(ids) or key not in ids):
        raise ExportError("activity_ids 须包含主活动 session_id 和同一次训练的其他活动")
    days = set()
    for activity_id in ids:
        activity = store.activity(activity_id)
        if activity is None:
            raise ExportError(f"本地没有活动 {activity_id}")
        days.add(date.fromisoformat(activity["run"]["start_local"][:10]))
    day = min(days)
    reviewed = record_date(raw.get("review_date"), "review_date")
    if len(days) != 1 or reviewed < day:
        raise ExportError("单次评价须对应同一天的活动，归档日期不能早于活动日期")
    if store.review_start and day < store.review_start:
        raise ExportError(f"单次评价仅接受 {store.review_start} 起的活动")
    return {
        "schema_version": version, "session_id": key, "activity_ids": ids,
        "session_date": day.isoformat(), "review_date": reviewed.isoformat(),
        "status": record_status(raw),
        **{field: text_field(raw.get(field), field) for field in fields},
        **({"future_adjustment_status": adjustment} if version == SCHEMA_VERSION else {}),
    }


def save_sessions(store, payload):
    if not isinstance(payload, list) or not payload:
        raise ExportError("训练评价须为非空 JSON 数组")
    current = {session["session_id"]: session for session in session_reviews(store)}
    replacements = [normalize_session(store, raw) for raw in payload]
    if len({record["session_id"] for record in replacements}) != len(replacements):
        raise ExportError("同一批次的 session_id 不能重复")
    for entry in replacements:
        key = entry["session_id"]
        current[key] = (revise(current[key], entry, keep=("athlete_feedback",)) if key in current
                        else {**entry, "athlete_feedback": [], "revisions": []})
    used = set()
    for session in current.values():
        ids = set(session["activity_ids"])
        if used & ids:
            raise ExportError("同一个 Garmin 活动只能归入一条训练评价")
        used.update(ids)
    records = sorted(current.values(), key=lambda session: (session["session_date"], session["session_id"]), reverse=True)
    return write_records(store, FILENAME, records)


def record_feedback(store, session_id, feedback):
    records = session_reviews(store)
    for session in records:
        if session["session_id"] != session_id:
            continue
        note = text_field(feedback, "训练反馈", 1200)
        if note not in session["athlete_feedback"]:
            session["athlete_feedback"].append(note)
        return write_records(store, FILENAME, records)
    raise ExportError(f"没有找到训练评价 {session_id}")
