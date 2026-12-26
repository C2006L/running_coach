from contextlib import closing
import hashlib, importlib.util, json, sqlite3, tempfile, unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location('readonly',Path(__file__).resolve().parents[1]/'scripts/readonly_coach.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class ReadonlyTests(unittest.TestCase):
 def test_dates(self):
  from datetime import date
  self.assertEqual(m.date_ranges('比较本周和上周',date(2026,12,24)),[('2026-12-21','2026-12-24'),('2026-12-14','2026-12-20')])
  self.assertEqual(m.date_ranges('最近五次',date(2026,12,24)),[('2026-11-27','2026-12-24')])
  self.assertEqual(m.date_ranges('最近7天',date(2026,1,2)),[('2025-12-27','2026-01-02')])
 def test_explicit_dates_adjacent_to_chinese(self):
  from datetime import date
  today=date(2026,12,24)
  for question in ('从2026-12-01到2026-12-20', '\u5f9e2026-12-01到2026-12-20'):
   with self.subTest(question=question):
    self.assertEqual(m.date_ranges(question,today),[('2026-12-01','2026-12-20')])
  self.assertEqual(m.date_ranges('查看2026-12-01的记录',today),[('2026-12-01','2026-12-01')])
 def test_traditional_week_aliases(self):
  from datetime import date
  today=date(2026,12,24)
  self.assertEqual(m.date_ranges('比\u8f03\u9019\u9031和上\u9031',today),[('2026-12-21','2026-12-24'),('2026-12-14','2026-12-20')])
 def test_invalid_explicit_ranges(self):
  from datetime import date
  for question in ('从2026-12-20到2026-12-01', '从2026-02-30到2026-03-01', '从2026-12-01到2026-12-2'):
   with self.subTest(question=question):
    with self.assertRaises(ValueError):m.date_ranges(question,date(2026,12,24))
 def test_recent_day_bounds(self):
  from datetime import date
  today=date(2026,12,24)
  for question in ('最近0天','最近367天','最近1000天'):
   with self.subTest(question=question):
    with self.assertRaises(ValueError):m.date_ranges(question,today)
  self.assertEqual(m.date_ranges('最近1天',today),[('2026-12-24','2026-12-24')])
  self.assertEqual(m.date_ranges('最近366天',today),[('2025-12-24','2026-12-24')])
 def test_units(self):
  r=m.display({'distance_m':10465.5,'duration_s':2787.03})
  self.assertEqual(r['distance_km'],10.47);self.assertEqual(r['duration_display'],'00:46:27')
  self.assertIsNone(m.display({'distance_m':0,'duration_s':None})['pace_seconds_per_km'])
 def test_queries_and_no_mutation(self):
  with tempfile.TemporaryDirectory() as folder:
   p=Path(folder)/'running.sqlite3'
   with closing(sqlite3.connect(p)) as db:
    db.executescript('CREATE TABLE runs(local_date TEXT,summary TEXT,fit_status TEXT); CREATE TABLE coverage(day TEXT); CREATE TABLE settings(name TEXT,value TEXT);')
    for i in range(1,21):
     r={'activity_id':i,'start_local':f'2026-12-{i:02}T08:00:00','distance_m':1000*i,'duration_s':300*i}
     db.execute('INSERT INTO runs VALUES(?,?,?)',(r['start_local'][:10],json.dumps(r),'missing'))
    db.execute('INSERT INTO runs VALUES(?,?,?)',('2026-12-20',json.dumps({'activity_id':21,'start_local':'2026-12-20T09:00:00','distance_m':None,'duration_s':20}),'missing'))
    db.commit()
   before=hashlib.sha256(p.read_bytes()).hexdigest();reader=m.Reader(folder)
   result=reader.query('activities','2026-12-01','2026-12-20')
   self.assertEqual([r['activity_id'] for r in result['activities']],[21,20,19,18,17])
   stats=reader.query('statistics','2026-12-01','2026-12-20')
   self.assertEqual(stats['excluded_records'],1);self.assertEqual(stats['weighted_pace_seconds_per_km'],300)
   self.assertEqual(len(stats['missing_coverage_days']),20)
   self.assertEqual(before,hashlib.sha256(p.read_bytes()).hexdigest())
   with self.assertRaises(ValueError):reader.query('delete')
   with self.assertRaises(ValueError):reader.query('activities','2026-12-20','2026-12-01')
 def test_missing_db_not_created(self):
  with tempfile.TemporaryDirectory() as folder:
   with self.assertRaises(sqlite3.OperationalError):m.Reader(folder).query()
   self.assertFalse((Path(folder)/'running.sqlite3').exists())
 def test_plan_cross_week_dedup(self):
  from datetime import date
  today=date(2026,12,24)
  single=json.dumps({'calls':[{'tool':'statistics'}]})
  self.assertEqual(m.build_tool_plan(single,'统计本周跑量',today),[{'tool':'statistics','start':'2026-12-21','end':'2026-12-24'}])
  expected=[{'tool':'statistics','start':'2026-12-21','end':'2026-12-24'},{'tool':'statistics','start':'2026-12-14','end':'2026-12-20'}]
  self.assertEqual(m.build_tool_plan(single,'比较本周和上周的跑量',today),expected)
  duplicate=json.dumps({'calls':[{'tool':'statistics'},{'tool':'statistics'}]})
  self.assertEqual(m.build_tool_plan(duplicate,'比较本周和上周的跑量',today),expected)
 def test_plan_activities_limit(self):
  from datetime import date
  today=date(2026,12,24)
  def plan(calls):
   return m.build_tool_plan(json.dumps({'calls':calls}),'查看本周跑步',today)
  self.assertEqual(plan([{'tool':'activities'}]),[{'tool':'activities','limit':5,'start':'2026-12-21','end':'2026-12-24'}])
  self.assertEqual(plan([{'tool':'activities','limit':5},{'tool':'activities'}]),[{'tool':'activities','limit':5,'start':'2026-12-21','end':'2026-12-24'}])
  for limit in (1,50):
   with self.subTest(limit=limit):
    self.assertEqual(plan([{'tool':'activities','limit':limit}]),[{'tool':'activities','limit':limit,'start':'2026-12-21','end':'2026-12-24'}])
  with self.assertRaises(ValueError):plan([{'tool':'activities','limit':5},{'tool':'activities','limit':10}])
  for limit in (0,51,True,5.0,'5',None):
   with self.subTest(limit=limit):
    with self.assertRaises(ValueError):plan([{'tool':'activities','limit':limit}])
 def test_plan_tool_parameters(self):
  from datetime import date
  today=date(2026,12,24)
  for call in ({'tool':'statistics','limit':5},{'tool':'statistics','start':'2026-12-01'},{'tool':'statistics','end':'2026-12-20'},{'tool':'statistics','extra':1},{'tool':'status','limit':5},{'tool':'profile','start':'2026-12-01'},{'tool':'activities','start':'2026-12-01'}):
   with self.subTest(call=call):
    with self.assertRaises(ValueError):m.build_tool_plan(json.dumps({'calls':[call]}),'本周训练',today)
 def test_plan_profile_independent_of_dates(self):
  from datetime import date
  today=date(2026,12,24)
  self.assertEqual(m.build_tool_plan(json.dumps({'calls':[{'tool':'profile'}]}),'查看上个月的跑者档案',today),[{'tool':'profile'}])
  self.assertEqual(m.build_tool_plan(json.dumps({'calls':[{'tool':'profile'},{'tool':'profile'}]}),'查看上个月的跑者档案',today),[{'tool':'profile'}])
  calls=m.build_tool_plan(json.dumps({'calls':[{'tool':'statistics'},{'tool':'profile'}]}),'比较本周和上周',today)
  self.assertEqual(calls,[{'tool':'statistics','start':'2026-12-21','end':'2026-12-24'},{'tool':'statistics','start':'2026-12-14','end':'2026-12-20'},{'tool':'profile'}])
 def test_plan_tool_and_range_boundaries(self):
  from datetime import date
  today=date(2026,12,24)
  def plan(calls,question):
   return m.build_tool_plan(json.dumps({'calls':calls}),question,today)
  self.assertEqual(plan([{'tool':'statistics'},{'tool':'activities'}],'查看本周训练'),[
   {'tool':'statistics','start':'2026-12-21','end':'2026-12-24'},
   {'tool':'activities','limit':5,'start':'2026-12-21','end':'2026-12-24'}])
  self.assertEqual(plan([{'tool':'status'},{'tool':'statistics'}],'查看本周训练'),[
   {'tool':'status','start':'2026-12-21','end':'2026-12-24'},
   {'tool':'statistics','start':'2026-12-21','end':'2026-12-24'}])
  self.assertEqual(len(plan([{'tool':'statistics'},{'tool':'status'},{'tool':'activities'}],'查看本周训练')),3)
  for calls in ([{'tool':'statistics'},{'tool':'activities'}],
                [{'tool':'statistics'},{'tool':'activities'},{'tool':'status'},{'tool':'profile'}],
                [{'tool':'statistics'}]*4):
   with self.subTest(calls=calls):
    with self.assertRaises(ValueError):plan(calls,'比较本周和上周')
 def test_plan_invalid_json_and_shapes(self):
  from datetime import date
  today=date(2026,12,24)
  for raw in ('not-json','[]','null','"x"','1','{}','{"calls":{},"extra":1}','{"calls":{}}','{"calls":[]}','{"calls":[{"tool":"statistics"}],"extra":1}','{"calls":[{"tool":"delete"}]}','{"calls":[{}]}','{"calls":[{"tool":null}]}','{"calls":[{"tool":["statistics"]}]}','{"calls":["statistics"]}','{"calls":[{"tool":"statistics"},{"tool":"statistics"},{"tool":"statistics"},{"tool":"statistics"}]}'):
   with self.subTest(raw=raw):
    with self.assertRaises(ValueError):m.build_tool_plan(raw,'本周训练',today)
  for raw in (None,['statistics'],{'calls':[{'tool':'statistics'}]}):
   with self.subTest(raw=raw):
    with self.assertRaises(ValueError):m.build_tool_plan(raw,'本周训练',today)
 def test_plan_date_range_boundaries(self):
  from datetime import date
  today=date(2026,12,24)
  stats=json.dumps({'calls':[{'tool':'statistics'}]})
  self.assertEqual(m.build_tool_plan(stats,'从2026-01-01到2027-01-01',today),[{'tool':'statistics','start':'2026-01-01','end':'2027-01-01'}])
  with self.assertRaises(ValueError):m.build_tool_plan(stats,'从2026-01-01到2027-01-02',today)
  for question in ('从2026-12-20到2026-12-01','从2026-12-01到2026-12-2','最近0天','最近367天','从2026-02-30到2026-03-01','上个月'):
   with self.subTest(question=question):
    with self.assertRaises(ValueError):m.build_tool_plan(stats,question,today)
def fixed_date_class():
 from datetime import date as real_date
 class FixedDate(real_date):
  @classmethod
  def today(cls):return cls(2026,12,24)
 return FixedDate
class MainFlowTests(unittest.TestCase):
 def test_cross_week_normal_path(self):
  import io
  from contextlib import redirect_stdout
  from unittest.mock import call, patch
  fake={'period':{'start':'2026-12-21','end':'2026-12-24'}}
  out=io.StringIO()
  with (
   patch.object(m,'date',fixed_date_class()),
   patch.object(m,'model',side_effect=['{"calls":[{"tool":"statistics"},{"tool":"statistics"}]}','固定测试解释']) as model,
   patch.object(m.Reader,'query',return_value=fake) as query,
   patch('builtins.input',side_effect=['比较本周和上周的跑量','/exit']),
   patch('sys.argv',['readonly_coach.py']),
   redirect_stdout(out),
  ):
   m.main()
  self.assertEqual(query.call_count,2)
  self.assertEqual(query.call_args_list,[call(tool='statistics',start='2026-12-21',end='2026-12-24'),call(tool='statistics',start='2026-12-14',end='2026-12-20')])
  self.assertEqual(model.call_count,2)
  text=out.getvalue()
  self.assertIn('程序核验事实',text)
  self.assertIn('固定测试解释',text)
 def test_invalid_model_output_stops_before_query(self):
  import io
  from contextlib import redirect_stdout
  from unittest.mock import patch
  for raw in ('[]','{"calls":[{"tool":"statistics"},{"tool":"delete"}]}'):
   with self.subTest(raw=raw):
    out=io.StringIO()
    with (
     patch.object(m,'date',fixed_date_class()),
     patch.object(m,'model',return_value=raw) as model,
     patch.object(m.Reader,'query') as query,
     patch('builtins.input',side_effect=['本周跑量','/exit']),
     patch('sys.argv',['readonly_coach.py']),
     redirect_stdout(out),
    ):
     m.main()
    self.assertEqual(query.call_count,0)
    self.assertEqual(model.call_count,1)
    self.assertIn('本次查询未完成',out.getvalue())
 def test_direct_tool_mode_without_model(self):
  import io
  from contextlib import redirect_stdout
  from unittest.mock import call, patch
  payload={'period':{'start':'2026-12-01','end':'2026-12-20'},'total_km':12.3}
  out=io.StringIO()
  with (
   patch.object(m,'model') as model,
   patch.object(m.Reader,'query',return_value=payload) as query,
   patch('sys.argv',['readonly_coach.py','--tool','statistics','--start','2026-12-01','--end','2026-12-20']),
   redirect_stdout(out),
  ):
   m.main()
  model.assert_not_called()
  self.assertEqual(query.call_count,1)
  self.assertEqual(query.call_args,call('statistics','2026-12-01','2026-12-20',5))
  self.assertEqual(out.getvalue(),json.dumps(payload,ensure_ascii=False,indent=2)+'\n')
if __name__=='__main__':unittest.main()
