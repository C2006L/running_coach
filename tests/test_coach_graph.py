import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path
from unittest.mock import Mock, call, patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import importlib.util
spec = importlib.util.spec_from_file_location('readonly', ROOT / 'scripts/readonly_coach.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

from coach import planner as planner_module
from coach.graph import build_graph
from coach.registry import build_registry
from coach.state import new_turn
from coach.workflow import build_nodes, run_turn

FIELDS = (
    'temperature_2m_max',
    'temperature_2m_min',
    'precipitation_probability_max',
    'weather_code',
    'wind_speed_10m_max',
)
UNITS = {
    'temperature_2m_max': '°C',
    'temperature_2m_min': '°C',
    'precipitation_probability_max': '%',
    'weather_code': 'wmo code',
    'wind_speed_10m_max': 'km/h',
}

def geocode_payload():
    return {'results': [{
        'name': '济南',
        'admin1': '山东省',
        'country': '中国',
        'latitude': 36.65,
        'longitude': 117.12,
        'timezone': 'Asia/Shanghai',
    }]}

def forecast_payload():
    return {
        'timezone': 'Asia/Shanghai',
        'daily': {
            'time': ['2026-12-24', '2026-12-25'],
            'temperature_2m_max': [6.0, 8.0],
            'temperature_2m_min': [-3.0, -2.0],
            'precipitation_probability_max': [10, 20],
            'weather_code': [2, 3],
            'wind_speed_10m_max': [10.0, 12.0],
        },
        'daily_units': dict(UNITS),
    }

class FakeWeatherFetch:
    def __init__(self, responses):
        self.responses = list(responses)
        self.urls = []

    def __call__(self, url):
        if len(self.urls) >= len(self.responses):
            raise AssertionError('unexpected weather request')
        self.urls.append(url)
        response = self.responses[len(self.urls) - 1]
        if isinstance(response, Exception):
            raise response
        return response

class RecordingRetriever:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def search(self, query, top_k):
        self.calls.append((query, top_k))
        return self.result

class GraphTests(unittest.TestCase):
    def _graph_success_nodes(self, events):
        fact = {'tool': 'statistics', 'total_km': 12.0}

        def model_fn(messages, structured=False):
            events.append(('model', structured))
            if structured:
                return '{"calls":[{"tool":"statistics"}]}'
            return '固定解释'

        class FakeRegistry:
            def execute(self, call):
                events.append(('execute', dict(call)))
                return dict(fact)

        def on_facts(facts):
            events.append(('facts', [dict(f) for f in facts]))

        return build_nodes(model_fn, FakeRegistry(), on_facts), fact

    def test_graph_success_matches_native(self):
        native_events = []
        native_nodes, fact = self._graph_success_nodes(native_events)
        native_state = new_turn('统计本周跑量', [], '2026-12-24')
        native_result = run_turn(native_state, native_nodes)
        graph_events = []
        graph_nodes, _ = self._graph_success_nodes(graph_events)
        graph = build_graph(graph_nodes)
        graph_result = graph.invoke(new_turn('统计本周跑量', [], '2026-12-24'))
        keys = ('question', 'history', 'today', 'raw_plan', 'tool_calls', 'facts', 'answer', 'error', 'status')
        self.assertEqual({k: native_result[k] for k in keys}, {k: graph_result[k] for k in keys})
        self.assertEqual(native_events, graph_events)
        self.assertEqual(graph_result['status'], 'ok')
        self.assertEqual(graph_result['facts'], [fact])
        self.assertEqual(len([e for e in graph_events if e == ('facts', [fact])]), 1)
        self.assertEqual(len([e for e in graph_events if e[0] == 'model' and e[1] is True]), 1)
        self.assertEqual(len([e for e in graph_events if e[0] == 'model' and e[1] is False]), 1)
        self.assertEqual(len([e for e in graph_events if e[0] == 'execute']), 1)

    def test_graph_invalid_plan_stops(self):
        raw = '{"calls":[{"tool":"weather","city":"济南","day":"tomorrow"},{"tool":"delete"}]}'
        for plan in ('[]', raw):
            with self.subTest(plan=plan):
                model_fn = Mock(return_value=plan)
                reader_query = Mock()
                weather_fetch = Mock(side_effect=AssertionError('weather must not be called'))
                retriever = Mock()
                retriever.search = Mock(side_effect=AssertionError('retriever must not be called'))
                on_facts = Mock()
                registry = build_registry(reader_query, weather_fetch=weather_fetch, retriever=retriever)
                graph = build_graph(build_nodes(model_fn, registry, on_facts))
                result = graph.invoke(new_turn('查济南明天天气', [], '2026-12-24'))
                self.assertEqual(result['status'], 'error')
                self.assertTrue(result['error'])
                self.assertEqual(result['tool_calls'], [])
                self.assertEqual(result['facts'], [])
                self.assertIsNone(result['answer'])
                self.assertEqual(model_fn.call_count, 1)
                reader_query.assert_not_called()
                weather_fetch.assert_not_called()
                retriever.search.assert_not_called()
                on_facts.assert_not_called()

    def test_graph_second_model_failure(self):
        events = []
        fact = {'tool': 'statistics', 'total_km': 5.0}

        def model_fn(messages, structured=False):
            events.append(('model', structured))
            if structured:
                return '{"calls":[{"tool":"statistics"}]}'
            raise ValueError('解释失败')

        registry = Mock()
        registry.execute.return_value = fact

        def on_facts(facts):
            events.append(('facts', list(facts)))

        graph = build_graph(build_nodes(model_fn, registry, on_facts))
        state = new_turn('统计本周跑量', ['历史问题'], '2026-12-24')
        result = graph.invoke(state)
        self.assertEqual(result['status'], 'error')
        self.assertEqual(result['error'], '解释失败')
        self.assertEqual(result['facts'], [fact])
        self.assertEqual(result['history'], ['历史问题'])
        self.assertEqual(state['history'], ['历史问题'])
        self.assertEqual(len(events), 3)
        self.assertEqual(events[0], ('model', True))
        self.assertEqual(events[1], ('facts', [fact]))
        self.assertEqual(events[2], ('model', False))
        self.assertEqual(len([e for e in events if e[0] == 'facts']), 1)

        all_messages = []
        explanation_count = 0

        def cli_model(messages, structured=False):
            nonlocal explanation_count
            all_messages.append(messages)
            if structured:
                return '{"calls":[{"tool":"statistics"}]}'
            explanation_count += 1
            if explanation_count == 1:
                raise ValueError('解释失败')
            return '第二次解释'

        out = io.StringIO()
        with (
            patch.object(m, 'date', type('FixedDate', (date,), {'today': classmethod(lambda cls: cls(2026, 12, 24))})),
            patch.object(m, 'model', new=cli_model),
            patch.object(m.Reader, 'query', return_value=fact) as query_mock,
            patch('builtins.input', side_effect=['第一个问题', '第二个问题', '/exit']),
            patch('sys.argv', ['readonly_coach.py']),
            redirect_stdout(out),
        ):
            m.main()
        self.assertEqual(query_mock.call_count, 2)
        second_selection_history = json.loads(all_messages[2][1]['content'])
        self.assertEqual(second_selection_history, ['第二个问题'])
        self.assertNotIn('第一个问题', all_messages[2][1]['content'])
        self.assertEqual(out.getvalue().count('程序核验事实（数字以此为准）'), 2)

    def test_graph_reader_error(self):
        first_fact = {'tool': 'statistics', 'total_km': 5.0}
        model_fn = Mock(side_effect=['{"calls":[{"tool":"statistics"},{"tool":"activities"}]}', '不应调用'])
        reader_query = Mock(side_effect=[first_fact, ValueError('数据库错误')])
        on_facts = Mock()
        graph = build_graph(build_nodes(model_fn, build_registry(reader_query), on_facts))
        result = graph.invoke(new_turn('查看本周训练', [], '2026-12-24'))
        self.assertEqual(result['status'], 'error')
        self.assertIn('数据库错误', result['error'])
        self.assertEqual(result['facts'], [first_fact])
        self.assertEqual(reader_query.call_count, 2)
        self.assertEqual(model_fn.call_count, 1)
        on_facts.assert_not_called()

    def test_graph_unavailable_new_tool_continues(self):
        raw = '{"calls":[{"tool":"weather","city":"济南","day":"tomorrow"},{"tool":"statistics"},{"tool":"rag_search","query":"训练配速"}]}'
        model_messages = []

        def model_fn(messages, structured=False):
            model_messages.append((messages, structured))
            if structured:
                return raw
            return '综合解释'

        stat_fact = {'tool': 'statistics', 'total_km': 7.0}
        reader_query = Mock(return_value=stat_fact)
        weather_fetch = FakeWeatherFetch([{'results': []}])
        docs = [{'source_id': 'fixture-1', 'title': '测试来源', 'text': '测试文本。'}]
        retriever = RecordingRetriever(docs)
        on_facts = Mock()
        graph = build_graph(build_nodes(
            model_fn,
            build_registry(reader_query, weather_fetch=weather_fetch, retriever=retriever),
            on_facts,
        ))
        result = graph.invoke(new_turn('查济南明天天气，统计最近7天跑量，检索训练配速', [], '2026-12-24'))
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['answer'], '综合解释')
        self.assertEqual(result['error'], None)
        self.assertEqual(len(result['facts']), 3)
        weather_fact, stats_fact, rag_fact = result['facts']
        self.assertEqual(weather_fact['tool'], 'weather')
        self.assertEqual(weather_fact['status'], 'unavailable')
        self.assertEqual(weather_fact['reason'], 'location_not_found')
        self.assertNotIn('daily', weather_fact)
        self.assertNotIn('date', weather_fact)
        self.assertNotIn('location', weather_fact)
        self.assertEqual(stats_fact, stat_fact)
        self.assertEqual(rag_fact['status'], 'ok')
        self.assertEqual(rag_fact['documents'], docs)
        self.assertEqual(reader_query.call_count, 1)
        self.assertEqual(len(weather_fetch.urls), 1)
        self.assertEqual(retriever.calls, [('训练配速', 3)])
        self.assertEqual(len(model_messages), 2)
        self.assertEqual([s for _, s in model_messages], [True, False])
        self.assertEqual(on_facts.call_count, 1)
        self.assertEqual(on_facts.call_args.args[0], result['facts'])
        explanation_payload = json.loads(model_messages[1][0][1]['content'])
        self.assertEqual(explanation_payload['facts'], result['facts'])

    def test_graph_new_turn_isolated(self):
        selections = 0
        explanations = 0

        def model_fn(messages, structured=False):
            nonlocal selections, explanations
            if structured:
                selections += 1
                return '{"calls":[{"tool":"statistics"}]}'
            explanations += 1
            if explanations == 1:
                raise ValueError('第一轮解释失败')
            return '第二轮解释'

        facts = [{'tool': 'statistics', 'turn': 1}, {'tool': 'statistics', 'turn': 2}]
        registry = Mock()
        registry.execute.side_effect = facts
        on_facts = Mock()
        graph = build_graph(build_nodes(model_fn, registry, on_facts))
        first = graph.invoke(new_turn('统计本周跑量', [], '2026-12-24'))
        second = graph.invoke(new_turn('统计本周跑量', [], '2026-12-24'))
        self.assertEqual(first['status'], 'error')
        self.assertEqual(first['facts'], [facts[0]])
        self.assertTrue(first['error'])
        self.assertEqual(second['status'], 'ok')
        self.assertIsNone(second['error'])
        self.assertEqual(second['facts'], [facts[1]])
        self.assertEqual(second['answer'], '第二轮解释')
        self.assertEqual(len(second['tool_calls']), 1)
        self.assertEqual(second['history'], [])
        self.assertEqual(on_facts.call_count, 2)
        self.assertEqual(registry.execute.call_count, 2)

    def test_direct_cli_without_graph(self):
        payload = {'period': {'start': '2026-12-01', 'end': '2026-12-20'}, 'total_km': 12.3}
        out = io.StringIO()
        with (
            patch.dict(sys.modules, {'coach.graph': None}),
            patch.object(m, 'model') as model_mock,
            patch.object(m.Reader, 'query', return_value=payload) as query_mock,
            patch('builtins.input') as input_mock,
            patch('sys.argv', ['readonly_coach.py', '--tool', 'statistics', '--start', '2026-12-01', '--end', '2026-12-20']),
            redirect_stdout(out),
        ):
            m.main()
        model_mock.assert_not_called()
        input_mock.assert_not_called()
        query_mock.assert_called_once_with('statistics', '2026-12-01', '2026-12-20', 5)
        self.assertEqual(out.getvalue(), json.dumps(payload, ensure_ascii=False, indent=2) + '\n')
        out2 = io.StringIO()
        with (
            patch.dict(sys.modules, {'coach.graph': None}),
            patch('builtins.input') as input_mock,
            patch('sys.argv', ['readonly_coach.py']),
            redirect_stdout(out2),
        ):
            m.main()
        input_mock.assert_not_called()
        self.assertIn('LangGraph', out2.getvalue())
        self.assertIn('requirements-agent.txt', out2.getvalue())

    def test_mixed_three_calls(self):
        raw = '{"calls":[{"tool":"statistics"},{"tool":"weather","city":"济南","day":"tomorrow"},{"tool":"rag_search","query":"训练配速"}]}'
        model_messages = []

        def model_fn(messages, structured=False):
            model_messages.append((messages, structured))
            if structured:
                return raw
            return '综合解释'

        stat_fact = {'tool': 'statistics', 'total_km': 11.0}
        reader_query = Mock(return_value=stat_fact)
        weather_fetch = FakeWeatherFetch([geocode_payload(), forecast_payload()])
        docs = [{'source_id': 'fixture-1', 'title': '测试来源', 'text': '测试文本。'}]
        retriever = RecordingRetriever(docs)
        on_facts = Mock()
        graph = build_graph(build_nodes(
            model_fn,
            build_registry(reader_query, weather_fetch=weather_fetch, retriever=retriever),
            on_facts,
        ))
        question = '统计最近7天跑量，查济南明天天气，检索训练配速'
        result = graph.invoke(new_turn(question, [], '2026-12-24'))
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['tool_calls'], [
            {'tool': 'statistics', 'start': '2026-12-18', 'end': '2026-12-24'},
            {'tool': 'weather', 'city': '济南', 'day': 'tomorrow'},
            {'tool': 'rag_search', 'query': '训练配速', 'top_k': 3},
        ])
        self.assertEqual(reader_query.call_count, 1)
        self.assertEqual(reader_query.call_args.kwargs, {
            'tool': 'statistics', 'start': '2026-12-18', 'end': '2026-12-24',
        })
        self.assertEqual(len(weather_fetch.urls), 2)
        self.assertEqual(retriever.calls, [('训练配速', 3)])
        self.assertEqual([s for _, s in model_messages], [True, False])
        on_facts.assert_called_once()
        facts = on_facts.call_args.args[0]
        self.assertEqual(len(facts), 3)
        self.assertEqual(facts[0], stat_fact)
        self.assertEqual(facts[1]['tool'], 'weather')
        self.assertEqual(facts[1]['status'], 'ok')
        self.assertEqual(facts[1]['source'], 'Open-Meteo')
        self.assertEqual(facts[1]['date'], '2026-12-25')
        self.assertEqual(facts[1]['requested_city'], '济南')
        self.assertEqual(facts[1]['day'], 'tomorrow')
        self.assertEqual(facts[2]['tool'], 'rag_search')
        self.assertEqual(facts[2]['status'], 'ok')
        self.assertEqual(facts[2]['documents'], docs)
        self.assertEqual(facts[2]['source'], 'RunWise RAG')

    def test_mixed_cross_week(self):
        raw = '{"calls":[{"tool":"statistics"},{"tool":"weather","city":"济南","day":"tomorrow"}]}'
        model_calls = []

        def model_fn(messages, structured=False):
            model_calls.append(structured)
            if structured:
                return raw
            return '综合解释'

        facts_by_call = [
            {'tool': 'statistics', 'total_km': 10.0},
            {'tool': 'statistics', 'total_km': 20.0},
        ]
        reader_query = Mock(side_effect=facts_by_call)
        weather_fetch = FakeWeatherFetch([geocode_payload(), forecast_payload()])
        on_facts = Mock()
        graph = build_graph(build_nodes(
            model_fn,
            build_registry(reader_query, weather_fetch=weather_fetch, retriever=RecordingRetriever([])),
            on_facts,
        ))
        result = graph.invoke(new_turn('比较本周和上周的跑量，查济南明天天气', [], '2026-12-24'))
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['tool_calls'], [
            {'tool': 'statistics', 'start': '2026-12-21', 'end': '2026-12-24'},
            {'tool': 'statistics', 'start': '2026-12-14', 'end': '2026-12-20'},
            {'tool': 'weather', 'city': '济南', 'day': 'tomorrow'},
        ])
        self.assertEqual(reader_query.call_args_list, [
            call(tool='statistics', start='2026-12-21', end='2026-12-24'),
            call(tool='statistics', start='2026-12-14', end='2026-12-20'),
        ])
        self.assertEqual(len(weather_fetch.urls), 2)
        self.assertEqual(model_calls, [True, False])
        on_facts.assert_called_once()
        facts = on_facts.call_args.args[0]
        self.assertEqual(len(facts), 3)
        self.assertEqual(facts[0], facts_by_call[0])
        self.assertEqual(facts[1], facts_by_call[1])
        self.assertEqual(facts[2]['tool'], 'weather')
        self.assertEqual(facts[2]['requested_city'], '济南')
        self.assertEqual(facts[2]['day'], 'tomorrow')
        self.assertEqual(facts[2]['date'], '2026-12-25')

    def test_mixed_budget_rejection(self):
        raw = '{"calls":[{"tool":"statistics"},{"tool":"weather","city":"济南","day":"tomorrow"},{"tool":"rag_search","query":"训练配速"}]}'
        model_fn = Mock(side_effect=[raw, '不应调用'])
        reader_query = Mock()
        weather_fetch = Mock(side_effect=AssertionError('weather must not be called'))
        retriever = Mock()
        retriever.search = Mock(side_effect=AssertionError('retriever must not be called'))
        on_facts = Mock()
        graph = build_graph(build_nodes(
            model_fn,
            build_registry(reader_query, weather_fetch=weather_fetch, retriever=retriever),
            on_facts,
        ))
        result = graph.invoke(new_turn('比较本周和上周的跑量，查济南明天天气，检索训练配速', [], '2026-12-24'))
        self.assertEqual(result['status'], 'error')
        self.assertTrue(result['error'])
        self.assertEqual(result['tool_calls'], [])
        self.assertEqual(result['facts'], [])
        self.assertEqual(model_fn.call_count, 1)
        reader_query.assert_not_called()
        weather_fetch.assert_not_called()
        retriever.search.assert_not_called()
        on_facts.assert_not_called()

    def test_mixed_date_isolation(self):
        today = date(2026, 12, 24)
        stats = '{"calls":[{"tool":"statistics"}]}'
        mixed = '{"calls":[{"tool":"statistics"},{"tool":"weather","city":"济南","day":"tomorrow"}]}'
        mixed_rag = '{"calls":[{"tool":"statistics"},{"tool":"weather","city":"济南","day":"tomorrow"},{"tool":"rag_search","query":"2026-11-01训练配速"}]}'
        planned = m.build_tool_plan(mixed, '统计最近7天跑量，查济南明天天气', today)
        self.assertEqual(planned, [
            {'tool': 'statistics', 'start': '2026-12-18', 'end': '2026-12-24'},
            {'tool': 'weather', 'city': '济南', 'day': 'tomorrow'},
        ])
        planned_rag = m.build_tool_plan(mixed_rag, '统计本周跑量，查济南明天天气，检索2026-11-01训练配速', today)
        self.assertEqual(planned_rag, [
            {'tool': 'statistics', 'start': '2026-12-21', 'end': '2026-12-24'},
            {'tool': 'weather', 'city': '济南', 'day': 'tomorrow'},
            {'tool': 'rag_search', 'query': '2026-11-01训练配速', 'top_k': 3},
        ])
        invalid_cases = [
            ('查济南明天天气并统计跑量', mixed),
            ('统计跑量，查济南明天天气', mixed),
            ('统计本周和最近7天跑量，查济南明天天气', mixed),
            ('统计本周跑量，统计上周跑量，查济南明天天气', mixed),
            ('统计昨天跑量，查济南明天天气', mixed),
            ('统计今天跑量，查济南明天天气', mixed),
            ('统计2026-12-01和本周跑量，查济南明天天气', mixed),
            ('统计本周跑量，查济南明天天气，查训练配速', mixed_rag),
            ('统计本月跑量，查济南明天天气', mixed),
        ]
        for question, raw in invalid_cases:
            with self.subTest(question=question):
                with self.assertRaises(ValueError):
                    m.build_tool_plan(raw, question, today)

    def test_new_plan_invalid_shapes(self):
        today = date(2026, 12, 24)
        question = '统计本周跑量，查济南明天天气，检索训练配速'
        invalid_raws = [
            '{"calls":[{"tool":"weather","city":"济南","day":"today"}],"extra":1}',
            '```json\n{"calls":[{"tool":"statistics"}]}\n```',
            '{"calls":[{"tool":"weather","city":"济南","day":"today","start":"2026-12-24"}]}',
            '{"calls":[{"tool":"weather","day":"today"}]}',
            '{"calls":[{"tool":"weather","city":"济南"}]}',
            '{"calls":[{"tool":"weather","city":"济南","day":"yesterday"}]}',
            '{"calls":[{"tool":"weather","city":123,"day":"today"}]}',
            '{"calls":[{"tool":"weather","city":"","day":"today"}]}',
            '{"calls":[{"tool":"weather","city":"济南,青岛","day":"today"}]}',
            '{"calls":[{"tool":"weather","city":"' + '济南' * 41 + '","day":"today"}]}',
            '{"calls":[{"tool":"rag_search","query":"配速","url":"http://x"}]}',
            '{"calls":[{"tool":"rag_search","top_k":3}]}',
            '{"calls":[{"tool":"rag_search","query":"","top_k":3}]}',
            '{"calls":[{"tool":"rag_search","query":"' + 'x' * 201 + '","top_k":3}]}',
            '{"calls":[{"tool":"rag_search","query":"配\\n速","top_k":3}]}',
            '{"calls":[{"tool":"rag_search","query":"配速","top_k":true}]}',
            '{"calls":[{"tool":"rag_search","query":"配速","top_k":0}]}',
            '{"calls":[{"tool":"rag_search","query":"配速","top_k":6}]}',
            '{"calls":[{"tool":"rag_search","query":"配速","top_k":3.0}]}',
            '{"calls":[{"tool":"rag_search","query":"配速","top_k":"3"}]}',
            '{"calls":[{"tool":"delete"}]}',
            '{"calls":[{"tool":"statistics","start":"2026-12-01","end":"2026-12-20"}]}',
            '{"calls":[{"tool":"activities","start":"2026-12-01","end":"2026-12-20"}]}',
            '{"calls":[{"tool":"profile","limit":5}]}',
            '{"calls":[{"tool":"statistics"},{"tool":"statistics"},{"tool":"statistics"},{"tool":"statistics"}]}',
            '{"calls":[{"tool":"statistics"},{"tool":"weather","city":"济南","day":"tomorrow","extra":1}]}',
            '{"calls":[{"tool":"weather","city":"济南","day":"tomorrow"},{"tool":"delete"}]}',
            '{"calls":[]}',
            '{"calls":{}}',
            '[]',
        ]
        for raw in invalid_raws:
            with self.subTest(raw=raw[:80]):
                with self.assertRaises(ValueError):
                    m.build_tool_plan(raw, question, today)

    def test_new_plan_dedup_and_conflict(self):
        today = date(2026, 12, 24)
        weather_dup = '{"calls":[{"tool":"weather","city":" 济南 ","day":"tomorrow"},{"tool":"weather","city":"济南","day":" tomorrow "}]}'
        self.assertEqual(m.build_tool_plan(weather_dup, '查济南明天天气', today), [
            {'tool': 'weather', 'city': '济南', 'day': 'tomorrow'},
        ])
        rag_dup = '{"calls":[{"tool":"rag_search","query":" 训练配速 "},{"tool":"rag_search","query":"训练配速","top_k":3}]}'
        self.assertEqual(m.build_tool_plan(rag_dup, '检索训练配速', today), [
            {'tool': 'rag_search', 'query': '训练配速', 'top_k': 3},
        ])
        conflicts = [
            ('查济南今天天气', '{"calls":[{"tool":"weather","city":"济南","day":"today"},{"tool":"weather","city":"济南","day":"tomorrow"}]}'),
            ('检索配速', '{"calls":[{"tool":"rag_search","query":"配速","top_k":2},{"tool":"rag_search","query":"配速","top_k":4}]}'),
            ('检索配速', '{"calls":[{"tool":"rag_search","query":"配速"},{"tool":"rag_search","query":"跑量"}]}'),
        ]
        for question, raw in conflicts:
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    m.build_tool_plan(raw, question, today)
        legacy_dup = '{"calls":[{"tool":"statistics"},{"tool":"statistics"}]}'
        self.assertEqual(m.build_tool_plan(legacy_dup, '比较本周和上周', today), [
            {'tool': 'statistics', 'start': '2026-12-21', 'end': '2026-12-24'},
            {'tool': 'statistics', 'start': '2026-12-14', 'end': '2026-12-20'},
        ])
        self.assertEqual(m.build_tool_plan('{"calls":[{"tool":"activities"}]}', '查看本周跑步', today), [
            {'tool': 'activities', 'limit': 5, 'start': '2026-12-21', 'end': '2026-12-24'},
        ])
        self.assertEqual(m.build_tool_plan('{"calls":[{"tool":"profile"}]}', '查看上个月的档案', today), [
            {'tool': 'profile'},
        ])

    def test_weather_day_city_grounding(self):
        today = date(2026, 12, 24)
        valid_traditional = '{"calls":[{"tool":"weather","city":"\u6fdf\u5357","day":"tomorrow"}]}'
        self.assertEqual(m.build_tool_plan(valid_traditional, '查\u6fdf\u5357明天\u5929\u6c23', today), [
            {'tool': 'weather', 'city': '\u6fdf\u5357', 'day': 'tomorrow'},
        ])
        valid_english_city = '{"calls":[{"tool":"weather","city":"new york","day":"tomorrow"}]}'
        self.assertEqual(m.build_tool_plan(valid_english_city, '查New York明天天气', today), [
            {'tool': 'weather', 'city': 'new york', 'day': 'tomorrow'},
        ])
        invalid_cases = [
            ('查明天天气', '{"calls":[{"tool":"weather","city":"济南","day":"tomorrow"}]}'),
            ('查济南昨天天气', '{"calls":[{"tool":"weather","city":"济南","day":"today"}]}'),
            ('查济南前天天气', '{"calls":[{"tool":"weather","city":"济南","day":"today"}]}'),
            ('查济南后天天气', '{"calls":[{"tool":"weather","city":"济南","day":"tomorrow"}]}'),
            ('查济南天气', '{"calls":[{"tool":"weather","city":"济南","day":"tomorrow"}]}'),
            ('查济南今天明天天气', '{"calls":[{"tool":"weather","city":"济南","day":"today"}]}'),
            ('查济南明天天气', '{"calls":[{"tool":"weather","city":"济南","day":"today"}]}'),
            ('查济南今天天气', '{"calls":[{"tool":"weather","city":"济南","day":"tomorrow"}]}'),
            ('查济南2026-12-25天气', '{"calls":[{"tool":"weather","city":"济南","day":"tomorrow"}]}'),
            ('查济南未来3天天气', '{"calls":[{"tool":"weather","city":"济南","day":"tomorrow"}]}'),
            ('查济南和青岛今天天气', '{"calls":[{"tool":"weather","city":"济南","day":"today"}]}'),
            ('查济南、青岛今天天气', '{"calls":[{"tool":"weather","city":"济南","day":"today"}]}'),
            ('查济南以及青岛今天天气', '{"calls":[{"tool":"weather","city":"济南","day":"today"}]}'),
            ('查济南 and 青岛今天天气', '{"calls":[{"tool":"weather","city":"济南","day":"today"}]}'),
            ('查济南今天和明天天气', '{"calls":[{"tool":"weather","city":"济南","day":"today"}]}'),
            ('查济南今天天气，青岛明天天气', '{"calls":[{"tool":"weather","city":"济南","day":"today"}]}'),
            ('查济南天气怎么样', '{"calls":[{"tool":"weather","city":"济南","day":"today"}]}'),
            ('查\u6fdf\u5357昨天\u5929\u6c23', '{"calls":[{"tool":"weather","city":"\u6fdf\u5357","day":"tomorrow"}]}'),
        ]
        for question, raw in invalid_cases:
            with self.subTest(question=question):
                with self.assertRaises(ValueError):
                    m.build_tool_plan(raw, question, today)

    def test_profile_new_tool_no_date(self):
        today = date(2026, 12, 24)
        with patch.object(planner_module, 'date_ranges', side_effect=AssertionError('date_ranges must not be called')) as date_ranges:
            weather_raw = '{"calls":[{"tool":"weather","city":"济南","day":"tomorrow"},{"tool":"profile"}]}'
            self.assertEqual(m.build_tool_plan(weather_raw, '查济南明天天气，查看我的跑者档案', today), [
                {'tool': 'weather', 'city': '济南', 'day': 'tomorrow'},
                {'tool': 'profile'},
            ])
            rag_raw = '{"calls":[{"tool":"rag_search","query":"训练配速"},{"tool":"profile"}]}'
            self.assertEqual(m.build_tool_plan(rag_raw, '检索训练配速，查看我的跑者档案', today), [
                {'tool': 'rag_search', 'query': '训练配速', 'top_k': 3},
                {'tool': 'profile'},
            ])
            profile_first = '{"calls":[{"tool":"profile"},{"tool":"weather","city":"济南","day":"today"}]}'
            self.assertEqual(m.build_tool_plan(profile_first, '查看我的跑者档案，查济南今天天气', today), [
                {'tool': 'profile'},
                {'tool': 'weather', 'city': '济南', 'day': 'today'},
            ])
            date_ranges.assert_not_called()


if __name__ == '__main__':
    unittest.main()
