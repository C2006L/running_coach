import copy
import importlib.util
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, call, patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location('readonly', ROOT / 'scripts/readonly_coach.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

from coach.registry import ToolRegistry, build_registry
from coach.state import new_turn
from coach.workflow import build_nodes, run_turn


class RegistryTests(unittest.TestCase):
    def test_registry_four_tools(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / 'running.sqlite3'
            with closing(sqlite3.connect(p)) as db:
                db.executescript('CREATE TABLE runs(local_date TEXT,summary TEXT,fit_status TEXT); CREATE TABLE coverage(day TEXT); CREATE TABLE settings(name TEXT,value TEXT);')
                for i in range(1, 6):
                    r = {'activity_id': i, 'start_local': f'2026-12-{i:02}T08:00:00', 'distance_m': 1000 * i, 'duration_s': 300 * i}
                    db.execute('INSERT INTO runs VALUES(?,?,?)', (r['start_local'][:10], json.dumps(r), 'missing'))
                db.execute('INSERT INTO settings VALUES(?,?)', ('sync', json.dumps({'last_sync': '2026-12-24'})))
                db.commit()
            (Path(folder) / '跑步训练档案.md').write_text('跑者档案测试', encoding='utf-8')
            reader = m.Reader(folder)
            registry = build_registry(reader.query)
            calls = [
                {'tool': 'activities', 'start': '2026-12-01', 'end': '2026-12-20', 'limit': 5},
                {'tool': 'statistics', 'start': '2026-12-01', 'end': '2026-12-20'},
                {'tool': 'status', 'start': '2026-12-01', 'end': '2026-12-20'},
                {'tool': 'profile'},
            ]
            expected = [
                reader.query('activities', '2026-12-01', '2026-12-20', 5),
                reader.query('statistics', '2026-12-01', '2026-12-20'),
                reader.query('status', '2026-12-01', '2026-12-20'),
                reader.query('profile'),
            ]
            self.assertEqual([registry.execute(c) for c in calls], expected)
            self.assertEqual(registry.execute({'tool': 'profile'}), {'profile': '跑者档案测试'})

    def test_registry_rejects_invalid_call(self):
        fake = Mock(return_value={'ok': True})
        registry = build_registry(fake)
        invalid_calls = [
            {'tool': 'delete', 'start': '2026-12-01', 'end': '2026-12-20'},
            {'tool': 'statistics', 'start': '2026-12-01', 'end': '2026-12-20', 'extra': 1},
            {'tool': 'statistics', 'start': '2026-12-01'},
            {'tool': 'status', 'end': '2026-12-20'},
            {'tool': 'profile', 'limit': 5},
            {'tool': 'activities', 'start': '2026-12-01', 'end': '2026-12-20', 'limit': 0},
            {'tool': 'activities', 'start': '2026-12-01', 'end': '2026-12-20', 'limit': 51},
            {'tool': 'activities', 'start': '2026-12-01', 'end': '2026-12-20', 'limit': True},
            {'tool': 'activities', 'start': '2026-12-01', 'end': '2026-12-20', 'limit': 5.0},
            {'tool': 'activities', 'start': '2026-12-01', 'end': '2026-12-20', 'limit': '5'},
            {'tool': 'statistics', 'start': '2026-12-20', 'end': '2026-12-01'},
            {'tool': 'statistics', 'start': '2026-12-1', 'end': '2026-12-20'},
            {'tool': 'statistics', 'start': '2026-02-30', 'end': '2026-03-01'},
            {'tool': 'statistics', 'start': '2026-01-01', 'end': '2027-01-02'},
            {'tool': 'statistics', 'start': None, 'end': '2026-12-20'},
            'statistics',
        ]
        for invalid in invalid_calls:
            with self.subTest(call=invalid):
                with self.assertRaises(ValueError):
                    registry.execute(invalid)
        fake.assert_not_called()
        with self.assertRaises(ValueError):
            ToolRegistry({'delete': lambda **kwargs: None})
        with self.assertRaises(ValueError):
            ToolRegistry({'activities': 'not-callable'})


class WorkflowTests(unittest.TestCase):
    def test_native_turn_success(self):
        events = []
        fact = {'tool': 'statistics', 'total_km': 12.5}

        class FakeRegistry:
            def execute(self, call_arg):
                events.append(('execute', dict(call_arg)))
                return dict(fact)

        def model_fn(messages, structured=False):
            events.append(('model', structured))
            if structured:
                return '{"calls":[{"tool":"statistics"}]}'
            return '固定解释'

        def on_facts(facts):
            events.append(('facts', list(facts)))

        nodes = build_nodes(model_fn, FakeRegistry(), on_facts)
        wrapped = {}
        for name in ('select_tools', 'validate_plan', 'execute_tools', 'explain'):
            def make(node_name, node_fn):
                def run(state):
                    events.append(('node', node_name))
                    return node_fn(state)
                return run
            wrapped[name] = make(name, nodes[name])
        state = new_turn('统计本周跑量', [], '2026-12-24')
        result = run_turn(state, wrapped)
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['answer'], '固定解释')
        self.assertIsNone(result['error'])
        self.assertEqual(result['tool_calls'], [{'tool': 'statistics', 'start': '2026-12-21', 'end': '2026-12-24'}])
        self.assertEqual(result['facts'], [fact])
        self.assertEqual([e[1] for e in events if e[0] == 'node'], ['select_tools', 'validate_plan', 'execute_tools', 'explain'])
        self.assertEqual(len([e for e in events if e[0] == 'model' and e[1] is True]), 1)
        self.assertEqual(len([e for e in events if e[0] == 'model' and e[1] is False]), 1)
        self.assertEqual(len([e for e in events if e[0] == 'execute']), 1)
        self.assertEqual(len([e for e in events if e[0] == 'facts']), 1)
        facts_index = next(i for i, e in enumerate(events) if e == ('facts', [fact]))
        second_model_index = next(i for i, e in enumerate(events) if e == ('model', False))
        self.assertLess(facts_index, second_model_index)

    def test_native_turn_invalid_plan(self):
        for raw in ('[]', '{"calls":[{"tool":"statistics"},{"tool":"delete"}]}'):
            with self.subTest(raw=raw):
                events = []
                model_fn = Mock(side_effect=[raw])
                registry = Mock()
                on_facts = Mock()
                nodes = build_nodes(model_fn, registry, on_facts)
                state = new_turn('本周跑量', [], '2026-12-24')
                result = run_turn(state, nodes)
                self.assertEqual(result['status'], 'error')
                self.assertTrue(result['error'])
                self.assertEqual(result['tool_calls'], [])
                self.assertEqual(result['facts'], [])
                self.assertIsNone(result['answer'])
                self.assertEqual(model_fn.call_count, 1)
                self.assertTrue(model_fn.call_args.args[1])
                registry.execute.assert_not_called()
                on_facts.assert_not_called()

    def test_native_turn_explanation_failure_keeps_facts(self):
        fact = {'tool': 'statistics', 'total_km': 8.0}
        model_fn = Mock(side_effect=['{"calls":[{"tool":"statistics"}]}', ValueError('解释失败')])
        registry = Mock()
        registry.execute.return_value = fact
        on_facts = Mock()
        nodes = build_nodes(model_fn, registry, on_facts)
        state = new_turn('统计本周跑量', [], '2026-12-24')
        result = run_turn(state, nodes)
        self.assertEqual(result['status'], 'error')
        self.assertEqual(result['error'], '解释失败')
        self.assertEqual(result['facts'], [fact])
        self.assertEqual(result['tool_calls'], [{'tool': 'statistics', 'start': '2026-12-21', 'end': '2026-12-24'}])
        self.assertIsNone(result['answer'])
        on_facts.assert_called_once_with([fact])
        self.assertEqual(model_fn.call_count, 2)

    def test_native_turn_legacy_query_failure(self):
        first_fact = {'tool': 'statistics', 'total_km': 5.0}
        registry = Mock()
        registry.execute.side_effect = [first_fact, ValueError('查询失败')]
        model_fn = Mock(side_effect=['{"calls":[{"tool":"statistics"},{"tool":"activities"}]}', '不应调用'])
        on_facts = Mock()
        nodes = build_nodes(model_fn, registry, on_facts)
        state = new_turn('查看本周训练', [], '2026-12-24')
        result = run_turn(state, nodes)
        self.assertEqual(result['status'], 'error')
        self.assertIn('查询失败', result['error'])
        self.assertEqual(result['facts'], [first_fact])
        self.assertEqual(model_fn.call_count, 1)
        self.assertEqual(registry.execute.call_count, 2)
        on_facts.assert_not_called()
        self.assertIsNone(result['answer'])

    def test_turn_state_isolation(self):
        history = ['旧问题']
        first = new_turn('问题一', history, '2026-12-24')
        second = new_turn('问题二', history, '2026-12-24')
        history.append('后来追加')
        self.assertEqual(first['history'], ['旧问题'])
        self.assertEqual(second['history'], ['旧问题'])
        self.assertIsNot(first['history'], second['history'])
        self.assertIsNot(first['facts'], second['facts'])
        self.assertIsNot(first['tool_calls'], second['tool_calls'])
        snapshot = copy.deepcopy(first)

        def make_nodes(value, answer):
            model_fn = Mock(side_effect=['{"calls":[{"tool":"statistics"}]}', answer])
            registry = Mock()
            registry.execute.return_value = {'tool': 'statistics', 'value': value}
            return build_nodes(model_fn, registry, Mock())

        result_first = run_turn(first, make_nodes(1, '答一'))
        result_second = run_turn(second, make_nodes(2, '答二'))
        self.assertEqual(first, snapshot)
        self.assertEqual(result_first['facts'], [{'tool': 'statistics', 'value': 1}])
        self.assertEqual(result_second['facts'], [{'tool': 'statistics', 'value': 2}])
        self.assertEqual(result_first['status'], 'ok')
        self.assertEqual(result_second['status'], 'ok')
        self.assertIsNot(result_first['facts'], result_second['facts'])
        self.assertIsNot(result_first['tool_calls'], result_second['tool_calls'])
        self.assertIsNot(result_first['history'], result_second['history'])

    def test_compat_import_and_direct_mode(self):
        for name in ('Reader', 'display', 'positive', 'date_ranges', 'build_tool_plan', 'model', 'date', 'ROOT', 'main'):
            self.assertTrue(hasattr(m, name), name)
        self.assertEqual(m.ROOT, ROOT)
        payload = {'period': {'start': '2026-12-01', 'end': '2026-12-20'}, 'total_km': 12.3}
        out = io.StringIO()
        with (
            patch.object(m, 'model') as model_mock,
            patch.object(m.Reader, 'query', return_value=payload) as query_mock,
            patch.object(m, 'build_registry', side_effect=AssertionError('direct mode must not build workflow')),
            patch('sys.argv', ['readonly_coach.py', '--tool', 'statistics', '--start', '2026-12-01', '--end', '2026-12-20']),
            redirect_stdout(out),
        ):
            m.main()
        model_mock.assert_not_called()
        self.assertEqual(query_mock.call_count, 1)
        self.assertEqual(query_mock.call_args, call('statistics', '2026-12-01', '2026-12-20', 5))
        self.assertEqual(out.getvalue(), json.dumps(payload, ensure_ascii=False, indent=2) + '\n')


if __name__ == '__main__':
    unittest.main()
