"""本人の公開プロフィールと第三者の開催案内を、公式サイトの代表者・屋号・URLと照合する。AIは使わない。"""

from concurrent.futures import ThreadPoolExecutor
from html import unescape
from html.parser import HTMLParser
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
PROBLEMS = ('missing', 'gone')
CONFIRMED = ('matched', *PROBLEMS)
# 公式ページが地域での活動の根拠として示す、本人以外が運営する媒体。
MEDIA = {'akashi-journal.com': '明石じゃーなる', 'harimap.com': 'はりまっぷ'}
LISTING = re.compile(r"\burl:\s*'(https://[^']+)'")
MEANINGS = {'name': '代表者名', 'family': '代表者の名字', 'official': '公式サイトのURL'}


def site_data(root):
    return json.loads((root / 'site/src/data/site.json').read_text(encoding='utf-8'))


def targets(root=ROOT, *, site=None):
    """公式サイトが実際に案内しているURLだけを照合する。"""
    profile = (site or site_data(root))['profile']
    rows = [{'kind': 'profile', 'label': row['label'], 'url': row['url'], 'needs': ['name', 'official']} for row in profile['profiles']]
    listed = dict.fromkeys(LISTING.findall((root / 'site/src/data/evidence.ts').read_text(encoding='utf-8')))
    # 第三者の記事は「○○氏」と名字だけで紹介することがある。
    rows += [{'kind': 'listing', 'label': MEDIA[urlsplit(url).hostname], 'url': url, 'needs': ['family']}
             for url in listed if urlsplit(url).hostname in MEDIA]
    return profile['name'], rows


def squeeze(text):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', unescape(text))).casefold()


class OfficialLink(HTMLParser):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.found = False

    def handle_starttag(self, tag, attrs):
        if tag != 'a' or self.found:
            return
        try:
            url = urlsplit((dict(attrs).get('href') or '').strip())
            self.found = (url.scheme in ('', 'http', 'https') and url.hostname == self.host
                          and url.username is None and url.port in (None, 80, 443))
        except ValueError:
            # 壊れたリンクがあっても、次のリンクを調べる。
            pass


def inspect(row, name, host, permitted, get=follow, *, brand=None):
    """確認できた・記載がない・確認できないを分ける。確認できないことを、記載がないとは扱わない。"""
    try:
        if not permitted(row['url']):
            return {**row, 'status': 'not_permitted', 'detail': '掲載先が自動取得を認めていないため、本人の画面での確認に任せる'}
        _, status, _, body = get(row['url'], permitted)
    except (SourceRetry, SourceUnavailable) as error:
        return {**row, 'status': 'unconfirmed', 'detail': str(error)}
    if status in GONE:
        return {**row, 'status': 'gone', 'detail': f'HTTP {status}。公式サイトから案内しているページが見つからない'}
    if status != 200:
        return {**row, 'status': 'unconfirmed', 'detail': f'HTTP {status}'}
    if not body.strip():
        return {**row, 'status': 'unconfirmed', 'detail': 'ページの内容を取得できない'}
    html = body.decode('utf-8', 'replace')
    text = squeeze(html)
    found = {'name': squeeze(name) in text, 'family': squeeze(name.split()[0]) in text, 'official': host in text}
    missing = [key for key in row['needs'] if not found[key]]
    # URLの文字だけでも従来の照合は通す。実際のリンクと屋号は参考にする。
    link = OfficialLink(host)
    try:
        link.feed(html)
        link.close()
    except AssertionError:
        link.found = None
    presence = {'name': found['name'], 'brand': squeeze(brand or site_data(ROOT)['brand']) in text, 'link': link.found}
    return {**row, 'status': 'missing' if missing else 'matched', 'missing': missing,
            'presence': presence,
            'detail': '、'.join(MEANINGS[key] for key in missing or row['needs']) + ('の記載を確認できない' if missing else 'の記載を確認')}


def carried(item, before):
    """前に確認した問題は、同じURLで記載を確認できるまで残す。今回読めなかったことを、直った証拠にしない。"""
    if item['status'] in CONFIRMED or not (found := before.get(item['url'])):
        return item
    unresolved = found.get('unresolved') or (found['detail'] if found['status'] in PROBLEMS else '')
    return {**item, 'unresolved': unresolved} if unresolved else item


def previous(history, origin, day):
    """今日より前で最も新しい、同じサイトの照合をURLごとに返す。"""
    for path in sorted((history / FOLDER).glob('????-??-??.json'), reverse=True):
        try:
            record = json.loads(path.read_text(encoding='utf-8')) if path.stem < day.isoformat() else {}
        except (OSError, ValueError):
            continue
        if record.get('origin') == origin:
            return {item['url']: item for item in record['items']}
    return {}


def check(root, history, origin, now, *, permitted=None, get=follow):
    """1日1回だけ照合する。同じ日の2回目以降は保存済みの結果を使う。"""
    path = history / FOLDER / f'{now.date().isoformat()}.json'
    if path.is_file():
        return json.loads(path.read_text(encoding='utf-8'))
    site = site_data(root)
    name, rows = targets(root, site=site)
    permitted = permitted or robots_checker()
    with ThreadPoolExecutor(max_workers=4) as pool:
        items = list(pool.map(lambda row: inspect(row, name, urlsplit(origin).hostname, permitted, get, brand=site['brand']), rows))
    before = previous(history, origin, now.date())
    items = [carried(item, before) for item in items]
    result = {'date': now.date().isoformat(), 'checked_at': now.isoformat(), 'origin': origin, 'items': items}
    path.parent.mkdir(parents=True, exist_ok=True)
    # 全件を読めない回は自分の接続の問題かもしれないため、確認済みにせず、同じ日の次の回にやり直す。
    if any(item['status'] in CONFIRMED for item in items):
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
    """記載の不足かページの消失を実際に確認し、まだ直ったことを確認できていない掲載だけを返す。"""
    return [{'title': f'{item["label"]}（{item["url"]}）', 'gap': item.get('unresolved') or item['detail']}
            for item in record.get('items', []) if item['status'] in PROBLEMS or item.get('unresolved')]


def attention(history, origin, today):
    return problems(latest(history, origin, today))
