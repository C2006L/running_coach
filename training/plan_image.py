"""Render plan JSON or an analysis snapshot as deterministic weekly PNG files."""

import json
import os
import tempfile
from datetime import date, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from garmin_export import ExportError

from .workout_dsl import parse_workout, serialize_workout


WIDTH = 1160
PAD = 28
COLORS = {
    "page": "#f6f9fe", "paper": "#ffffff", "ink": "#27364f", "muted": "#71809a",
    "line": "#e6edf6", "blue": "#3979e8", "blue_dark": "#28549a",
    "blue_soft": "#e7f1ff", "header": "#edf6ff", "header_ink": "#2b5da8",
    "lime": "#ffe16b", "coral": "#ff806a", "race_bg": "#fff0e9", "race_ink": "#bc5842",
    "confirmed_bg": "#e7f8f5", "confirmed_ink": "#168982",
    "draft_bg": "#3979e8", "draft_ink": "#ffffff",
    "fallback_bg": "#f1f4f8", "fallback_ink": "#71809a",
    "cancelled_bg": "#f1f4f8", "cancelled_ink": "#71809a",
    "phase_wu": "#eaf5ff", "phase_wu_ink": "#5598d5",
    "phase_ms": "#fff0e9", "phase_ms_ink": "#e3775c",
    "phase_cd": "#fff7d9", "phase_cd_ink": "#d0a12b",
}
STATUS = {
    "race": ("比赛", "race_bg", "race_ink"),
    "confirmed": ("已确认", "confirmed_bg", "confirmed_ink"),
    "draft": ("计划", "draft_bg", "draft_ink"),
    "fallback": ("备选方案", "fallback_bg", "fallback_ink"),
    "cancelled": ("已取消", "cancelled_bg", "cancelled_ink"),
}
WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
PHASE_LABELS = {"WU": "热身", "MS": "主训练", "CD": "冷身"}
PHASE_COLORS = {
    "WU": ("phase_wu", "phase_wu_ink"),
    "MS": ("phase_ms", "phase_ms_ink"),
    "CD": ("phase_cd", "phase_cd_ink"),
}
ZONE_NAMES = {"E": "轻松", "M": "马配", "T": "阈值", "I": "摄氧", "R": "速度", "ST": "加速"}


def _font_paths(explicit=None):
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_file():
            raise ExportError(f"指定的字体文件不存在：{path}")
        return path, path
    regular = (
        "C:/Windows/Fonts/msyh.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    )
    bold = (
        "C:/Windows/Fonts/msyhbd.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    )
    regular_path = next((Path(path) for path in regular if Path(path).is_file()), None)
    bold_path = next((Path(path) for path in bold if Path(path).is_file()), regular_path)
    if not regular_path:
        raise ExportError("未找到支持中文的字体；请用 --font 指定字体文件")
    return regular_path, bold_path


def _fonts(font_path=None):
    regular_path, bold_path = _font_paths(font_path)
    try:
        return {
            "title": ImageFont.truetype(str(bold_path), 32),
            "week": ImageFont.truetype(str(bold_path), 20),
            "date": ImageFont.truetype(str(bold_path), 33),
            "entry": ImageFont.truetype(str(bold_path), 19),
            "body_bold": ImageFont.truetype(str(bold_path), 16),
            "body": ImageFont.truetype(str(regular_path), 16),
            "small": ImageFont.truetype(str(regular_path), 14),
        }
    except OSError as exc:
        raise ExportError(f"无法加载字体文件：{regular_path}") from exc


def _measure(draw, text, font):
    return draw.textbbox((0, 0), text, font=font)[2]


def _wrap(draw, text, font, max_width):
    result = []
    for paragraph in str(text).splitlines() or [""]:
        line = ""
        for char in paragraph:
            candidate = line + char
            if line and _measure(draw, candidate, font) > max_width:
                result.append(line.rstrip())
                line = char.lstrip() if char.isspace() else char
            else:
                line = candidate
        result.append(line)
    return result


def _read_input(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise ExportError(f"无法读取课表文件：{path}") from exc
    except json.JSONDecodeError as exc:
        raise ExportError(f"课表 JSON 格式无效：第 {exc.lineno} 行") from exc
    if isinstance(data, list) and len(data) == 1 and isinstance(data[0], dict):
        data = data[0]
    if isinstance(data, dict) and isinstance(data.get("plan_preview"), dict):
        return data["plan_preview"]
    if not isinstance(data, dict):
        raise ExportError("输入须为 DSL 课表 JSON 或 analysis.json 快照")
    return data


def _load_label(load):
    if load["type"] == "distance":
        meters = load["meters"]
        if meters >= 1000:
            value = f"{meters / 1000:.3f}".rstrip("0").rstrip(".")
            return f"{value} km"
        return f"{meters} m"
    seconds = load["seconds"]
    if seconds % 60 == 0:
        return f"{seconds // 60} min"
    return f"{seconds} s"


def _pace_label(target):
    fast = target["fastSecondsPerKm"]
    slow = target["slowSecondsPerKm"]
    def pace(value):
        return f"{value // 60}:{value % 60:02d}"
    return f"{pace(fast)}–{pace(slow)}/km"


def _segment_label(segment):
    kind = segment["kind"]
    if kind == "repeat":
        parts = " + ".join(_segment_label(item) for item in segment["segments"])
        return f"{segment['repetitions']} 组 · {parts}"
    load = _load_label(segment["load"])
    if kind == "recovery":
        return f"{load} 慢跑恢复"
    if kind == "rest":
        return f"{load} 休息"
    target = segment["target"]
    if target["type"] == "pace-range":
        intensity = _pace_label(target)
    elif target["type"] == "daniels":
        zone = target["zone"]
        intensity = f"{zone} {ZONE_NAMES.get(zone, '')}".strip()
    elif target["type"] == "rpe":
        intensity = f"RPE {target['value']}"
    elif target["type"] == "heart-rate":
        unit = "%HRR" if target["basis"] == "reserve" else "%最大心率"
        intensity = f"{target['minPercent']}–{target['maxPercent']}{unit}"
    elif target["type"] == "heart-rate-absolute":
        intensity = f"{target['minBpm']}–{target['maxBpm']} bpm"
    else:
        intensity = ""
    return " · ".join(part for part in (load, intensity) if part)


def _workout_text(entry):
    dsl = entry.get("workout_dsl")
    if not dsl and isinstance(entry.get("workout"), dict):
        dsl = serialize_workout(entry["workout"])
    if not dsl:
        return entry.get("title", "训练课"), [], {}
    workout = parse_workout(dsl)
    phases = []
    for phase in workout["phases"]:
        code = next((key for key, role in (("WU", "warmup"), ("MS", "main"), ("CD", "cooldown"))
                     if role == phase["role"]), "MS")
        phases.append({"code": code, "label": PHASE_LABELS[code],
                       "text": "  +  ".join(_segment_label(step) for step in phase["segments"])})
    return workout.get("title", entry.get("title", workout["goal"])), phases, workout


def _entry(status, title, details=(), phases=()):
    return {"status": status, "title": str(title), "details": [str(x) for x in details if x],
            "phases": list(phases)}


def _option_entries(option, status):
    kind = option.get("kind")
    if kind == "workout":
        title, phases, workout = _workout_text(option)
        goal = workout.get("goal")
        note = workout.get("note")
        external_note = option.get("note")
        return [_entry(status, title, [goal, note, external_note], phases)]
    if kind == "rest":
        return [_entry(status, option.get("title", "休息"), [option.get("note")])]
    if kind == "pending":
        return [_entry(status, option.get("title", "待安排"), [option.get("note")])]
    return []


def _normalise(plan):
    if isinstance(plan.get("weeks"), list):
        weeks = []
        for source_week in plan["weeks"]:
            days = []
            for source_day in source_week.get("days", []):
                entries = []
                sessions = source_day.get("sessions", [])
                matched_sessions = set()
                for race in source_day.get("races", []):
                    distance = race.get("distance_km")
                    distance_text = f"{distance:g} km" if isinstance(distance, (int, float)) else ""
                    details = [" · ".join(x for x in (distance_text, race.get("plan")) if x)]
                    phases = []
                    for index, session in enumerate(sessions):
                        if session.get("status") == "confirmed" and session.get("course_name") == race.get("name"):
                            _, phases, workout = _workout_text(session)
                            details.extend([workout.get("goal") or session.get("purpose"),
                                            workout.get("note"), session.get("change_if")])
                            matched_sessions.add(index)
                            break
                    entries.append(_entry("race", race.get("name", "比赛"), details, phases))
                for index, session in enumerate(sessions):
                    if index in matched_sessions:
                        continue
                    status = session.get("status", "confirmed")
                    if status not in STATUS:
                        status = "confirmed"
                    details = []
                    if status == "cancelled":
                        details.append(session.get("decision_reason"))
                    else:
                        title, phases, workout = _workout_text(session)
                        details = [workout.get("goal") or session.get("purpose"),
                                   workout.get("note"), session.get("change_if"), session.get("fallback")]
                        entries.append(_entry(status, session.get("course_name", title), details, phases))
                        if session.get("fallback_workout_dsl"):
                            fallback = dict(session.get("fallback_workout", {}))
                            fallback["workout_dsl"] = session["fallback_workout_dsl"]
                            entries.extend(_option_entries(fallback, "fallback"))
                        continue
                    entries.append(_entry(status, session.get("course_name", "已取消安排"), details))
                if source_day.get("draft"):
                    draft = source_day["draft"]
                    entries.extend(_option_entries(draft, "draft"))
                    if draft.get("fallback"):
                        entries.extend(_option_entries(draft["fallback"], "fallback"))
                days.append({"date": source_day["date"], "entries": entries})
            weeks.append({"start": source_week["start"], "end": source_week["end"],
                          "summary": source_week.get("summary"), "days": days})
        return plan.get("title", "训练计划"), plan.get("updated_on"), weeks

    raw_days = plan.get("days")
    if not isinstance(raw_days, list) or not raw_days:
        raise ExportError("未找到可导出的日期安排；输入须包含 plan_preview.weeks 或 days")
    title = plan.get("title", "训练计划")
    updated = plan.get("updated_on")
    grouped = {}
    week_notes = plan.get("week_notes", {})
    for raw_day in raw_days:
        try:
            day = date.fromisoformat(raw_day["date"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ExportError("每条课表安排都须包含有效的 YYYY-MM-DD 日期") from exc
        monday = day - timedelta(days=day.weekday())
        key = monday.isoformat()
        entries = _option_entries(raw_day, "draft")
        if raw_day.get("fallback"):
            entries.extend(_option_entries(raw_day["fallback"], "fallback"))
        grouped.setdefault(key, {})[day.isoformat()] = entries
    weeks = []
    for monday_text, dates in sorted(grouped.items()):
        monday = date.fromisoformat(monday_text)
        first = min(date.fromisoformat(item) for item in dates)
        last = max(date.fromisoformat(item) for item in dates)
        days = []
        for offset in range((last - first).days + 1):
            current = first + timedelta(days=offset)
            days.append({"date": current.isoformat(), "entries": dates.get(current.isoformat(), [])})
        weeks.append({"start": first.isoformat(), "end": last.isoformat(),
                      "summary": week_notes.get(monday_text) if isinstance(week_notes, dict) else None,
                      "week_start": monday_text, "days": days})
    return title, updated, weeks


def _format_date(value):
    day = date.fromisoformat(value)
    return f"{day.month}月{day.day}日 {WEEKDAYS[day.weekday()]}"


def _entry_layout(draw, entry, fonts, text_width):
    status, bg, ink = STATUS.get(entry["status"], STATUS["draft"])
    inner_width = text_width - 22 if entry["status"] == "fallback" else text_width
    title_lines = _wrap(draw, entry["title"], fonts["entry"], inner_width - 100)
    phase_rows = []
    for phase in entry.get("phases", []):
        lines = _wrap(draw, phase["text"], fonts["body_bold"], inner_width - 100)
        phase_rows.append((phase, lines))
    detail_lines = []
    for detail in entry["details"]:
        detail_lines.extend(_wrap(draw, detail, fonts["body"], inner_width - 8))
    height = (max(30, len(title_lines) * 27) +
              sum(max(34, len(lines) * 23 + 12) + 6 for _, lines in phase_rows) +
              len(detail_lines) * 22 + 18)
    return status, COLORS[bg], COLORS[ink], title_lines, phase_rows, detail_lines, height


def render_week(title, updated, week, font_path=None):
    fonts = _fonts(font_path)
    scratch = Image.new("RGB", (WIDTH, 100), COLORS["page"])
    draw = ImageDraw.Draw(scratch)
    content_left = PAD + 158
    content_width = WIDTH - PAD - content_left - 18
    layouts = []
    y = 0
    if week.get("summary"):
        summary_lines = _wrap(draw, week["summary"], fonts["body"], WIDTH - PAD * 2 - 32)
        y += len(summary_lines) * 26 + 30
    for day in week["days"]:
        entries = [_entry_layout(draw, entry, fonts, content_width) for entry in day["entries"]]
        row_height = max(104, 20 + sum(item[6] for item in entries))
        layouts.append((day, entries, y, row_height))
        y += row_height
    title_lines = _wrap(draw, title, fonts["title"], WIDTH - PAD * 2 - 210)
    title_height = len(title_lines) * 42
    header_h = max(154, 28 + title_height + 48)
    week_h = 58
    height = header_h + week_h + (42 if week.get("summary") else 0) + y + PAD + 12
    image = Image.new("RGB", (WIDTH, height), COLORS["page"])
    draw = ImageDraw.Draw(image)

    draw.rectangle((0, 0, WIDTH, header_h), fill=COLORS["header"])
    draw.rectangle((WIDTH - 150, 0, WIDTH, 7), fill=COLORS["coral"])
    # A light running-track motif anchors the header without competing with the plan.
    for inset, color, line_width in ((0, "#b9d9ff", 3), (22, "#9bc9f8", 2), (43, "#ffad91", 2)):
        draw.arc((WIDTH - 176 + inset, 22 + inset, WIDTH + 76 - inset, 250 - inset),
                 196, 344, fill=color, width=line_width)
    draw.ellipse((WIDTH - 72, 40, WIDTH - 58, 54), fill=COLORS["lime"])
    for index, line in enumerate(title_lines):
        draw.text((PAD, 24 + index * 42), line, font=fonts["title"], fill=COLORS["header_ink"])
    range_text = f"{week['start']}  —  {week['end']}"
    if updated:
        range_text += f"    ·    计划更新于 {updated}"
    subtitle_y = 23 + title_height + 4
    draw.text((PAD, subtitle_y), range_text, font=fonts["body"], fill=COLORS["muted"])
    badge_y = header_h - 34
    draw.rounded_rectangle((PAD, badge_y, PAD + 156, badge_y + 26), radius=13, fill=COLORS["blue_soft"])
    draw.text((PAD + 12, badge_y + 4), "按 Workout DSL 生成", font=fonts["small"], fill=COLORS["blue"])

    section_top = header_h + 15
    draw.rounded_rectangle((PAD, section_top, WIDTH - PAD, section_top + week_h - 5), radius=14,
                           fill=COLORS["blue_soft"])
    draw.rounded_rectangle((PAD + 14, section_top + 13, PAD + 20, section_top + 40), radius=3,
                           fill=COLORS["coral"])
    draw.text((PAD + 32, section_top + 13), "本周安排", font=fonts["week"], fill=COLORS["blue_dark"])
    draw.text((PAD + 146, section_top + 16), f"{week['start']} – {week['end']}",
              font=fonts["small"], fill=COLORS["muted"])
    row_top = section_top + week_h
    if week.get("summary"):
        summary_lines = _wrap(draw, week["summary"], fonts["body"], WIDTH - PAD * 2 - 34)
        box_height = len(summary_lines) * 23 + 20
        draw.rounded_rectangle((PAD, row_top, WIDTH - PAD, row_top + box_height), radius=12,
                               fill="#fff8df")
        draw.ellipse((PAD + 14, row_top + 14, PAD + 22, row_top + 22), fill=COLORS["coral"])
        for index, line in enumerate(summary_lines):
            draw.text((PAD + 32, row_top + 8 + index * 23), line, font=fonts["body"], fill=COLORS["muted"])
        row_top += box_height + 9

    for day, entries, offset, row_height in layouts:
        top = row_top + offset
        draw.rounded_rectangle((PAD, top, WIDTH - PAD, top + row_height - 7), radius=14,
                               fill=COLORS["paper"], outline=COLORS["line"], width=1)
        day_date = date.fromisoformat(day["date"])
        day_accent = COLORS["coral"] if any(item.get("status") == "race" for item in day["entries"]) else COLORS["blue"]
        draw.rounded_rectangle((PAD + 11, top + 12, PAD + 17, top + row_height - 20), radius=3,
                               fill=day_accent)
        draw.text((PAD + 29, top + 12), f"{day_date.day:02d}", font=fonts["date"], fill=COLORS["blue_dark"])
        draw.text((PAD + 31, top + 49), f"{day_date.month}月", font=fonts["small"], fill=COLORS["muted"])
        draw.text((PAD + 31, top + 69), WEEKDAYS[day_date.weekday()], font=fonts["body_bold"],
                  fill=COLORS["blue_dark"])
        if not entries:
            draw.text((content_left, top + 26), "待安排", font=fonts["body"], fill=COLORS["muted"])
        entry_y = top + 13
        for entry in entries:
            status, bg, ink, title_lines, phase_rows, detail_lines, _ = entry
            entry_height = entry[-1]
            entry_content_width = content_width
            if status == "备选方案":
                # Nest alternate choices in their own quiet container under the primary plan.
                x1 = content_left + 10
                x2 = content_left + content_width - 4
                draw.rounded_rectangle((x1, entry_y - 2, x2, entry_y + entry_height - 3),
                                       radius=10, fill="#f7f9fc", outline="#dce3ec", width=1)
                dash_y = entry_y + 7
                while dash_y < entry_y + entry_height - 8:
                    draw.rounded_rectangle((x1 + 9, dash_y, x1 + 12, min(dash_y + 6, entry_y + entry_height - 8)),
                                           radius=1, fill="#a9b5c5")
                    dash_y += 11
                content_left += 30
                entry_content_width -= 34
            pill_w = max(65, _measure(draw, status, fonts["small"]) + 20)
            draw.rounded_rectangle((content_left, entry_y + 1, content_left + pill_w, entry_y + 25),
                                   radius=12, fill=bg)
            draw.text((content_left + 10, entry_y + 4), status, font=fonts["small"], fill=ink)
            title_x = content_left + pill_w + 12
            for line in title_lines:
                draw.text((title_x, entry_y + 1), line, font=fonts["entry"], fill=COLORS["ink"])
                entry_y += 27
            entry_y += 5
            for phase, lines in phase_rows:
                bg_key, ink_key = PHASE_COLORS[phase["code"]]
                phase_height = max(33, len(lines) * 22 + 11)
                draw.rounded_rectangle((content_left, entry_y, content_left + entry_content_width, entry_y + phase_height),
                                       radius=9, fill=COLORS[bg_key])
                label_w = 67 if phase["code"] != "MS" else 79
                draw.rounded_rectangle((content_left + 7, entry_y + 6, content_left + label_w,
                                        entry_y + phase_height - 6), radius=7, fill=COLORS[ink_key])
                draw.text((content_left + 14, entry_y + 8), phase["label"], font=fonts["small"],
                          fill="#ffffff")
                for index, line in enumerate(lines):
                    draw.text((content_left + label_w + 12, entry_y + 6 + index * 22), line,
                              font=fonts["body_bold"], fill=COLORS["ink"])
                entry_y += phase_height + 5
            for line in detail_lines:
                draw.text((content_left + 2, entry_y), line, font=fonts["small"], fill=COLORS["muted"])
                entry_y += 22
            entry_y += 13
            if status == "备选方案":
                content_left -= 30
    return image


def export_plan_images(input_path, output_dir, week_start=None, font_path=None):
    plan = _read_input(input_path)
    title, updated, weeks = _normalise(plan)
    if not weeks:
        raise ExportError("课表中没有可导出的周次")
    if week_start:
        try:
            requested = date.fromisoformat(week_start)
        except ValueError as exc:
            raise ExportError("--week-start 须使用 YYYY-MM-DD") from exc
        monday = (requested - timedelta(days=requested.weekday())).isoformat()
        selected = []
        for week in weeks:
            start_day = date.fromisoformat(week["start"])
            actual_monday = (start_day - timedelta(days=start_day.weekday())).isoformat()
            if week.get("week_start", actual_monday) == monday:
                selected.append(week)
        if not selected:
            raise ExportError(f"课表中没有以 {monday} 开始的周")
    else:
        selected = weeks
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    outputs = []
    for week in selected:
        filename = f"训练课表-{week['start']}_{week['end']}.png"
        destination = output_dir / filename
        image = render_week(title, updated, week, font_path)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(prefix=destination.stem + ".", suffix=".tmp.png",
                                             dir=output_dir, delete=False) as file:
                temporary = Path(file.name)
            image.save(temporary, format="PNG", optimize=False, compress_level=9)
            os.replace(temporary, destination)
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)
        outputs.append(destination)
    return outputs
