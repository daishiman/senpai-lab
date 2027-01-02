"""明石AIラボの公開Peatixイベントを週ごとに取得し、表示用の項目だけ保存する。"""

import argparse
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / 'site/src/data/akashi-events.json'
GROUP_URL = 'https://akashi-ai-lab.peatix.com/'
GROUP_ID = 16591453  # 本人のグループページのcanonicalと公開グループ情報で照合済み
API_URL = f'https://peatix-api.com/v4/groups/{GROUP_ID}/upcoming-events'
INTERVAL = timedelta(days=7)
LIMIT = 2_000_000
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36',
    'Accept': 'application/json',
    'Accept-Language': 'ja-JP,ja;q=0.9',
    'Cache-Control': 'no-cache',
}
API_HEADERS = {**HEADERS, 'Origin': GROUP_URL.rstrip('/'), 'Referer': GROUP_URL,
               'Peatix-API-Version': '2025-01-31'}
TOKYO = timezone(timedelta(hours=9))
# 説明文の「【開催日時】 2027年1月16日（土） 13:30 〜 16:00」。
WRITTEN_TIME = re.compile(r'開催日時】?\s*(\d{4})年(\d{1,2})月(\d{1,2})日[^\d]{0,8}(\d{1,2})[:：](\d{2})\s*[〜～~\-–—]\s*(\d{1,2})[:：](\d{2})')
ERRORS = (URLError, TimeoutError, OSError, ValueError, KeyError, TypeError, AttributeError)


def read_json(url, headers):
    with urlopen(Request(url, headers=headers), timeout=12) as response:
        if response.geturl() != url or response.headers.get_content_type() != 'application/json':
            raise ValueError('取得先または応答形式が一致しません')
        body = response.read(LIMIT + 1)
    if len(body) > LIMIT:
        raise ValueError('告知データが大きすぎます')
    return json.loads(body)


def date(value):
    result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        raise ValueError('開催時刻にタイムゾーンがありません')
    return result.astimezone(timezone.utc)


def iso(value):
    return value.astimezone(timezone.utc).isoformat(timespec='seconds')


class Description(HTMLParser):
    """公開説明の段落と見出しを、HTMLを実行せずテキストとして取得する。"""
    block_tags = {'p', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'div'}

    def __init__(self):
        super().__init__()
        self.blocks = []
        self.parts = []
        self.tag = 'p'
        self.suppressed = False

    def flush(self):
        value = ' '.join(''.join(self.parts).split())
        if value:
            self.blocks.append((self.tag, value))
        self.parts.clear()

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.suppressed = True
        elif tag in self.block_tags:
            self.flush()
            self.tag = tag
        elif tag == 'br':
            self.parts.append(' ')

    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.suppressed = False
        elif tag in self.block_tags:
            self.flush()

    def handle_data(self, data):
        if not self.suppressed:
            self.parts.append(data)


def blocks(description):
    parser = Description()
    parser.feed(description)
    parser.close()
    parser.flush()
    return parser.blocks


def held_at(item):
    """開催の開始と終了。日時欄の午前・午後の入れ間違いに備え、説明文に開催日時があればその時刻を使う。

    日付まで違うときは、どちらが正しいか決められないので None を返す。
    """
    start, end = date(item['start']['utc']), date(item['end']['utc'])
    written = WRITTEN_TIME.search(' '.join(text for _, text in blocks(item['details'].get('description') or '')))
    if written:
        year, month, day, *clock = map(int, written.groups())
        times = [datetime(year, month, day, *pair, tzinfo=TOKYO) for pair in (clock[:2], clock[2:])]
        if times[0].date() != start.astimezone(TOKYO).date():
            return None
        start, end = times
    return start, end


def excerpt(description):
    intro, topics = [], []
    section = ''
    for tag, text in blocks(description):
        if tag.startswith('h'):
            section = text
            continue
        # 要約欄には連絡先や公開サイトで避けている専門用語を転記しない。
        if re.search(r'https?://|@|ハーネス|化学工学|github', text, re.I):
            continue
        if not section or 'イベント概要' in section:
            if len(intro) < 3 and len(text) <= 220:
                intro.append(text)
        elif re.search(r'扱うこと|学べること|勉強会の内容|開催内容|テーマ', section) and tag == 'li':
            if len(topics) < 4 and len(text) <= 150:
                topics.append(text)
    return intro, topics


def public_event(item, now):
    if item['groupId'] != GROUP_ID:
        raise ValueError('別グループのイベントが含まれています')
    if item['privacySettings']['type'] != 'public' or item['status'] != 'open':
        return None
    held = held_at(item)
    if held is None:
        print(f'イベント{item["id"]}は、日時欄と説明文の開催日が違うため掲載しません。Peatixを確かめてください。', file=sys.stderr)
        return None
    start, end = held
    if start >= end:
        raise ValueError('イベントの日時が不正です')
    if start <= now:
        return None
    identifier = item['id']
    if type(identifier) is not int or identifier <= 0:
        raise ValueError('イベントIDが不正です')
    url = f'https://peatix.com/event/{identifier}'
    if item['details']['longUrl'] != url:
        raise ValueError('イベントのURLが一致しません')
    intro, topics = excerpt(item['details'].get('description') or '')
    location = item.get('locationSettings') or {}
    prices = sorted({ticket['price'] for ticket in item.get('tickets', [])
                     if ticket.get('currency', {}).get('code') == 'JPY'
                     and type(ticket.get('price')) is int and ticket['price'] >= 0})
    fee = ''
    if prices:
        fee = '無料' if prices == [0] else (f'{prices[0]:,}円' if len(prices) == 1 else f'{prices[0]:,}円〜{prices[-1]:,}円')
    return {'id': identifier, 'title': item['name'].strip(), 'url': url,
            'startAt': iso(start), 'endAt': iso(end),
            'venue': (location.get('venueName') or ('オンライン' if item.get('locationType') == 'online' else '')).strip(),
            'address': (location.get('venueAddress') or '').strip(), 'fee': fee,
            'intro': intro, 'topics': topics}


def validate(snapshot):
    if snapshot['source'] != GROUP_URL or set(snapshot) != {'source', 'checkedAt', 'events'}:
        raise ValueError('明石AIラボの告知データではありません')
    date(snapshot['checkedAt'])
    seen = set()
    for event in snapshot['events']:
        if set(event) != {'id', 'title', 'url', 'startAt', 'endAt', 'venue', 'address', 'fee', 'intro', 'topics'}:
            raise ValueError('告知データの項目が一致しません')
        identifier = event['id']
        if type(identifier) is not int or identifier <= 0 or identifier in seen or event['url'] != f'https://peatix.com/event/{identifier}':
            raise ValueError('イベントIDまたはURLが不正です')
        seen.add(identifier)
        if date(event['startAt']) >= date(event['endAt']) or not event['title'].strip():
            raise ValueError('イベント名または日時が不正です')
        for key in ('title', 'venue', 'address', 'fee'):
            if not isinstance(event[key], str) or len(event[key]) > 300:
                raise ValueError('告知の表示項目が不正です')
        for key in ('intro', 'topics'):
            if not isinstance(event[key], list) or not all(isinstance(text, str) and len(text) <= 220 for text in event[key]):
                raise ValueError('告知の説明が不正です')
    return snapshot


def fetch_events(now):
    events = []
    page = 1
    while True:
        result = read_json(f'{API_URL}?{urlencode({"currentPage": page, "itemPerPage": 20})}', API_HEADERS)
        info = result['paginationInfo']
        if info['currentPage'] != page or not 0 <= info['totalPages'] <= 100:
            raise ValueError('イベント一覧のページ番号が不正です')
        events.extend(event for item in result['data'] if (event := public_event(item, now)) is not None)
        if page >= info['totalPages']:
            break
        page += 1
    snapshot = {'source': GROUP_URL, 'checkedAt': iso(now),
                'events': sorted(events, key=lambda event: event['startAt'])}
    return validate(snapshot)


def save_snapshot(path, value):
    with NamedTemporaryFile(dir=path.parent, mode='w', encoding='utf-8', delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
            file.close()
            temporary.chmod(0o644)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def refresh(path, origin, now, *, force=False):
    previous = validate(json.loads(path.read_text(encoding='utf-8')))
    live_read = not origin
    if origin:
        parsed = urlsplit(origin)
        if parsed.scheme != 'https' or not parsed.hostname or origin != f'https://{parsed.netloc}' or parsed.username:
            raise ValueError('本番サイトのURLが不正です')
        try:
            live = validate(read_json(f'{origin}/akashi-events.json', HEADERS))
            live_read = True
            if date(live['checkedAt']) > date(previous['checkedAt']):
                previous = live
        except ERRORS as error:
            print(f'公開中の告知記録を取得できませんでした（{type(error).__name__}）。Peatixを確認します。', file=sys.stderr)
    if force or not live_read or now - date(previous['checkedAt']) >= INTERVAL:
        try:
            previous = fetch_events(now)
            print(f'明石AIラボの開催予定をPeatixから取得しました（{len(previous["events"])}件）。')
        except ERRORS as error:
            # 一時障害では確認日を進めず、次の日次配信で再度取得する。
            print(f'Peatixの取得に失敗しました（{type(error).__name__}）。前回確認した告知を保持します。', file=sys.stderr)
    else:
        print('明石AIラボの告知は7日以内に確認済みです。')
    if json.loads(path.read_text(encoding='utf-8')) != previous:
        save_snapshot(path, previous)
    return previous


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--force', action='store_true', help='今すぐPeatixを確認する')
    args = parser.parse_args()
    refresh(SNAPSHOT, os.environ.get('SENPAI_SITE_ORIGIN'), datetime.now(timezone.utc), force=args.force)


if __name__ == '__main__':
    main()
