# 本机部署与使用

部署位置为 D:\running_method\running-coach，使用 Python 3.14 独立环境 .venv。

双击 open-dashboard.cmd 可重建并打开仪表板。双击 start-coach.cmd 可与本地 Ollama 模型对话，输入 /exit 结束。默认 gemma3:4b，可在终端执行 start-coach.cmd --model gemma3:12b 切换。Ollama 必须保持运行。

双击 start-readonly-coach.cmd 进入只读教练 V2.0，输入 /exit 结束；该入口需先执行 `.\\.venv\\Scripts\\python.exe -m pip install -r requirements-agent.txt` 安装 LangGraph，默认模型同为 gemma3:4b，对话不保存、不写训练资料。不带模型直接查询可用 `.\\.venv\\Scripts\\python.exe -B scripts\\readonly_coach.py --tool status`，完整说明见 READONLY_AGENT.md。

本地教练读取 START_HERE.md、AI_HANDOFF.md、个人档案与 analysis.json。对话保存在 training-data/ollama-chats。每次启动载入最新档案，不会自动恢复上次对话。长对话接近模型上下文上限时，请先整理摘要到个人档案，再重新启动。

目前个人资料未填，没有虚构训练或赛程。首次对话可以输入「请开始建立我的跑步档案」。教练没有文件操作工具，生成的档案与课表需要核对后通过原项目接口保存。对话记录与已确认课表分别保存。

常用 PowerShell 命令请在项目根目录执行。

```powershell
.\.venv\Scripts\python.exe -m training build
.\.venv\Scripts\python.exe -m training status
.\.venv\Scripts\python.exe -m unittest discover -s tests -q
```

若要同步 Garmin，在本机配置 README.md 说明的个人 API 密钥后，按帐户区域选择一条命令。

```powershell
.\.venv\Scripts\python.exe -m training sync --region cn
.\.venv\Scripts\python.exe -m training sync --region global
```

目前尚未配置 Garmin、同步活动或注册定时任务。sync_start 和 review_start 保留原始 null，首次同步预设回填最近 56 天。可在 training-data/settings.json 调整起点。请勿将密钥贴入对话。

个人资料位于 training-data，包括跑步训练档案.md、training-plan.json、settings.json、analysis.json 和资料库。定期备份完整 training-data。更换电脑时需重建 .venv。
