"""本人の公開プロフィールと第三者の開催案内を、公式サイトの代表者・屋号・URLと照合する。AIは使わない。"""

from concurrent.futures import ThreadPoolExecutor
from html import unescape
import json
import re
import unicodedata
from urllib.parse import urlsplit

from knowledge import ROOT
from monitor_common import write_json
from public_source import SourceRetry, SourceUnavailable, follow, robots_checker

FOLDER = 'external-profiles'
FRESH_DAYS = 2
GONE = {404, 410}
# 公式ページが地域での活動の根拠として示す、本人以外が運営する媒体。
MEDIA = {'akashi-journal.com': '明石じゃーなる', 'harimap.com': 'はりまっぷ', 'akashi.mypl.net': 'まいぷれ明石'}
LISTING = re.compile(r"\burl:\s*'(https://[^']+)'")
MEANINGS = {'name': '代表者名', 'family': '代表者の名字', 'official': '公式サイトのURL'}


def targets(root=ROOT):
    """公式サイトが実際に案内しているURLだけを照合する。"""
    profile = json.loads((root / 'site/src/data/site.json').read_text(encoding='utf-8'))['profile']
    rows = [{'kind': 'profile', 'label': row['label'], 'url': row['url'], 'needs': ['name', 'official']} for row in profile['profiles']]
    listed = dict.fromkeys(LISTING.findall((root / 'site/src/data/evidence.ts').read_text(encoding='utf-8')))
    # 第三者の記事は「○○氏」と名字だけで紹介することがある。
    rows += [{'kind': 'listing', 'label': MEDIA[urlsplit(url).hostname], 'url': url, 'needs': ['family']}
             for url in listed if urlsplit(url).hostname in MEDIA]
    return profile['name'], rows


def squeeze(text):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', unescape(text))).casefold()


def inspect(row, name, host, permitted, get=follow):
    """確認できた・記載がない・確認できないを分ける。確認できないことを、記載がないとは扱わない。"""
    if not permitted(row['url']):
        return {**row, 'status': 'not_permitted', 'detail': '掲載先が自動取得を認めていないため、本人の画面での確認に任せる'}
    try:
        _, status, _, body = get(row['url'], permitted)
    except (SourceRetry, SourceUnavailable) as error:
        return {**row, 'status': 'unconfirmed', 'detail': str(error)}
    if status in GONE:
        return {**row, 'status': 'gone', 'detail': f'HTTP {status}。公式サイトから案内しているページが見つからない'}
    if status != 200:
        return {**row, 'status': 'unconfirmed', 'detail': f'HTTP {status}'}
    text = squeeze(body.decode('utf-8', 'replace'))
    found = {'name': squeeze(name) in text, 'family': squeeze(name.split()[0]) in text, 'official': host in text}
    missing = [key for key in row['needs'] if not found[key]]
    return {**row, 'status': 'missing' if missing else 'matched', 'missing': missing,
            'detail': '、'.join(MEANINGS[key] for key in missing or row['needs']) + ('の記載を確認できない' if missing else 'の記載を確認')}


def check(root, history, origin, now, *, permitted=None, get=follow):
    """1日1回だけ照合する。同じ日の2回目以降は保存済みの結果を使う。"""
    path = history / FOLDER / f'{now.date().isoformat()}.json'
    if path.is_file():
        return json.loads(path.read_text(encoding='utf-8'))
    name, rows = targets(root)
    permitted = permitted or robots_checker()
    with ThreadPoolExecutor(max_workers=4) as pool:
        items = list(pool.map(lambda row: inspect(row, name, urlsplit(origin).hostname, permitted, get), rows))
    result = {'date': now.date().isoformat(), 'checked_at': now.isoformat(), 'origin': origin, 'items': items}
    path.parent.mkdir(parents=True, exist_ok=True)
    # 全件を読めない回は自分の接続の問題かもしれないため、確認済みにせず、同じ日の次の回にやり直す。
    if any(item['status'] in ('matched', 'missing', 'gone') for item in items):
        write_json(path, result)
    return result


def latest(history, origin, today):
    """数日以内の照合だけを現在の状態として扱う。"""
    files = [path for path in sorted((history / FOLDER).glob('????-??-??.json')) if path.stem <= today.isoformat()]
    try:
        record = json.loads(files[-1].read_text(encoding='utf-8')) if files else {}
    except (OSError, ValueError):
        return {}
    if record.get('origin') != origin or (today - today.fromisoformat(record['date'])).days > FRESH_DAYS:
        return {}
    return record


def problems(record):
    """記載の不足かページの消失を実際に確認した掲載だけを返す。"""
    return [{'title': f'{item["label"]}（{item["url"]}）', 'gap': item['detail']}
            for item in record.get('items', []) if item['status'] in ('missing', 'gone')]


def attention(history, origin, today):
    return problems(latest(history, origin, today))
