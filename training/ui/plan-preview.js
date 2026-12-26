"use strict";

const planLabels = {race: "比赛", confirmed: "已确认", draft: "计划", fallback: "备选方案", cancelled: "已取消"};
const planImageStyles = {
  race: ["#fff0e9", "#bc5842"], confirmed: ["#e7f8f5", "#168982"],
  draft: ["#3979e8", "#ffffff"], fallback: ["#f1f4f8", "#71809a"], cancelled: ["#eff2f8", "#4d5d79"],
};
const planDateFormat = new Intl.DateTimeFormat("zh-CN", {
  month: "numeric", day: "numeric", weekday: "short", timeZone: "UTC",
});

function workoutPhases(workoutDsl) {
  const labels = {WU: "热身", MS: "主训练", CD: "冷身"};
  return (workoutDsl || "").split("\n").flatMap((line) => {
    const tag = line.slice(0, 2);
    return labels[tag] && line[2] === ":" ? [{tag, label: labels[tag], steps: line.slice(3)}] : [];
  });
}

function workoutSummary(workoutDsl) {
  return workoutPhases(workoutDsl).map(({label, steps}) => label + "  " + steps).join("\n");
}

function draftEntry(option, status) {
  const workout = option.workout;
  return {
    status, title: option.title, workout_dsl: option.workout_dsl,
    dose: workoutSummary(option.workout_dsl) || option.dose ||
      (option.kind === "rest" ? "休息" : "执行待确认"),
    note: [workout?.goal, workout?.note, option.note].filter(Boolean).join("\n"),
  };
}

function planView(week, dose) {
  return {
    range: week.start + " 至 " + week.end,
    summary: week.summary,
    days: week.days.map((day) => {
      const entries = day.races.map((race) => ({
        status: "race", title: race.name, dose: [race.distance_km + " km", race.plan].filter(Boolean).join(" · "),
      }));
      for (const session of day.sessions) {
        const cancelled = session.status === "cancelled";
        entries.push({
          status: session.status,
          title: session.course_name,
          workout_dsl: cancelled ? null : session.workout_dsl,
          dose: cancelled ? "" : workoutSummary(session.workout_dsl) || dose(session),
          note: cancelled ? session.decision_reason : [
            session.workout?.goal || session.purpose, session.workout?.note,
            session.change_if && "调整条件 " + session.change_if,
            session.fallback && "备选 " + session.fallback,
          ].filter(Boolean).join("\n"),
        });
        if (!cancelled && session.fallback_workout_dsl) {
          entries.push(draftEntry({
            title: session.fallback_workout.title || "备选方案",
            workout: session.fallback_workout, workout_dsl: session.fallback_workout_dsl,
          }, "fallback"));
        }
      }
      if (day.draft) {
        entries.push(draftEntry(day.draft, "draft"));
        if (day.draft.fallback) entries.push(draftEntry(day.draft.fallback, "fallback"));
      }
      return {date: day.date, label: planDateFormat.format(new Date(day.date)), entries};
    }),
  };
}

function renderPlanWeek(week) {
  const section = el("section", null, "full-plan-week");
  section.append(el("h3", week.range, "full-plan-week-title"));
  if (week.summary) section.append(el("p", week.summary, "full-plan-week-summary"));
  const days = el("ol", null, "full-plan-days");
  for (const day of week.days) {
    const row = el("li", null, "full-plan-day");
    const date = el("time", day.label);
    date.dateTime = day.date;
    const content = el("div", null, "full-plan-entries");
    if (!day.entries.length) content.append(el("span", "待安排", "muted"));
    for (const entry of day.entries) {
      const item = el("div", null, "full-plan-entry " + entry.status);
      const heading = el("div", null, "full-plan-entry-heading");
      heading.append(el("span", planLabels[entry.status], "full-plan-tag"), el("strong", entry.title));
      item.append(heading);
      if (entry.dose) item.append(el("p", entry.dose, "full-plan-dose"));
      if (entry.note) item.append(el("p", entry.note, "full-plan-note"));
      if (entry.workout_dsl) item.append(workoutShare(entry));
      content.append(item);
    }
    row.append(date, content);
    days.append(row);
  }
  section.append(days);
  return section;
}

let currentPlanImage;

function renderFullPlan(plan, today, dose) {
  if (!plan?.weeks.length) {
    $("planRows").replaceChildren(el("p", "暂无训练计划。保存计划或确认课程后会显示在这里。", "muted"));
    return;
  }
  $("planControls").hidden = false;
  const select = $("planWeek");
  const views = plan.weeks.map((week) => planView(week, dose));
  const title = plan.title;
  const fullRange = plan.weeks[0].start + " 至 " + plan.weeks.at(-1).end;
  $("planSubtitle").textContent = [title, plan.updated_on && "计划更新于 " + plan.updated_on].filter(Boolean).join(" · ");
  select.replaceChildren(...views.map((week, i) => new Option(week.range, String(i))), new Option("全部周次", "all"));
  const next = plan.weeks.findIndex((week) => week.end >= today);
  select.value = String(next === -1 ? views.length - 1 : next);
  const selected = () => select.value === "all" ? views : [views[Number(select.value)]];
  const renderSelection = () => {
    $("planImageStatus").textContent = "";
    $("planRows").replaceChildren(...selected().map(renderPlanWeek));
  };
  select.addEventListener("change", renderSelection);
  renderSelection();

  const button = $("planImageButton");
  const dialog = $("planImageDialog");
  dialog.addEventListener("close", () => {
    if (currentPlanImage) URL.revokeObjectURL(currentPlanImage);
    currentPlanImage = null;
    $("planImage").removeAttribute("src");
    $("planImageDownload").removeAttribute("href");
  });
  button.addEventListener("click", async () => {
    button.disabled = true;
    $("planImageStatus").textContent = "";
    const weeks = selected();
    const range = select.value === "all" ? fullRange : weeks[0].range;
    try {
      await document.fonts?.ready;
      const blob = await makePlanPng(title, range, plan.updated_on, weeks);
      currentPlanImage = URL.createObjectURL(blob);
      $("planImage").src = currentPlanImage;
      $("planImageRange").textContent = range;
      $("planImageDownload").href = currentPlanImage;
      $("planImageDownload").download = "训练课表-" + range.replace(" 至 ", "_") + ".png";
      dialog.showModal();
    } catch (error) {
      $("planImageStatus").textContent = error.message || "生成课表图片失败，请重试。";
    } finally {
      button.disabled = false;
    }
  });
}

function wrapPlanText(ctx, text, width) {
  const lines = [];
  for (const paragraph of text.split("\n")) {
    let line = "";
    for (const token of paragraph.match(/[\x21-\x7e]+|[^\x21-\x7e]/gu) || []) {
      if (line && ctx.measureText(line + token).width > width) {
        lines.push(line.trimEnd());
        line = "";
      }
      if (ctx.measureText(token).width > width) {
        for (const point of token) {
          if (line && ctx.measureText(line + point).width > width) {
            lines.push(line);
            line = "";
          }
          line += point;
        }
      } else if (line || token.trim()) {
        line += token;
      }
    }
    lines.push(line.trimEnd());
  }
  return lines;
}

function makePlanPng(title, range, updated, weeks) {
  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("当前浏览器无法绘制课表图片。");
  const width = 860;
  const fonts = '"Microsoft YaHei UI", "PingFang SC", "Noto Sans CJK SC", sans-serif';
  const commands = [];
  const rect = (x, y, w, h, color) => commands.push(() => {
    ctx.fillStyle = color;
    ctx.fillRect(x, y, w, h);
  });
  const text = (value, x, y, size, color, bold = false, available = width - x - 30) => {
    const font = (bold ? "700 " : "") + size + "px " + fonts;
    ctx.font = font;
    const lines = wrapPlanText(ctx, value, available);
    const lineHeight = size + 9;
    commands.push(() => {
      ctx.font = font;
      ctx.fillStyle = color;
      lines.forEach((line, i) => ctx.fillText(line, x, y + i * lineHeight));
    });
    return lines.length * lineHeight;
  };

  let headerHeight;
  commands.push(() => {
    ctx.fillStyle = "#1736bf";
    ctx.fillRect(0, 0, width, headerHeight);
  });
  rect(width - 164, 0, 164, 5, "#ff9968");
  const titleHeight = text(title, 32, 20, 26, "#ffffff", true);
  const subtitleHeight = text(range + (updated ? "   ·   计划更新于 " + updated : ""),
    32, 26 + titleHeight, 16, "#e5edff");
  headerHeight = 38 + titleHeight + subtitleHeight;
  let y = headerHeight + 14;
  for (const week of weeks) {
    rect(22, y, width - 44, 36, "#e4ecff");
    text(week.range, 36, y + 7, 17, "#1736bf", true);
    y += 36;
    if (week.summary) y += text(week.summary, 36, y + 5, 15, "#4d5d79") + 9;
    for (const day of week.days) {
      const start = y;
      let end;
      commands.push(() => {
        ctx.fillStyle = "#ffffff";
        ctx.fillRect(22, start, width - 44, end - start);
      });
      text(day.label, 36, y + 12, 16, "#1736bf", true, 130);
      if (!day.entries.length) {
        text("待安排", 186, y + 12, 16, "#4d5d79");
        y += 44;
      } else {
        for (const entry of day.entries) {
          const [background, ink] = planImageStyles[entry.status];
          const entryTop = y;
          let entryBottom = entryTop;
          if (entry.status === "draft" || entry.status === "fallback") {
            commands.push(() => {
              const left = entry.status === "fallback" ? 190 : 180;
              const right = width - 34;
              ctx.fillStyle = entry.status === "fallback" ? "#f7f9fc" : "#edf4ff";
              ctx.fillRect(left, entryTop + 3, right - left, Math.max(34, entryBottom - entryTop - 2));
              if (entry.status === "fallback") {
                ctx.strokeStyle = "#cbd4e0";
                ctx.setLineDash([3, 3]);
                ctx.strokeRect(left, entryTop + 3, right - left, Math.max(34, entryBottom - entryTop - 2));
                ctx.setLineDash([]);
              } else {
                ctx.fillStyle = "#3979e8";
                ctx.fillRect(left, entryTop + 3, 3, Math.max(34, entryBottom - entryTop - 2));
              }
            });
          }
          y += 9;
          rect(184, y, 75, 25, background);
          text(planLabels[entry.status], 192, y + 1, 14, ink, true, 64);
          y += text(entry.title, 270, y, 18, "#141e39", true);
          if (entry.dose) y += text(entry.dose, 270, y, 16, ink, true);
          if (entry.note) y += text(entry.note, 270, y, 15, "#4d5d79");
          y += 4;
          entryBottom = y + 4;
        }
      }
      end = y;
      rect(22, y, width - 44, 1, "#dce5f5");
      y += 1;
    }
    y += 13;
  }
  const height = y + 12;
  if (height > 8192) throw new Error("这份课表较长，请选择单周生成图片。");
  const scale = Math.min(2, 8192 / height);
  canvas.width = Math.ceil(width * scale);
  canvas.height = Math.ceil(height * scale);
  ctx.scale(scale, scale);
  ctx.textBaseline = "top";
  ctx.fillStyle = "#f4f7ff";
  ctx.fillRect(0, 0, width, height);
  for (const draw of commands) draw();
  return new Promise((resolve, reject) => canvas.toBlob(
    (blob) => blob ? resolve(blob) : reject(new Error("无法编码课表 PNG，请重试。")), "image/png",
  ));
}
