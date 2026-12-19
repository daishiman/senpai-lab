"""本番のD1変更を、版管理された非破壊のSQLに限定して確認する。"""
import argparse
from pathlib import Path
import re
import sqlite3
import subprocess

ROOT = Path(__file__).resolve().parents[2]
FOLDERS = ('contacts', 'analytics')
# 旧パスを使うツールとの互換性を維持する。SQLの正本は migrations/ のみ。
COMPATIBILITY_FILES = {
    'tools/admin-analytics/contact-schema.sql': 'migrations/contacts/0001_contacts.sql',
    'tools/admin-analytics/case-schema.sql': 'migrations/contacts/0002_consultation_cases.sql',
    'tools/admin-analytics/contact-reply-schema.sql': 'migrations/contacts/0003_contact_replies.sql',
    'tools/growth/analytics_history_d1.sql': 'migrations/analytics/0001_analytics_history.sql',
}
# 受信・紐付け・作成・送信・集計の冪等性を成立させる必須の一意制約。
UNIQUE_CONTRACTS = {
    'contacts': (
        ('people', ('email',), 'email is not null'),
        ('people', ('line_user_id',), 'line_user_id is not null'),
        ('contacts', ('source', 'source_id'), 'source_id is not null'),
        ('line_events', ('message_id',), ''),
        ('case_definitions', ('version_label',), ''),
        ('case_links', ('contact_id',), ''),
        ('contact_replies', ('id',), ''),
        ('contact_reply_delivery', ('reply_id',), ''),
        ('contact_ai_requests', ('contact_id',), "status in ('queued','running')"),
        ('contact_gmail_messages', ('message_id',), ''),
        ('contact_gmail_messages', ('contact_id',), ''),
    ),
    'analytics': (
        ('daily_aggregates', ('day', 'origin', 'scope'), ''),
        ('analyses', ('end', 'origin', 'kind'), ''),
        ('monitor_snapshots', ('kind', 'record_key'), ''),
        ('operation_runs', ('run_id', 'attempt', 'kind'), ''),
    ),
}


def compatibility_sql(root, source):
    return f'-- {source} から生成。直接編集しないでください。\n' + (root / source).read_text(encoding='utf-8')


def sync_compatibility(root=ROOT):
    for target, source in COMPATIBILITY_FILES.items():
        (root / target).write_text(compatibility_sql(root, source), encoding='utf-8')


def statements(sql):
    # コメントはSQLの意味を変更しない。1行に複数の文がある場合も個別に確認する。
    sql = re.sub(r'(?m)^\s*--[^\n]*', '', sql)
    pending = ''
    for character in sql:
        pending += character
        if character == ';' and sqlite3.complete_statement(pending):
            yield pending.strip()
            pending = ''
    if pending.strip():
        raise ValueError('マイグレーションの末尾に未完了のSQLがあります')


def apply_migrations(connection, files):
    for file in files:
        for statement in statements(file.read_text(encoding='utf-8')):
            # 自動適用できる操作の範囲。既存のテーブルを再作成したりデータを消す操作は別扱い。
            create = re.match(r'^CREATE\s+(?:TABLE|(?:UNIQUE\s+)?INDEX)\s+IF\s+NOT\s+EXISTS\s+', statement, re.I)
            add_column = re.match(r'^ALTER\s+TABLE\s+[a-z_][a-z0-9_]*\s+ADD\s+(?:COLUMN\s+)?[a-z_][a-z0-9_]*\s+', statement, re.I)
            if not (create or add_column):
                raise ValueError(f'{file.name}: 自動適用できないSQLです')
            if add_column and re.search(r'\bNOT\s+NULL\b', statement, re.I):
                has_default = re.search(r'\bDEFAULT\b', statement, re.I)
                null_default = re.search(r'\bDEFAULT\s*(?:\(\s*)*NULL\b', statement, re.I)
                if not has_default or null_default:
                    raise ValueError(f'{file.name}: 既存行を保持できる列の初期値を指定してください')
            connection.execute(statement)


def assert_unique_contracts(connection, folder):
    for table, columns, predicate in UNIQUE_CONTRACTS[folder]:
        observed = set()
        for name, partial in connection.execute("SELECT name, partial FROM pragma_index_list(?) WHERE [unique]=1", (table,)):
            indexed = tuple(row[0] for row in connection.execute('SELECT name FROM pragma_index_info(?) ORDER BY seqno', (name,)))
            where = ''
            if partial:
                sql = connection.execute('SELECT sql FROM sqlite_master WHERE name=?', (name,)).fetchone()[0]
                where = re.split(r'\bWHERE\b', sql, maxsplit=1, flags=re.I)[1]
                where = ' '.join(where.lower().strip().rstrip(';').split())
            observed.add((indexed, where))
        if (columns, predicate) not in observed:
            raise ValueError(f'{folder}: {table} の一意制約 {columns} が一致しません')


def verify(root=ROOT):
    for target, source in COMPATIBILITY_FILES.items():
        path = root / target
        if not path.is_file() or path.read_text(encoding='utf-8') != compatibility_sql(root, source):
            raise ValueError(f'{target}: 正本との差分があります。--sync-compatibility で再生成してください')
    for folder in FOLDERS:
        files = sorted((root / 'migrations' / folder).glob('*.sql'))
        if not files or any(not re.fullmatch(r'\d{4}_[a-z0-9_]+\.sql', file.name) for file in files):
            raise ValueError(f'{folder}: マイグレーションの連番を確認してください')
        if [int(file.name[:4]) for file in files] != list(range(1, len(files) + 1)):
            raise ValueError(f'{folder}: マイグレーションの連番が欠けています')
        with sqlite3.connect(':memory:') as actual:
            apply_migrations(actual, files)
            assert_unique_contracts(actual, folder)
            # 実際の適用済み版の再実行はD1のマイグレーション台帳を使う統合検査で確認する。
        print(f'{folder}: {len(files)}件のマイグレーションを確認しました。')


def verify_immutable(base, root=ROOT):
    if not base or set(base) == {'0'}:
        return
    changed = subprocess.check_output(['git', 'diff', '--name-status', '--no-renames', base, 'HEAD', '--', 'migrations/'], cwd=root, text=True)
    for line in changed.splitlines():
        status, path = line.split('\t', 1)
        if status != 'A' and path.endswith('.sql'):
            raise ValueError(f'適用済みの可能性があるマイグレーションは変更できません: {path}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', default='')
    parser.add_argument('--sync-compatibility', action='store_true')
    args = parser.parse_args()
    verify_immutable(args.base)
    if args.sync_compatibility:
        sync_compatibility()
    verify()
