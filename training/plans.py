"""Confirmed calendar sessions and their linked execution results."""

import re
from datetime import timedelta

from garmin_export import ExportError

from .guidance import courses
from .records import read_records, record_date, revise, text_field, write_records
from .workout_dsl import complete_dose, parse_workout, serialize_workout


FILENAME = "effective-plans.json"
PRESCRIPTION = ("scheduled_on", "status", "course_id", "purpose", "duration_s", "distance_m", "intensity", "workout")


def optional_text(raw, field, maximum=600):
    value = raw.get(field)
    return None if value is None else text_field(value, field, maximum)


def optional_dose(raw, field):
    value = raw.get(field)
    if value is not None and (type(value) is not int or value <= 0):
        raise ExportError(f"{field} 须为正整数")
    return value


def normalize_plan(raw, catalog, previous=None, *, require_workout=False):
    if not isinstance(raw, dict) or raw.get("schema_version") != 1:
        raise ExportError("计划课须使用 schema_version 1")
    key = raw.get("plan_id")
    if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,63}", key):
        raise ExportError("plan_id 须为稳定的字母、数字或连字符 ID")
    day = record_date(raw.get("scheduled_on"), "scheduled_on")
    confirmed = record_date(raw.get("confirmed_on"), "confirmed_on")
    status = raw.get("status")
    if status not in ("confirmed", "cancelled"):
        raise ExportError("生效课表只接受已确认安排或已确认取消")
    course = raw.get("course_id")
    if not isinstance(course, str) or course not in catalog:
        raise ExportError("course_id 须引用课程库")
    duration = optional_dose(raw, "duration_s")
    distance = optional_dose(raw, "distance_m")
    intensity = optional_text(raw, "intensity", 140)
    workout = previous.get("workout") if previous and previous["course_id"] == course else None
    if "workout_dsl" in raw:
        workout = parse_workout(text_field(raw["workout_dsl"], "workout_dsl", 8000))
    same_workout = workout and previous and previous["course_id"] == course and previous.get("workout") == workout
    if course == "rest":
        if any(value is not None for value in (duration, distance, intensity, workout)):
            raise ExportError("休息日无需填写训练量、强度或 Workout DSL")
    elif workout:
        known_duration, known_distance = complete_dose(workout)
        if known_duration is not None and duration not in (None, known_duration):
            raise ExportError("duration_s 与 Workout DSL 的完整时长不一致")
        if known_distance is not None and distance not in (None, known_distance):
            raise ExportError("distance_m 与 Workout DSL 的完整距离不一致")
        duration = known_duration if duration is None else duration
        distance = known_distance if distance is None else distance
        if require_workout:
            if ((duration != known_duration and (not same_workout or duration != previous["duration_s"]))
                    or (distance != known_distance and (not same_workout or distance != previous["distance_m"]))):
                raise ExportError("混合单位的 Workout DSL 不能填入未经计算的完整时长或距离")
            intensity = previous["intensity"] if same_workout else None
    elif require_workout and status == "confirmed":
        raise ExportError("确认跑步课须提供 Workout DSL v2")
    elif intensity is None or (duration is None and distance is None):
        raise ExportError("训练须给出强度和至少一项时长或距离")
    course_name = catalog[course]
    purpose = raw.get("purpose")
    if workout:
        course_name = workout.get("title", course_name)
        purpose = workout["goal"] if require_workout or purpose is None else purpose
        if same_workout:
            course_name = previous["course_name"]
            if require_workout:
                purpose = previous["purpose"]
    alternate = previous.get("fallback_workout") if previous else None
    if "fallback_workout_dsl" in raw:
        alternate = (parse_workout(text_field(raw["fallback_workout_dsl"], "fallback_workout_dsl", 8000))
                     if raw["fallback_workout_dsl"] is not None else None)
    return {
        "schema_version": 1, "plan_id": key, "scheduled_on": day.isoformat(),
        "confirmed_on": confirmed.isoformat(), "status": status, "course_id": course,
        "course_name": course_name,
        "purpose": text_field(purpose, "训练目的"),
        "duration_s": duration, "distance_m": distance, "intensity": intensity,
        "decision_reason": text_field(raw.get("decision_reason"), "安排或调整依据"),
        "change_if": optional_text(raw, "change_if"),
        "fallback": optional_text(raw, "fallback"),
        "source": optional_text(raw, "source"),
        **({"workout": workout} if workout else {}),
        **({"fallback_workout": alternate} if alternate else {}),
    }


def save_plans(store, payload, *, require_workout=False):
    if not isinstance(payload, list) or not payload:
        raise ExportError("生效课表须为非空 JSON 数组")
    catalog = {course["id"]: course["name"] for course in courses(store)}
    current = {plan["plan_id"]: plan for plan in read_records(store, FILENAME)}
    replacements = []
    for raw in payload:
        key = raw.get("plan_id") if isinstance(raw, dict) else None
        previous = current.get(key) if isinstance(key, str) else None
        replacements.append(normalize_plan(raw, catalog, previous, require_workout=require_workout))
    if len({plan["plan_id"] for plan in replacements}) != len(replacements):
        raise ExportError("同一批次的 plan_id 不能重复")
    for plan in replacements:
        key = plan["plan_id"]
        previous = current.get(key)
        if previous is None:
            if plan["status"] == "cancelled":
                raise ExportError(f"计划 {key} 尚未建立")
            current[key] = {**plan, "outcome": None, "revisions": []}
            continue
        if plan["confirmed_on"] < previous["confirmed_on"]:
            raise ExportError(f"计划 {key} 的确认日期早于当前版本")
        if previous["outcome"] and any(plan.get(field) != previous.get(field) for field in PRESCRIPTION):
            raise ExportError(f"计划 {key} 已关联实跑，需保留执行前的原课表")
        current[key] = revise(previous, plan, keep=("outcome",))
    return write_records(store, FILENAME, sorted(current.values(), key=lambda p: (p["scheduled_on"], p["plan_id"])))


def share_workout(store, plan_id):
    for plan in read_records(store, FILENAME):
        if plan["plan_id"] == plan_id and plan["status"] == "confirmed":
            if workout := plan.get("workout"):
                return serialize_workout(workout)
            raise ExportError(f"计划 {plan_id} 没有可分享的 Workout DSL")
    raise ExportError(f"未找到已确认的计划课 {plan_id}")


def record_plan_outcome(store, plan_id, raw):
    records = read_records(store, FILENAME)
    plan = next((entry for entry in records if entry["plan_id"] == plan_id), None)
    if plan is None or plan["status"] != "confirmed":
        raise ExportError(f"未找到生效的计划课 {plan_id}")
    result = raw.get("result") if isinstance(raw, dict) else None
    if result not in ("as_planned", "modified", "skipped"):
        raise ExportError("结果须为 as_planned、modified 或 skipped")
    ids = raw.get("activity_ids")
    if (not isinstance(ids, list) or len(ids) > 12
            or any(type(key) is not int or not 0 < key < 2**63 for key in ids)
            or len(set(ids)) != len(ids)):
        raise ExportError("activity_ids 须为最多 12 个唯一活动 ID")
    if result == "skipped" or (plan["course_id"] == "rest" and result == "as_planned"):
        if ids:
            raise ExportError("休息或跳过的计划无需关联跑步活动")
    elif not ids:
        raise ExportError("完成或调整执行须关联同一天的实际活动")
    already_linked = {
        key for entry in records if entry["plan_id"] != plan_id and entry["outcome"]
        for key in entry["outcome"]["activity_ids"]
    }
    for key in ids:
        activity = store.activity(key)
        if key in already_linked or activity is None or activity["run"]["start_local"][:10] != plan["scheduled_on"]:
            raise ExportError(f"活动 {key} 已关联、缺失或与计划日期不符")
    observation = {"result": result, "activity_ids": ids, "note": text_field(raw.get("note"), "执行说明")}
    plan["outcome"] = (revise(plan["outcome"], observation) if plan["outcome"]
                       else {**observation, "revisions": []})
    return write_records(store, FILENAME, records)


def total(rows, field):
    values = [row.get(field) for row in rows]
    return round(sum(values), 2) if values and all(value is not None for value in values) else None


def plan_context(store, today, runs=None):
    if runs is None:
        runs = store.dashboard(today)["runs"]
    activities = {row["activity_id"]: row for row in runs}
    plans = read_records(store, FILENAME)
    by_day = {}
    for plan in plans:
        if plan["status"] == "confirmed" and (workout := plan.get("workout")):
            plan["workout_dsl"] = serialize_workout(workout)
        if plan["status"] == "confirmed" and (alternate := plan.get("fallback_workout")):
            plan["fallback_workout_dsl"] = serialize_workout(alternate)
        if outcome := plan["outcome"]:
            keys = outcome["activity_ids"]
            known = [activities[key] for key in keys if key in activities]
            if len(known) == len(keys):
                distance = total(known, "distance_m")
                duration = total(known, "duration_s")
                plan["actual"] = {
                    "distance_m": distance, "duration_s": duration,
                    "distance_delta_m": round(distance - plan["distance_m"], 2)
                    if distance is not None and plan["distance_m"] is not None else None,
                    "duration_delta_s": round(duration - plan["duration_s"], 2)
                    if duration is not None and plan["duration_s"] is not None else None,
                }
        by_day.setdefault(plan["scheduled_on"], []).append(plan)
    upcoming = [plan for plan in plans if plan["status"] == "confirmed" and plan["outcome"] is None
                and plan["scheduled_on"] >= today.isoformat()]
    completed = [plan for plan in plans if plan["outcome"] and plan["scheduled_on"] <= today.isoformat()]
    week = [(today + timedelta(days=offset)).isoformat() for offset in range(7)]
    linked = {key for plan in plans if plan["outcome"] for key in plan["outcome"]["activity_ids"]}
    unlinked_by_day = {}
    for row in runs:
        if row["activity_id"] not in linked:
            unlinked_by_day.setdefault(row["start_local"][:10], []).append(row["activity_id"])
    return {
        "as_of": today.isoformat(), "next_session": upcoming[0] if upcoming else None,
        "week": [{"date": day, "sessions": by_day.get(day, []),
                  "unlinked_activity_ids": unlinked_by_day.get(day, [])} for day in week],
        "latest_outcome": completed[-1] if completed else None, "sessions": plans,
    }
