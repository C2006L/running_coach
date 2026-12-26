"""Export running activities from the official Garmin Connect Personal API."""

import argparse
import csv
import getpass
import io
import math
import os
import sys
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile, ZipFile
from zlib import error as ZipDecompressionError

import requests
from garmin_personal_api import (
    DEFAULT_API_KEY_FILE,
    GarminPersonalApiClient,
    GarminPersonalApiError,
    HttpError,
    PersonalApiAuthenticator,
    resolve_api_key,
)
from requests.adapters import HTTPAdapter
from urllib3.util import Retry


REGIONS = {
    "global": "https://personal.connectapi.garmin.com",
    "cn": "https://personal.connectapi.garmin.cn",
}
METRICS = {
    "distance_m": "distance",
    "duration_s": "duration",
    "elapsed_s": "elapsedDuration",
    "moving_s": "movingDuration",
    "avg_speed_m_per_s": "averageSpeed",
    "avg_hr_bpm": "averageHR",
    "max_hr_bpm": "maxHR",
    "avg_cadence_spm": "averageRunningCadenceInStepsPerMinute",
    "max_cadence_spm": "maxRunningCadenceInStepsPerMinute",
    "elevation_gain_m": "elevationGain",
    "elevation_loss_m": "elevationLoss",
    "avg_power_w": "avgPower",
    "max_power_w": "maxPower",
    "calories_kcal": "calories",
}
CSV_FIELDS = (
    "activity_id", "activity_type", "activity_name", "start_local", "start_utc",
    *METRICS, "avg_pace_s_per_km", "original_file",
)
ORIGINAL_SUFFIXES = {".fit", ".tcx", ".gpx"}


class ExportError(Exception):
    """An export could not be completed."""


@contextmanager
def atomic_open(path, mode, **options):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode, dir=path.parent, delete=False, **options) as file:
        temporary = Path(file.name)
        try:
            yield file
            file.close()
            temporary.replace(path)
        finally:
            file.close()
            temporary.unlink(missing_ok=True)


def running_activities(client, start_date, end_date):
    offset = 0
    seen = set()
    while True:
        page = client.search_activities(
            start=offset, limit=20, start_date=start_date, end_date=end_date,
            activity_type="running",
        )
        if not isinstance(page, list):
            raise ExportError("Garmin's activity search did not return an array.")
        if not page:
            return
        previous_count = len(seen)
        for item in page:
            activity_id = item.get("activityId") if isinstance(item, dict) else None
            if type(activity_id) is not int or activity_id <= 0:
                raise ExportError(f"Invalid activity ID in the page at offset {offset}.")
            if activity_id not in seen:
                seen.add(activity_id)
                yield item
        if len(seen) == previous_count:
            raise ExportError(f"Garmin repeated activities at offset {offset}.")
        # Advance by the number returned, even if Garmin caps the requested page size.
        offset += len(page)


def row_for_activity(item):
    activity_id = item["activityId"]
    try:
        activity_type = item["activityType"]["typeKey"]
        if not isinstance(activity_type, str) or not activity_type:
            raise ValueError("Missing activity type key")
        start_local = datetime.fromisoformat(item["startTimeLocal"]).isoformat()
        start_utc = ""
        if item.get("startTimeGMT"):
            gmt = datetime.fromisoformat(item["startTimeGMT"])
            gmt = gmt.replace(tzinfo=UTC) if gmt.tzinfo is None else gmt.astimezone(UTC)
            start_utc = gmt.isoformat().replace("+00:00", "Z")
    except (KeyError, TypeError, ValueError) as exc:
        raise ExportError(f"Invalid type or start time for activity {activity_id}.") from exc

    metrics = {column: item.get(field) for column, field in METRICS.items()}
    for column, value in metrics.items():
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
            raise ExportError(f"Invalid {column} for activity {activity_id}.")
    speed = metrics["avg_speed_m_per_s"]
    duration = metrics["duration_s"]
    distance = metrics["distance_m"]
    if speed is not None and speed > 0:
        pace = 1000 / speed
    elif duration is not None and duration > 0 and distance is not None and distance > 0:
        pace = 1000 * duration / distance
    else:
        pace = None

    return {
        "activity_id": activity_id,
        "activity_type": activity_type,
        "activity_name": item.get("activityName"),
        "start_local": start_local,
        "start_utc": start_utc,
        **metrics,
        "avg_pace_s_per_km": round(pace, 3) if pace is not None else None,
        "original_file": "",
    }


def download_original(client, activity_id, output):
    try:
        content = client.download_activity(activity_id)
    except HttpError as exc:
        if exc.status_code == 404:
            return ""
        raise

    try:
        with ZipFile(io.BytesIO(content)) as archive:
            members = [
                member for member in archive.infolist()
                if not member.is_dir() and Path(member.filename).suffix.lower() in ORIGINAL_SUFFIXES
            ]
            if len(members) != 1 or not members[0].file_size:
                raise ExportError(f"Activity {activity_id}: expected one FIT, TCX or GPX file.")
            member = members[0]
            data = archive.read(member)
    except (BadZipFile, RuntimeError, ZipDecompressionError) as exc:
        raise ExportError(f"Activity {activity_id}: cannot read Garmin's original ZIP.") from exc

    relative_path = Path("original") / f"{activity_id}{Path(member.filename).suffix.lower()}"
    with atomic_open(output / relative_path, "wb") as file:
        file.write(data)
    return relative_path.as_posix()


def export_runs(client, start_date, end_date, output, *, originals=False):
    activities = list(running_activities(client, start_date, end_date))
    rows = [row_for_activity(activity) for activity in activities]
    if originals:
        for activity, row in zip(activities, rows, strict=True):
            if not (activity.get("manualActivity") or activity.get("isManualActivity")):
                row["original_file"] = download_original(client, row["activity_id"], output)

    rows.sort(key=lambda row: (row["start_local"], row["activity_id"]))
    with atomic_open(output / "runs.csv", "w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    if originals:
        missing = sum(not row["original_file"] for row in rows)
        if missing:
            print(f"{missing} activities had no original file available.", file=sys.stderr)
    return len(rows)


def request_session():
    retry = Retry(
        total=3, allowed_methods={"GET"}, status_forcelist={429, 500, 502, 503, 504},
        backoff_factor=1, raise_on_status=False,
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def cli_key(key_file):
    if (key_file is not None or "GARMIN_PERSONAL_API_KEY" in os.environ
            or Path(DEFAULT_API_KEY_FILE).expanduser().exists() or not sys.stdin.isatty()):
        try:
            key = resolve_api_key(key_file=key_file).removeprefix("\ufeff").strip()
        except GarminPersonalApiError as exc:
            sources = "use --api-key-file, GARMIN_PERSONAL_API_KEY or the default key file"
            raise ExportError(f"Cannot load Garmin Personal API key. {sources}.") from exc
    else:
        key = getpass.getpass("Garmin Personal API key: ").strip()
    if not key or not key.isascii() or not key.isprintable() or " " in key:
        raise ExportError("The Garmin Personal API key is empty or contains invalid characters.")
    return key


def garmin_operation(region, key_file, operation):
    key = cli_key(key_file)
    with PersonalApiAuthenticator(timeout=30, session=request_session()) as auth:
        auth.base_url = REGIONS[region]
        token = auth.obtain_token(key)
        with GarminPersonalApiClient(token.access_token, timeout=30, session=request_session()) as client:
            client.base_url = REGIONS[region]
            try:
                return operation(client)
            except HttpError as exc:
                if exc.status_code != 401:
                    raise
            token = auth.obtain_token(key, force_refresh=True)
            client.update_bearer_token(token.access_token)
            return operation(client)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, required=True, help="First local date (YYYY-MM-DD).")
    parser.add_argument("--end", type=date.fromisoformat, required=True, help="Last local date (YYYY-MM-DD).")
    parser.add_argument("--region", choices=REGIONS, default="global", help="Garmin account server (default: global).")
    parser.add_argument("--output", type=Path, default=Path("garmin-export"), help="Output folder (default: garmin-export).")
    parser.add_argument("--original", action="store_true", help="Also download original FIT, TCX or GPX files.")
    parser.add_argument("--api-key-file", type=Path, help="File containing the Garmin Personal API key.")
    args = parser.parse_args(argv)
    if args.start > args.end:
        parser.error("--start must be on or before --end.")

    try:
        count = garmin_operation(
            args.region, args.api_key_file,
            lambda client: export_runs(client, args.start, args.end, args.output, originals=args.original),
        )
    except HttpError as exc:
        detail = f"Garmin returned HTTP {exc.status_code} ({args.region})."
        if exc.status_code in {401, 403}:
            detail += " Check the key's validity and the account's region."
    except requests.RequestException as exc:
        detail = f"Garmin request failed ({type(exc).__name__})."
    except GarminPersonalApiError:
        detail = "Garmin returned an invalid token or an empty original file."
    except OSError as exc:
        detail = f"Could not read or write a local file ({type(exc).__name__})."
    except ExportError as exc:
        detail = str(exc)
    except (KeyboardInterrupt, EOFError):
        print("Export canceled.", file=sys.stderr)
        return 130
    else:
        print(f"Exported {count} running activities to {args.output / 'runs.csv'}")
        return 0

    print(f"Export failed. {detail}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
