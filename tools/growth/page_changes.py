"""日次の公開確認で得たHTMLから、本文を残さずページごとの変更を記録する。"""

from datetime import date, datetime
from hashlib import sha256
from html.parser import HTMLParser
import json
import re
import sys
from zoneinfo import ZoneInfo

from knowledge import save
from monitor_common import JST, read_json
from release import publication
import site_consistency

PACIFIC = ZoneInfo('America/Los_Angeles')
FIELDS = ('title', 'description', 'body')
LISTS = {'news-list', 'side-news', 'article-list', 'reading-directory', 'publishing-entries', 'article-dates', 'update-list'}
DATE = re.compile(r'\d{4}(?:年\d{1,2}月\d{1,2}日|[-/.]\d{1,2}[-/.]\d{1,2})')


class MainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.main = False
        self.skip = []
        self.parts = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == 'main':
            self.main = True
        if self.skip:
            if tag == self.skip[-1]:
                self.skip.append(tag)
        elif (tag in ('nav', 'footer', 'time', 'script', 'style', 'svg', 'template')
              or attributes.get('role') == 'navigation' or 'data-side-news' in attributes
              or LISTS.intersection((attributes.get('class') or '').split())):
            self.skip.append(tag)

    def handle_endtag(self, tag):
        if tag == 'main':
            self.main = False
        if self.skip and self.skip[-1] == tag:
            self.skip.pop()

    def handle_data(self, data):
        if self.main and not self.skip:
            self.parts.append(data)


def fingerprints(html, titles, descriptions):
    parser = MainText()
    parser.feed(html)
    body = DATE.sub('', ''.join(parser.parts))
    values = (''.join(titles), ''.join(descriptions), body)
    return {field: sha256(''.join(value.split()).encode()).hexdigest() for field, value in zip(FIELDS, values)}


def history_file(history):
    return history / 'page-changes/history.json'


def record(history, origin, now, sources):
    path = history_file(history)
    # 壊れた記録を初回扱いで上書きしない。
    state = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {
        'origin': origin, 'checked_at': '', 'fingerprints': {}, 'changes': []}
    today, checked = now.date().isoformat(), state['checked_at'][:10]
    if state['origin'] != origin or checked > today:
        return
    unread = [route for route, source in sources.items() if source is None]
    sources = {route: source for route, source in sources.items() if source is not None}
    if checked == today:
        # 同じ日の2回目以降は、まだ確認できていないページだけを補う。
        missing = state.get('unconfirmed', [])
        if missing is not None:
            sources = {route: source for route, source in sources.items() if route in missing}
            unread = [route for route in missing if route not in sources]
        if not sources:
            return
    state['checked_at'] = now.isoformat()
    state['unconfirmed'] = unread if sources or unread else None
    for route, source in sources.items():
        current = fingerprints(*source)
        previous = state['fingerprints'].get(route, current)
        fields = [key for key in FIELDS if previous[key] != current[key]]
        if fields:
            state['changes'].append({'path': route, 'fields': fields, 'checked_at': now.isoformat()})
        state['fingerprints'][route] = current
    save(path, state)


def capture(history, origin, now):
    sources = {}
    try:
        return site_consistency.capture(origin, sources=sources)
    finally:
        # 一部を取れなくても、ほかのページの確認結果は残す。
        try:
            record(history, origin, now, sources)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            print(f'ページの変更は未確認です（{type(error).__name__}）', file=sys.stderr, flush=True)


def timeline(history, origin, root, improvements):
    """同じページ・日本日付の項目をまとめる。公開確認日時があれば検索の集計日にも使う。"""
    rows, times = {}, {}

    def add(path, day, fields, verified_at=None):
        date.fromisoformat(day)
        key = (day, path)
        row = rows.setdefault(key, {'path': path, 'date': day, 'fields': set()})
        row['fields'].update(field if field in FIELDS else 'body' for field in fields)
        if verified_at:
            row['verified_at'] = verified_at
            times.setdefault(key, set()).add(datetime.fromisoformat(verified_at))

    # 壊れた記録を「変更なし」と扱わない。
    path = history_file(history)
    state = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    if state.get('origin') == origin:
        for row in state.get('changes', []):
            add(row['path'], row['checked_at'][:10], row['fields'], row['checked_at'])
    for row in read_json(root / 'site/src/data/search-intents.json', {}).get('manualPageUpdates', []):
        add(row['path'], row['date'], row.get('fields', []))
    for item in improvements:
        if item.get('status') != 'updated' or not item.get('path') or item.get('origin', origin) != origin:
            continue
        proof = item.get('publication') or publication(history, item.get('cycle_id') or item['period_end'], item)
        if proof['state'] != 'verified':
            continue
        at = proof['verified_at']
        before = {**(item.get('before_display') or {}), **(item.get('before') or {})}
        fields = [key for key, value in (item.get('after') or {}).items() if before.get(key) != value]
        add(item['path'], datetime.fromisoformat(at).astimezone(JST).date().isoformat(), fields, at)
    for key, found in times.items():
        # 検索の集計日をまたぐ変更は、どの日に何度変えたかを比較へ渡す。
        if len({at.astimezone(PACIFIC).date() for at in found}) > 1:
            ats = [at.isoformat() for at in sorted(found)]
            rows[key].update(verified_at=ats[-1], verified_ats=ats)
    return [{**rows[key], 'fields': [field for field in FIELDS if field in rows[key]['fields']]}
            for key in sorted(rows, reverse=True)]
