"""本人の公開プロフィールと第三者の開催案内を、公式サイトの代表者・屋号・URLと照合する。AIは使わない。"""

from concurrent.futures import ThreadPoolExecutor
from html import unescape
import json
import re
import unicodedata
from urllib.parse import urlsplit

from knowledge import ROOT
from monitor_common import moment, read_json, write_json
from search_practices import CHALLENGES
from public_source import PageStyles, PageText, SourceRetry, SourceUnavailable, decoded_text, follow, page_rules, robots_checker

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


ADDRESS = re.compile(r"[a-z0-9:/?#\[\]@!$&'()*+,;=%._~-]+")


def same_host(value, host):
    """URLかドメイン名を解析し、公式サイトと同じホストかを調べる。"""
    try:
        url = urlsplit(value.strip())
        return (url.scheme in ('', 'http', 'https') and url.hostname == host
                and url.username is None and url.port in (None, 80, 443))
    except ValueError:
        return False


class ProfileText(PageText):
    """本文と公式サイトへのリンクを照合する。題名は取得制限の判定だけに使う。"""
    HIDDEN = PageText.HIDDEN | {'title'}

    def __init__(self, host, rules):
        super().__init__(rules)
        self.host, self.found = host, False
        self.title = []

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if tag == 'a' and not self.hidden and same_host(dict(attrs).get('href') or '', self.host):
            self.found = True

    def handle_data(self, data):
        if self.hidden == 'title':
            self.title.append(data)
        super().handle_data(data)

    def mentions(self):
        text = unicodedata.normalize('NFKC', ''.join(self.parts)).casefold()
        # 文の終わりの記号は外す。スキームのない表記は // を補って解析する。
        words = (word.strip(".,:;()[]'!?") for word in ADDRESS.findall(text))
        return any(same_host(word if '//' in word else '//' + word, self.host) for word in words)


def inspect(row, name, host, permitted, get=follow, *, brand=None):
    """確認できた・記載がない・確認できないを分ける。確認できないことを、記載がないとは扱わない。"""
    try:
        if not permitted(row['url']):
            return {**row, 'status': 'not_permitted', 'detail': '掲載先が自動取得を認めていないため、本人の画面での確認に任せる'}
        _, status, headers, body = get(row['url'], permitted)
    except (SourceRetry, SourceUnavailable) as error:
        return {**row, 'status': 'unconfirmed', 'detail': str(error)}
    if status in GONE:
        return {**row, 'status': 'gone', 'detail': f'HTTP {status}。公式サイトから案内しているページが見つからない'}
    if status != 200:
        return {**row, 'status': 'unconfirmed', 'detail': f'HTTP {status}'}
    if not body.strip():
        return {**row, 'status': 'unconfirmed', 'detail': 'ページの内容を取得できない'}
    html = decoded_text(body, headers.get_content_charset() if headers else None)
    try:
        styles = PageStyles()
        styles.feed(html)
        page = ProfileText(host, page_rules('\n'.join(styles.parts)))
        page.feed(html)
        page.close()
    except AssertionError:
        return {**row, 'status': 'unconfirmed', 'detail': 'ページの内容を読み取れない'}
    text = squeeze(''.join(page.parts))
    start = squeeze(''.join(page.title)) + text[:200]
    if not text or any(squeeze(word) in start for word in CHALLENGES):
        return {**row, 'status': 'unconfirmed', 'detail': '取得制限の画面などで、本文を確認できない'}
    # 画面を作るためのデータにだけある記載は、あるとも、ないとも決めない。
    raw = squeeze(html)

    def mention(value):
        word = squeeze(value)
        return True if word in text else None if word in raw else False

    # URLの文字だけでも照合は通す。実際のリンクと屋号は参考にする。
    official = page.found or page.mentions()
    found = {'name': mention(name), 'family': mention(name.split()[0]),
             'official': None if not official and host in raw else official}
    presence = {'name': found['name'], 'brand': mention(brand or site_data(ROOT)['brand']),
                'link': None if found['official'] is None else page.found}
    missing = [key for key in row['needs'] if not found[key]]
    absent = [key for key in missing if found[key] is False]
    status = 'missing' if absent else 'unconfirmed' if missing else 'matched'
    named = absent or missing or row['needs']
    ending = {'matched': 'の記載を確認', 'missing': 'の記載を確認できない', 'unconfirmed': 'が画面に表示されるか確認できない'}[status]
    return {**row, 'status': status, 'missing': missing, 'presence': presence,
            'detail': '、'.join(MEANINGS[key] for key in named) + ending}


def load(path, origin):
    """保存済みの照合。読めない掲載だけを除き、ほかの掲載の確認結果は使う。"""
    record = read_json(path, {})
    if record.get('origin') != origin or record.get('date') != path.stem:
        return {}
    rows = record['items'] if isinstance(record.get('items'), list) else []
    items = [row for row in rows if isinstance(row, dict)
             and row.get('status') in (*CONFIRMED, 'not_permitted', 'unconfirmed')
             and all(isinstance(row.get(key), str) for key in ('label', 'url', 'detail'))]
    checked = moment(record.get('checked_at'))
    complete = bool(items) and len(items) == len(rows) and checked is not None and checked.date().isoformat() == path.stem
    return {**record, 'items': items, 'complete': complete}


def carried(item, before):
    """前に確認した問題は、同じURLで記載を確認できるまで残す。今回読めなかったことを、直った証拠にしない。"""
    if item['status'] in CONFIRMED or not (found := before.get(item['url'])):
        return item
    unresolved = found.get('unresolved') or (found['detail'] if found['status'] in PROBLEMS else '')
    return {**item, 'unresolved': unresolved} if unresolved else item


def previous(history, origin, day):
    """今日より前で最も新しい、同じサイトの照合をURLごとに返す。"""
    before = {}
    for path in sorted((history / FOLDER).glob('????-??-??.json'), reverse=True):
        record = load(path, origin) if path.stem < day.isoformat() else {}
        for item in record.get('items', []):
            before.setdefault(item['url'], item)
        if record.get('complete'):
            break
    return before


def check(root, history, origin, now, *, permitted=None, get=follow):
    """1日1回だけ照合する。同じ日の2回目以降は保存済みの結果を使う。"""
    path = history / FOLDER / f'{now.date().isoformat()}.json'
    # 壊れた記録は使い回さず、同じ日でも照合し直す。
    if (saved := load(path, origin)).pop('complete', False):
        return saved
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
    record = load(files[-1], origin) if files else {}
    try:
        return record if record and (today - today.fromisoformat(record['date'])).days <= FRESH_DAYS else {}
    except ValueError:
        return {}


def problems(record):
    """記載の不足かページの消失を実際に確認し、まだ直ったことを確認できていない掲載だけを返す。"""
    return [{'title': f'{item["label"]}（{item["url"]}）', 'gap': item.get('unresolved') or item['detail']}
            for item in record.get('items', []) if item['status'] in PROBLEMS or item.get('unresolved')]
