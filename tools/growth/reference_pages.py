"""本人が手で検索して選んだ、参考にする公開ページの一覧。

検索サービスやAIの画面は自動で操作しない。本人が渡したURLだけを、サイト側が取得を認めている範囲で1回読む。

  python3 tools/growth/reference_pages.py add https://example.com/ --query '検索した語' --searched-on 2026-12-27
  python3 tools/growth/reference_pages.py list
"""

import argparse
from datetime import date, datetime
import json
from pathlib import Path

from aio_quality import source_identity
from knowledge import HISTORY
from monitor_common import JST, write_json

# 開けない日がこの回数に達したURLは、読めないものとして終える。
ATTEMPTS = 3


def file(history):
    return Path(history) / 'top-pages' / 'references.json'


def load(history):
    try:
        return json.loads(file(history).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []


def add(history, url, query, searched_on, now):
    """同じURLは、最後に検索した日と語へ更新する。query と searched_on は、本人の検索を改善の根拠から除くために残す。"""
    identity = source_identity(url)
    if not identity or identity['query_removed']:
        raise ValueError('http・httpsの公開ページで、?以降を含まないURLを指定してください')
    if searched_on > now.date():
        raise ValueError('検索した日に未来の日付は使えません')
    row = {'url': identity['url'], 'source_id': identity['source_id'], 'query': query.strip(), 'searched_on': searched_on.isoformat(), 'added_at': now.isoformat()}
    file(history).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_json(file(history), [*(saved for saved in load(history) if saved['source_id'] != row['source_id']), row])
    return row


def waiting(history, day, records):
    """本人が選んだ後に、まだ読んでいないページ。records は、それまでの日の分析記録。

    選ぶ前に自動検索の候補として読んだ記録と、開けなかった回数は数えない。
    """
    def left(row):
        since = [record for record in records if (record.get('analyzed_at') or record['date']) >= row['added_at']]
        found = lambda key: sum(site['url'] == row['url'] for record in since for site in record.get(key, []))
        return not found('sites') and found('unread') < ATTEMPTS
    return [{**row, 'reference': True, 'observations': 0} for row in load(history) if row['added_at'][:10] <= day.isoformat() and left(row)]


def main(arguments=None, history=HISTORY):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    adding = commands.add_parser('add')
    adding.add_argument('url')
    adding.add_argument('--query', default='')
    adding.add_argument('--searched-on', type=date.fromisoformat)
    commands.add_parser('list')
    options, now = parser.parse_args(arguments), datetime.now(JST)
    if options.command == 'add':
        row = add(history, options.url, options.query, options.searched_on or now.date(), now)
        print(f'{row["url"]} を登録しました。次の毎日の確認で読みます。')
        return
    for row in load(history):
        print(f'{row["searched_on"]} {row["url"]} {row["query"]}')


if __name__ == '__main__':
    main()
