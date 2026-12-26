# AI 跑步教练

将整个 `running-coach.zip` 上传给 AI 助手，发送下面这句话。

> 请阅读 START_HERE.md，做我的跑步教练。从第一个问题开始，一步步帮我配置个人档案、评估当前能力，再和我讨论第一周的课表。

如果助手无法读取压缩包，解压后单独上传 `START_HERE.md` 即可。助手会根据你的回答或训练记录整理档案、评估能力和编排课表。对话模式下请保存助手整理的档案，换对话时连同本包一起提供。

**给 AI 助手**　首次使用请按包内 `START_HERE.md` 引导跑者。使用源码目录时，先读 [首次配置流程](templates/onboarding.md)，再读 [教练工作流程](COACH.md)、[训练方法](COACHING_METHOD.md)、[空白档案](templates/athlete.md) 和 `training-courses.json`。

## 本地仪表盘与 Garmin 同步（可选）

希望在电脑上保存记录、查看仪表盘、导出图片或同步 Garmin 时，把整个包解压至独立目录。在该目录使用 Python 3.12 或更新版本执行以下命令。

**Windows**

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m training init
.\.venv\Scripts\python.exe -m training open
```

**macOS / Linux**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m training init
.venv/bin/python -m training open
```

`init` 只补齐缺少的档案文件并生成仪表盘。可以先用自己的记录和 [教练工作流程](COACH.md) 开始训练讨论。使用 Garmin 时，按下文配置自己的密钥，再运行 `python -m training sync`（默认国区，国际账户加 `--region global`）。本文的 `python` 指已安装依赖的解释器。

### 个人数据目录

`training-data/` 存放以下输入，以及生成的数据库、原始活动、复盘、课表、分析快照、网页和图片。更新输入后运行 `python -m training build`。

| 文件 | 内容 |
| --- | --- |
| `跑步训练档案.md` | 个人配速基准、训练日志、可用时间、偏好和恢复反馈。由 AI 或跑者阅读。 |
| `training-plan.json` | 已确认的比赛数组。无赛事可保留 `[]`。 |
| `training-courses.json` | 个人专用课数组，格式同根目录的通用课程库，ID 须唯一。 |
| `settings.json` | `sync_start` 和 `review_start` 分别控制回填及单次评价的起始日期。使用 `YYYY-MM-DD` 或 `null`。 |

赛程格式示例：

```json
[
  {"date":"2030-04-28", "name":"春季半马", "distance_km":21.0975, "kind":"主赛", "plan":"按近期专项课和恢复情况确定目标"}
]
```

若要在同一份代码下使用独立档案，建议在项目外创建数据目录，每条命令都指定同一位置，如 `python -m training --data-dir ../runner-b init` 和 `python -m training --data-dir ../runner-b build`。同步时另行指定对应账户的 `--api-key-file`。独立 CSV 导出默认写入 `garmin-export/`，只有默认数据目录会从中复用原始文件。

### 查看训练与复盘

直接打开 `training-data/dashboard/index.html`，首页会列出下一堂已确认训练、目的、安排依据、调整条件和未来 7 天的课表。计划下方可查看实跑对照、周跑量、赛程、分圈、采样曲线和历史复盘。网页刷新会读取最新本地快照。

按个人 `review_start` 起点评价每堂训练，默认覆盖全部活动，热身、主课和放松可关联在一起。复盘明确记录计划与实跑匹配度、本次训练评价、对整体计划的影响、未来计划调整情况。AI 先在对话里解释初步结论并询问相关体感，再根据你的反馈修订和归档。具体后续课程、备选和 DSL 单独讨论、确认和保存；旧版评价继续可读。[AI 接手说明](AI_HANDOFF.md)

AI 先给下一堂课的首选建议，再说明什么情况会改用备选。具体课程确认后，`python -m training publish-plan <JSON 文件>` 更新生效课表和首页。实跑在复盘确认后通过 `python -m training record-plan-outcome <计划 ID> <JSON 文件>` 关联原课表。换 AI 时先读取 `training-data/analysis.json` 中的 `effective_plan`，可以接上已经确认的下一堂课。

### 本地只读教练（可选）

在已有 `training-data/` 的电脑上，可以让本地 Ollama 模型通过只读工具查询训练数据、查看天气预报和检索知识。先安装额外依赖（固定版本 `langgraph`）：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-agent.txt
```

双击 `start-readonly-coach.cmd` 进入交互查询，输入 `/exit` 退出；默认模型 `gemma3:4b`，需要本机 Ollama 运行。完整说明、工具表、限制和验证记录见 [只读教练 V2.0](READONLY_AGENT.md)。也可以不调用模型直接只读查询：

```powershell
.\.venv\Scripts\python.exe -B scripts/readonly_coach.py --tool status
```

只读教练不保存聊天、不修改训练数据；天气来自 Open-Meteo 公开预报接口，知识检索（RunWise RAG）尚未接入，默认返回不可用。

### 训练方法

[训练理念与选课规则](COACHING_METHOD.md) 是 AI 制定课表、给出建议和复盘的默认依据。以 TrainForMarathon 的丹尼尔斯框架为基础，从主赛倒推各阶段，按当前能力和可恢复的训练量选课。换 AI 时，将这份规则和 [AI 接手说明](AI_HANDOFF.md) 一起提供。

### 查看与分享训练计划

从仪表盘的「查看完整计划」进入训练计划区，可切换周次或选择「全部周次」。同一日期会显示比赛要求和该日的训练状态。尚未确认的计划用于讨论，确认后的课程可执行；同日备选会单独标识。将当前计划 JSON 交给 `python -m training publish-plan-draft <JSON 文件>` 即可更新，字段见 [AI 接手说明](AI_HANDOFF.md)。

「生成课表图片」直接用当前所选周次生成 PNG，支持离线预览和下载。同一份计划同时用于网页和图片。长周期超过可导出高度时，按周导出。

也可以在命令行独立导出 PNG，不依赖仪表盘是否打开。默认读取 `training-data/analysis.json`，每周输出一张图片：

```powershell
.\.venv\Scripts\python.exe -m training export-plan-image
```

导出单周时传入该周任意日期；使用 `--input` 可读取完整分析快照，或 `publish-plan-draft` 使用的 DSL 课表 JSON。默认保存到 `training-data/plan-images/`。需要不同机器保持相同字体时，可用 `--font <字体文件>` 指定同一款支持中文的字体。

```powershell
.\.venv\Scripts\python.exe -m training export-plan-image --week-start 2024-04-15
.\.venv\Scripts\python.exe -m training export-plan-image --input .\my-plan.json --output-dir .\exports
```

### 课程记录与分享

推荐课程、计划、备选方案和已确认的跑步课统一使用 [TrainForMarathon Workout DSL v2](https://github.com/TatsuyaPan/TrainForMarathon/blob/4967c156c441c1c8d18f14055dc54638c61df74b/spec/dsl/v2/workout-dsl-v2.md)。发布时填写 `workout_dsl` 字符串（换行写成 `\n`）。网页和 PNG 从同一份 DSL 生成训练步骤。休息、比赛目标和待定状态由日历记录，旧课表和历史复盘仍可查看。

```text
WORKOUT/2
TITLE:轻松跑
GOAL:维持有氧节奏
MS:35min@E
```

在仪表盘展开「查看 Workout DSL」后点「复制课程」，也可以运行 `python -m training share-workout <计划 ID>`。分享输出只包含单堂课程的 DSL。热身用 `WU:`，主训练用 `MS:`，冷身用 `CD:`。主动恢复写 `@jog`，被动休息写 `@rest`。循环会重复括号里的所有步骤，包括最后一组恢复。

### 同步设置

默认首次回填最近 56 天，可通过 `sync_start` 固定起点，后续重查最近 14 天及中断期间的缺口。日期按 14 天分段保存，重复同步用活动 ID 更新。原始文件存在时复用，FIT 内容变更或解析版本提高时重新解析。使用 `python -m training sync --start YYYY-MM-DD --end YYYY-MM-DD` 可指定窗口，`python -m training status` 查看结果。运动数据以 Garmin 活动当地日期归档，调度与「今天」按北京时间。

Windows 下运行 `./scripts/enable-sync.ps1` 注册每天 20:30 的本机同步，可用 `-Time '21:00'` 调整。任务使用当前 Windows 用户，运行时该用户需登录。本机任务管理同步、解析和刷新网页。[AI 接手说明](AI_HANDOFF.md) 定义复盘的输入和发布方式，可由不同的 AI 工具执行。

### 迁移和迭代

- **生成新的分享包**。在项目根目录执行 `python scripts/share.py`，仅需 Python 标准库。分享 `dist/running-coach.zip`。脚本将首次配置流程、教练工作流程、训练方法、空白档案和通用课程合成 `START_HERE.md`，其余文件按 `PUBLIC_FILES` 清单收录。个人定制写入数据目录。
- 同一台电脑换 AI 时，让新工具打开本目录并读取 `COACHING_METHOD.md` 和 `AI_HANDOFF.md`。只接收文件的 AI 还应收到 `training-data/analysis.json` 及训练档案，可按固定结构交回复盘 JSON。
- 换电脑时，在同步结束后复制项目和完整的 `training-data/` 目录。在新电脑重建 Python 环境、单独配置密钥并注册同步任务。数据库、历史复盘、原始 FIT 和静态页面都随数据目录迁移。
- `training-data/`、`garmin-export/` 和 `dist/` 都被 Git 忽略。仓库可在任意支持文件和终端的 AI 编程工具中继续维护。

## 独立 CSV 导出

从 Garmin Connect 官方 Personal API 导出个人账户已同步的跑步活动。适用于固定日期范围的训练分析，可在 PowerShell 中重复执行。

## 配置 Garmin

需要 Python 3.12 或更新版本。在项目目录运行以下命令。

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

在 Garmin Connect 网页的「账户设置 → 个人 API 密钥」创建密钥。选择你实际登录的服务器。 [中国大陆账户](https://connect.garmin.cn/app/settings/personalApiToken) · [国际账户](https://connect.garmin.com/app/settings/personalApiToken) · [佳明说明](https://support.garmin.com/zh-CN/?faq=HfTwLfw1Gn2A7WS1GdAMH8)

运行时可以在终端隐藏输入密钥。需要无人值守运行时，优先使用 `--api-key-file` 指定只包含密钥的 UTF-8 文件，或通过运行环境注入 `GARMIN_PERSONAL_API_KEY`。脚本也会读取默认文件 `%USERPROFILE%\.config\garmin\connect-personal-api-key`。把密钥文件留在用户目录，脚本会通过 Garmin SDK 在该目录下缓存短期令牌。

## 导出

```powershell
.\.venv\Scripts\python.exe garmin_export.py --region cn --start 2024-04-01 --end 2024-04-30 --original
```

例子使用中国大陆账户。国际账户使用 `--region global`（默认）。起止日期都包含在内，按 Garmin 记录的活动当地日期筛选。使用 `--output <目录>` 指定存放位置。去掉 `--original` 可只导出汇总。

## 下游读取

- `garmin-export/runs.csv` 每行对应一次跑步活动，涵盖 Garmin 跑步分类下的户外跑、跑步机、越野跑等子类。按当地开始时间和 `activity_id` 排序。Garmin 搜索默认排除铁三等多项运动的子活动。无记录时 CSV 仍包含表头。
- CSV 使用带 BOM 的 UTF-8。Python 下游可使用 `encoding="utf-8-sig"`，用 `activity_id` 去重或关联。每次成功运行都会用本次日期窗口的快照替换 CSV。抓取失败时进程退出码非零，已有 CSV 保持可读。
- `start_local` 是活动所在地时间，`start_utc` 是换算分析可用的 UTC 时间。列名中的 `m`、`s`、`bpm`、`spm` 和 `w` 分别表示米、秒、每分钟心跳次数、每分钟步数和瓦。缺失的设备指标留空，真实零值照常写入。
- `avg_pace_s_per_km` 是秒/公里，优先用 Garmin 平均速度计算。没有可用平均速度时，使用计时器时长 `duration_s` 和距离 `distance_m` 计算。时长另有 `elapsed_s`（含暂停的经过时间）和 `moving_s`（移动时间）。
- `original_file` 是相对导出目录的文件路径，例如 `original/123456789.fit`。原始文件保留 FIT、TCX 或 GPX 格式，按实际记录提供分圈、GPS 和逐点指标。手工活动或 Garmin 找不到原始文件时，汇总行保留且路径为空。下游按本次 CSV 中的路径读取。

脚本遇到限流或短暂的服务端错误会重试读取。访问令牌失效时会重新获取一次。个人 API 密钥过期或被撤销后，在对应区服重新创建密钥即可。 [Garmin Personal API 文档](https://developer.garmin.com/gc-developer-program/personal/swagger-docs/)

## 本地测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
