#!/usr/bin/env python3
"""監視・分析の記録をSQLiteに日ごとに蓄積する。

定義（何を・どこから・どの頻度で監視するか）は knowledge/monitoring/ にGitで管理し、値は公開リポジトリに
入れないよう knowledge/local/analytics-history.sqlite3 に保存する。このファイルは analytics_history.py
（収集時に原本の要約を保存する層）と共有し、ここでは監視定義に沿って項目別に引ける表を作る。表名は重ならない。
スキーマは Cloudflare D1 と同じSQLite構文。取得できなかった日は行を作らず、0と未取得を混同しない。
同じ内容のファイルは二度取り込まない。
"""

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
from zoneinfo import ZoneInfo

from recommendation_rows import merge_recommendations

ROOT = Path(__file__).resolve().parents[2]
JST = ZoneInfo('Asia/Tokyo')
DATABASE = 'analytics-history.sqlite3'
IDENT = re.compile(r'^[a-z_]+$')
JOBS = (('collection', 'collection/*.json'), ('reading', 'readings/*/status.json'),
        ('improvement', 'improvements/*/status.json'), ('aio', 'aio/*/status.json'), ('release', 'releases/*.json'))
SEARCH = {'overall': 'search', 'generativeAi': 'ai_search'}
ERRORS = (ValueError, KeyError, TypeError, IndexError, AttributeError)


def paths(root):
    root = Path(root)
    return root / 'knowledge/local', root / 'knowledge/monitoring'


def connect(root=ROOT):
    history, definitions = paths(root)
    history.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = history / DATABASE
    created = not path.exists()
    db = sqlite3.connect(path, timeout=10)
    if created:
        path.chmod(0o600)
    db.executescript((definitions / 'schema.sql').read_text(encoding='utf-8'))
    return db


def digest(*files):
    value = hashlib.sha256()
    for file in files:
        value.update(file.name.encode() + b'\0' + (file.read_bytes() if file.is_file() else b''))
    return value.hexdigest()


def fresh(db, label, value):
    row = db.execute('SELECT digest FROM ingested_files WHERE path = ?', (label,)).fetchone()
    return not row or row[0] != value


def valid(data, day):
    return isinstance(data, dict) and data.get('date') == day and not data.get('limited')


def put_metric(db, day, source, metric, value):
    db.execute('INSERT OR REPLACE INTO daily_metrics VALUES (?, ?, ?, ?)', (day, source, metric, value))


def ga4(db, day, data):
    db.execute("DELETE FROM daily_metrics WHERE day = ? AND source = 'ga4'", (day,))
    db.execute('DELETE FROM traffic_sources WHERE day = ?', (day,))
    if not valid(data, day):
        return
    key = day.replace('-', '')
    put_metric(db, day, 'ga4', 'sessions', sum(metrics[0] for dims, metrics in data.get('totals', []) if dims[0] == key))
    put_metric(db, day, 'ga4', 'views', sum(metrics[0] for _, metrics in data['pages']))
    sources = {}
    for dims, metrics in data['sources']:
        name = (dims[0], dims[1] if len(dims) > 1 else '')
        sources[name] = sources.get(name, 0) + metrics[0]
    db.executemany('INSERT INTO traffic_sources VALUES (?, ?, ?, ?)',
                   [(day, source, medium, count) for (source, medium), count in sources.items()])


def search(db, day, scope, data):
    source = SEARCH[scope]
    db.execute('DELETE FROM daily_metrics WHERE day = ? AND source = ?', (day, source))
    db.execute('DELETE FROM search_pages WHERE day = ? AND scope = ?', (day, scope))
    if not valid(data, day):
        return
    rows = data['rows']
    put_metric(db, day, source, 'impressions', sum(values[0] for values in rows.values()))
    put_metric(db, day, source, 'clicks', sum(values[1] for values in rows.values()))
    db.executemany('INSERT INTO search_pages VALUES (?, ?, ?, ?, ?)',
                   [(day, scope, page, values[0], values[1]) for page, values in rows.items()])


def queries(db, day, data):
    db.execute('DELETE FROM search_queries WHERE day = ?', (day,))
    if not valid(data, day):
        return
    db.executemany('INSERT INTO search_queries VALUES (?, ?, ?, ?, ?)',
                   [(day, page, query, values[0], values[1])
                    for page, grouped in data['rows'].items() for query, values in grouped.items()])


def job(db, kind, key, data):
    if kind == 'collection':
        state = 'ok' if data.get('exit_code') == 0 else 'failed'
    else:
        state = str(data['status'])
    db.execute('INSERT OR REPLACE INTO job_runs VALUES (?, ?, ?, ?, ?)',
               (kind, key, state, str(data.get('detail', '')), json.dumps(data, ensure_ascii=False, sort_keys=True)))


def recommendations(db, day, data):
    # 過去の記録には同じ施策IDのAI別観測が複数行ある。元JSONはそのまま保持し、DBの施策単位で統合する。
    rows = merge_recommendations(dict(item) for item in data['recommendations'])
    for rank, row in enumerate(rows, 1):
        if 'priority_rank' in row:
            row['priority_rank'] = rank
    db.execute('DELETE FROM recommendations WHERE generated_on = ?', (day,))
    db.executemany('INSERT INTO recommendations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)', [
        (day, rank, item['id'], item['area'], item['title'], item.get('priority'), item['effort'], item['automation'],
         json.dumps(item, ensure_ascii=False, sort_keys=True))
        for rank, item in enumerate(rows, 1)])


def checks(db, checked_at, items):
    rows = [(checked_at, item['key'], item['label'], item['status'], item['detail']) for item in items]
    db.executemany('INSERT OR IGNORE INTO monitor_checks VALUES (?, ?, ?, ?, ?)', rows)


def monitor(db, file):
    """~/.senpai-lab の30分ごとの点検履歴。正常な行は取り込み、壊れた行の番号を返す。"""
    broken = []
    for number, line in enumerate(file.read_text(encoding='utf-8').splitlines(), 1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
            checks(db, entry['checked_at'], entry['checks'])
        except ERRORS:
            broken.append(number)
    return broken


def load(file):
    return json.loads(file.read_text(encoding='utf-8')) if file.is_file() else None


def review(db, run):
    meta = load(run / 'run.json')
    checks = load(run / 'verify' / 'checks.json') or {}
    gaps = checks.get('gaps') or {}
    db.execute('INSERT OR REPLACE INTO review_runs VALUES (?, ?, ?, ?, ?, ?)',
               (meta['stamp'], meta['created'], meta['files'],
                None if 'tests_ok' not in checks else int(bool(checks['tests_ok'])), gaps.get('verdict'),
                len(gaps['missing']) if 'missing' in gaps else None))
    db.execute('DELETE FROM review_findings WHERE stamp = ?', (meta['stamp'],))
    for agent in ('claude', 'codex', 'grok'):
        result = load(run / 'review' / agent / 'result.json') or {}
        db.executemany('INSERT OR REPLACE INTO review_findings VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)', [
            (meta['stamp'], agent, item['id'], item['severity'], item['category'], item['file'], int(item['line']),
             item['problem'], item['fix']) for item in result.get('findings', [])])
    db.execute('DELETE FROM review_tasks WHERE stamp = ?', (meta['stamp'],))
    db.executemany('INSERT INTO review_tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?)', [
        (meta['stamp'], task['id'], task['title'], task['severity'], task['decision'], task['assignee'],
         json.dumps(task['files'], ensure_ascii=False), json.dumps(task['sources']))
        for task in load(run / 'tasks.json') or []])


def units(history, monitor_file):
    """取り込み単位（ラベル・対象ファイル・処理）を列挙する。"""
    for folder in sorted((history / 'daily').glob('????-??-??')):
        day = folder.name
        for name, handler in (('ga4', lambda db, data, day=day: ga4(db, day, data)),
                              ('overall', lambda db, data, day=day: search(db, day, 'overall', data)),
                              ('generativeAi', lambda db, data, day=day: search(db, day, 'generativeAi', data)),
                              ('queries', lambda db, data, day=day: queries(db, day, data))):
            file = folder / f'{name}.json'
            if file.is_file():
                yield f'daily/{day}/{name}.json', [file], lambda db, file=file, handler=handler: handler(db, load(file))
    for kind, pattern in JOBS:
        for file in sorted(history.glob(pattern)):
            key = file.stem if file.name != 'status.json' else file.parent.name
            yield (str(file.relative_to(history)), [file],
                   lambda db, kind=kind, key=key, file=file: job(db, kind, key, load(file)))
    for file in sorted(history.glob('monitor/*.json')):
        yield (str(file.relative_to(history)), [file],
               lambda db, file=file: checks(db, load(file)['date'], load(file)['checks']))
    for file in sorted(history.glob('insights/????-??-??.json')):
        yield (str(file.relative_to(history)), [file],
               lambda db, file=file: recommendations(db, file.stem, load(file)))
    for run in sorted((history / 'cross-review').glob('*/run.json')):
        run = run.parent
        files = [run / 'run.json', run / 'tasks.json', run / 'verify' / 'checks.json',
                 *(run / 'review' / agent / 'result.json' for agent in ('claude', 'codex', 'grok'))]
        yield f'cross-review/{run.name}', files, lambda db, run=run: review(db, run)
    if monitor_file and monitor_file.is_file():
        yield 'monitoring/history.jsonl', [monitor_file], lambda db, file=monitor_file: monitor(db, file)


def ingest(root=ROOT, monitor_file=None):
    if monitor_file is None:
        monitor_file = Path.home() / '.senpai-lab/monitoring/history.jsonl'
    history, _ = paths(root)
    db = connect(root)
    # partial: 正常な部分は取り込んだが、壊れた行が残る単位。取り込み済みにせず、次回も再処理する。
    counts = {'imported': 0, 'unchanged': 0, 'skipped': [], 'partial': []}
    try:
        for label, files, handler in units(history, monitor_file):
            value = digest(*files)
            if not fresh(db, label, value):
                counts['unchanged'] += 1
                continue
            db.execute('SAVEPOINT unit')
            try:
                broken = handler(db)
            except ERRORS + (OSError,):
                db.execute('ROLLBACK TO unit')
                counts['skipped'].append(label)
            else:
                if broken:
                    counts['partial'].append({'label': label, 'lines': broken})
                    db.execute('RELEASE unit')
                    continue
                db.execute('INSERT OR REPLACE INTO ingested_files VALUES (?, ?, ?)',
                           (label, value, datetime.now(JST).isoformat(timespec='seconds')))
                counts['imported'] += 1
            db.execute('RELEASE unit')
        db.commit()
    finally:
        db.close()
    return counts


def summary(root=ROOT):
    """定義ごとの最新の記録日・件数・最新値。定義にない表や列は読まない。"""
    _, definitions = paths(root)
    catalog = json.loads((definitions / 'catalog.json').read_text(encoding='utf-8'))
    db = connect(root)
    rows = []
    try:
        for item in catalog['items']:
            names = [item['table'], item['time'], *item['filter']]
            if not all(IDENT.match(name) for name in names):
                raise ValueError(f"監視定義の名前が不正です: {item['key']}")
            where = ' AND '.join(f'{column} = ?' for column in item['filter']) or '1 = 1'
            params = list(item['filter'].values())
            latest, count = db.execute(f"SELECT MAX({item['time']}), COUNT(*) FROM {item['table']} WHERE {where}",
                                       params).fetchone()
            value = None
            if item['table'] == 'daily_metrics' and latest:
                value = db.execute(f'SELECT value FROM daily_metrics WHERE {where} AND day = ?',
                                   [*params, latest]).fetchone()[0]
            rows.append({'key': item['key'], 'label': item['label'], 'group': item['group'], 'cadence': item['cadence'],
                         'latest': latest, 'count': count, 'value': value})
    finally:
        db.close()
    return rows


def render(rows):
    lines = ['| 区分 | 項目 | 頻度 | 最新の記録 | 件数 | 最新値 |', '|---|---|---|---|---|---|']
    for row in rows:
        value = '' if row['value'] is None else f"{row['value']:g}"
        lines.append(f"| {row['group']} | {row['label']} | {row['cadence']} | {row['latest'] or '記録なし'} | "
                     f"{row['count']} | {value} |")
    return '\n'.join(lines)


def main(argv=None, root=ROOT, monitor_file=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('ingest', 'summary'))
    args = parser.parse_args(argv)
    code = 0
    if args.command == 'ingest':
        counts = ingest(root, monitor_file)
        print(f"取り込み {counts['imported']}件・変更なし {counts['unchanged']}件"
              + (f"・読めない記録 {len(counts['skipped'])}件: {', '.join(counts['skipped'])}" if counts['skipped'] else '')
              + ''.join(f"・読めない行 {len(item['lines'])}件: {item['label']}（{', '.join(map(str, item['lines']))}行目）"
                        for item in counts['partial']))
        if counts['skipped'] or counts['partial']:
            code = 1
    print(render(summary(root)))
    return code


if __name__ == '__main__':
    sys.exit(main())
