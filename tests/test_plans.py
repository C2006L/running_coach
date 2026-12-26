import tempfile
import unittest
from datetime import date
from pathlib import Path

from garmin_export import ExportError
from training.guidance import save_guidance
from training.plans import plan_context, record_plan_outcome, save_plans, share_workout
from training.publish import analysis_input, build_dashboard
from training.records import read_records
from training.store import TrainingStore, normalized_run


DAY = date(2020, 11, 18)


class EffectivePlanTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = TrainingStore(Path(directory.name))
        self.session = {
            "schema_version": 1, "plan_id": "easy-19", "scheduled_on": "2020-11-19",
            "confirmed_on": "2020-11-18", "status": "confirmed", "course_id": "easy",
            "purpose": "Recover after the quality workout", "duration_s": 2100,
            "intensity": "Easy effort", "decision_reason": "Maintain rhythm at low cost",
            "change_if": "If fatigue rises: rest",
        }

    def add_run(self, activity_id, day=DAY, distance=7000, duration=2200):
        activity = normalized_run({
            "activityId": activity_id, "activityType": {"typeKey": "running"},
            "startTimeLocal": f"{day.isoformat()} 08:00:00", "distance": distance,
            "duration": duration,
        })
        self.store.save_summaries([activity], day, day)

    def test_concrete_plan_and_gaps_are_portable(self):
        save_plans(self.store, [self.session])
        self.add_run(5)
        context = analysis_input(self.store, DAY)["effective_plan"]
        self.assertEqual(context["next_session"]["plan_id"], "easy-19")
        self.assertEqual(context["next_session"]["duration_s"], 2100)
        self.assertEqual(context["next_session"]["change_if"], "If fatigue rises: rest")
        self.assertEqual(context["week"][0]["sessions"], [])
        self.assertEqual(context["week"][0]["unlinked_activity_ids"], [5])
        self.assertEqual(context["week"][1]["sessions"][0]["plan_id"], "easy-19")
        page = build_dashboard(self.store, DAY)
        self.assertIn('"effective_plan"', page.with_name("data.js").read_text())
        self.assertIn('id="nextWorkoutHeading"', page.read_text(encoding="utf-8"))

    def test_drafts_do_not_enter_effective_plan_and_adjustments_keep_history(self):
        with self.assertRaises(ExportError):
            save_plans(self.store, [{**self.session, "status": "draft"}])
        save_plans(self.store, [self.session])
        save_plans(self.store, [{**self.session, "duration_s": 1500, "decision_reason": "Reduce load"}])
        amended = plan_context(self.store, DAY)["next_session"]
        self.assertEqual(amended["duration_s"], 1500)
        self.assertEqual(amended["revisions"][0]["duration_s"], 2100)
        save_plans(self.store, [{**self.session, "status": "cancelled", "decision_reason": "Athlete cancelled"}])
        self.assertIsNone(plan_context(self.store, DAY)["next_session"])

    def test_workout_shares_only_canonical_course_text_and_is_frozen_after_execution(self):
        payload = {
            **self.session, "scheduled_on": DAY.isoformat(), "duration_s": None,
            "workout_dsl": 'GOAL:Interval session\nMS:2x(3min@H+1.5min@jog)+3min@I',
        }
        canonical = 'WORKOUT/2\nGOAL:Interval session\nMS:2x(3min@I+90s@jog)+3min@I'
        save_plans(self.store, [payload])
        self.assertEqual(share_workout(self.store, "easy-19"), canonical)
        saved = read_records(self.store, "effective-plans.json")[0]
        self.assertIn("workout", saved)
        self.assertNotIn("workout_dsl", saved)
        context = analysis_input(self.store, DAY)["effective_plan"]
        self.assertEqual(context["next_session"]["workout_dsl"], canonical)
        self.assertEqual(context["next_session"]["duration_s"], 720)

        self.add_run(5)
        record_plan_outcome(self.store, "easy-19", {"result": "as_planned", "activity_ids": [5], "note": "Done"})
        save_plans(self.store, [{key: value for key, value in payload.items() if key != "workout_dsl"}])
        with self.assertRaisesRegex(ExportError, "已关联实跑"):
            save_plans(self.store, [{**payload, "workout_dsl": payload["workout_dsl"].replace("+3min@I", "+3min@T")}])
        self.assertEqual(share_workout(self.store, "easy-19"), canonical)

    def test_actuals_are_linked_to_one_lesson_and_compared_with_plan(self):
        today = {**self.session, "scheduled_on": DAY.isoformat(), "distance_m": 10000}
        save_plans(self.store, [today, {**today, "plan_id": "second"}])
        self.add_run(5)
        self.add_run(6, distance=3100, duration=420)
        self.add_run(7, date(2020, 11, 19))
        report = {"result": "modified", "activity_ids": [5, 6], "note": "Extended by a few minutes"}
        with self.assertRaises(ExportError):
            record_plan_outcome(self.store, "easy-19", {**report, "activity_ids": [7]})
        record_plan_outcome(self.store, "easy-19", report)
        with self.assertRaises(ExportError):
            record_plan_outcome(self.store, "second", report)
        context = plan_context(self.store, DAY)
        self.assertEqual(context["next_session"]["plan_id"], "second")
        self.assertEqual(context["latest_outcome"]["actual"]["distance_delta_m"], 100)
        self.assertEqual(context["latest_outcome"]["actual"]["duration_delta_s"], 520)
        self.assertEqual(context["week"][0]["unlinked_activity_ids"], [])
        with self.assertRaises(ExportError):
            save_plans(self.store, [{**today, "scheduled_on": "2020-11-19"}])

    def test_rest_is_explicit_and_single_direction_is_valid(self):
        rest = {**self.session, "course_id": "rest", "duration_s": None, "intensity": None}
        save_plans(self.store, [rest])
        record_plan_outcome(self.store, "easy-19", {"result": "as_planned", "activity_ids": [], "note": "Rested"})
        context = plan_context(self.store, date(2020, 11, 19))
        self.assertEqual(context["week"][0]["sessions"][0]["outcome"]["result"], "as_planned")
        self.assertIsNone(context["next_session"])
        save_guidance(self.store, {
            "schema_version": 1, "guidance_date": DAY.isoformat(), "review_date": DAY.isoformat(),
            "status": "confirmed", "adjustment": "keep", "preferred_direction": 0,
            "reason": "Agreed on recovery", "confirmation": "Rest on the 19th",
            "directions": [{"name": "Recover", "when_to_choose": "Confirmed", "course_ids": ["rest"]}],
        })
