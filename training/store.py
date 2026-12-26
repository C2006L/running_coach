"""SQLite archive with repeatable Garmin sync and FIT indexing."""

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests
from garmin_personal_api import GarminPersonalApiError, HttpError

from garmin_export import ExportError, ORIGINAL_SUFFIXES, atomic_open, download_original, row_for_activity, running_activities

from .fit import FitError, decode_fit, number
from .records import record_date


PROJECT = Path(__file__).resolve().parents[1]
DEFAULT_DATA = PROJECT / "training-data"
BEIJING = timezone(timedelta(hours=8))
FIT_VERSION = 2
EXTRA_METRICS = {
    "training_load": "activityTrainingLoad",
    "aerobic_effect": "aerobicTrainingEffect",
    "anaerobic_effect": "anaerobicTrainingEffect",
}


def local_now():
    return datetime.now(BEIJING)


def init_athlete(directory):
    directory.mkdir(parents=True, exist_ok=True)
    files = {
        "跑步训练档案.md": (PROJECT / "templates/athlete.md").read_text(encoding="utf-8"),
        "training-plan.json": "[]\n",
        "training-courses.json": "[]\n",
        "settings.json": '{\n  "sync_start": null,\n  "review_start": null\n}\n',
    }
    for name, content in files.items():
        try:
            with (directory / name).open("x", encoding="utf-8", newline="\n") as file:
                file.write(content)
        except FileExistsError:
            continue


def athlete_dates(directory):
    path = directory / "settings.json"
    if not path.exists():
        return None, None
    settings = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(settings, dict):
        raise ExportError("settings.json 须为 JSON 对象")
    sync = settings.get("sync_start")
    review = settings.get("review_start")
    return (
        record_date(sync, "sync_start") if sync is not None else None,
        record_date(review, "review_start") if review is not None else None,
    )


def dates(start, end):
    return (start + timedelta(days=offset) for offset in range((end - start).days + 1))


@contextmanager
def sync_lock(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(directory / "sync-lock.db", timeout=0)) as lock:
        try:
            lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                raise ExportError("已有同步正在运行") from exc
            raise
        yield


class TrainingStore:
    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.sync_start, self.review_start = athlete_dates(self.directory)
        self.database = self.directory / "running.sqlite3"
        with self.connection() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runs (
                    activity_id INTEGER PRIMARY KEY,
                    local_date TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    original_file TEXT NOT NULL DEFAULT '',
                    original_size INTEGER,
                    original_mtime INTEGER,
                    fit_status TEXT NOT NULL DEFAULT 'pending',
                    fit_detail TEXT,
                    fit_version INTEGER,
                    checked_on TEXT
                );
                CREATE INDEX IF NOT EXISTS runs_local_date ON runs(local_date);
                CREATE TABLE IF NOT EXISTS coverage (day TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.database, timeout=12)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def status(self, result=None):
        with self.connection() as db:
            if result is not None:
                db.execute(
                    "INSERT OR REPLACE INTO settings(name, value) VALUES ('sync', ?)",
                    (json.dumps(result),),
                )
            row = db.execute("SELECT value FROM settings WHERE name = 'sync'").fetchone()
        return json.loads(row["value"]) if row else None

    def next_start(self, today):
        with self.connection() as db:
            covered = {row["day"] for row in db.execute("SELECT day FROM coverage")}
        first = self.sync_start or today - timedelta(days=55)
        if not self.sync_start and covered:
            first = min(first, date.fromisoformat(min(covered)))
        overlap = max(first, today - timedelta(days=13))
        return next((day for day in dates(first, overlap) if day.isoformat() not in covered), overlap)

    def coverage_gaps(self, start, end):
        with self.connection() as db:
            covered = {row["day"] for row in db.execute(
                "SELECT day FROM coverage WHERE day BETWEEN ? AND ?", (start.isoformat(), end.isoformat()),
            )}
        return {"observed_days": len(covered),
                "missing_days": [day.isoformat() for day in dates(start, end) if day.isoformat() not in covered]}

    def save_summaries(self, summaries, start, end):
        added = updated = 0
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            for summary in summaries:
                activity_id = summary["activity_id"]
                old = db.execute("SELECT summary FROM runs WHERE activity_id = ?", (activity_id,)).fetchone()
                encoded = json.dumps(summary, ensure_ascii=False)
                added += old is None
                updated += old is not None and old["summary"] != encoded
                db.execute("""
                    INSERT INTO runs(activity_id, local_date, summary) VALUES (?, ?, ?)
                    ON CONFLICT(activity_id) DO UPDATE
                    SET local_date = excluded.local_date, summary = excluded.summary
                    WHERE runs.summary <> excluded.summary
                """, (activity_id, summary["start_local"][:10], encoded))
            db.executemany("INSERT OR IGNORE INTO coverage(day) VALUES (?)",
                           ((day.isoformat(),) for day in dates(start, end)))
        return added, updated

    def original_records(self):
        with self.connection() as db:
            return db.execute("""
                SELECT activity_id, summary, original_file, original_size, original_mtime,
                       fit_status, fit_version, checked_on
                FROM runs ORDER BY local_date DESC, activity_id DESC
            """).fetchall()

    def save_original(self, activity_id, status, checked_on, path="", stat=None, detail=None):
        with self.connection() as db:
            db.execute("""
                UPDATE runs SET fit_status=?, checked_on=?, original_file=?, original_size=?,
                    original_mtime=?, fit_detail=?, fit_version=? WHERE activity_id=?
            """, (status, checked_on.isoformat(), path, stat.st_size if stat else None,
                  stat.st_mtime_ns if stat else None, json.dumps(detail) if detail is not None else None,
                  FIT_VERSION, activity_id))

    def dashboard(self, today):
        with self.connection() as db:
            data = db.execute("SELECT summary, fit_status FROM runs ORDER BY local_date DESC").fetchall()
            covered = {row["day"] for row in db.execute("SELECT day FROM coverage")}
        runs = [{**json.loads(row["summary"]), "fit_status": row["fit_status"]} for row in data]
        runs.sort(key=lambda row: (row["start_local"], row["activity_id"]), reverse=True)
        weeks = []
        monday = today - timedelta(days=today.weekday())
        for offset in reversed(range(8)):
            start = monday - timedelta(weeks=offset)
            end = min(start + timedelta(days=6), today)
            week_runs = [run for run in runs if start.isoformat() <= run["start_local"][:10] <= end.isoformat()]
            weeks.append({
                "start": start.isoformat(), "end": end.isoformat(), "is_current": offset == 0,
                "covered": all(day.isoformat() in covered for day in dates(start, end)),
                "runs": len(week_runs),
                "distance_m": round(sum(run.get("distance_m") or 0 for run in week_runs), 2),
                "duration_s": round(sum(run.get("duration_s") or 0 for run in week_runs), 2),
                "elevation_m": round(sum(run.get("elevation_gain_m") or 0 for run in week_runs), 2),
                "longest_m": max((run.get("distance_m") or 0 for run in week_runs), default=0),
            })
        return {
            "today": today.isoformat(), "runs": runs, "weeks": weeks, "sync": self.status(),
            "coverage_start": min(covered, default=None), "coverage_end": max(covered, default=None),
        }

    def activity(self, activity_id):
        with self.connection() as db:
            row = db.execute(
                "SELECT summary, fit_status, fit_detail, original_file FROM runs WHERE activity_id=?",
                (activity_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "run": json.loads(row["summary"]), "status": row["fit_status"],
            "fit": json.loads(row["fit_detail"]) if row["fit_detail"] else None,
            "original_file": row["original_file"],
        }


def normalized_run(item):
    row = row_for_activity(item)
    row.pop("original_file")
    row["manual"] = bool(item.get("manualActivity") or item.get("isManualActivity"))
    return {**row, **{column: number(item.get(field)) for column, field in EXTRA_METRICS.items()}}


def get_original(store, client, record, seed_originals):
    activity_id = record["activity_id"]
    known = store.directory / record["original_file"]
    if record["original_file"] and known.is_file():
        return known, False
    for suffix in sorted(ORIGINAL_SUFFIXES):
        relative = Path("original") / f"{activity_id}{suffix}"
        target = store.directory / relative
        if target.is_file():
            return target, False
        if seed_originals is not None:
            seed = seed_originals / relative.name
            if seed.is_file():
                with atomic_open(target, "wb") as file:
                    file.write(seed.read_bytes())
                return target, True
    relative = download_original(client, activity_id, store.directory)
    return (store.directory / relative, True) if relative else (None, False)


def sync_training(store, client, start, end, *, today, seed_originals=None):
    result = {"status": "ok", "start": start.isoformat(), "end": end.isoformat(),
              "added": 0, "updated": 0, "originals": 0, "decoded": 0, "errors": []}
    # Keep the newest activities available even when an older window needs retrying.
    window_end = end
    while window_end >= start:
        window_start = max(start, window_end - timedelta(days=13))
        try:
            rows = [normalized_run(item) for item in running_activities(client, window_start, window_end)]
            added, updated = store.save_summaries(rows, window_start, window_end)
            result["added"] += added
            result["updated"] += updated
        except HttpError as exc:
            if exc.status_code in {401, 403}:
                raise
            result["errors"].append({"start": window_start.isoformat(), "end": window_end.isoformat(),
                                     "error": f"Garmin HTTP {exc.status_code}"})
            if exc.status_code == 429:
                result["status"] = "partial"
                return result
        window_end = window_start - timedelta(days=1)

    for record in store.original_records():
        activity_id = record["activity_id"]
        if json.loads(record["summary"])["manual"]:
            if record["fit_status"] != "unavailable":
                store.save_original(activity_id, "unavailable", today)
            continue
        if (record["fit_status"] == "unavailable" and record["checked_on"]
                and date.fromisoformat(record["checked_on"]) + timedelta(days=7) > today):
            continue
        try:
            path, added_original = get_original(store, client, record, seed_originals)
            result["originals"] += added_original
            if path is None:
                store.save_original(activity_id, "unavailable", today)
                continue
            stat = path.stat()
            if (record["fit_status"] in {"decoded", "other"} and record["fit_version"] == FIT_VERSION
                    and record["original_size"] == stat.st_size and record["original_mtime"] == stat.st_mtime_ns):
                continue
            relative = path.relative_to(store.directory).as_posix()
            if path.suffix.lower() != ".fit":
                store.save_original(activity_id, "other", today, relative, stat)
                continue
            try:
                detail = decode_fit(path)
            except FitError:
                store.save_original(activity_id, "fit_error", today, relative, stat)
                raise
            store.save_original(activity_id, "decoded", today, relative, stat, detail)
            result["decoded"] += 1
        except HttpError as exc:
            if exc.status_code in {401, 403}:
                raise
            result["errors"].append({"id": activity_id, "error": f"Garmin HTTP {exc.status_code}"})
            if exc.status_code == 429 or exc.status_code >= 500:
                break
        except (FitError, ExportError, GarminPersonalApiError, requests.RequestException, OSError) as exc:
            result["errors"].append({"id": activity_id, "error": type(exc).__name__})
            if isinstance(exc, requests.RequestException):
                break

    if result["errors"]:
        result["status"] = "partial"
    return result
