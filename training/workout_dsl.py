"""Parse and serialize TrainForMarathon Workout DSL v2."""

import json
import re
from decimal import Decimal
from fractions import Fraction

from garmin_export import ExportError


PHASES = {"WU": "warmup", "MS": "main", "CD": "cooldown"}
NUMBER = r"[0-9]+(?:\.[0-9]+)?"
INTEGER = r"[0-9]+"
NOTE = r'note\s*\(\s*("(?:[^"\\]|\\.)*")\s*\)'


class Sequence:
    def __init__(self, text, line):
        self.text = text
        self.line = line
        self.pos = 0

    def take(self, pattern):
        match = re.compile(r"\s*" + pattern).match(self.text, self.pos)
        if match:
            self.pos = match.end()
        return match

    def fail(self, message):
        raise ExportError(f"Workout DSL 第 {self.line} 行，第 {self.pos + 1} 列：{message}")

    def parse(self, depth=0):
        segments = [self.segment(depth)]
        while self.take(r"\+"):
            segments.append(self.segment(depth))
        return segments

    def segment(self, depth):
        if repeat := self.take(rf"({INTEGER})\s*x\s*\("):
            count = int(repeat[1])
            if count < 1 or depth >= 10:
                self.fail("循环次数须为正整数，嵌套最多 10 层")
            segment = {"kind": "repeat", "repetitions": count, "segments": self.parse(depth + 1)}
            if not self.take(r"\)"):
                self.fail("循环缺少右括号")
        else:
            load = self.take(rf"({NUMBER})\s*(min|km|m|s)\s*@")
            if not load:
                self.fail("需要负荷和训练目标，例如 8min@T")
            time = load[2] in ("min", "s")
            quantity = Fraction(load[1]) * {"min": 60, "km": 1000, "m": 1, "s": 1}[load[2]]
            if quantity <= 0 or quantity.denominator != 1:
                self.fail("负荷须能无损转换为正整数秒或米")
            amount = int(quantity)
            value = {"type": "time", "seconds": amount} if time else {"type": "distance", "meters": amount}
            if self.take(r"jog\b"):
                segment = {"kind": "recovery", "load": value}
            elif self.take(r"rest\b"):
                if not time:
                    self.fail("被动休息只接受时间负荷")
                segment = {"kind": "rest", "durationSeconds": amount}
            else:
                segment = {"kind": "run", "load": value, "target": self.target(time)}
        self.attributes(segment)
        return segment

    def target(self, time):
        if match := self.take(r"(ST|[EMTIHR])\b"):
            if match[1] == "H" and not time:
                self.fail("H 只接受时间负荷，距离型训练写 @I")
            return {"type": "daniels", "zone": "I" if match[1] == "H" else match[1]}
        if match := self.take(r"P([0-9]{1,3}):([0-9]{2})-([0-9]{1,3}):([0-9]{2})/km"):
            minutes1, seconds1, minutes2, seconds2 = map(int, match.groups())
            fast, slow = minutes1 * 60 + seconds1, minutes2 * 60 + seconds2
            if seconds1 >= 60 or seconds2 >= 60 or not 90 <= fast < slow <= 900:
                self.fail("配速须在 1:30–15:00/km 内，快端须小于慢端")
            return {"type": "pace-range", "fastSecondsPerKm": fast, "slowSecondsPerKm": slow}
        if match := self.take(rf"HR({INTEGER})-({INTEGER})(%max|%hrr|bpm)"):
            low, high = int(match[1]), int(match[2])
            if not 40 <= low < high <= (230 if match[3] == "bpm" else 100):
                self.fail("心率区间无效，须使用 40–230 bpm 或 40–100%")
            if match[3] == "bpm":
                return {"type": "heart-rate-absolute", "minBpm": low, "maxBpm": high}
            return {"type": "heart-rate", "basis": "max" if match[3] == "%max" else "reserve",
                    "minPercent": low, "maxPercent": high}
        if match := self.take(rf"RPE({INTEGER})"):
            return {"type": "rpe", "value": self.rpe(match[1])}
        self.fail("需要强度档位、配速、心率或 RPE 目标")

    def rpe(self, value):
        value = int(value)
        if not 1 <= value <= 10:
            self.fail("RPE 须为 1–10 的整数")
        return value

    def attributes(self, segment):
        order = 0
        while self.take("@"):
            if segment["kind"] == "run" and (match := self.take(rf"RPE({INTEGER})")):
                index, key, value = 1, "rpe", self.rpe(match[1])
            elif segment["kind"] == "run" and (match := self.take(rf"inc({NUMBER})")):
                incline = Decimal(match[1])
                if not 0 <= incline <= 20:
                    self.fail("坡度须为 0–20")
                index, key, value = 2, "inclinePercent", float(incline)
            elif match := self.take(NOTE):
                try:
                    note = json.loads(match[1]).strip()
                    note.encode("utf-8")
                except (ValueError, UnicodeError):
                    self.fail("步骤备注须为有效的 JSON 字符串")
                index, key, value = 3, "note", note
            else:
                self.fail("此步骤不支持该属性")
            if index < order:
                self.fail("步骤属性须按 @RPE、@inc、@note 的顺序书写")
            if value == "":
                segment.pop(key, None)
            else:
                segment[key] = value
            order = index


def parse_workout(text):
    if not isinstance(text, str):
        raise ExportError("workout_dsl 须为 Workout DSL 文本")
    workout = {"dslVersion": 2, "phases": []}
    tags = ("WORKOUT", "TITLE", "GOAL", "NOTE", *PHASES)
    previous = -1
    for line_no, raw in enumerate(re.split(r"\r\n?|\n", text.removeprefix("\ufeff")), 1):
        line = raw.strip()
        if not line:
            continue
        version = re.fullmatch(rf"WORKOUT\s*/\s*({INTEGER})", line)
        if version:
            tag, value = "WORKOUT", version[1]
            if int(value) != 2:
                raise ExportError(f"不支持 Workout DSL 版本 {value}，请使用 WORKOUT/2")
        else:
            tag, _, value = line.partition(":")
            tag, value = tag.strip(), value.strip()
            if tag not in tags[1:] or ":" not in line:
                raise ExportError(f"Workout DSL 第 {line_no} 行：无法识别该行")
        index = tags.index(tag)
        if index <= previous:
            raise ExportError(f"Workout DSL 第 {line_no} 行：{tag} 重复或顺序有误")
        previous = index
        if tag in PHASES:
            parser = Sequence(value, line_no)
            segments = parser.parse()
            if parser.text[parser.pos:].strip():
                parser.fail("步骤后有无法识别的内容")
            workout["phases"].append({"role": PHASES[tag], "segments": segments})
        elif tag != "WORKOUT" and value:
            workout[tag.lower()] = value
    if not workout.get("goal") or not any(phase["role"] == "main" for phase in workout["phases"]):
        raise ExportError("Workout DSL 须包含非空 GOAL 和主训练 MS")
    return workout


def time_text(seconds):
    return f"{seconds // 60}min" if seconds % 60 == 0 else f"{seconds}s"


def load_text(load):
    if load["type"] == "time":
        return time_text(load["seconds"])
    meters = load["meters"]
    if meters < 1000:
        return f"{meters}m"
    whole, remainder = divmod(meters, 1000)
    return f"{whole}.{remainder:03d}".rstrip("0").rstrip(".") + "km"


def target_text(target):
    match target["type"]:
        case "daniels":
            return target["zone"]
        case "pace-range":
            fast, slow = (divmod(target[key], 60) for key in ("fastSecondsPerKm", "slowSecondsPerKm"))
            return f"P{fast[0]}:{fast[1]:02d}-{slow[0]}:{slow[1]:02d}/km"
        case "heart-rate":
            basis = "max" if target["basis"] == "max" else "hrr"
            return f'HR{target["minPercent"]}-{target["maxPercent"]}%{basis}'
        case "heart-rate-absolute":
            return f'HR{target["minBpm"]}-{target["maxBpm"]}bpm'
        case "rpe":
            return f'RPE{target["value"]}'
    raise ExportError("未知的 Workout DSL 训练目标")


def segment_text(segment):
    match segment["kind"]:
        case "repeat":
            inner = "+".join(map(segment_text, segment["segments"]))
            text = f'{segment["repetitions"]}x({inner})'
        case "rest":
            text = time_text(segment["durationSeconds"]) + "@rest"
        case "recovery":
            text = load_text(segment["load"]) + "@jog"
        case "run":
            text = load_text(segment["load"]) + "@" + target_text(segment["target"])
            if "rpe" in segment:
                text += f'@RPE{segment["rpe"]}'
            if "inclinePercent" in segment:
                incline = Decimal(str(segment["inclinePercent"]))
                text += "@inc" + format(incline.normalize(), "f")
        case _:
            raise ExportError("未知的 Workout DSL 步骤")
    if "note" in segment:
        text += "@note(" + json.dumps(segment["note"], ensure_ascii=False) + ")"
    return text


def serialize_workout(workout):
    if workout["dslVersion"] != 2:
        raise ExportError("课表须使用 Workout DSL v2")
    lines = ["WORKOUT/2"]
    lines.extend(f"{key.upper()}:{workout[key]}" for key in ("title", "goal", "note") if key in workout)
    tags = {role: tag for tag, role in PHASES.items()}
    for phase in workout["phases"]:
        lines.append(tags[phase["role"]] + ":" + "+".join(map(segment_text, phase["segments"])))
    return "\n".join(lines)


def complete_dose(workout):
    """Return exact totals only for dimensions where every moving step uses that unit."""
    def totals(segments):
        seconds = meters = 0
        loads = set()
        for segment in segments:
            if segment["kind"] == "repeat":
                time, distance, types = totals(segment["segments"])
                seconds += time * segment["repetitions"]
                meters += distance * segment["repetitions"]
                loads.update(types)
            elif segment["kind"] == "rest":
                seconds += segment["durationSeconds"]
            else:
                load = segment["load"]
                loads.add(load["type"])
                seconds += load.get("seconds", 0)
                meters += load.get("meters", 0)
        return seconds, meters, loads

    seconds, meters, loads = totals(segment for phase in workout["phases"] for segment in phase["segments"])
    return (seconds or None) if "distance" not in loads else None, (meters or None) if "time" not in loads else None
