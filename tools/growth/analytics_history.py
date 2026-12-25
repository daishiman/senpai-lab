"""非公開の分析・監視履歴を冪等にSQLiteへ蓄積する。"""

from datetime import datetime, timezone
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3


SCHEMA_VERSION = 1
D1_BINDING = 'ANALYTICS_HISTORY_DB'
HISTORY_SCHEMA = Path(__file__).resolve().parents[2] / 'migrations/analytics/0001_analytics_history.sql'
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
    'observation_end', 'release', 'updated_at', 'recommendation_id',
)


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',', ':'))


def _now():
    return datetime.now(timezone.utc).isoformat()


def _connect(history):
    schema = HISTORY_SCHEMA.read_text(encoding='utf-8')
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
    connection.executescript(schema)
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


def upsert_review_events(history, events, resolve=None):
    """確認待ちの根拠を保存し、同じ観測の繰返しは更新しない。"""
    from hashlib import sha256

    kind = 'admin_review_event'
    with _database(history) as connection:
        previous = {key: json.loads(payload) for key, payload in connection.execute(
            'SELECT record_key,payload_json FROM monitor_snapshots WHERE kind=?', (kind,))}
        now = _now()
        for event in events:
            key = f"{event['kind']}:{event['key']}"
            old = previous.pop(key, {}).get('detail', {})
            fingerprint = event['revision']
            if old.get('fingerprint') == fingerprint and old.get('active', True):
                event = {**event, 'revision': old['revision'], 'observed_on': old['observed_on']}
            elif old:
                event = {**event, 'revision': sha256(f"{old['revision']}:{fingerprint}:{now}".encode()).hexdigest()}
            completed = list(old.get('completed_revisions', []))
            if old.get('resolution'):
                completed.append({key: value for key, value in old.items() if key != 'completed_revisions'})
            elif (old and fingerprint != old.get('fingerprint') and event['key'] == 'daily-publication-review'
                  and resolve is not None and (resolution := resolve(old))):
                # 先行する公開待ちが実測で完了し、次の候補が同じ施策枠に出る場合も根拠を残す。
                completed.append({**{key: value for key, value in old.items() if key != 'completed_revisions'},
                                  'active': False, 'resolution': resolution})
            detail = {**event, 'fingerprint': fingerprint, 'active': True}
            if completed:
                detail['completed_revisions'] = completed
            _upsert_monitor(connection, kind, key, _json({'status': 'pending_review', 'detail': detail}), now)
        # 観測日ごとの訪問、本人照会、施策を過去の確認対象として保持する。
        for key, payload in previous.items():
            detail = payload['detail']
            if detail['kind'] not in ('actions', 'system', 'audience') or (
                    detail['kind'] == 'audience' and detail['key'] == detail['observed_on']):
                continue
            if not detail.get('resolution') and resolve is not None and (resolution := resolve(detail)):
                detail = {**detail, 'active': False, 'resolution': resolution}
                _upsert_monitor(connection, kind, key, _json({**payload, 'status': 'resolved_review', 'detail': detail}), now)
            elif detail.get('active', True):
                _upsert_monitor(connection, kind, key, _json({**payload, 'detail': {**detail, 'active': False}}), now)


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


def _ingest_monitor(connection, history, updated_at):
    count = 0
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


def ingest_monitor_files(history):
    history = Path(history)
    with _database(history) as connection:
        return _ingest_monitor(connection, history, _now())


def _ingest_saved(connection, history, updated_at):
    imported = {'daily': 0, 'period': 0, 'insights': 0}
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


def ingest_saved_history(history):
    """保持された非公開JSONをDBへ初回・差分取り込みする。JSON原本は変更しない。"""
    history = Path(history)
    with _database(history) as connection:
        return _ingest_saved(connection, history, _now())


def _counts(connection, d1_status):
    return {
        'path': 'knowledge/local/analytics-history.sqlite3',
        'schema_version': connection.execute('PRAGMA user_version').fetchone()[0],
        'status': 'ready',
        'daily_rows': connection.execute('SELECT COUNT(*) FROM daily_aggregates').fetchone()[0],
        'analysis_rows': connection.execute('SELECT COUNT(*) FROM analyses').fetchone()[0],
        'monitor_rows': connection.execute('SELECT COUNT(*) FROM monitor_snapshots').fetchone()[0],
        'd1_status': d1_status,
        'd1_binding': D1_BINDING,
    }


def summary(history, *, d1_status='not_configured'):
    """保存済みの記録を取り込み、件数を返す。取り込みと集計は1つのトランザクションで行う。"""
    history = Path(history)
    with _database(history) as connection:
        updated_at = _now()
        _ingest_saved(connection, history, updated_at)
        _ingest_monitor(connection, history, updated_at)
        return _counts(connection, d1_status)


@contextmanager
def saving_analysis(history, end, origin, kind, *, d1_status='not_configured'):
    """分析の保存を1つのトランザクションで行う。

    保存済みの記録を取り込み、当日分を含む件数（counts）を先に求める。
    store(payload) は最終の内容を1回だけ登録し、件数が counts と一致することを確かめる。
    with の中で例外が起きたとき、または store を呼ばなかったときは、取り込みも登録も取り消す。
    呼び出し側は with の中でファイルを書けば、DB とファイルの失敗をまとめて扱える。
    """
    if kind not in ('period', 'insights'):
        raise ValueError('分析履歴のkindが不正です')
    history = Path(history)
    with _database(history) as connection:
        updated_at = _now()
        _ingest_saved(connection, history, updated_at)
        _ingest_monitor(connection, history, updated_at)
        counts = _counts(connection, d1_status)
        exists = connection.execute('SELECT 1 FROM analyses WHERE end = ? AND origin = ? AND kind = ?',
                                    (str(end), origin, kind)).fetchone()
        if exists is None:
            # 当日分はまだ無いので、これから登録する1行を件数に含める。
            counts['analysis_rows'] += 1
        stored = []

        def store(payload):
            if stored:
                raise ValueError('同じ分析を1回の保存で2回登録できません')
            _upsert_analysis(connection, end, origin, kind, _json(payload), _now())
            if _counts(connection, d1_status) != counts:
                raise ValueError('分析履歴DBの件数が保存する内容と一致しません')
            stored.append(True)

        yield counts, store
        if not stored:
            raise ValueError('分析の内容を登録しないまま保存を終えられません')
