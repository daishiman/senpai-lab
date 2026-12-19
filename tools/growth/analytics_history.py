"""非公開の分析・監視履歴を冪等にSQLiteへ蓄積する。"""

from datetime import datetime, timezone
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3


SCHEMA_VERSION = 1
D1_BINDING = 'ANALYTICS_HISTORY_DB'
MONITOR_PATHS = (
    ('collection', 'collection/*.json'),
    ('monitor', 'monitor/*.json'),
    ('aio', 'aio/*/status.json'),
    ('readings', 'readings/*/status.json'),
    ('improvements', 'improvements/*/status.json'),
    ('releases', 'releases/*.json'),
    ('effects', 'effects/*/*.json'),
    ('insights', 'insights/*/ai.json'),
)
STATUS_KEYS = (
    'date', 'origin', 'status', 'detail', 'exit_code', 'admin_sync', 'configured', 'opportunities',
    'insights', 'recorded_at', 'path', 'next_evaluation', 'checks', 'sources', 'ai_enabled',
    'auto_reload_off_confirmed', 'scope', 'baseline_rate', 'observed_rate', 'difference', 'views',
    'observation_end', 'release', 'updated_at',
)


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',', ':'))


def _now():
    return datetime.now(timezone.utc).isoformat()


def _connect(history):
    history = Path(history)
    history.mkdir(parents=True, exist_ok=True, mode=0o700)
    history.chmod(0o700)
    path = history / 'analytics-history.sqlite3'
    connection = sqlite3.connect(path, timeout=10)
    version = connection.execute('PRAGMA user_version').fetchone()[0]
    if version > SCHEMA_VERSION:
        connection.close()
        raise ValueError('分析履歴DBのschema versionが新しいため、この処理では更新できません')
    connection.execute('PRAGMA foreign_keys = ON')
    connection.executescript('''
        CREATE TABLE IF NOT EXISTS daily_aggregates (
            day TEXT NOT NULL,
            origin TEXT NOT NULL,
            scope TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (day, origin, scope)
        );
        CREATE TABLE IF NOT EXISTS analyses (
            end TEXT NOT NULL,
            origin TEXT NOT NULL,
            kind TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (end, origin, kind)
        );
        CREATE TABLE IF NOT EXISTS monitor_snapshots (
            kind TEXT NOT NULL,
            record_key TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (kind, record_key)
        );
    ''')
    if version < SCHEMA_VERSION:
        connection.execute(f'PRAGMA user_version = {SCHEMA_VERSION}')
    path.chmod(0o600)
    return connection


@contextmanager
def _database(history):
    connection = _connect(history)
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _upsert_daily(connection, day, origin, scope, payload_json, updated_at):
    connection.execute('''INSERT INTO daily_aggregates(day, origin, scope, payload_json, updated_at)
        VALUES(?, ?, ?, ?, ?) ON CONFLICT(day, origin, scope) DO UPDATE SET
        payload_json=excluded.payload_json, updated_at=excluded.updated_at
        WHERE daily_aggregates.payload_json != excluded.payload_json''',
                       (str(day), origin, scope, payload_json, updated_at))


def upsert_daily(history, day, origin, scope, payload):
    with _database(history) as connection:
        _upsert_daily(connection, day, origin, scope, _json(payload), _now())


def _upsert_analysis(connection, end, origin, kind, payload_json, updated_at):
    connection.execute('''INSERT INTO analyses(end, origin, kind, payload_json, updated_at)
        VALUES(?, ?, ?, ?, ?) ON CONFLICT(end, origin, kind) DO UPDATE SET
        payload_json=excluded.payload_json, updated_at=excluded.updated_at
        WHERE analyses.payload_json != excluded.payload_json''',
                       (str(end), origin, kind, payload_json, updated_at))


def upsert_analysis(history, end, origin, kind, payload):
    if kind not in ('period', 'insights'):
        raise ValueError('分析履歴のkindが不正です')
    with _database(history) as connection:
        _upsert_analysis(connection, end, origin, kind, _json(payload), _now())


def _status_payload(payload):
    if not isinstance(payload, dict):
        return {'status': 'invalid'}
    return {key: payload[key] for key in STATUS_KEYS if key in payload}


def _upsert_monitor(connection, kind, record_key, payload_json, updated_at):
    connection.execute('''INSERT INTO monitor_snapshots(kind, record_key, payload_json, updated_at)
        VALUES(?, ?, ?, ?) ON CONFLICT(kind, record_key) DO UPDATE SET
        payload_json=excluded.payload_json, updated_at=excluded.updated_at
        WHERE monitor_snapshots.payload_json != excluded.payload_json''',
                       (kind, str(record_key), payload_json, updated_at))


def upsert_monitor(history, kind, record_key, payload):
    with _database(history) as connection:
        _upsert_monitor(connection, kind, record_key, _json(_status_payload(payload)), _now())


def record_file(history, path, payload):
    """knowledge/local 内の監視状態ファイルのみ、要約してDBへ記録する。"""
    path = Path(path)
    try:
        relative = path.relative_to(Path(history))
    except ValueError:
        return False
    parts = relative.parts
    if not parts:
        return False
    kind = parts[0]
    if kind == 'insights' and path.name != 'ai.json':
        return False
    if kind == 'analysis':
        return False
    if kind not in {item[0] for item in MONITOR_PATHS}:
        return False
    upsert_monitor(history, kind, relative.as_posix(), payload)
    return True


def ingest_monitor_files(history):
    history = Path(history)
    count = 0
    updated_at = _now()
    with _database(history) as connection:
        for kind, pattern in MONITOR_PATHS:
            for path in sorted(history.glob(pattern)):
                try:
                    payload = json.loads(path.read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    continue
                relative = path.relative_to(history).as_posix()
                _upsert_monitor(connection, kind, relative, _json(_status_payload(payload)), updated_at)
                count += 1
    return count


def ingest_saved_history(history):
    """保持された非公開JSONをDBへ初回・差分取り込みする。JSON原本は変更しない。"""
    history = Path(history)
    imported = {'daily': 0, 'period': 0, 'insights': 0}
    updated_at = _now()
    with _database(history) as connection:
        for folder in sorted((history / 'daily').glob('????-??-??')):
            for scope in ('ga4', 'overall', 'generativeAi', 'queries'):
                path = folder / f'{scope}.json'
                try:
                    payload = json.loads(path.read_text(encoding='utf-8'))
                    if (not isinstance(payload, dict) or payload.get('date') != folder.name
                            or not isinstance(payload.get('origin'), str)):
                        continue
                except (OSError, ValueError):
                    continue
                _upsert_daily(connection, folder.name, payload['origin'], scope, _json(payload), updated_at)
                imported['daily'] += 1
        for kind, pattern in (('period', 'analysis/????-??-??.json'), ('insights', 'insights/????-??-??.json')):
            for path in sorted(history.glob(pattern)):
                try:
                    payload = json.loads(path.read_text(encoding='utf-8'))
                    if (not isinstance(payload, dict) or payload.get('end') != path.stem
                            or not isinstance(payload.get('origin'), str)):
                        continue
                except (OSError, ValueError):
                    continue
                _upsert_analysis(connection, path.stem, payload['origin'], kind, _json(payload), updated_at)
                imported[kind] += 1
    return imported


def summary(history, *, d1_status='not_configured'):
    history = Path(history)
    ingest_saved_history(history)
    ingest_monitor_files(history)
    with _database(history) as connection:
        daily_rows = connection.execute('SELECT COUNT(*) FROM daily_aggregates').fetchone()[0]
        analysis_rows = connection.execute('SELECT COUNT(*) FROM analyses').fetchone()[0]
        monitor_rows = connection.execute('SELECT COUNT(*) FROM monitor_snapshots').fetchone()[0]
        schema_version = connection.execute('PRAGMA user_version').fetchone()[0]
    return {
        'path': 'knowledge/local/analytics-history.sqlite3',
        'schema_version': schema_version,
        'status': 'ready',
        'daily_rows': daily_rows,
        'analysis_rows': analysis_rows,
        'monitor_rows': monitor_rows,
        'd1_status': d1_status,
        'd1_binding': D1_BINDING,
    }
