import json
import re
import unicodedata
from datetime import date

from .dates import date_ranges

LEGACY_TOOLS = ('activities', 'statistics', 'status', 'profile')
TIME_TOOLS = ('activities', 'statistics', 'status')
NEW_TOOLS = ('weather', 'rag_search')
ALL_TOOLS = LEGACY_TOOLS + NEW_TOOLS

_ISO_LIKE = re.compile(r'(?<![0-9])[0-9]{4}-[0-9]+-[0-9]+(?![0-9])')
_WEEK = re.compile(r'本周|这周|上周')
_RECENT = re.compile(r'(?:最近|近)[0-9]+天')
_WEATHER_MARKER = re.compile(r'天气|\u5929\u6c23|weather', re.IGNORECASE)
_RAG_MARKER = re.compile(r'检索|\u6aa2\u7d22|知识库|\u77e5\u8b58\u5eab|rag', re.IGNORECASE)
_WEATHER_FORBIDDEN = re.compile(r'以及|和|及|与|\u8207|、|还是|\u9084\u662f|(?<![a-z])and(?![a-z])|(?<![a-z])or(?![a-z])', re.IGNORECASE)
_CLAUSE_SPLIT = re.compile(r'[，,；;\n。！？?!]')
_UNSUPPORTED_TRAINING_WORDS = (
    '今天', '今日', '明天', '明日', '昨天', '昨日', '后天', '\u5f8c\u5929', '前天', '前日',
    '上上周', '下周', '未来', '\u672a\u4f86', '去年', '前年', '明年', '今年', '前周',
)

def validate_iso_range(start, end):
    if not isinstance(start, str) or not isinstance(end, str):
        raise ValueError('日期须为 YYYY-MM-DD 字符串')
    if any(not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value) for value in (start, end)):
        raise ValueError('请使用 YYYY-MM-DD 日期格式')
    first = date.fromisoformat(start)
    last = date.fromisoformat(end)
    if first > last:
        raise ValueError('开始日期不能晚于结束日期')
    if not 1 <= (last - first).days + 1 <= 366:
        raise ValueError('日期范围须为 1 至 366 个自然日（含首尾）')
    return start, end

def _check_no_control(text, label):
    if any(unicodedata.category(ch) in ('Cc', 'Cf') for ch in text):
        raise ValueError(label + ' 含非法控制字符')

def validate_city(value):
    if not isinstance(value, str):
        raise ValueError('city 须为字符串')
    cleaned = value.strip()
    if not 1 <= len(cleaned) <= 80:
        raise ValueError('city 长度须为 1 至 80')
    _check_no_control(cleaned, 'city')
    for ch in cleaned:
        if unicodedata.category(ch).startswith('L') or unicodedata.category(ch) == 'Nd' or ch in " -'’":
            continue
        raise ValueError('city 含不支持的字符')
    return cleaned

def validate_day(value):
    if not isinstance(value, str):
        raise ValueError('day 须为字符串')
    cleaned = value.strip()
    if cleaned not in ('today', 'tomorrow'):
        raise ValueError('day 只能为 today 或 tomorrow')
    return cleaned

def validate_query(value):
    if not isinstance(value, str):
        raise ValueError('query 须为字符串')
    cleaned = value.strip()
    if not 1 <= len(cleaned) <= 200:
        raise ValueError('query 长度须为 1 至 200')
    _check_no_control(cleaned, 'query')
    return cleaned

def validate_top_k(value):
    if type(value) is not int or not 1 <= value <= 5:
        raise ValueError('top_k 须为 1 至 5 的整数')
    return value

def _build_legacy_tool_plan(raw_plan: str, question: str, today=None) -> list[dict]:
    """Validate model tool selections and build bounded read-only calls."""
    if not isinstance(raw_plan, str):
        raise ValueError("工具计划必须是 JSON 字符串")
    try:
        plan = json.loads(raw_plan)
    except (ValueError, TypeError) as exc:
        raise ValueError("工具计划不是合法 JSON") from exc

    if not isinstance(plan, dict) or set(plan) != {"calls"}:
        raise ValueError("工具计划必须是仅含 calls 的 JSON 对象")

    calls = plan["calls"]
    if not isinstance(calls, list) or not 1 <= len(calls) <= 3:
        raise ValueError("需要 1 至 3 个只读工具选择")

    allowed = {"activities", "statistics", "status", "profile"}
    selections = {}
    for call in calls:
        if not isinstance(call, dict):
            raise ValueError("工具选择必须是 JSON 对象")
        tool = call.get("tool")
        if not isinstance(tool, str) or tool not in allowed:
            raise ValueError("工具不在只读白名单")
        keys = {"tool", "limit"} if tool == "activities" else {"tool"}
        if not set(call).issubset(keys):
            raise ValueError("工具参数不合法")

        selection = {"tool": tool}
        if tool == "activities":
            limit = call.get("limit", 5)
            if type(limit) is not int or not 1 <= limit <= 50:
                raise ValueError("limit 须为 1 至 50 的整数")
            selection["limit"] = limit

        if tool in selections:
            if selections[tool] != selection:
                raise ValueError("同一工具存在冲突参数")
        else:
            selections[tool] = selection

    time_tools = [tool for tool in selections if tool != "profile"]
    ranges = date_ranges(question, today) if time_tools else []
    if len(ranges) > 1 and len(time_tools) > 1:
        raise ValueError("多个工具和多个日期范围的组合暂不支持，请拆分问题")

    for first, last in ranges:
        start = date.fromisoformat(first)
        end = date.fromisoformat(last)
        if not 1 <= (end - start).days + 1 <= 366:
            raise ValueError("日期范围须为 1 至 366 个自然日（含首尾）")

    final_calls = []
    for tool, selection in selections.items():
        if tool == "profile":
            final_calls.append(dict(selection))
        else:
            for first, last in ranges:
                final_calls.append({**selection, "start": first, "end": last})
    if not 1 <= len(final_calls) <= 3:
        raise ValueError("查询超过限制，请缩小问题范围")
    return final_calls

def _split_clauses(question):
    return [part.strip() for part in _CLAUSE_SPLIT.split(question) if part.strip()]

def _validate_weather_clause(clause, selection):
    if _WEATHER_FORBIDDEN.search(clause):
        raise ValueError('天气查询仅支持单个明确城市，请改写为“查济南明天天气”等格式')
    city = selection['city']
    if city.casefold() not in clause.casefold():
        raise ValueError('天气城市必须在本轮天气子句中明确出现')
    has_today = ('今天' in clause) or ('今日' in clause)
    has_tomorrow = ('明天' in clause) or ('明日' in clause)
    if has_today and has_tomorrow:
        raise ValueError('天气查询一次只能指定今天或明天中的一天')
    if not has_today and not has_tomorrow:
        raise ValueError('天气查询必须明确今天或明天')
    unsupported = (
        re.search(r'后天|\u5f8c\u5929|昨天|昨日|前天|前日', clause)
        or re.search(r'(?<![0-9])[0-9]{4}-[0-9]+-[0-9]+(?![0-9])', clause)
        or re.search(r'(?:未来|\u672a\u4f86)\s*[0-9一二三四五六七八九十]+\s*天', clause)
    )
    if unsupported:
        raise ValueError('天气查询仅支持今天或明天')
    expected = 'today' if has_today else 'tomorrow'
    if selection['day'] != expected:
        raise ValueError('天气日期选择与用户子句不一致')

def _validate_training_dates(training_clauses):
    date_clauses = []
    for clause in training_clauses:
        normalized = clause.replace('\u9031', '周').replace('\u9019', '这')
        masked = _ISO_LIKE.sub(' ', normalized)
        if '月' in masked or any(word in masked for word in _UNSUPPORTED_TRAINING_WORDS):
            raise ValueError('训练查询包含未支持的日期表达，请使用 YYYY-MM-DD、本周/上周或最近N天')
        categories = set()
        if _ISO_LIKE.search(normalized):
            categories.add('iso')
        if _WEEK.search(normalized):
            categories.add('week')
        if _RECENT.search(normalized):
            categories.add('recent')
        if categories:
            date_clauses.append(categories)
    if not date_clauses:
        raise ValueError('含新工具的训练查询需要独立的训练子句并提供明确日期')
    if len(date_clauses) > 1:
        raise ValueError('所有训练日期表达必须位于同一训练子句')
    if len(set().union(*date_clauses)) > 1:
        raise ValueError('训练查询不支持混合日期类型')

def _parse_selections(raw_plan):
    if not isinstance(raw_plan, str):
        raise ValueError("工具计划必须是 JSON 字符串")
    try:
        plan = json.loads(raw_plan)
    except (ValueError, TypeError) as exc:
        raise ValueError("工具计划不是合法 JSON") from exc
    if not isinstance(plan, dict) or set(plan) != {"calls"}:
        raise ValueError("工具计划必须是仅含 calls 的 JSON 对象")
    calls = plan["calls"]
    if not isinstance(calls, list) or not 1 <= len(calls) <= 3:
        raise ValueError("需要 1 至 3 个只读工具选择")
    selections = {}
    for call in calls:
        if not isinstance(call, dict):
            raise ValueError("工具选择必须是 JSON 对象")
        tool = call.get("tool")
        if not isinstance(tool, str) or tool not in ALL_TOOLS:
            raise ValueError("工具不在只读白名单")
        if tool in LEGACY_TOOLS:
            keys = {"tool", "limit"} if tool == "activities" else {"tool"}
            if not set(call).issubset(keys):
                raise ValueError("工具参数不合法")
            selection = {"tool": tool}
            if tool == "activities":
                limit = call.get("limit", 5)
                if type(limit) is not int or not 1 <= limit <= 50:
                    raise ValueError("limit 须为 1 至 50 的整数")
                selection["limit"] = limit
        elif tool == "weather":
            if set(call) != {"tool", "city", "day"}:
                raise ValueError("天气工具参数不合法")
            selection = {"tool": "weather", "city": validate_city(call["city"]), "day": validate_day(call["day"])}
        else:
            if "query" not in call or not set(call).issubset({"tool", "query", "top_k"}):
                raise ValueError("RAG 工具参数不合法")
            selection = {"tool": "rag_search", "query": validate_query(call["query"]), "top_k": validate_top_k(call.get("top_k", 3))}
        if tool in selections:
            if selections[tool] != selection:
                raise ValueError("同一工具存在冲突参数")
        else:
            selections[tool] = selection
    return selections

def build_tool_plan(raw_plan: str, question: str, today=None) -> list[dict]:
    selections = _parse_selections(raw_plan)
    names = list(selections)
    if all(name in LEGACY_TOOLS for name in names):
        return _build_legacy_tool_plan(raw_plan, question, today)

    clauses = _split_clauses(question)
    weather_index = None
    if 'weather' in selections:
        weather_indices = [i for i, clause in enumerate(clauses) if _WEATHER_MARKER.search(clause)]
        if len(weather_indices) != 1:
            raise ValueError('天气查询需要恰好一个包含天气标记的子句')
        weather_index = weather_indices[0]
        _validate_weather_clause(clauses[weather_index], selections['weather'])

    old_time_tools = [name for name in names if name in TIME_TOOLS]
    training_question = question
    if old_time_tools:
        remove = set()
        if weather_index is not None:
            remove.add(weather_index)
        if 'rag_search' in selections:
            rag_indices = [i for i, clause in enumerate(clauses) if i not in remove and _RAG_MARKER.search(clause)]
            if len(rag_indices) != 1:
                raise ValueError('含多个工具时，请将知识检索写成独立子句并用逗号等分隔')
            remove.add(rag_indices[0])
        training_clauses = [clause for i, clause in enumerate(clauses) if i not in remove]
        if not training_clauses:
            raise ValueError('查询训练数据时需要独立的训练子句，请按逗号拆分问题')
        _validate_training_dates(training_clauses)
        training_question = '，'.join(training_clauses)

    legacy_selections = [dict(selections[name]) for name in names if name in LEGACY_TOOLS]
    legacy_calls = []
    if legacy_selections:
        legacy_calls = _build_legacy_tool_plan(json.dumps({'calls': legacy_selections}), training_question, today)
    by_tool = {}
    for call in legacy_calls:
        by_tool.setdefault(call['tool'], []).append(call)

    final_calls = []
    for name in names:
        if name in LEGACY_TOOLS:
            final_calls.extend(by_tool.get(name, []))
        else:
            final_calls.append(dict(selections[name]))
    if not 1 <= len(final_calls) <= 3:
        raise ValueError("查询超过限制，请缩小问题范围")
    return final_calls
