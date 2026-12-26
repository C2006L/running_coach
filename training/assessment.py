"""Summarize observed training volume and structured work for the coach."""

from datetime import date
from itertools import groupby
from statistics import median


def work_blocks(laps):
    # A single workout step can span several automatic laps. Recovery breaks a block.
    blocks = []
    def step_key(lap):
        return lap.get("intensity"), lap.get("workout_step")

    for (kind, step), group in groupby(laps, key=step_key):
        if kind not in ("active", "interval") or step is None:
            continue
        rows = list(group)
        if any((row.get("distance_m") or 0) <= 0 or (row.get("duration_s") or 0) <= 0 for row in rows):
            continue
        distance = sum(row["distance_m"] for row in rows)
        duration = sum(row["duration_s"] for row in rows)
        blocks.append({
            "step": step, "first_lap": rows[0]["lap"], "last_lap": rows[-1]["lap"],
            "distance_m": round(distance, 2), "duration_s": round(duration, 2),
            "pace_s_per_km": round(duration * 1000 / distance, 2),
        })
    return blocks


def ability_evidence(facts, workouts):
    period = facts["period"]
    missing = {row["start_local"][:10] for row in facts["runs"] if row.get("distance_m") is None}
    complete = []
    for week in facts["weeks"]:
        first, last = week["start"], week["end"]
        if not week["covered"] or first < period["start"] or last > period["end"]:
            continue
        if (date.fromisoformat(last) - date.fromisoformat(first)).days != 6:
            continue
        if not any(first <= day <= last for day in missing):
            complete.append(week["distance_m"])

    return {
        "complete_weeks": len(complete),
        "median_weekly_km": round(median(complete) / 1000, 2) if complete else None,
        "structured_workouts": workouts,
    }
