"use strict";

const $ = (id) => document.getElementById(id);
const dayFormat = (day) => day.slice(5).replace("-", ".");
const km = (meters, digits = 1) => meters == null ? "—" : (meters / 1000).toFixed(digits);
const compactInt = (value) => value == null ? "—" : Math.round(value).toLocaleString("zh-CN");
const pace = (seconds) => {
  if (!seconds) return "—";
  const whole = Math.round(seconds);
  return Math.floor(whole / 60) + ":" + String(whole % 60).padStart(2, "0");
};
const duration = (seconds) => {
  if (seconds == null) return "—";
  const whole = Math.round(seconds);
  const mins = String(Math.floor(whole / 60) % 60).padStart(2, "0");
  return whole >= 3600
    ? Math.floor(whole / 3600) + ":" + mins + ":" + String(whole % 60).padStart(2, "0")
    : mins + ":" + String(whole % 60).padStart(2, "0");
};

const fitLabels = {
  decoded: "FIT 已解析", pending: "待下载", other: "原始文件",
  unavailable: "无原始文件", fit_error: "FIT 解析失败",
};
const metricLabels = {
  heart_rate: ["心率", "bpm"], pace: ["配速", "min/km"], altitude: ["海拔", "m"],
  power: ["功率", "W"], cadence: ["步频", "spm"],
};
const chartTheme = getComputedStyle(document.documentElement);
const chartColors = {
  ink: chartTheme.getPropertyValue("--ink").trim(),
  muted: chartTheme.getPropertyValue("--muted").trim(),
  grid: chartTheme.getPropertyValue("--plot-grid").trim(),
  blue: chartTheme.getPropertyValue("--primary").trim(),
  orange: chartTheme.getPropertyValue("--orange").trim(),
  orangeInk: chartTheme.getPropertyValue("--orange-ink").trim(),
};
const lapLabels = {active: "活动", warmup: "热身", cooldown: "放松", recovery: "恢复", rest: "休息", interval: "间隔"};
const dashboard = window.trainingDashboard;
window.trainingDetails = Object.create(null);
let selectedWeek = null;
let limit = 12;
let detailRequest = 0;
let chartObserver;

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

const planOutcomeLabels = {as_planned: "按计划完成", modified: "调整后执行", skipped: "已跳过"};

function planDose(plan) {
  if (plan.workout_dsl) return workoutPhases(plan.workout_dsl).find((phase) => phase.tag === "MS")?.steps || "按课程步骤执行";
  const dose = [];
  if (plan.distance_m != null) dose.push(plan.distance_m / 1000 + " km");
  if (plan.duration_s != null) dose.push(duration(plan.duration_s));
  if (plan.intensity) dose.push(plan.intensity);
  return dose.join(" · ") || (plan.workout_dsl ? "按课程步骤执行" : "休息");
}

function workoutShare(plan, label = "查看 Workout DSL") {
  const details = el("details", null, "workout-share");
  const field = el("textarea");
  field.value = plan.workout_dsl;
  field.readOnly = true;
  field.rows = Math.min(8, plan.workout_dsl.split("\n").length);
  field.setAttribute("aria-label", "课程文本");
  const button = el("button", "复制课程", "button");
  button.type = "button";
  const status = el("span");
  status.setAttribute("role", "status");
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(field.value);
      status.textContent = "已复制";
    } catch {
      field.focus();
      field.select();
      status.textContent = "已选中文本，请按 Ctrl+C 复制";
    }
  });
  details.append(el("summary", label), field, button, status);
  return details;
}

function renderPlanOutcome(plan, includeLinks) {
  const body = el("div", null, "plan-comparison");
  const actual = plan.actual;
  const metrics = [];
  const deltas = [];
  if (actual?.distance_m != null) metrics.push(km(actual.distance_m, 2) + " km");
  if (actual?.duration_s != null) metrics.push(duration(actual.duration_s));
  if (actual?.distance_delta_m != null) {
    const delta = actual.distance_delta_m;
    deltas.push((delta > 0 ? "+" : delta < 0 ? "−" : "") + km(Math.abs(delta), 2) + " km");
  }
  if (actual?.duration_delta_s != null) {
    const delta = actual.duration_delta_s;
    deltas.push((delta > 0 ? "+" : delta < 0 ? "−" : "") + duration(Math.abs(delta)));
  }
  body.append(el("strong", dayFormat(plan.scheduled_on) + " · " + plan.course_name + " · " + planOutcomeLabels[plan.outcome.result]));
  body.append(el("p", "计划 " + planDose(plan) + (metrics.length ? "　实跑 " + metrics.join(" · ") : "")));
  if (deltas.length) body.append(el("p", "实跑较计划 " + deltas.join(" · "), "muted"));
  body.append(el("p", plan.outcome.note, "muted"));
  if (plan.workout_dsl) body.append(workoutShare(plan));
  if (includeLinks) {
    for (const [index, id] of plan.outcome.activity_ids.entries()) {
      const link = el("button", "查看活动 " + (index + 1), "link-button");
      link.addEventListener("click", () => openRun(id));
      body.append(link, document.createTextNode("　"));
    }
  }
  return body;
}

function renderEffectivePlan() {
  const plan = dashboard.effective_plan;
  const next = plan?.next_session;
  const week = plan?.week || [];
  const workout = $("nextWorkout");
  const marker = $("nextWorkoutDate");
  if (next) {
    marker.hidden = false;
    marker.textContent = next.scheduled_on;
    const facts = el("dl", null, "coach-facts");
    for (const [label, value] of [["训练目的", next.purpose], ["安排依据", next.decision_reason],
      ["何时调整", next.change_if || "调整条件待确认"]]) {
      const item = el("div");
      item.append(el("dt", label), el("dd", value));
      facts.append(item);
    }
    if (next.fallback) {
      const item = el("div");
      item.append(el("dt", "备选方案"), el("dd", next.fallback));
      facts.append(item);
    }
    workout.replaceChildren(el("h2", next.course_name, "coach-title"), el("p", planDose(next), "coach-dose"), facts);
    if (next.workout_dsl) workout.append(workoutShare(next));
    if (next.fallback_workout_dsl) {
      workout.append(workoutShare({workout_dsl: next.fallback_workout_dsl}, "查看备选方案 Workout DSL"));
    }
  } else {
    marker.hidden = true;
    workout.replaceChildren(el("p", "暂无已确认的下一堂课", "coach-title"),
      el("p", "在对话里确认具体安排后，课表会显示在这里。", "coach-empty"));
  }

  const gaps = week.filter((day) => day.date > dashboard.today && day.sessions.length === 0
    && (!next || day.date < next.scheduled_on));
  if (gaps.length) {
    workout.append(el("p", gaps.map((day) => dayFormat(day.date)).join("、") + " 的训练安排待确认。", "coach-gap"));
  }

  $("coachCalendarRange").textContent = week.length ? dayFormat(week[0].date) + "—" + dayFormat(week.at(-1).date) : "";
  $("coachCalendar").replaceChildren(...week.map((day) => {
    const row = el("li", null, "plan-day");
    const dayLabel = el("time", dayFormat(day.date));
    dayLabel.dateTime = day.date;
    const entries = el("div");
    for (const session of day.sessions) {
      const line = el("div", null, "plan-day-session");
      const caption = session.status === "cancelled" ? "已取消" : session.outcome
        ? planOutcomeLabels[session.outcome.result] : planDose(session);
      line.append(el("strong", session.course_name), el("span", caption, "muted"));
      entries.append(line);
      if (session.workout_dsl && session.plan_id !== next?.plan_id) entries.append(workoutShare(session));
      if (session.plan_id === next?.plan_id) row.classList.add("next");
    }
    if (day.unlinked_activity_ids?.length) {
      entries.append(el("span", day.sessions.length ? "有实跑待对照" : "已实跑 · 原计划待核对", "muted"));
    } else if (!day.sessions.length) {
      entries.append(el("span", "待安排", "muted"));
    }
    row.append(dayLabel, entries);
    return row;
  }));
  if (plan?.latest_outcome) {
    $("lastPlanOutcomeBody").replaceChildren(renderPlanOutcome(plan.latest_outcome, true));
    $("lastPlanOutcome").hidden = false;
  }
}

function readActivity(id) {
  if (window.trainingDetails[id]) return Promise.resolve(window.trainingDetails[id]);
  return new Promise((resolve, reject) => {
    const tag = el("script");
    tag.src = "activities/" + id + ".js";
    tag.onload = () => {
      tag.remove();
      const detail = window.trainingDetails[id];
      if (detail) resolve(detail);
      else reject(new Error("该活动的页面数据不完整"));
    };
    tag.onerror = () => {
      tag.remove();
      reject(new Error("读取活动失败，请重新生成训练页面"));
    };
    document.head.append(tag);
  });
}

function raceList(today, races) {
  const future = races.find((race) => race.date >= today);
  if (future) {
    const days = (Date.parse(future.date) - Date.parse(today)) / 86400000;
    $("nextRace").textContent = days === 0 ? "下一场 · 今天" : "下一场 · " + days + " 天后";
  } else {
    $("nextRace").textContent = races.length ? "本周期已结束" : "暂无赛程";
  }
  const rows = races.map((race) => {
    const li = el("li", null, "race");
    if (race === future) li.classList.add("upcoming");
    if (race.kind === "主赛") li.classList.add("primary");
    if (race.date < today) li.classList.add("past");
    const label = el("div");
    label.append(el("div", race.name, "race-name"), el("div", race.plan, "muted"));
    li.append(el("time", dayFormat(race.date), "race-day"), label, el("span", race.kind, "race-tag"));
    li.firstElementChild.dateTime = race.date;
    return li;
  });
  $("races").replaceChildren(...rows);
}

function renderWeeks() {
  const weeks = dashboard.weeks;
  const week = weeks.at(-1);
  $("weekRange").textContent = dayFormat(week.start) + " — " + dayFormat(week.end);
  const show = week.covered || week.runs;
  $("weekDistance").textContent = show ? km(week.distance_m, 1) : "—";
  $("weekRuns").textContent = show ? week.runs + " 次" : "—";
  $("weekDuration").textContent = show ? duration(week.duration_s) : "—";
  $("weekElevation").textContent = show ? compactInt(week.elevation_m) + " m" : "—";

  const max = Math.max(1, ...weeks.map((value) => value.distance_m));
  $("weeks").replaceChildren(...weeks.map((item) => {
    const available = item.covered || item.runs > 0;
    const button = el("button", null, "week-bar");
    if (item.is_current) button.classList.add("current");
    if (!item.covered) button.classList.add("missing");
    button.type = "button";
    button.setAttribute("aria-disabled", String(!available));
    button.setAttribute("aria-pressed", String(selectedWeek === item.start));
    const label = dayFormat(item.start);
    const value = available ? km(item.distance_m) : "—";
    button.setAttribute("aria-label", label + " 当周 " + (available ? value + " 公里" : "未同步"));
    if (!item.covered && available) button.title = "该周仅包含已同步的日期";
    const zone = el("span", null, "bar-zone");
    const bar = el("span", null, "bar-fill");
    bar.style.setProperty("--bar-height", (item.distance_m / max * 100) + "%");
    zone.append(bar);
    button.append(el("span", value, "bar-value"), zone, el("span", label, "bar-label"));
    button.addEventListener("click", () => {
      if (!available) return;
      selectedWeek = selectedWeek === item.start ? null : item.start;
      limit = 12;
      renderWeeks();
      renderRuns();
      $("activities").scrollIntoView({block: "nearest"});
    });
    return button;
  }));
  $("weekReset").hidden = !selectedWeek;
}

function focusCard(title, description, activityId) {
  const card = el("div", null, "focus-item");
  card.append(el("strong", title), el("p", description, "muted"));
  if (activityId) {
    const button = el("button", "打开活动", "link-button");
    button.addEventListener("click", () => openRun(activityId));
    card.append(button);
  }
  return card;
}

function renderFocus() {
  const complete = dashboard.weeks.filter((week) => week.covered
    && Date.parse(week.end) - Date.parse(week.start) === 6 * 86400000);
  const last = complete.at(-1);
  const earlier = complete.at(-2);
  const cards = [];
  if (last) {
    const comparison = earlier && (last.distance_m - earlier.distance_m) / 1000;
    const delta = earlier ? "，较前一完整周 " + (comparison >= 0 ? "+" : "−") + Math.abs(comparison).toFixed(1) + " km" : "";
    cards.push(focusCard("上一个完整同步周", dayFormat(last.start) + "–" + dayFormat(last.end)
      + " · " + km(last.distance_m) + " km · " + last.runs + " 次" + delta));
  }
  const long = dashboard.runs.find((run) => run.distance_m >= 25000);
  if (long) {
    cards.push(focusCard("最近一次长距离 · ≥25 km", dayFormat(long.start_local.slice(0, 10)) + " · "
      + km(long.distance_m, 2) + " km · " + pace(long.avg_pace_s_per_km) + "/km · "
      + compactInt(long.avg_hr_bpm) + " bpm", long.activity_id));
  }
  if (!cards.length) cards.push(focusCard("等待训练数据", "完成同步后可查看周跑量和最近的长距离活动。"));
  $("focus").replaceChildren(...cards);
}

function renderStatus() {
  const state = dashboard.sync;
  const label = $("syncState");
  const failed = state && ["error", "partial"].includes(state.status);
  label.dataset.state = state?.status || "";
  label.dataset.error = String(Boolean(failed));
  if (state?.status === "running") {
    label.textContent = "正在同步佳明";
  } else if (state?.status === "ok") {
    label.textContent = "已同步 " + state.finished.slice(5, 16).replace("T", " ");
  } else if (failed) {
    label.textContent = state.status === "partial" ? "部分文件待补" : "同步失败";
    label.title = state.error || (state.errors?.length || 0) + " 项失败，后续同步会重试";
  } else {
    label.textContent = "尚未同步";
  }
  if (!failed) label.removeAttribute("title");
}

function renderReview(review) {
  const index = new Map(dashboard.runs.map((run) => [run.activity_id, run]));
  $("reviewPeriod").textContent = review.period_start + " 至 " + review.period_end;
  const observations = el("div", null, "review-observations");
  for (const item of review.observations) {
    const article = el("article", null, "review-item");
    article.append(el("h3", item.title), el("p", item.finding));
    const links = el("div", null, "review-links");
    for (const id of item.activity_ids) {
      const run = index.get(id);
      if (!run) continue;
      const label = dayFormat(run.start_local.slice(0, 10)) + " · " + km(run.distance_m, 2) + " km";
      const button = el("button", label, "link-button");
      button.addEventListener("click", () => openRun(id));
      links.append(button);
    }
    if (links.childElementCount) article.append(links);
    observations.append(article);
  }
  const footer = el("div", null, "review-footer");
  for (const [heading, text] of [["数据边界", review.uncertainty], ["接下来关注", review.next_focus]]) {
    const note = el("div", null, "muted");
    note.append(el("strong", heading), el("p", text));
    footer.append(note);
  }
  $("reviewBody").replaceChildren(el("p", review.summary, "review-summary"), observations, footer);
}

const adjustmentLabels = {keep: "保留原计划", conditional: "有条件调整", adjust: "建议调整", pending: "调整待判断"};
const coachingStatus = (record) => el("span", record.status === "confirmed" ? "已确认" : "讨论中", "record-status " + record.status);
const sessionFor = (id) => (dashboard.session_reviews || []).find((session) => session.activity_ids.includes(id));

function coachingField(label, text) {
  const field = el("div", null, "coaching-field");
  field.append(el("h3", label), el("p", text));
  return field;
}

function sessionFields(session) {
  const fields = el("div", null, "coaching-fields");
  if (session.schema_version >= 2) {
    fields.append(coachingField("计划与实跑匹配度", session.plan_match));
    const assessment = el("div", null, "coaching-field");
    assessment.append(el("h3", "本次训练评价"), el("p", session.session_assessment));
    if (session.feel_check) {
      const feel = el("p", null, "coaching-feel-check");
      feel.append(el("strong", "体感确认 · "), document.createTextNode(session.feel_check));
      assessment.append(feel);
    }
    fields.append(assessment);
    fields.append(coachingField("对整体计划的影响", session.plan_impact));
    const adjustment = el("div", null, "coaching-field");
    adjustment.append(el("h3", "未来计划调整"),
      el("p", adjustmentLabels[session.future_adjustment_status] || "调整状态未记录", "coaching-adjustment"),
      el("p", session.future_adjustment_reason));
    fields.append(adjustment);
  } else {
    const legacyLabels = [
      ["原计划目的", "planned_purpose"], ["实跑效果", "actual_effect"],
      ["需要确认的体感", "feel_check"], ["对整体目标的影响", "goal_impact"],
    ];
    fields.append(...legacyLabels.map(([label, key]) => coachingField(label, session[key])));
  }
  return fields;
}

function recordHistory(record, renderRevision) {
  const details = el("details", null, "coaching-history");
  details.append(el("summary", "查看历次修订（" + record.revisions.length + "）"));
  for (const [index, old] of record.revisions.toReversed().entries()) {
    const article = el("article", null, "history-entry");
    const label = "第 " + (record.revisions.length - index) + " 版 · " + old.review_date
      + (old.status === "confirmed" ? " · 已确认" : " · 当时计划");
    article.append(el("h3", label),
      renderRevision(old));
    details.append(article);
  }
  return details;
}

function renderSession(session) {
  const status = el("div", null, "coaching-record-header");
  status.append(coachingStatus(session), el("span", session.athlete_feedback.length ? "已有运动员反馈" : "体感待确认", "muted"));
  for (const [index, id] of session.activity_ids.entries()) {
    const link = el("button", id === session.session_id ? "打开主活动" : "打开关联活动 " + (index + 1), "link-button");
    link.addEventListener("click", () => openRun(id));
    status.append(link);
  }
  const body = $("sessionReviewBody");
  body.replaceChildren(status, sessionFields(session));
  if (session.athlete_feedback.length) {
    const feedback = el("div", null, "coaching-feedback");
    feedback.append(el("strong", "我的体感反馈"), ...session.athlete_feedback.map((note) => el("p", note, "feedback-note")));
    body.append(feedback);
  }
  if (session.revisions.length) body.append(recordHistory(session, sessionFields));
}

function courseDirections(guidance) {
  const options = el("div", null, "course-options");
  const catalog = new Map((dashboard.training_courses || []).map((course) => [course.id, course]));
  for (const [index, direction] of guidance.directions.entries()) {
    const option = el("article", null, index === guidance.preferred_direction ? "course-option preferred" : "course-option");
    option.append(el("h3", direction.name + (index === guidance.preferred_direction ? " · 优先" : "")),
      el("p", direction.when_to_choose, "muted"));
    const list = el("ul");
    for (const id of direction.course_ids) {
      const course = catalog.get(id);
      if (!course) continue;
      const item = el("li");
      item.append(el("strong", course.name), el("span", course.content, "muted"));
      if (course.workout_dsl) item.append(workoutShare(course));
      list.append(item);
    }
    option.append(list);
    options.append(option);
  }
  return options;
}

function renderGuidance(guidance) {
  const summary = el("div");
  summary.append(el("p", adjustmentLabels[guidance.adjustment] + "。 " + guidance.reason, "review-summary"),
    courseDirections(guidance), coachingField(guidance.status === "confirmed" ? "确认事项" : "需要确认的安排", guidance.confirmation));
  return summary;
}

function fillChoices(id, records, value, title, show) {
  const select = $(id);
  select.replaceChildren(...records.map((record) => {
    const option = el("option", title(record));
    option.value = value(record);
    return option;
  }));
  select.addEventListener("change", () => show(records.find((record) => String(value(record)) === select.value)));
  show(records[0]);
}

function renderCoaching() {
  const sessions = dashboard.session_reviews || [];
  const eligible = dashboard.runs.filter((run) => run.start_local.slice(0, 10) >= dashboard.session_review_start);
  const covered = new Set(sessions.flatMap((session) => session.activity_ids));
  const pending = eligible.filter((run) => !covered.has(run.activity_id));
  if (eligible.length) {
    $("sessionReviews").hidden = false;
    const scope = dashboard.session_review_start ? dashboard.session_review_start + " 起 · " : "";
    $("sessionReviewScope").textContent = scope + sessions.length + " 堂训练已评价"
      + (pending.length ? " · " + pending.length + " 条活动待评价" : "");
    $("sessionSelectLabel").hidden = !sessions.length;
    if (sessions.length) {
      const runs = new Map(dashboard.runs.map((run) => [run.activity_id, run]));
      fillChoices("sessionReviewSelect", sessions, (session) => session.session_id, (session) => {
        const main = runs.get(session.session_id);
        const total = session.activity_ids.reduce((sum, key) => sum + (runs.get(key)?.distance_m || 0), 0);
        return session.session_date + " · " + (main?.start_local.slice(11, 16) || "") + " · " + km(total, 2) + " km";
      }, renderSession);
    } else {
      $("sessionReviewBody").replaceChildren(el("p", "已同步活动，等待第一次训练评价。", "muted"));
    }
  }
  const guidance = dashboard.training_guidance || [];
  if (guidance.length) {
    $("trainingGuidance").hidden = false;
    fillChoices("guidanceSelect", guidance, (record) => record.guidance_date, (record) => record.guidance_date, (record) => {
      $("guidanceDateLabel").textContent = "更新于 " + record.review_date;
      const body = $("guidanceBody");
      body.replaceChildren(coachingStatus(record), renderGuidance(record));
      if (record.revisions.length) body.append(recordHistory(record, renderGuidance));
    });
  }
}

function renderRuns() {
  const normalized = $("search").value.trim().toLowerCase();
  const days = Number($("range").value);
  const cutoff = new Date(Date.parse(dashboard.today) - (days - 1) * 86400000);
  const lower = days ? cutoff.toISOString().slice(0, 10) : "";
  const week = dashboard.weeks.find((item) => item.start === selectedWeek);
  const runs = dashboard.runs.filter((run) => {
    const day = run.start_local.slice(0, 10);
    if (week ? day < week.start || day > week.end : day < lower) return false;
    return [run.activity_name, run.start_local].some((value) => (value || "").toLowerCase().includes(normalized));
  });
  const rows = runs.slice(0, limit).map((run) => {
    const row = el("tr");
    const title = el("td");
    const open = el("button", run.activity_name || "跑步", "activity-link");
    open.title = run.activity_name || "跑步";
    open.addEventListener("click", () => openRun(run.activity_id));
    title.append(open, el("span", run.start_local.slice(0, 16).replace("T", " · "), "muted activity-date"));
    const values = [
      run.distance_m == null ? "—" : km(run.distance_m, 2) + " km",
      run.avg_pace_s_per_km ? pace(run.avg_pace_s_per_km) + "/km" : "—",
      duration(run.duration_s), run.avg_hr_bpm == null ? "—" : compactInt(run.avg_hr_bpm) + " bpm",
    ];
    const status = el("td", fitLabels[run.fit_status] || "待同步", "fit-label");
    status.dataset.state = run.fit_status;
    row.append(title, ...values.map((value) => el("td", value)), status);
    return row;
  });
  if (runs.length === 0) {
    const row = el("tr");
    const empty = el("td", "这个范围内没有活动", "muted");
    empty.colSpan = 6;
    row.append(empty);
    rows.push(row);
  }
  $("runRows").replaceChildren(...rows);
  $("activityCount").textContent = "显示 " + Math.min(limit, runs.length) + " / " + runs.length + " 条";
  $("showMore").hidden = limit >= runs.length;
  $("range").disabled = Boolean(week);
}

function render() {
  if (!dashboard) throw new Error("未找到数据快照，请先运行同步或重新生成页面。");
  $("pageError").hidden = true;
  renderStatus();
  renderEffectivePlan();
  renderFullPlan(dashboard.plan_preview, dashboard.today, planDose);
  renderWeeks();
  renderFocus();
  raceList(dashboard.today, dashboard.races);
  $("coverage").textContent = dashboard.coverage_start
    ? "已同步 " + dashboard.coverage_start + " 至 " + dashboard.coverage_end
    : "从佳明补齐活动后即可查看记录";
  renderCoaching();
  if (dashboard.reviews.length) {
    const select = $("reviewDate");
    select.replaceChildren(...dashboard.reviews.map((review) => {
      const option = el("option", review.review_date);
      option.value = review.review_date;
      return option;
    }));
    select.addEventListener("change", () => {
      renderReview(dashboard.reviews.find((review) => review.review_date === select.value));
    });
    renderReview(dashboard.reviews[0]);
    $("reviews").hidden = false;
  }
  renderRuns();
}

function showError(error) {
  $("pageError").textContent = error.message || "无法连接本地训练项目";
  $("pageError").hidden = false;
}

function chartContext(canvas) {
  const ratio = window.devicePixelRatio || 1;
  const width = Math.max(1, canvas.clientWidth);
  const height = Math.max(1, canvas.clientHeight);
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  const context = canvas.getContext("2d");
  context.scale(ratio, ratio);
  context.font = "11px Bahnschrift, sans-serif";
  return {context, width, height};
}

function plotSeries(canvas, data, metric, selected) {
  const {context: ctx, width, height} = chartContext(canvas);
  const left = 50, top = 22, right = width - 16, bottom = height - 33;
  const end = Math.max(1, data.at(-1)[0]);
  const rawLow = Math.min(...data.map((point) => point[1]));
  const rawHigh = Math.max(...data.map((point) => point[1]));
  const padding = (rawHigh - rawLow) * .08 || 1;
  const low = rawLow - padding, high = rawHigh + padding;
  const x = (time) => left + (right - left) * time / end;
  const y = (value) => metric === "pace"
    ? top + (bottom - top) * (value - low) / (high - low)
    : bottom - (bottom - top) * (value - low) / (high - low);
  const label = (value) => metric === "pace" ? pace(Math.max(1, value)) : compactInt(value);
  ctx.fillStyle = chartColors.muted;
  ctx.fillText(metricLabels[metric][1], 6, 13);
  ctx.strokeStyle = chartColors.grid;
  ctx.textAlign = "right";
  for (let mark = 0; mark <= 4; mark++) {
    const value = low + (high - low) * mark / 4;
    const py = y(value);
    ctx.beginPath();
    ctx.moveTo(left, py);
    ctx.lineTo(right, py);
    ctx.stroke();
    ctx.fillText(label(value), left - 6, py + 3);
  }
  ctx.textAlign = "center";
  for (let mark = 0; mark <= 4; mark++) {
    const time = end * mark / 4;
    ctx.fillText(String(Math.round(time / 60)), x(time), bottom + 14);
  }
  ctx.fillText("经过时间 / min", (left + right) / 2, height - 5);
  ctx.beginPath();
  ctx.strokeStyle = metric === "heart_rate" ? chartColors.orangeInk : chartColors.blue;
  ctx.lineWidth = 1.8;
  data.forEach(([time, value], i) => i ? ctx.lineTo(x(time), y(value)) : ctx.moveTo(x(time), y(value)));
  ctx.stroke();
  if (selected) {
    ctx.beginPath();
    ctx.arc(x(selected[0]), y(selected[1]), 4, 0, Math.PI * 2);
    ctx.fillStyle = chartColors.ink;
    ctx.fill();
  }
}

function seriesSection(series) {
  const section = el("section", null, "detail-section");
  const entries = Object.entries(series);
  let [metric, data] = entries[0];
  const canvas = el("canvas", null, "series-chart");
  canvas.setAttribute("role", "img");
  const tabs = el("div", null, "series-tabs");
  const reading = el("p", "将鼠标移到曲线查看采样点", "chart-reading muted");
  function select(key, points) {
    metric = key;
    data = points;
    canvas.setAttribute("aria-label", metricLabels[key][0] + "随经过时间变化");
    tabs.querySelectorAll("button").forEach((button) => {
      button.setAttribute("aria-pressed", String(button.dataset.metric === key));
    });
    plotSeries(canvas, data, metric);
  }
  for (const [key, points] of entries) {
    const button = el("button", metricLabels[key][0]);
    button.dataset.metric = key;
    button.setAttribute("aria-pressed", String(key === metric));
    button.addEventListener("click", () => select(key, points));
    tabs.append(button);
  }
  canvas.addEventListener("pointermove", (event) => {
    const fraction = (event.offsetX - 50) / Math.max(1, canvas.clientWidth - 66);
    const target = fraction * data.at(-1)[0];
    const point = data.reduce((best, next) => Math.abs(next[0] - target) < Math.abs(best[0] - target) ? next : best);
    const label = metric === "pace" ? pace(point[1]) : compactInt(point[1]);
    reading.textContent = duration(point[0]) + " · " + label + " " + metricLabels[metric][1];
    plotSeries(canvas, data, metric, point);
  });
  canvas.addEventListener("pointerleave", () => plotSeries(canvas, data, metric));
  section.append(el("h3", "采样曲线"), tabs, canvas, reading);
  chartObserver ??= new ResizeObserver((entries) => {
    entries.forEach((entry) => entry.target.redraw());
  });
  canvas.redraw = () => plotSeries(canvas, data, metric);
  canvas.setAttribute("aria-label", metricLabels[metric][0] + "随经过时间变化");
  chartObserver.observe(canvas);
  return section;
}

function routeSection(points) {
  const section = el("section", null, "detail-section");
  const canvas = el("canvas", null, "route-chart");
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", "GPS 路线，蓝色为起点，橙色为终点");
  canvas.redraw = () => {
    const {context: ctx, width, height} = chartContext(canvas);
    const latitudes = points.map(([lat]) => lat);
    const scaleLat = Math.cos(latitudes[0] * Math.PI / 180);
    const xs = points.map(([, lng]) => lng * scaleLat);
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...latitudes), y1 = Math.max(...latitudes);
    const scale = Math.min((width - 36) / (x1 - x0 || 1), (height - 36) / (y1 - y0 || 1));
    const x = (value) => width / 2 + (value - (x0 + x1) / 2) * scale;
    const y = (value) => height / 2 - (value - (y0 + y1) / 2) * scale;
    ctx.strokeStyle = chartColors.blue;
    ctx.lineWidth = 2;
    ctx.beginPath();
    for (let index = 0; index < points.length; index++) {
      if (index === 0) ctx.moveTo(x(xs[index]), y(latitudes[index]));
      else ctx.lineTo(x(xs[index]), y(latitudes[index]));
    }
    ctx.stroke();
    for (const [index, color] of [[0, chartColors.blue], [points.length - 1, chartColors.orange]]) {
      ctx.beginPath();
      ctx.fillStyle = color;
      ctx.arc(x(xs[index]), y(latitudes[index]), 4, 0, 2 * Math.PI);
      ctx.fill();
    }
  };
  chartObserver ??= new ResizeObserver((entries) => entries.forEach((entry) => entry.target.redraw()));
  chartObserver.observe(canvas);
  section.append(el("h3", "GPS 路线"), el("p", "蓝色起点 · 橙色终点", "muted"), canvas);
  return section;
}

function lapsSection(laps, hasWorkout) {
  const section = el("section", null, "detail-section");
  const heading = el("div", null, "section-heading");
  heading.append(el("h3", "Garmin 分圈"), el("span", laps.length + " 圈" + (hasWorkout ? " · 含训练步骤" : ""), "muted"));
  const scroll = el("div", null, "table-scroll");
  const table = el("table");
  const header = el("tr");
  for (const title of ["圈", "类型", "公里", "用时", "配速/km", "平均心率", "平均功率"]) {
    const th = el("th", title);
    th.scope = "col";
    header.append(th);
  }
  const head = el("thead");
  head.append(header);
  const body = el("tbody");
  for (const lap of laps) {
    const row = el("tr");
    const label = lap.trigger === "distance" ? "距离圈" : (lapLabels[lap.intensity] || "—");
    for (const value of [lap.lap, label, km(lap.distance_m, 3), duration(lap.duration_s),
      pace(lap.pace_s_per_km), compactInt(lap.avg_hr_bpm), compactInt(lap.avg_power_w)]) {
      row.append(el("td", value));
    }
    body.append(row);
  }
  table.append(head, body);
  scroll.append(table);
  section.append(heading, scroll);
  return section;
}

async function openRun(id) {
  const requestId = ++detailRequest;
  const dialog = $("runDialog");
  $("runDate").textContent = "";
  $("runTitle").textContent = "活动详情";
  $("runDetail").replaceChildren(el("p", "正在读取活动", "muted"));
  if (!dialog.open) dialog.showModal();
  try {
    const detail = await readActivity(id);
    if (requestId !== detailRequest || !dialog.open) return;
    renderDetail(detail);
  } catch (error) {
    if (requestId === detailRequest) $("runDetail").replaceChildren(el("p", error.message, "notice"));
  }
}

function renderDetail({run, status, fit, self_evaluation: evaluation, original_file: originalFile}) {
  $("runTitle").textContent = run.activity_name || "跑步";
  $("runDate").textContent = run.start_local.slice(0, 16).replace("T", " · ");
  const metrics = el("dl", null, "detail-metrics");
  const entries = [
    ["距离", run.distance_m == null ? "—" : km(run.distance_m, 2) + " km"],
    ["用时", duration(run.duration_s)],
    ["配速", run.avg_pace_s_per_km ? pace(run.avg_pace_s_per_km) + "/km" : "—"],
    ["平均心率", run.avg_hr_bpm == null ? "—" : compactInt(run.avg_hr_bpm) + " bpm"],
  ];
  if (run.training_load != null) entries.push(["佳明活动负荷", compactInt(run.training_load)]);
  if (run.aerobic_effect != null) entries.push(["有氧训练效果", run.aerobic_effect.toFixed(1)]);
  if (run.anaerobic_effect != null) entries.push(["无氧训练效果", run.anaerobic_effect.toFixed(1)]);
  if (run.avg_power_w != null) entries.push(["平均功率", compactInt(run.avg_power_w) + " W"]);
  if (evaluation?.rpe_0_to_10 != null) entries.push(["手表自评 · RPE", evaluation.rpe_0_to_10 + " / 10"]);
  if (evaluation?.feel_0_to_100 != null) entries.push(["手表自评 · 体感", evaluation.feel_0_to_100 + " / 100"]);
  for (const [label, value] of entries) {
    const item = el("div");
    item.append(el("dt", label, "muted"), el("dd", value));
    metrics.append(item);
  }
  const body = $("runDetail");
  const summary = el("div", null, "section-heading");
  summary.append(el("span", (fitLabels[status] || "未解析") + (fit ? " · " + compactInt(fit.sample_count) + " 条原始采样" : ""), "muted"));
  if (originalFile) {
    const link = el("a", "下载原始文件", "link-button");
    link.href = "../" + originalFile;
    link.download = "";
    summary.append(link);
  }
  body.replaceChildren(metrics, summary);
  const linkedPlan = dashboard.effective_plan?.sessions.find((entry) => entry.outcome?.activity_ids.includes(run.activity_id));
  if (linkedPlan) {
    const comparison = el("section", null, "detail-section");
    comparison.append(el("h3", "对应计划与实跑"), renderPlanOutcome(linkedPlan, false));
    body.append(comparison);
  }
  const session = sessionFor(run.activity_id);
  if (session) {
    const assessment = el("section", null, "detail-section");
    const heading = el("div", null, "section-heading");
    heading.append(el("h3", "单次训练评价"), coachingStatus(session));
    assessment.append(heading, sessionFields(session));
    body.append(assessment);
  }
  if (!fit) return;
  if (Object.keys(fit.series).length) body.append(seriesSection(fit.series));
  if (fit.laps.length) body.append(lapsSection(fit.laps, fit.has_workout));
  if (fit.route.length > 1) body.append(routeSection(fit.route));
}

$("runDialog").addEventListener("close", () => {
  detailRequest++;
  chartObserver?.disconnect();
});
$("search").addEventListener("input", () => { limit = 12; if (dashboard) renderRuns(); });
$("range").addEventListener("change", () => { limit = 12; if (dashboard) renderRuns(); });
$("showMore").addEventListener("click", () => { limit += 12; renderRuns(); });
$("weekReset").addEventListener("click", () => { selectedWeek = null; limit = 12; renderWeeks(); renderRuns(); });
$("refreshButton").addEventListener("click", () => window.location.reload());
try {
  render();
} catch (error) {
  showError(error);
}
