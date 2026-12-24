"""監視履歴DBから、管理画面で比較できる日単位の観測結果を返す。"""
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo


def monitor_timeline(history):
    path = Path(history) / 'analytics-history.sqlite3'
    if not path.is_file():
        return {'status': 'not_configured', 'days': [], 'latest': None}
    days = {}
    latest = None
    try:
        with sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5) as database:
            records = database.execute("SELECT payload_json FROM monitor_snapshots WHERE kind='monitor' ORDER BY record_key").fetchall()
        for (payload,) in records:
            try:
                record = json.loads(payload)
                timestamp = datetime.fromisoformat(record['date']).astimezone(ZoneInfo('Asia/Tokyo'))
                checks = record['checks']
                if not isinstance(checks, list):
                    continue
                observed = Counter(item['status'] for item in checks if isinstance(item, dict) and isinstance(item.get('status'), str))
                day = timestamp.date().isoformat()
                target = days.setdefault(day, {'date': day, 'runs': 0, 'failed_runs': 0, 'warning_runs': 0, 'pending_runs': 0})
                target['runs'] += 1
                target['failed_runs'] += bool(observed['fail'])
                target['warning_runs'] += bool(observed['warning'])
                target['pending_runs'] += bool(observed['pending'])
                if latest is None or timestamp.isoformat() > latest['checked_at']:
                    latest = {'checked_at': timestamp.isoformat(), 'checks': [
                        {'label': str(item.get('label', ''))[:120], 'status': str(item.get('status', ''))[:24], 'detail': str(item.get('detail', ''))[:280],
                         **{key: str(item[key])[:40] for key in ('reason', 'evidence_at') if item.get(key)}}
                        for item in checks if isinstance(item, dict)]}
            except (KeyError, TypeError, ValueError):
                continue
    except sqlite3.Error:
        return {'status': 'unavailable', 'days': [], 'latest': None}
    return {'status': 'ready', 'days': list(days.values()), 'latest': latest}

if __name__ == '__main__':
    import sys
    print(json.dumps(monitor_timeline(Path(sys.argv[1])), ensure_ascii=False))
