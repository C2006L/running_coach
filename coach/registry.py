from .planner import (
    ALL_TOOLS,
    LEGACY_TOOLS,
    validate_city,
    validate_day,
    validate_iso_range,
    validate_query,
    validate_top_k,
)
from .rag import UnavailableRetriever, rag_search
from .weather import get_weather

class ToolRegistry:
    def __init__(self, handlers: dict):
        if not isinstance(handlers, dict):
            raise ValueError('工具注册表必须是映射')
        for name, handler in handlers.items():
            if name not in ALL_TOOLS:
                raise ValueError('工具不在只读白名单')
            if not callable(handler):
                raise ValueError('工具处理器必须可调用')
        self._handlers = dict(handlers)

    def _validate(self, call):
        if not isinstance(call, dict):
            raise ValueError('工具调用必须是对象')
        tool = call.get('tool')
        if not isinstance(tool, str) or tool not in ALL_TOOLS or tool not in self._handlers:
            raise ValueError('工具不在只读白名单')
        if tool == 'profile':
            if set(call) != {'tool'}:
                raise ValueError('工具参数不合法')
            return tool, {}
        if tool == 'activities':
            if not {'tool', 'start', 'end'}.issubset(call) or not set(call).issubset({'tool', 'start', 'end', 'limit'}):
                raise ValueError('工具参数不合法')
            validate_iso_range(call['start'], call['end'])
            kwargs = {'start': call['start'], 'end': call['end']}
            if 'limit' in call:
                limit = call['limit']
                if type(limit) is not int or not 1 <= limit <= 50:
                    raise ValueError('limit 须为 1 至 50 的整数')
                kwargs['limit'] = limit
            return tool, kwargs
        if tool in ('statistics', 'status'):
            if set(call) != {'tool', 'start', 'end'}:
                raise ValueError('工具参数不合法')
            validate_iso_range(call['start'], call['end'])
            return tool, {'start': call['start'], 'end': call['end']}
        if tool == 'weather':
            if set(call) != {'tool', 'city', 'day'}:
                raise ValueError('天气工具参数不合法')
            return tool, {'city': validate_city(call['city']), 'day': validate_day(call['day'])}
        if set(call) != {'tool', 'query', 'top_k'}:
            raise ValueError('RAG 工具参数不合法')
        return tool, {'query': validate_query(call['query']), 'top_k': validate_top_k(call['top_k'])}

    def execute(self, call: dict):
        tool, kwargs = self._validate(call)
        return self._handlers[tool](**kwargs)

def build_registry(reader_query, weather_fetch=None, retriever=None):
    if retriever is None:
        retriever = UnavailableRetriever()
    def handler(name):
        def run(**kwargs):
            return reader_query(tool=name, **kwargs)
        return run
    handlers = {name: handler(name) for name in LEGACY_TOOLS}
    handlers['weather'] = lambda city, day: get_weather(city, day, fetch_json=weather_fetch)
    handlers['rag_search'] = lambda query, top_k: rag_search(query, top_k, retriever=retriever)
    return ToolRegistry(handlers)
