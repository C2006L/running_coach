"""Publish a self-contained static view and a portable AI input snapshot."""

import json
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path

from garmin_export import ExportError, atomic_open

from .assessment import ability_evidence, work_blocks
from .fit import number, self_evaluation
from .guidance import courses, guidance_records
from .plan_preview import plan_preview
from .plans import plan_context
from .records import read_records, record_date, text_field
from .sessions import session_reviews


UI = Path(__file__).with_name("ui")
REVIEW_VERSION = 1


def write_if_changed(path, data):
    if path.is_file() and path.read_bytes() == data:
        return
    with atomic_open(path, "wb") as file:
        file.write(data)


def races_for(store):
    races = read_records(store, "training-plan.json")
    for race in races:
        if not isinstance(race, dict):
            raise ExportError("赛程中的每场比赛须为 JSON 对象")
        record_date(race.get("date"), "比赛日期")
        text_field(race.get("name"), "比赛名称")
        distance = number(race.get("distance_km"))
        if distance is None or distance <= 0:
            raise ExportError("比赛 distance_km 须为正数")
        for field in ("plan", "kind"):
            if not isinstance(race.setdefault(field, ""), str):
                raise ExportError(f"比赛 {field} 须为文本")
    return sorted(races, key=lambda race: race["date"])


def analysis_input(store, end, start=None, activity_id=None):
    start = start or end - timedelta(days=27)
    if start > end:
        raise ExportError("分析开始日期不能晚于结束日期")
    dashboard = store.dashboard(end)
    review_start = store.review_start.isoformat() if store.review_start else ""
    runs = [row for row in dashboard["runs"] if start.isoformat() <= row["start_local"][:10] <= end.isoformat()]
    if activity_id is not None and not any(row["activity_id"] == activity_id for row in runs):
        detail = store.activity(activity_id)
        if detail is None:
            raise ExportError("没有找到指定活动")
        projected = {**detail["run"], "fit_status": detail["status"]}
        runs.append(projected)
    selected = []
    workouts = []
    ratings = []
    planned = []
    for row in runs:
        activity_key = row["activity_id"]
        fit = store.activity(activity_key)["fit"]
        if not fit:
            continue
        day = row["start_local"][:10]
        if fit.get("has_workout") and start.isoformat() <= day <= end.isoformat():
            if blocks := work_blocks(fit["laps"]):
                workouts.append({"activity_id": activity_key, "date": day, "blocks": blocks})
        if activity_id == activity_key or (row.get("distance_m") or 0) >= 25000 or (row.get("training_load") or 0) >= 180:
            selected.append({"activity_id": row["activity_id"], "has_workout": fit["has_workout"],
                             "lap_count": len(fit["laps"]), "laps": fit["laps"]})
        if day >= review_start:
            if rating := self_evaluation(fit):
                ratings.append({"activity_id": activity_key, **rating})
            if workout := fit.get("planned_workout"):
                planned.append({"activity_id": activity_key, **workout})
    facts = {
        "schema_version": 1,
        "period": {"start": start.isoformat(), "end": end.isoformat()},
        "coverage": store.coverage_gaps(start, end),
        "weeks": dashboard["weeks"],
        "races": races_for(store),
        "runs": runs,
        "key_activity_laps": selected,
    }
    fingerprint = sha256(json.dumps(facts, sort_keys=True).encode("utf-8")).hexdigest()
    stored_sessions = session_reviews(store)
    reviewed_ids = {key for session in stored_sessions for key in session["activity_ids"]}
    effective = plan_context(store, end, dashboard["runs"])
    return {
        **facts, "snapshot_id": fingerprint, "sync": dashboard["sync"],
        "ability_evidence": ability_evidence(facts, workouts),
        "effective_plan": effective,
        "plan_preview": plan_preview(store, effective, facts["races"]),
        "garmin_self_evaluations": ratings, "original_workouts": planned,
        "session_reviews": [session for session in stored_sessions if start.isoformat() <= session["session_date"] <= end.isoformat()],
        "unreviewed_activity_ids": [
            row["activity_id"] for row in dashboard["runs"]
            if review_start <= row["start_local"][:10] <= end.isoformat()
            and row["activity_id"] not in reviewed_ids
        ],
        "training_guidance": [entry for entry in guidance_records(store) if entry["guidance_date"] <= end.isoformat()],
        "training_courses": courses(store),
    }


def review_text(object_, key, length):
    text = object_.get(key)
    if not isinstance(text, str) or not text.strip() or len(text) > length:
        raise ExportError(f"分析字段 {key} 需要 1–{length} 个字符")
    return text.strip()


def validate_review(store, review):
    if not isinstance(review, dict) or review.get("schema_version") != REVIEW_VERSION:
        raise ExportError("分析须使用 schema_version 1")
    try:
        review_date = date.fromisoformat(review_text(review, "review_date", 10))
        start = date.fromisoformat(review_text(review, "period_start", 10))
        end = date.fromisoformat(review_text(review, "period_end", 10))
    except ValueError as exc:
        raise ExportError("分析日期请使用 YYYY-MM-DD") from exc
    if start > end or review_date < end or (end - start).days > 366:
        raise ExportError("分析日期范围无效")
    source = review.get("source_snapshot")
    if source != analysis_input(store, end, start)["snapshot_id"]:
        raise ExportError("分析引用的快照与当前资料不同，请重读最新数据")
    observations = review.get("observations")
    if not isinstance(observations, list) or not 1 <= len(observations) <= 6:
        raise ExportError("分析需要 1–6 条观察")

    cleaned = []
    for entry in observations:
        if not isinstance(entry, dict):
            raise ExportError("每条观察须为对象")
        ids = entry.get("activity_ids")
        if not isinstance(ids, list) or len(ids) > 10:
            raise ExportError("activity_ids 须为最多 10 个活动 ID 的数组")
        for activity_id in ids:
            if type(activity_id) is not int or activity_id <= 0 or activity_id >= 2**63:
                raise ExportError("activity_ids 须包含有效活动 ID")
            activity = store.activity(activity_id)
            if activity is None or not start.isoformat() <= activity["run"]["start_local"][:10] <= end.isoformat():
                raise ExportError(f"活动 {activity_id} 不在本地分析期间")
        cleaned.append({"title": review_text(entry, "title", 45), "finding": review_text(entry, "finding", 340),
                        "activity_ids": list(dict.fromkeys(ids))})

    return {
        "schema_version": REVIEW_VERSION, "review_date": review_date.isoformat(),
        "period_start": start.isoformat(), "period_end": end.isoformat(), "source_snapshot": source,
        "summary": review_text(review, "summary", 240), "observations": cleaned,
        "uncertainty": review_text(review, "uncertainty", 300),
        "next_focus": review_text(review, "next_focus", 300),
    }


def save_review(store, payload):
    review = validate_review(store, payload)
    path = store.directory / "reviews" / f"{review['review_date']}.json"
    write_if_changed(path, (json.dumps(review, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return path


def build_dashboard(store, today):
    output = store.directory / "dashboard"
    for name in ("index.html", "app.css", "app.js", "plan-preview.js"):
        write_if_changed(output / name, (UI / name).read_bytes())

    dashboard = store.dashboard(today)
    dashboard["races"] = races_for(store)
    dashboard["reviews"] = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted((store.directory / "reviews").glob("????-??-??.json"), reverse=True)
    ]
    dashboard["session_reviews"] = session_reviews(store)
    dashboard["training_guidance"] = guidance_records(store)
    dashboard["training_courses"] = courses(store)
    dashboard["effective_plan"] = plan_context(store, today, dashboard["runs"])
    dashboard["plan_preview"] = plan_preview(store, dashboard["effective_plan"], dashboard["races"])
    dashboard["session_review_start"] = store.review_start.isoformat() if store.review_start else ""
    for row in dashboard["runs"]:
        activity_id = row["activity_id"]
        detail = store.activity(activity_id)
        detail["self_evaluation"] = self_evaluation(detail["fit"])
        if detail["original_file"]:
            original = store.directory / detail["original_file"]
            if not original.is_file():
                detail["original_file"] = ""
        # JSON is loaded as a script so the browser can open the dashboard under file://.
        content = f'window.trainingDetails[{activity_id}] = {json.dumps(detail, ensure_ascii=True)};\n'
        write_if_changed(output / "activities" / f"{activity_id}.js", content.encode("ascii"))
    content = f"window.trainingDashboard = {json.dumps(dashboard, ensure_ascii=True)};\n"
    write_if_changed(output / "data.js", content.encode("ascii"))
    facts = analysis_input(store, today)
    write_if_changed(store.directory / "analysis.json",
                     (json.dumps(facts, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return output / "index.html"
