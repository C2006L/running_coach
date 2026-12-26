import base64
import csv
import io
import json
import tempfile
import threading
import time
import unittest
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

from garmin_personal_api import HttpError, PersonalApiAuthenticator

from garmin_export import ExportError, export_runs, main, request_session


START = date(2020, 10, 1)
END = date(2020, 10, 31)


def activity(activity_id=5000000001, activity_type="running", **fields):
    return {
        "activityId": activity_id,
        "activityName": "晨跑",
        "activityType": {"typeKey": activity_type},
        "startTimeLocal": "2020-10-01 06:00:00",
        "startTimeGMT": "2020-09-30 22:00:00",
        "distance": 5000,
        "duration": 1800,
        **fields,
    }


def archive(filename, data):
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as zip_file:
        zip_file.writestr(filename, data)
    return buffer.getvalue()


class ExportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name)
        self.client = Mock()

    def read_csv(self):
        with (self.output / "runs.csv").open(encoding="utf-8-sig", newline="") as file:
            return list(csv.DictReader(file))

    def test_paginates_partial_pages_and_normalizes_rows(self):
        first = activity()
        later = activity(
            5000000002, "treadmill_running", startTimeLocal="2020-10-31 18:00:00",
            startTimeGMT="2020-10-31 10:00:00", averageSpeed=4,
            averageRunningCadenceInStepsPerMinute=174, avgPower=213, elevationGain=0,
        )
        self.client.search_activities.side_effect = [[later], [later, first], []]

        self.assertEqual(export_runs(self.client, START, END, self.output), 2)

        calls = [call.kwargs for call in self.client.search_activities.call_args_list]
        self.assertEqual([call["start"] for call in calls], [0, 1, 3])
        self.assertTrue(all(call["activity_type"] == "running" for call in calls))
        self.assertTrue(all(call["start_date"] == START and call["end_date"] == END for call in calls))
        row, treadmill = self.read_csv()
        self.assertEqual(row["activity_id"], "5000000001")
        self.assertEqual(row["activity_name"], "晨跑")
        self.assertEqual(row["start_local"], "2020-10-01T06:00:00")
        self.assertEqual(row["start_utc"], "2020-09-30T22:00:00Z")
        self.assertEqual(float(row["avg_pace_s_per_km"]), 360)
        self.assertEqual(row["avg_hr_bpm"], "")
        self.assertEqual(treadmill["activity_type"], "treadmill_running")
        self.assertEqual(float(treadmill["avg_pace_s_per_km"]), 250)
        self.assertEqual(treadmill["avg_cadence_spm"], "174")
        self.assertEqual(treadmill["avg_power_w"], "213")
        self.assertEqual(treadmill["elevation_gain_m"], "0")

    def test_no_runs_writes_csv_header(self):
        self.client.search_activities.return_value = []
        self.assertEqual(export_runs(self.client, START, END, self.output), 0)
        self.assertIn("activity_id", (self.output / "runs.csv").read_text(encoding="utf-8-sig"))
        self.assertEqual(self.read_csv(), [])

    def test_repeated_page_is_reported_and_keeps_old_csv(self):
        csv_path = self.output / "runs.csv"
        csv_path.write_bytes(b"previous export")
        self.client.search_activities.return_value = [activity()]
        with self.assertRaisesRegex(ExportError, "repeated"):
            export_runs(self.client, START, END, self.output)
        self.assertEqual(csv_path.read_bytes(), b"previous export")

    def test_unexpected_api_shape_is_not_an_empty_export(self):
        self.client.search_activities.return_value = {"error": "invalid response"}
        with self.assertRaisesRegex(ExportError, "array"):
            export_runs(self.client, START, END, self.output)
        self.assertFalse((self.output / "runs.csv").exists())

    def test_originals_use_activity_ids_and_manual_runs_have_empty_paths(self):
        self.client.search_activities.side_effect = [
            [activity(), activity(42), activity(43, manualActivity=True)], [],
        ]
        self.client.download_activity.side_effect = [
            archive("../anything.FIT", b"original FIT"),
            archive("imported.tcx", b"original TCX"),
        ]

        self.assertEqual(export_runs(self.client, START, END, self.output, originals=True), 3)

        self.assertEqual((self.output / "original/5000000001.fit").read_bytes(), b"original FIT")
        self.assertEqual((self.output / "original/42.tcx").read_bytes(), b"original TCX")
        self.assertEqual(self.client.download_activity.call_count, 2)
        self.assertEqual(
            [row["original_file"] for row in self.read_csv()],
            ["original/42.tcx", "", "original/5000000001.fit"],
        )

    def test_original_404_keeps_the_activity(self):
        self.client.search_activities.side_effect = [[activity()], []]
        self.client.download_activity.side_effect = HttpError(
            status_code=404, method="GET", url="https://example.com", response_text="",
        )
        export_runs(self.client, START, END, self.output, originals=True)
        self.assertEqual(self.read_csv()[0]["original_file"], "")

    def test_corrupt_download_preserves_old_csv(self):
        csv_path = self.output / "runs.csv"
        csv_path.write_bytes(b"previous export")
        self.client.search_activities.side_effect = [[activity()], []]
        self.client.download_activity.return_value = b"<html>error</html>"
        with self.assertRaisesRegex(ExportError, "5000000001"):
            export_runs(self.client, START, END, self.output, originals=True)
        self.assertEqual(csv_path.read_bytes(), b"previous export")

    def test_cli_uses_official_endpoints_retries_and_refreshes_token(self):
        calls = []
        statuses = iter([503, 401, 200, 200])
        token_payload = base64.urlsafe_b64encode(
            json.dumps({"exp": int(time.time()) + 7200}).encode()
        ).decode().rstrip("=")

        class Handler(BaseHTTPRequestHandler):
            def respond(self, status, body):
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                calls.append(("POST", self.path, self.headers["Authorization"]))
                self.respond(200, f"header.{token_payload}.{len(calls)}".encode())

            def do_GET(self):
                calls.append(("GET", self.path, self.headers["Authorization"]))
                status = next(statuses, 500)
                activities = [activity()] if "start=0&" in self.path else []
                self.respond(status, json.dumps(activities).encode())

            def log_message(self, *args):
                pass

        def session_for_test():
            session = request_session()
            session.mount("http://", session.adapters["https://"])
            return session

        key_file = self.output / "test-key"
        key_file.write_text("test-key", encoding="utf-8-sig")
        token_cache = self.output / "test-token-cache"
        rc = None
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}"
                with (
                    patch.dict("garmin_export.REGIONS", {"cn": url}),
                    patch("garmin_export.request_session", side_effect=session_for_test),
                    patch("garmin_export.PersonalApiAuthenticator", side_effect=lambda **opts:
                          PersonalApiAuthenticator(bearer_token_cache_file=token_cache, **opts)),
                ):
                    rc = main([
                        "--start", START.isoformat(), "--end", END.isoformat(),
                        "--region", "cn", "--api-key-file", str(key_file),
                        "--output", str(self.output),
                    ])
            finally:
                server.shutdown()
                thread.join()

        self.assertEqual(rc, 0)
        self.assertEqual([method for method, _, _ in calls], ["POST", "GET", "GET", "POST", "GET", "GET"])
        token_path = "/personalapitoken-service/personal-api/personal-api-key/token"
        self.assertEqual(calls[0], ("POST", token_path, "ApiKey test-key"))
        self.assertEqual(calls[3], calls[0])
        self.assertNotEqual(calls[1][2], calls[4][2])
        request = urlsplit(calls[5][1])
        self.assertEqual(request.path, "/activitylist-service/activities/search/activities")
        self.assertEqual(parse_qs(request.query), {
            "start": ["1"], "limit": ["20"], "activityType": ["running"],
            "startDate": [START.isoformat()], "endDate": [END.isoformat()],
        })
        self.assertEqual(len(self.read_csv()), 1)
