"""本番のD1変更を、版管理された非破壊のSQLに限定して確認する。"""
import argparse
from pathlib import Path
import re
import sqlite3
import subprocess

ROOT = Path(__file__).resolve().parents[2]
FOLDERS = ('contacts', 'analytics')
SOURCES = {
    'contacts': ('tools/admin-analytics/contact-schema.sql', 'tools/admin-analytics/case-schema.sql', 'tools/admin-analytics/contact-reply-schema.sql'),
    'analytics': ('tools/growth/analytics_history_d1.sql',),
}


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
            if add_column and re.search(r'\bNOT\s+NULL\b', statement, re.I) and not re.search(r'\bDEFAULT\b', statement, re.I):
                raise ValueError(f'{file.name}: 既存行を保持できる列の初期値を指定してください')
            connection.execute(statement)


def structure(connection):
    return {name: tuple(connection.execute(f'PRAGMA table_info("{name}")'))
            for name, in connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}


def verify(root=ROOT):
    for folder in FOLDERS:
        files = sorted((root / 'migrations' / folder).glob('*.sql'))
        if not files or any(not re.fullmatch(r'\d{4}_[a-z0-9_]+\.sql', file.name) for file in files):
            raise ValueError(f'{folder}: マイグレーションの連番を確認してください')
        if [int(file.name[:4]) for file in files] != list(range(1, len(files) + 1)):
            raise ValueError(f'{folder}: マイグレーションの連番が欠けています')
        with sqlite3.connect(':memory:') as actual, sqlite3.connect(':memory:') as expected:
            apply_migrations(actual, files)
            for source in SOURCES[folder]:
                expected.executescript((root / source).read_text(encoding='utf-8'))
            observed = structure(actual)
            for table, columns in structure(expected).items():
                if observed.get(table) != columns:
                    raise ValueError(f'{folder}: {table} の実装とマイグレーションが一致しません')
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
    args = parser.parse_args()
    verify_immutable(args.base)
    verify()
