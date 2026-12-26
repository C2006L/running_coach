# 接手跑步训练项目

本项目的数据、仪表盘和复盘历史在本机目录中。可以用任何能够读取工作区或接收 JSON 文件的 AI 工具接手。

开始训练建议、课表规划或复盘前，先读 [训练理念与选课规则](COACHING_METHOD.md)。它是默认教练框架。先根据已确认的赛程、比赛角色和当前能力判断阶段，再按工作段容量选择课程，并检查下一场比赛或质量课前的恢复空间。

## 当前跑者与能力评估

首次建档时按分享包的 `START_HERE.md` 或 [首次配置流程](templates/onboarding.md) 逐步提问，再按 [教练工作流程](COACH.md) 进行能力评估和排课。对话模式用可复制的档案与课表交接。以下命令用于本地项目。

默认使用 `training-data/`。如果指定数据目录，以下所有个人文件都以该目录为准，命令统一使用 `python -m training --data-dir <目录> <子命令>`。个人赛程、偏好、配速、体感和专用课程都写入当前数据目录。项目根目录仅保存通用规则和课程。

新跑者可先运行 `python -m training init`，按档案模板收集信息。没有 Garmin 数据时以跑者提供的记录为依据，可直接讨论和发布课表。无同步覆盖的日期视为未知。

`analysis.json` 中的 `ability_evidence` 提供两组证据。`complete_weeks` 和 `median_weekly_km` 取分析期与仪表盘最近八个自然周交集中的完整、有覆盖且距离齐全的周。无完整周时中位数为 `null`。`structured_workouts` 按活动汇总带训练步骤编号的 FIT 工作段，合并同一步骤的连续圈，遇到恢复段即分开，略过距离或时间缺失的段。结合 `original_workouts`、实际分圈和体感核对强度，按需要用 `analysis --activity` 查询。记录结论的依据和待确认项，基准变更经跑者确认后写入个人档案。

## 教练的首要任务

先回答用户下一堂该怎么练。读取 `analysis.json` 的 `effective_plan.next_session`、`week` 和 `latest_outcome`，再结合赛程、原课表、实跑、既有决定和用户反馈。先说明是否建议调整，给出一个首选及其依据。把建议落到日期、课程、训练目的、时长或距离、强度与适用条件。需要时给备选，并明确什么反馈会改变首选。

缺少体感时说明首选所用的假设，优先问能改变安排的一两个问题。空白日期表示等待安排。已确认的休息是课程库的 `rest`。赛程是目标与日期，具体待执行的课从生效课表读取。

## 先在对话讨论，再归档

1. 分析完成后，先在当前对话按训练日期说明**初步评价、关键依据和需要注意的地方**。把原计划和实际执行对照起来，分清有证据的结论与待确认的判断。优先问最可能改变结论或下一堂课安排的体感问题。
2. 收到用户回复后，接着讨论。告诉用户哪些判断因此调整、目前的结论和理由。如果还有分歧或信息缺口，继续在对话澄清。将单次评价与后续安排分别说明，说明建议调整的部分、备选课程及适用条件。
3. 以用户认可对应结论或明确要求归档作为结束信号。结束后才用项目命令保存确认的评价、用户实际反馈及仍适用的注意事项。后续安排单独确认，并将已选的具体课程写入生效课表。已有计划通过原 ID 接续讨论，确认后保存修订并保留版本历史。

对话进行中用聊天承接分析和反馈。每晚任务遇到尚待用户回复的评价时，接着处理新反馈或新增证据，避免重复提出已经问过的问题。Garmin 同步和原始数据入库按原有调度独立进行。

## 每次复盘的输入

1. 使用 Garmin 时，在项目目录运行 `python -m training status`，检查最近同步时间和失败项。需要同步时，用已安装依赖的解释器执行 `python -m training sync`。
2. 阅读 `training-data/跑步训练档案.md` 和 `training-data/training-plan.json`。以用户确认的赛程、近期实跑和手工补记的体感为上下文。历史聊天里的估计、未验证指标和备选计划保留各自的来源。
3. 读取 `training-data/analysis.json`，默认覆盖到今天的 28 天。需要指定日期或查看指定活动的分圈时，用 `python -m training analysis --start YYYY-MM-DD --end YYYY-MM-DD --activity 活动ID`。发布复盘要用同日期范围、未带 `--activity` 的基础快照。
4. 查看 `analysis.json` 的 `effective_plan`、`unreviewed_activity_ids`、`session_reviews`、`garmin_self_evaluations`、`original_workouts` 和 `training_guidance`。这些字段承接有效课表、每堂课、用户反馈和已有安排。查看 `training-data/reviews/` 的区间复盘，在新增重要训练、数据补齐、赛后情况更新或用户提出新问题时再更新。

## 单次训练评价口径

- 从 `training-data/settings.json` 的 `review_start`（含当天）开始，留空时覆盖全部活动。同步后从 `unreviewed_activity_ids` 补齐每堂训练。只在有依据时合并同一天拆录的热身、主课和放松。相互独立的课按各自活动评价。早于起始日的记录只保留原始数据。
- 每条评价在对话与仪表盘中明确分为四项：**计划与实跑匹配度**，对照已确认课表或用户确认的原定计划与实际执行；缺少原计划依据时明确写待确认。**本次训练评价**，结合 FIT 工作段、工作量、强度、执行质量及用户体感判断是否达到本课目的。**对整体计划的影响**，解释对近期比赛、关键课、恢复与长期目标的影响，并说明证据边界。**未来计划调整**，记录 `keep`（保留）、`conditional`（有条件调整）、`adjust`（建议调整）或 `pending`（待判断）及理由。具体的后续训练课程、备选方向和 DSL 仍单独记入 `training-guidance` 与生效课表，不塞入训练评价结论。
- 体感确认仍是每次复盘对话的必要步骤，但作为“本次训练评价”下的待确认补充，不替代上述四项。优先询问一两个会改变本堂判断或后续安排的问题；收到回复后更新结论，并通过 `record-feedback` 只记录用户实际提供的反馈。手表 RPE 和体感评分是运动员自评。
- 新的初步评价直接在对话里说明。将已有 `draft` 视作尚待讨论。用户确认后，用同一个 `session_id` 归档 `confirmed` 评价，再用 `record-feedback` 补记用户的实际反馈。
- 完成讨论后，把能够对应的实跑与原计划关联。拆录的热身、主课和放松可一起关联。只凭同一天有跑步活动时先讨论是否对应；若训练曾改期，先保存用户确认的改期和理由，再关联实际执行。

## 后续训练安排口径

- 后续建议单独发布。先判断原计划应保留、条件调整、建议调整或待判断，并写清依据和待用户确认的问题。带上原计划和眼下的时间窗口，不根据样本不足的单次心率或一次快跑重定目标。
- 给出首选方向。存在值得比较的选择时，补充备选及适用条件。按 [训练理念与选课规则](COACHING_METHOD.md) 判断目标与剂量，再从 `analysis.json` 的 `training_courses` 引用通用或个人课型。个人新增课型写入 `training-data/training-courses.json`。候选课可替代或分日执行，按说明决定。
- 回复、实跑或恢复情况变化后，在对话中说明拟修订的安排。确认归档时沿用同一 `guidance_date` 并标 `confirmed`，另用 `publish-plan` 保存已选择的具体课。课程候选、赛程日期和生效课表分别记录。目标赛程发生已确认变化时更新 `training-data/training-plan.json` 并运行 `python -m training build`。复盘保留效果判断，具体下一堂课如何做放在后续安排。
- 对话中给出可执行的跑步建议时，用 [TrainForMarathon Workout DSL v2](https://github.com/TatsuyaPan/TrainForMarathon/blob/4967c156c441c1c8d18f14055dc54638c61df74b/spec/dsl/v2/workout-dsl-v2.md) 写出首选及跑步备选，并用自然语言解释依据。用 `WORKOUT/2` 声明版本，填 `GOAL` 与 `MS`，根据已知内容填 `TITLE`、`NOTE`、`WU`、`CD`。L 用较长的 E 跑表达，ST 是该规范扩展的短加速。括号内恢复随循环执行，若最后一组不恢复，将最后一个工作段放在循环之外。DSL 步骤使用固定剂量。弹性范围可写在 `NOTE`，具体跑步备选使用独立的 DSL。步骤缺乏依据时保留待定，休息日使用日历休息状态。

## 项目发布接口

用 `python -m training publish-plan-draft <JSON 文件>` 更新完整计划。文件是单个对象，字段为 `schema_version: 2`、`title`、`updated_on` 和 `days`。每日填写 `date`（YYYY-MM-DD）和 `kind`。跑步课用 `kind: "workout"` 加 `workout_dsl`。休息和待定用 `kind: "rest"` 或 `"pending"` 加 `title`。每日可加 `note`，也可用 `fallback` 对象存一条同样格式的备选方案，备选省略日期。网页、PNG 和 `analysis.json` 的 `plan_preview` 都读取这份计划。确认或取消后，以生效课表为准。

用 `python -m training export-plan-image` 将本地 `analysis.json` 中的课表按周导出为 PNG。可用 `--week-start YYYY-MM-DD` 只导出该周，用 `--input` 指定分析快照或上述 DSL 课表 JSON，用 `--output-dir` 指定输出目录。默认保存到 `training-data/plan-images/`。导出直接解析 Workout DSL v2，不读取仪表盘页面状态；缺少中文字体时可用 `--font` 指定字体文件。

排完逐日课表后核算各周总量和质量课，再选择 DSL 的固定剂量。参考近期普通 E 跑的长度、用户通常周量及相似赛事后的恢复。赛前一天按个人档案及选课规则安排。短 E 留给其他恢复等具体目的。可用 `week_notes` 数组记录周目标和累计量，每项填 `start`（周一）与 `summary`。标明比赛是否计入、时间型步骤的里程是估算，以及什么时候下调。已确认课程改变后，复核相应周说明。

讨论完成后，使用已安装依赖的 Python 解释器执行以下命令。它们维护格式、来源、版本和静态展示。

- `python -m training publish-sessions <JSON 数组文件>`。每项必填 `schema_version`（2）、`session_id`（主活动 ID）、`activity_ids`（含主活动）、`review_date`（归档日期）、`plan_match`（计划与实跑匹配度）、`session_assessment`（本次训练评价）、`feel_check`（一两个需要确认的体感问题或已确认说明）、`plan_impact`（对整体计划的影响）、`future_adjustment_status`（`keep`、`conditional`、`adjust`、`pending`）和 `future_adjustment_reason`。归档时明确设 `status: confirmed`，保留运动员反馈及旧版本。旧版 schema 1 评价由仪表盘按原字段继续显示。
- `python -m training record-feedback <session_id> <UTF-8 文本文件>`。只录入用户实际提供的体感或纠正。手表自评已从 FIT 单独读取。
- `python -m training publish-guidance <JSON 对象文件>`。必填 `schema_version`（1）、`guidance_date`（此安排列入时的日期，修订时沿用）、`review_date`（本次修改日期）、`status`、`adjustment`（`keep`、`conditional`、`adjust`、`pending`）、`reason`、`preferred_direction`（从 0 开始）、`confirmation`、`directions`。每个方向填 `name`、`when_to_choose` 和非空 `course_ids`。
- `python -m training publish-plan <JSON 数组文件>`。每项填写 `schema_version`（1）、`plan_id`（固定的字母、数字、连字符 ID）、`scheduled_on`、`confirmed_on`、`status`（`confirmed` 或取消旧课用 `cancelled`）、`course_id`、`decision_reason`。确认跑步课须填写 `workout_dsl`，标题、目的、工作段和可算出的总量从 DSL 得出。休息用 `course_id: "rest"` 和 `purpose`。确认过的调整条件填 `change_if`，已约定的执行提示填 `fallback`。调整同一堂时沿用 `plan_id`，步骤有变更时提交新的 DSL。旧课表与历史复盘继续可读。
- 已确认计划中的跑步备选填写 `fallback_workout_dsl`。将选择备选的条件写进 `change_if`。计划、备选方案和课程库可在页面复制标准 DSL。命令 `python -m training share-workout <计划 ID>` 输出单堂已确认课程的标准 DSL。
- `python -m training record-plan-outcome <plan_id> <JSON 对象文件>`。填写 `result`（`as_planned`、`modified` 或 `skipped`）、`activity_ids`（同日活动 ID 数组，按计划休息或跳过填空数组）和 `note`（执行说明）。项目计算计划和实跑的距离与计时时长对照，保留执行前的课表。

每次发布都会重建静态仪表盘和 `analysis.json`。生效课表、训练评价和后续讨论分别保存在 `training-data/effective-plans.json`、`training-data/session-reviews.json` 和 `training-data/training-guidance.json`。

## 固定分析口径

- 按活动当地日期比较，周从周一开始。未同步日期保持未知，比较相同长度或完整覆盖的窗口。本周未完结时注明累计至哪天。
- 报告保留训练的实际组织方式，同一早上的热身、主课、放松可能记录成多个 Garmin 活动。使用 FIT 的圈类型和训练步骤识别工作段和恢复段。配速以对应距离与用时计算，跨圈汇总用总时间除以总距离。心率汇总注明取设备平均值或按时长加权。
- 使用带单位的数值和活动日期。将配速量级、跑量或心率变化与可能的解释分开，不凭心率判断身体恢复或旧伤状态。无补给、体感、睡眠或身体不适记录时，明确待用户补充。
- 最近赛程按用户确认记录。对下阶段的建议以现有证据为条件，保留用户当前目标和不确定性。

## 区间复盘发布

区间复盘也先在对话说明，完成讨论后保存 UTF-8 JSON 到 `training-data/` 下的临时文件，再执行 `python -m training publish-review <临时文件>`。命令校验来源快照、日期和证据活动，把文件归档为 `training-data/reviews/YYYY-MM-DD.json`，并重新生成页面。同一天再次发布会更新当天复盘。

字段如下。把示例内容换成实际观察，`source_snapshot` 使用输入 JSON 的 `snapshot_id`。

```json
{
  "schema_version": 1,
  "review_date": "2030-04-28",
  "period_start": "2030-04-01",
  "period_end": "2030-04-28",
  "source_snapshot": "由 analysis.json 提供",
  "summary": "一段结论",
  "observations": [
    {
      "title": "观察标题",
      "finding": "事实、比较口径和解释",
      "activity_ids": []
    }
  ],
  "uncertainty": "未同步日期、未记录体感或其他数据边界",
  "next_focus": "下一次复盘需要关注的实跑或手工反馈"
}
```

每份复盘保留 1–6 条观察。引用具体活动时使用活动 ID。只有按周等汇总观察可以留空。网页不依赖你使用哪一个模型，模型的措辞和判断仍可能不同。

## 迭代

阅读 [README](README.md)，先运行 `python -m unittest discover -s tests -v`。当前同步、FIT 解码、页面发布和原始导出分别有独立入口。修改字段时优先兼容已保存数据，必要时增加明确的 schema 版本或 SQLite 迁移。修改 FIT 解析规则后更新 `FIT_VERSION`，下次同步会用已有原始文件重建解析结果。提交代码前确认本地训练数据、复盘、原始 GPS 和凭据都留在私有目录。
