"""A dated proposal and the calendar shared by the dashboard and exports."""

from datetime import date, timedelta

from garmin_export import ExportError

from .records import read_records, record_date, text_field, write_records
from .workout_dsl import parse_workout, serialize_workout


FILENAME = "plan-preview.json"


def normalize_option(raw):
    if not isinstance(raw, dict):
        raise ExportError("课程或备选须为对象")
    kind = raw.get("kind")
    if kind not in ("workout", "rest", "pending"):
        raise ExportError("kind 须为 workout、rest 或 pending")
    option = {"kind": kind}
    if kind == "workout":
        workout = parse_workout(text_field(raw.get("workout_dsl"), "workout_dsl", 8000))
        option.update(workout=workout, title=workout.get("title", workout["goal"]))
    else:
        if "workout_dsl" in raw:
            raise ExportError("休息或待定安排无需提供 Workout DSL")
        option["title"] = text_field(raw.get("title"), "安排名称", 60)
    if raw.get("note") is not None:
        option["note"] = text_field(raw["note"], "安排说明或调整条件", 300)
    if "dose" in raw:
        raise ExportError("训练内容请写进 workout_dsl")
    return option


def save_plan_preview(store, raw):
    if not isinstance(raw, dict) or raw.get("schema_version") != 2:
        raise ExportError("课表草案须使用 schema_version 2 与 Workout DSL")
    updated = record_date(raw.get("updated_on"), "updated_on")
    title = text_field(raw.get("title"), "草案名称", 60)
    entries = raw.get("days")
    if not isinstance(entries, list) or not 1 <= len(entries) <= 366:
        raise ExportError("草案须包含 1–366 天")
    days = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ExportError("每日草案须为对象")
        day = record_date(entry.get("date"), "date")
        option = normalize_option(entry)
        if "fallback" in entry:
            option["fallback"] = normalize_option(entry["fallback"])
        days.append({"date": day.isoformat(), **option})
    days.sort(key=lambda item: item["date"])
    if len({item["date"] for item in days}) != len(days):
        raise ExportError("草案每天只能有一条安排，可在训练内容中说明多段训练")
    notes = raw.get("week_notes", [])
    if not isinstance(notes, list) or len(notes) > 54:
        raise ExportError("week_notes 须为最多 54 个周说明的数组")
    draft_dates = [date.fromisoformat(day["date"]) for day in days]
    draft_weeks = {day - timedelta(days=day.weekday()) for day in draft_dates}
    week_notes = {}
    for note in notes:
        if not isinstance(note, dict):
            raise ExportError("周说明须为对象")
        monday = record_date(note.get("start"), "周一日期")
        if monday not in draft_weeks or monday.isoformat() in week_notes:
            raise ExportError("周说明日期须为草案内的周一，且不能重复")
        week_notes[monday.isoformat()] = text_field(note.get("summary"), "周说明", 240)
    return write_records(store, FILENAME, [{
        "schema_version": 2, "title": title, "updated_on": updated.isoformat(),
        "days": days, "week_notes": week_notes,
    }])


def project_option(option):
    projected = dict(option)
    if workout := option.get("workout"):
        projected["workout_dsl"] = serialize_workout(workout)
    if fallback := option.get("fallback"):
        projected["fallback"] = project_option(fallback)
    return projected


def plan_preview(store, effective, races):
    saved = read_records(store, FILENAME)
    draft = saved[0] if saved else None
    days = {}

    def entry(day):
        return days.setdefault(day, {"date": day, "draft": None, "sessions": [], "races": []})

    if draft:
        for proposed in draft["days"]:
            entry(proposed["date"])["draft"] = project_option(proposed)
    for session in effective["sessions"]:
        item = entry(session["scheduled_on"])
        item["sessions"].append(session)
        # A confirmed session or an explicit cancellation supersedes that day's proposal.
        item["draft"] = None
    for race in races:
        entry(race["date"])["races"].append(race)

    week_starts = set()
    for day in days:
        parsed = date.fromisoformat(day)
        week_starts.add(parsed - timedelta(days=parsed.weekday()))
    weeks = []
    first_day = min(days, default="")
    last_day = max(days, default="")
    for start in sorted(week_starts):
        dates = [(start + timedelta(days=offset)).isoformat() for offset in range(7)]
        week_days = [entry(day) for day in dates if first_day <= day <= last_day]
        weeks.append({
            "start": week_days[0]["date"], "end": week_days[-1]["date"], "days": week_days,
            "summary": (draft or {}).get("week_notes", {}).get(start.isoformat()),
        })
    return {
        "title": draft["title"] if draft else "跑步训练计划",
        "updated_on": draft["updated_on"] if draft else None,
        "weeks": weeks,
    }
