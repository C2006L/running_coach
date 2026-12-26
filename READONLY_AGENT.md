# 只读教练 V2.0

本阶段仍独立运行，不接入 RunWise 生产服务。旧 `start-coach.cmd` 仍为原聊天脚本；新增入口 `start-readonly-coach.cmd` 进入只读教练。默认使用现有本地 `gemma3:4b`。

## 使用与命令

双击入口进入对话，输入 `/exit` 退出，空输入跳过。仅保留进程内最近两个成功用户问题用于提示词上下文，不保存聊天、不写数据库。只有解释成功的轮次才更新历史。模型解释未经自动逐句事实验证，应以程序事实卡片为准；模型失败不会编造成功结果。

依赖安装（仅阶段 B 新增的 LangGraph，固定版本；原有 `requirements.txt` 不变）：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-agent.txt
```

直接只读查询命令继续支持，且不调用模型、LangGraph、天气或 RAG；四种老工具无需 LangGraph：

```powershell
.\.venv\Scripts\python.exe -B scripts/readonly_coach.py --tool activities --limit 5
.\.venv\Scripts\python.exe -B scripts/readonly_coach.py --tool statistics --start 2026-12-01 --end 2026-12-20
.\.venv\Scripts\python.exe -B scripts/readonly_coach.py --tool status
.\.venv\Scripts\python.exe -B scripts/readonly_coach.py --tool profile
```

交互入口缺少 LangGraph 时会提示安装 `requirements-agent.txt` 并退出；直接 `--tool` 仍可使用。

测试命令（全部为离线 mock/临时数据库测试，不访问 Ollama、真实天气服务或生产训练库）：

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p test_readonly_coach.py -v
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p test_coach_refactor.py -v
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p test_coach_graph.py -v
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p test_coach_weather.py -v
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p test_coach_rag.py -v
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p 'test_coach_*.py' -v
.\.venv\Scripts\python.exe -m pip check
```

## 两阶段文件职责

- 阶段 A（V1.3，原生模块化）：`coach/reader.py` 只读数据库与档案访问；`coach/dates.py` 日期解析；`coach/model.py` 本地 Ollama HTTP；`coach/planner.py` 计划校验与展开；`coach/prompts.py` 提示词；`coach/state.py` 单轮 `TurnState`；`coach/registry.py` 固定白名单注册表；`coach/workflow.py` 原生四个节点与 `run_turn`。`scripts/readonly_coach.py` 只保留兼容入口、CLI 交互、历史与异常提示。
- 阶段 B（V2.0，图编排与工具扩展）：`coach/graph.py` 用 LangGraph 固定有向图连接同一组节点；`coach/weather.py` 真实 Open-Meteo 天气工具；`coach/rag.py` 只读检索契约与默认不可用实现；`coach/planner.py`、`coach/registry.py`、`coach/prompts.py` 扩展六工具；`requirements-agent.txt` 仅固定 `langgraph==1.0.8`。`coach/reader.py`、`dates.py`、`model.py` 未改变业务逻辑。

固定流程：`select_tools -> validate_plan -> execute_tools -> explain`。每轮最多 1 次工具选择模型调用、1–3 次具体工具调用、1 次解释模型调用；失败提前结束，不自动重试、不并行。天气工具内部 geocode + forecast 属于同一个逻辑工具调用。

## 工具表

| 工具 | 模型可选参数 | 说明 |
| --- | --- | --- |
| `activities` | 可选 `limit` | 严格整数 1–50，默认 5 |
| `statistics` | 仅 `tool` | 指定日期区间统计 |
| `status` | 仅 `tool` | 同步覆盖状态 |
| `profile` | 仅 `tool` | 读取本地跑者档案，不解析日期 |
| `weather` | 必填 `city`、`day` | `city` 为本轮原文 1–80 字符单一城市名；`day` 仅 `today`/`tomorrow`；来源 Open-Meteo |
| `rag_search` | 必填 `query`，可选 `top_k` | `query` 1–200 字符搜索词；`top_k` 严格整数 1–5，默认 3；来源 RunWise RAG 契约，默认不可用 |

模型 JSON 只允许 `{"calls":[...]}`，原始选择 1–3 项；旧工具禁止 `start`/`end`，日期由程序根据本轮问题解析。相同工具同参数去重，参数冲突拒绝整个计划；任何结构、字段、类型、范围或后项错误都整轮拒绝，校验失败时 Reader/天气/RAG 调用均为 0。profile 独立于日期，仅生成一次。多个日期范围只允许至多一种时间工具（可同时带 profile）；多周期统计 + 其他工具若展开后超过 3 项则整轮拒绝。

## 日期、天气与 RAG 边界

- 旧日期规则不变：`YYYY-MM-DD`、本周/这周、上周、最近N天；默认最近28天，日期范围含首尾最多 366 个自然日。旧工具单独使用时继续沿用原默认与解析。
- 混合新工具与旧时间工具时，问题需按逗号/分号/换行/句号/问号/叹号等拆成独立子句：天气子句恰好一个，含 `天气/繁体天气/weather`，明确单一城市与今天/今日/明天/明日之一；RAG 子句需含 `检索/繁体检索/知识库/繁体知识库/RAG`；剩余训练子句必须含显式支持日期（`YYYY-MM-DD`、本周/这周/上周、最近N天/近N天），所有训练日期须在同一子句且不混合类型，不得出现今天/明天/昨天/后天/前天/上月/去年等未授权训练表达。天气/RAG 子句中的日期不进入训练日期解析。
- 示例问题：“最近五次跑步是什么？”、“比较本周和上周的跑量”、“统计最近7天跑量，查济南明天天气，检索跑步训练中的配速概念”、“查济南明天天气”、“查看跑者档案”。拒绝示例：“查明天天气”（无城市）、“查济南和青岛今天天气”（并列地点）、“查济南昨天的天气”（不支持）、“查济南天气”（未明确今天/明天）。
- 天气使用 Open-Meteo 两个固定 HTTPS GET 端点：地名解析 `https://geocoding-api.open-meteo.com/v1/search` 与预报 `https://api.open-meteo.com/v1/forecast`。只发送用户明确提供的城市名和解析坐标；不读取定位、不发历史或档案。两个请求各 8 秒超时、响应上限 256 KiB、不跟随重定向、不自动重试、不缓存。预报不是实测，日期按预报地点当地时区；五项全缺测时不可用，部分缺测在 `missing_fields` 列出且保持 null。错误以 `status=unavailable` + 固定 `reason` 返回：`location_not_found`、`ambiguous_location`、`provider_error`、`invalid_response`，不向用户透传第三方原文。当前保守地拒绝含“和/及/与/、/and/or”等的地点子句，也不自动转换繁简地名；可能误拒部分含这些字或翻译差异的城市名，需要用户改写为“查济南明天天气”等单一明确城市名。
- RAG 默认注入 `UnavailableRetriever()`，返回 `status=unavailable`、`reason=not_configured`、`documents=[]`，不产生任何真实检索请求；尚未接入 RunWise 真实知识库、向量库或检索服务。接口仅接受 `query`、`top_k`，文档只允许 `source_id`/`title`/`text` 三字段，空结果为 `no_results`，异常为 `retriever_error`，非法响应为 `invalid_response`。测试中的 FakeRetriever 仅为契约验证，不是真实跑步知识或召回率验证。

## 只读与限制

数据来自 `training-data/running.sqlite3` 和个人档案，可用 `--data-dir` 指定已有目录。SQLite 以 `mode=ro` 打开并启用 `query_only=ON`，文件读取不更新训练数据，缺失数据库时不会创建；未调用原 `TrainingStore`，不写训练数据、FIT、档案或聊天记录。距离内部为米、时长为秒；显示公里、HH:MM:SS、秒/公里；时长显示向下取整到秒，统计保留原始秒；加权配速使用有效距离时长对总时长除以总距离，无效对排除并显示数量，缺失保留 null；活动按开始时间和 ID 倒序。同步缺口和 FIT 状态单独展示，没有记录不代表休息；不合并手动打卡，不跨时区归一化。

当前仍为单用户、只读、同步 CLI，未接入 RunWise、无 Web/FastAPI、无账户隔离、无 RAG 真实服务、无 LangChain Agent 自循环、无工具重试、无流式/异步、无 checkpoint/聊天持久化。模型仅参与工具选择与解释，所有日期、参数、白名单、执行和数据校验由程序负责；本地 4B 模型不保证始终遵守 JSON 契约，模型解释未经事实验证。真实 Ollama 端到端准确率与真实 RAG 召回率尚未验证；Open-Meteo 真实联网结果见下方验证记录。

验证记录：当前离线测试共 82 个方法通过，其中只读教练相关 59 个：`test_readonly_coach.py` 18 个、`test_coach_refactor.py` 8 个、`test_coach_graph.py` 15 个、`test_coach_weather.py` 11 个、`test_coach_rag.py` 7 个；其余 23 个为训练仪表盘与 Garmin 导出测试。交互链路、天气与 RAG 的离线测试均使用 mock/固定 fixture。手动联网验证：Open-Meteo 真实天气查询（`get_weather('济南', 'today')`、`get_weather('济南', 'tomorrow')`，以及注册表调用和 LangGraph 图调用）返回 `status=ok`；`rag_search` 在默认 `UnavailableRetriever` 下返回 `not_configured`，尚未接入 RunWise 真实服务。真实 Ollama 端到端准确率与真实 RAG 召回率未验证。
