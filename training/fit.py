"""Decode original FIT workout laps and samples with the Garmin SDK."""

from datetime import datetime
from math import ceil, isfinite
from pathlib import Path

from garmin_fit_sdk import Decoder, Stream


class FitError(Exception):
    """The original FIT file could not be decoded."""


def number(value):
    return value if type(value) in (int, float) and isfinite(value) else None


def pace(seconds, meters):
    return round(seconds * 1000 / meters, 2) if seconds and meters and meters > 0 else None


def cadence(value):
    value = number(value)
    return round(value * 2, 1) if value else None


def sampled(points, maximum=560):
    if len(points) <= maximum:
        return points
    return [*points[:-1:ceil((len(points) - 1) / (maximum - 1))], points[-1]]


def planned_workout(messages, steps):
    if not steps:
        return None
    workout = next(iter(messages.get("workout_mesgs", [])), {})
    planned = []
    for step in steps:
        low = number(step.get("custom_target_speed_low"))
        high = number(step.get("custom_target_speed_high"))
        target = sorted([round(1000 / high), round(1000 / low)]) if low and high and min(low, high) > 0 else None
        planned.append({
            "step": step.get("message_index"), "intensity": step.get("intensity"),
            "duration_type": step.get("duration_type"), "duration_s": number(step.get("duration_time")),
            "repeat_from": step.get("duration_step"), "repeat_count": step.get("repeat_steps"),
            "target_pace_s_per_km": target,
        })
    return {"name": workout.get("wkt_name"), "steps": planned}


def self_evaluation(fit):
    session = (fit or {}).get("session", {})
    feel = number(session.get("workout_feel"))
    raw_rpe = number(session.get("workout_rpe"))
    result = {}
    if feel is not None and 0 <= feel <= 100:
        result["feel_0_to_100"] = feel
    if raw_rpe is not None and 0 <= raw_rpe <= 100:
        result["rpe_0_to_10"] = raw_rpe / 10
    return result


def summarize_messages(messages):
    workout_steps = messages.get("workout_step_mesgs", [])
    laps = []
    for index, lap in enumerate(messages.get("lap_mesgs", []), 1):
        distance = number(lap.get("total_distance"))
        duration = number(lap.get("total_timer_time"))
        laps.append({
            "lap": index, "distance_m": distance, "duration_s": duration,
            "pace_s_per_km": pace(duration, distance),
            "avg_hr_bpm": number(lap.get("avg_heart_rate")),
            "max_hr_bpm": number(lap.get("max_heart_rate")),
            "cadence_spm": cadence(lap.get("avg_running_cadence", lap.get("avg_cadence"))),
            "avg_power_w": number(lap.get("avg_power")),
            "ascent_m": number(lap.get("total_ascent")),
            "intensity": lap.get("intensity"), "trigger": lap.get("lap_trigger"),
            "workout_step": lap.get("wkt_step_index"),
        })

    records = messages.get("record_mesgs", [])
    session = next(iter(messages.get("session_mesgs", [])), {})
    start = session.get("start_time")
    if not isinstance(start, datetime):
        start = next((r["timestamp"] for r in records if isinstance(r.get("timestamp"), datetime)), None)

    series = {name: [] for name in ("heart_rate", "pace", "altitude", "power", "cadence")}
    route = []
    for record in records:
        stamp = record.get("timestamp")
        if not isinstance(stamp, datetime) or start is None:
            continue
        seconds = round((stamp - start).total_seconds(), 1)
        if seconds < 0:
            continue
        speed = number(record.get("enhanced_speed", record.get("speed")))
        values = {
            "heart_rate": number(record.get("heart_rate")),
            "pace": round(1000 / speed, 1) if speed is not None and speed >= 0.75 else None,
            "altitude": number(record.get("enhanced_altitude", record.get("altitude"))),
            "power": number(record.get("power")),
            "cadence": cadence(record.get("cadence")),
        }
        for name, value in values.items():
            if value is not None:
                series[name].append([seconds, value])
        latitude = number(record.get("position_lat"))
        longitude = number(record.get("position_long"))
        if latitude is not None and longitude is not None:
            factor = 180 / 2**31
            route.append([round(latitude * factor, 6), round(longitude * factor, 6)])

    return {
        "laps": laps, "sample_count": len(records), "has_workout": bool(workout_steps),
        "planned_workout": planned_workout(messages, workout_steps),
        "series": {name: sampled(points) for name, points in series.items() if points},
        "route": sampled(route),
        "session": {
            "workout_feel": number(session.get("workout_feel")),
            "workout_rpe": number(session.get("workout_rpe")),
            "training_load": number(session.get("training_load_peak")),
        },
    }


def decode_fit(path: Path):
    messages, errors = Decoder(Stream.from_byte_array(bytearray(path.read_bytes()))).read()
    if errors or not (messages.get("lap_mesgs") or messages.get("record_mesgs") or messages.get("session_mesgs")):
        raise FitError("FIT 文件未通过解码校验")
    return summarize_messages(messages)
