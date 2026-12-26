import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from garmin_personal_api import HttpError

from garmin_export import ExportError
from training.fit import summarize_messages
from training.guidance import courses, save_guidance
from training.plans import save_plans
from training.publish import analysis_input, build_dashboard, save_review
from training.sessions import record_feedback, save_sessions
from training.store import TrainingStore, init_athlete, normalized_run, sync_training


DAY = date(2020, 11, 18)


def garmin_run(activity_id=5, distance=10000, **fields):
    return {
        "activityId": activity_id, "activityType": {"typeKey": "running"},
        "startTimeLocal": "2020-11-18 06:00:00", "distance": distance,
        "duration": 2700, "averageHR": 150, "activityTrainingLoad": 155, **fields,
    }


class TrainingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        self.store = TrainingStore(self.data)
        self.client = Mock()

    def summarize(self, runs):
        self.client.search_activities.side_effect = [runs, []]

    def test_sync_updates_by_id_and_reuses_original_and_decoding(self):
        self.summarize([garmin_run()])
        original = self.data / "original/5.fit"

        def download(*_):
            original.parent.mkdir()
            original.write_bytes(b"FIT")
            return "original/5.fit"

        with (
            patch("training.store.download_original", side_effect=download) as downloader,
            patch("training.store.decode_fit", return_value={"laps": [], "series": {}}) as decoder,
        ):
            first = sync_training(self.store, self.client, DAY, DAY, today=DAY)
            self.summarize([garmin_run(distance=10200)])
            second = sync_training(self.store, self.client, DAY, DAY, today=DAY)
        self.assertEqual((first["added"], second["updated"]), (1, 1))
        self.assertEqual(downloader.call_count, 1)
        self.assertEqual(decoder.call_count, 1)
        row = self.store.dashboard(DAY)["runs"][0]
        self.assertEqual(row["distance_m"], 10200)
        self.assertEqual(row["fit_status"], "decoded")

    def test_download_error_preserves_summary_and_retries_next_sync(self):
        self.summarize([garmin_run()])
        with patch("training.store.download_original", side_effect=OSError()):
            result = sync_training(self.store, self.client, DAY, DAY, today=DAY)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(self.store.dashboard(DAY)["runs"][0]["fit_status"], "pending")
        self.summarize([garmin_run()])
        with patch("training.store.download_original", return_value="") as retry:
            result = sync_training(self.store, self.client, DAY, DAY, today=DAY)
        retry.assert_called_once()
        self.assertEqual(result["status"], "ok")
        self.assertEqual(self.store.dashboard(DAY)["runs"][0]["fit_status"], "unavailable")

    def test_missing_date_is_included_even_when_older_than_the_overlap(self):
        early = date(2020, 10, 1)
        (self.data / "settings.json").write_text(json.dumps({"sync_start": early.isoformat()}))
        self.store = TrainingStore(self.data)
        self.store.save_summaries([], early, early)
        self.store.save_summaries([], date(2020, 11, 10), DAY)
        self.assertEqual(self.store.next_start(DAY), date(2020, 10, 2))

    def test_old_window_failure_keeps_newer_coverage_and_uncovered_days(self):
        first = date(2020, 11, 1)
        self.client.search_activities.side_effect = [
            [garmin_run()], [],
            HttpError(status_code=500, method="GET", url="https://example.com", response_text=""),
        ]
        with patch("training.store.download_original", return_value=""):
            result = sync_training(self.store, self.client, first, DAY, today=DAY)
        self.assertEqual((result["status"], result["added"]), ("partial", 1))
        self.assertEqual(self.store.coverage_gaps(first, DAY)["missing_days"],
                         ["2020-11-01", "2020-11-02", "2020-11-03", "2020-11-04"])

    def test_review_is_linked_to_source_snapshot_and_renders_offline(self):
        self.store.save_summaries([normalized_run(garmin_run())], DAY, DAY)
        snapshot = analysis_input(self.store, DAY, DAY)
        review = {
            "schema_version": 1, "review_date": DAY.isoformat(),
            "period_start": DAY.isoformat(), "period_end": DAY.isoformat(),
            "source_snapshot": snapshot["snapshot_id"], "summary": "Test review",
            "observations": [{"title": "Lap review", "finding": "One run.", "activity_ids": [5]}],
            "uncertainty": "No subjective report", "next_focus": "Next run",
        }
        self.assertTrue(save_review(self.store, review).exists())
        with self.assertRaisesRegex(ExportError, "本地分析期间"):
            save_review(self.store, {**review, "observations": [
                {"title": "Lap review", "finding": "Wrong activity.", "activity_ids": [6]},
            ]})
        self.store.save_summaries([normalized_run(garmin_run(distance=11000))], DAY, DAY)
        with self.assertRaisesRegex(ExportError, "快照"):
            save_review(self.store, review)
        output = build_dashboard(self.store, DAY)
        self.assertTrue(output.exists())
        self.assertIn("Test review", (output.parent / "data.js").read_text())
        self.assertIn("11000", (output.parent / "activities/5.js").read_text())
        self.assertTrue((self.data / "analysis.json").exists())

    def test_fit_units_distance_pace_and_sample_clock(self):
        start = datetime(2020, 11, 17, 22, tzinfo=timezone.utc)
        messages = {
            "session_mesgs": [{"start_time": start, "workout_feel": 0, "workout_rpe": 40}],
            "workout_mesgs": [{"wkt_name": "Intervals"}],
            "workout_step_mesgs": [{"message_index": 1, "duration_time": 480,
                                      "custom_target_speed_low": 4.545, "custom_target_speed_high": 4.878}],
            "lap_mesgs": [{"total_distance": 1000, "total_timer_time": 240,
                           "avg_running_cadence": 86, "intensity": "interval"}],
            "record_mesgs": [
                {"timestamp": start, "heart_rate": 120, "enhanced_speed": 4, "cadence": 88},
                {"timestamp": start + timedelta(seconds=30), "heart_rate": 136},
            ],
        }
        output = summarize_messages(messages)
        self.assertEqual(output["laps"][0]["pace_s_per_km"], 240)
        self.assertEqual(output["laps"][0]["cadence_spm"], 172)
        self.assertEqual(output["series"]["heart_rate"], [[0, 120], [30, 136]])
        self.assertEqual(output["series"]["pace"], [[0, 250]])
        self.assertEqual(output["series"]["cadence"], [[0, 176]])
        self.assertEqual(output["planned_workout"]["steps"][0]["target_pace_s_per_km"], [205, 220])

    def test_session_evaluation_groups_activities_and_preserves_athlete_feedback(self):
        day_before_scope = date(2020, 11, 11)
        start = day_before_scope + timedelta(days=1)
        (self.data / "settings.json").write_text(json.dumps({"review_start": start.isoformat()}))
        self.store = TrainingStore(self.data)
        rows = [normalized_run(garmin_run(activity_id)) for activity_id in (5, 6, 7)]
        old = normalized_run(garmin_run(4, startTimeLocal="2020-11-11 06:00:00"))
        self.store.save_summaries([old, *rows], day_before_scope, DAY)
        detail = {"session": {"workout_feel": 0, "workout_rpe": 40}, "laps": [], "has_workout": False}
        self.store.save_original(5, "decoded", DAY, detail=detail)
        self.store.save_original(7, "decoded", DAY, detail=detail)
        payload = {
            "schema_version": 1, "session_id": 5, "activity_ids": [5, 6], "review_date": DAY.isoformat(),
            "planned_purpose": "Measured effort", "actual_effect": "Work completed",
            "feel_check": "How hard was it?", "goal_impact": "Relevant to endurance",
        }
        save_sessions(self.store, [payload])
        record_feedback(self.store, 5, "Legs felt good")
        save_sessions(self.store, [{**payload, "actual_effect": "Updated effect"}])
        result = analysis_input(self.store, DAY, day_before_scope)
        self.assertEqual(result["session_reviews"][0]["actual_effect"], "Updated effect")
        session = result["session_reviews"][0]
        self.assertEqual(session["athlete_feedback"], ["Legs felt good"])
        self.assertEqual(session["revisions"][0]["actual_effect"], "Work completed")
        self.assertEqual(result["unreviewed_activity_ids"], [7])
        self.assertEqual(result["garmin_self_evaluations"],
                         [{"activity_id": 7, "feel_0_to_100": 0, "rpe_0_to_10": 4.0},
                          {"activity_id": 5, "feel_0_to_100": 0, "rpe_0_to_10": 4.0}])
        with self.assertRaises(ExportError):
            save_sessions(self.store, [{**payload, "session_id": 4, "activity_ids": [4]}])
        with self.assertRaises(ExportError):
            save_sessions(self.store, [{**payload, "session_id": 6, "activity_ids": [6, 7]}])

    def test_guidance_keeps_choices_and_prior_revision_separate(self):
        payload = {
            "schema_version": 1, "guidance_date": DAY.isoformat(), "review_date": DAY.isoformat(),
            "status": "draft", "adjustment": "conditional", "reason": "Assess recovery",
            "confirmation": "Are the legs still heavy?", "preferred_direction": 0,
            "directions": [
                {"name": "Recover", "when_to_choose": "If tired", "course_ids": ["rest", "easy"]},
                {"name": "Maintain rhythm", "when_to_choose": "If fresh", "course_ids": ["easy_strides"]},
            ],
        }
        save_guidance(self.store, payload)
        save_guidance(self.store, {**payload, "reason": "Reviewed again", "status": "confirmed"})
        result = analysis_input(self.store, DAY, DAY)
        guidance = result["training_guidance"][0]
        self.assertEqual(guidance["status"], "confirmed")
        self.assertEqual(guidance["revisions"][0]["status"], "draft")
        self.assertEqual(guidance["directions"][0]["course_ids"], ["rest", "easy"])
        self.assertEqual(result["session_reviews"], [])

    def test_private_files_and_plans_stay_in_the_selected_directory(self):
        init_athlete(self.data)
        race = {"date": DAY.isoformat(), "name": "Private race", "distance_km": 5}
        custom = {"id": "personal", "name": "Personal", "workout_dsl": "WORKOUT/2\nGOAL:Easy\nMS:20min@E"}
        (self.data / "training-plan.json").write_text(json.dumps([race]))
        (self.data / "training-courses.json").write_text(json.dumps([custom]))
        (self.data / "跑步训练档案.md").write_text("private notes")
        init_athlete(self.data)
        self.assertEqual((self.data / "跑步训练档案.md").read_text(), "private notes")
        session = {
            "schema_version": 1, "plan_id": "custom", "course_id": custom["id"],
            "status": "confirmed", "scheduled_on": DAY.isoformat(), "confirmed_on": DAY.isoformat(),
            "workout_dsl": custom["workout_dsl"], "decision_reason": "Recovery",
        }
        save_plans(self.store, [session], require_workout=True)
        current = analysis_input(self.store, DAY)
        self.assertEqual(current["races"][0]["name"], race["name"])
        self.assertEqual(current["effective_plan"]["next_session"]["course_id"], custom["id"])
        other = TrainingStore(self.data / "other")
        self.assertEqual(other.next_start(DAY), DAY - timedelta(days=55))
        fresh = analysis_input(other, DAY)
        self.assertEqual(fresh["races"], [])
        self.assertEqual(fresh["training_courses"], courses())
        self.assertIsNone(fresh["effective_plan"]["next_session"])
        self.assertIsNone(fresh["ability_evidence"]["median_weekly_km"])
        with self.assertRaisesRegex(ExportError, "course_id"):
            save_plans(other, [session], require_workout=True)
        (self.data / "training-courses.json").write_text(json.dumps([{**custom, "id": "rest"}]))
        with self.assertRaisesRegex(ExportError, "重复"):
            courses(self.store)

    def test_evidence_uses_complete_weeks_and_separates_repeated_work_steps(self):
        monday = DAY - timedelta(days=DAY.weekday())
        first = monday - timedelta(days=7)
        run = normalized_run(garmin_run(startTimeLocal=f"{first} 06:00:00"))
        self.store.save_summaries([run, normalized_run(garmin_run(6))], first, DAY)
        active = {"intensity": "active", "workout_step": 1, "distance_m": 500, "duration_s": 150}
        self.store.save_original(5, "decoded", DAY, detail={"has_workout": True, "laps": [
            {**active, "lap": 1}, {**active, "lap": 2, "distance_m": 1000, "duration_s": 270},
            {"lap": 3, "intensity": "recovery", "workout_step": 2}, {**active, "lap": 4},
        ]})
        evidence = analysis_input(self.store, DAY)["ability_evidence"]
        self.assertEqual(evidence["complete_weeks"], 1)
        self.assertEqual(evidence["median_weekly_km"], 10)
        blocks = evidence["structured_workouts"][0]["blocks"]
        self.assertEqual([block["pace_s_per_km"] for block in blocks], [280, 300])
        shorter = analysis_input(self.store, DAY, monday, activity_id=5)["ability_evidence"]
        self.assertEqual(shorter["structured_workouts"], [])
        self.assertIsNone(shorter["median_weekly_km"])
