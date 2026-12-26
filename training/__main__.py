"""Sync or open the local running dashboard."""

import argparse
import json
import sqlite3
import sys
import webbrowser
from datetime import date
from functools import partial
from pathlib import Path

import requests
from garmin_personal_api import GarminPersonalApiError, HttpError

from garmin_export import ExportError, REGIONS, garmin_operation

from .guidance import save_guidance
from .plan_preview import save_plan_preview
from .plans import record_plan_outcome, save_plans, share_workout
from .plan_image import export_plan_images
from .publish import analysis_input, build_dashboard, save_review
from .sessions import record_feedback, save_sessions
from .store import DEFAULT_DATA, PROJECT, TrainingStore, init_athlete, local_now, sync_lock, sync_training


def sync_command(store, args):
    clock = local_now()
    today = clock.date()
    end = args.end or today
    start = args.start or store.next_start(end)
    if start > end or end > today:
        raise ExportError("起始日期必须早于或等于结束日期，结束日期不能晚于今天")

    with sync_lock(store.directory):
        started = clock.isoformat(timespec="seconds")
        store.status({"status": "running", "started": started, "start": start.isoformat(), "end": end.isoformat()})
        try:
            result = garmin_operation(args.region, args.api_key_file, lambda client: sync_training(
                store, client, start, end, today=today,
                seed_originals=PROJECT / "garmin-export/original" if store.directory == DEFAULT_DATA else None,
            ))
        except HttpError as exc:
            result = {"status": "error", "error": f"Garmin HTTP {exc.status_code}（{args.region}）"}
        except (requests.RequestException, GarminPersonalApiError, sqlite3.Error, OSError, ExportError) as exc:
            detail = str(exc) if isinstance(exc, ExportError) else type(exc).__name__
            result = {"status": "error", "error": detail}
        except KeyboardInterrupt:
            store.status({"status": "error", "started": started, "error": "同步已中断"})
            return 130
        result.update(started=started, finished=local_now().isoformat(timespec="seconds"))
        store.status(result)
        build_dashboard(store, today)

    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "ok" else 1


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Create missing athlete files and build the local dashboard.")
    sync = commands.add_parser("sync", help="Sync Garmin activities and index original files.")
    sync.add_argument("--start", type=date.fromisoformat)
    sync.add_argument("--end", type=date.fromisoformat)
    sync.add_argument("--region", choices=REGIONS, default="cn")
    sync.add_argument("--api-key-file", type=Path)
    commands.add_parser("build", help="Build the static dashboard from local data.")
    commands.add_parser("open", help="Open the static dashboard in the default browser.")
    commands.add_parser("status", help="Print the most recent sync result.")
    analysis = commands.add_parser("analysis", help="Print a portable JSON snapshot for any AI tool.")
    analysis.add_argument("--start", type=date.fromisoformat)
    analysis.add_argument("--end", type=date.fromisoformat)
    analysis.add_argument("--activity", type=int)
    review = commands.add_parser("publish-review", help="Validate, archive and display an AI review JSON.")
    review.add_argument("file", type=Path)
    sessions = commands.add_parser("publish-sessions", help="Archive per-session AI evaluations from a JSON array.")
    sessions.add_argument("file", type=Path)
    guidance = commands.add_parser("publish-guidance", help="Archive a separate training guidance draft or confirmed decision.")
    guidance.add_argument("file", type=Path)
    schedule = commands.add_parser("publish-plan", help="Update confirmed, dated training sessions from a JSON array.")
    schedule.add_argument("file", type=Path)
    preview = commands.add_parser("publish-plan-draft", help="Save a proposal for the dashboard and PNG export.")
    preview.add_argument("file", type=Path)
    plan_image = commands.add_parser("export-plan-image", help="Render a DSL plan or analysis snapshot as weekly PNG files.")
    plan_image.add_argument("--input", type=Path)
    plan_image.add_argument("--output-dir", type=Path)
    plan_image.add_argument("--week-start", help="Export only the week containing this YYYY-MM-DD date.")
    plan_image.add_argument("--font", type=Path, help="Optional CJK font file for consistent rendering across machines.")
    share = commands.add_parser("share-workout", help="Print one confirmed workout as Workout DSL v2.")
    share.add_argument("plan_id")
    outcome = commands.add_parser("record-plan-outcome", help="Link an actual result to a planned session.")
    outcome.add_argument("plan_id")
    outcome.add_argument("file", type=Path)
    feedback = commands.add_parser("record-feedback", help="Append the athlete's own report from a UTF-8 text file.")
    feedback.add_argument("session_id", type=int)
    feedback.add_argument("file", type=Path)
    try:
        args = parser.parse_args(argv)
        if args.command == "init":
            init_athlete(args.data_dir)
        store = TrainingStore(args.data_dir)
        if args.command == "sync":
            return sync_command(store, args)
        if args.command == "status":
            print(json.dumps(store.status(), ensure_ascii=False, indent=2))
            return 0
        if args.command == "share-workout":
            print(share_workout(store, args.plan_id))
            return 0
        if args.command == "export-plan-image":
            outputs = export_plan_images(
                args.input or store.directory / "analysis.json",
                args.output_dir or store.directory / "plan-images", args.week_start, args.font,
            )
            for output in outputs:
                print(output.resolve())
            return 0
        today = local_now().date()
        if args.command == "analysis":
            data = analysis_input(store, args.end or today, args.start, args.activity)
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return 0
        with sync_lock(store.directory):
            publishers = {
                "publish-review": save_review, "publish-sessions": save_sessions,
                "publish-guidance": save_guidance, "publish-plan": partial(save_plans, require_workout=True),
                "publish-plan-draft": save_plan_preview,
            }
            if args.command in publishers:
                payload = json.loads(args.file.read_text(encoding="utf-8-sig"))
                print(publishers[args.command](store, payload))
            if args.command == "record-feedback":
                print(record_feedback(store, args.session_id, args.file.read_text(encoding="utf-8-sig")))
            if args.command == "record-plan-outcome":
                payload = json.loads(args.file.read_text(encoding="utf-8-sig"))
                print(record_plan_outcome(store, args.plan_id, payload))
            output = build_dashboard(store, today)
        if args.command == "open":
            webbrowser.open(output.resolve().as_uri())
        print(output)
        return 0
    except (OSError, sqlite3.Error, ExportError, ValueError) as exc:
        detail = str(exc) if isinstance(exc, ExportError) else type(exc).__name__
        print(f"训练项目运行失败。{detail}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
