from contextlib import closing
import hashlib
import json
import math
import sqlite3
from datetime import date, timedelta
from pathlib import Path

def positive(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0

def display(run):
    d, t = run.get('distance_m'), run.get('duration_s')
    result = {k: run.get(k) for k in ('activity_id', 'start_local', 'fit_status')}
    result.update(distance_km=round(d / 1000, 2) if positive(d) else None,
                  duration_seconds=t if positive(t) else None,
                  duration_display=f'{int(t)//3600:02}:{int(t)%3600//60:02}:{int(t)%60:02}' if positive(t) else None,
                  pace_seconds_per_km=round(t * 1000 / d, 2) if positive(d) and positive(t) else None)
    return result

class Reader:
    def __init__(self, folder):
        self.folder = Path(folder).resolve()
    def query(self, tool='activities', start=None, end=None, limit=5):
        if tool not in ('activities', 'statistics', 'status', 'profile'):
            raise ValueError('工具不在只读白名单')
        if tool == 'profile':
            p = self.folder / '跑步训练档案.md'
            return {'profile': p.read_text(encoding='utf-8-sig')[:6000] if p.exists() else None}
        end = date.fromisoformat(end) if end else date.today()
        start = date.fromisoformat(start) if start else end - timedelta(days=27)
        if start > end or (end-start).days > 366:
            raise ValueError('查询范围须为 0 至 366 天')
        limit = int(limit)
        if not 1 <= limit <= 50:
            raise ValueError('limit 须为 1 至 50')
        dbpath = self.folder / 'running.sqlite3'
        with closing(sqlite3.connect(dbpath.as_uri() + '?mode=ro', uri=True)) as db:
            db.execute('PRAGMA query_only=ON')
            rows = db.execute('SELECT summary,fit_status FROM runs WHERE local_date BETWEEN ? AND ?', (str(start),str(end))).fetchall()
            covered = {r[0] for r in db.execute('SELECT day FROM coverage WHERE day BETWEEN ? AND ?', (str(start),str(end)))}
            status = db.execute("SELECT value FROM settings WHERE name='sync'").fetchone()
        runs = [{**json.loads(row[0]), 'fit_status': row[1]} for row in rows]
        runs.sort(key=lambda r:(r.get('start_local') or '',str(r.get('activity_id') or '').zfill(24)), reverse=True)
        result = {'source':'Garmin local database', 'period':{'start':str(start),'end':str(end)},
                  'data_version':hashlib.sha256(json.dumps(runs,sort_keys=True).encode()).hexdigest(),
                  'missing_coverage_days':[str(start+timedelta(days=i)) for i in range((end-start).days+1) if str(start+timedelta(days=i)) not in covered],
                  'note':'未记录不等于休息；覆盖状态不保证原始文件完整；未与手动打卡合并。'}
        if tool == 'status':
            result['sync'] = json.loads(status[0]) if status else None
            result['fit_status_counts'] = {s:sum(r['fit_status']==s for r in runs) for s in {r['fit_status'] for r in runs}}
        elif tool == 'activities':
            result.update(total_records=len(runs), activities=[display(r) for r in runs[:limit]])
        else:
            valid=[r for r in runs if positive(r.get('distance_m')) and positive(r.get('duration_s'))]
            distance=sum(r['distance_m'] for r in valid)
            seconds=sum(r['duration_s'] for r in valid)
            result.update(record_count=len(runs), valid_pairs=len(valid), excluded_records=len(runs)-len(valid),
                          total_km=round(distance/1000,2),total_seconds=round(seconds,2),
                          weighted_pace_seconds_per_km=round(seconds*1000/distance,2) if distance else None,
                          longest_km=max((r['distance_m']/1000 for r in valid),default=None))
        return result
