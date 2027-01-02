"""日次の公開確認で得たHTMLから、本文を残さずページごとの変更を記録する。"""

from datetime import date, datetime
from hashlib import sha256
from html.parser import HTMLParser
import json
import re
import sys
from zoneinfo import ZoneInfo

from knowledge import save
from monitor_common import JST, moment, read_json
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


def fingerprint(value):
    return sha256(''.join(value.split()).encode()).hexdigest()


def body_fingerprint(html):
    parser = MainText()
    parser.feed(html)
    return fingerprint(DATE.sub('', ''.join(parser.parts)))


def fingerprints(html, titles, descriptions):
    return {'title': fingerprint(''.join(titles)), 'description': fingerprint(''.join(descriptions)),
            'body': body_fingerprint(html)}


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
    last = state['checked_at']
    state['checked_at'] = now.isoformat()
    state['unconfirmed'] = unread if sources or unread else None
    for route, source in sources.items():
        current = fingerprints(*source)
        previous = state['fingerprints'].get(route, current)
        fields = [key for key in FIELDS if previous[key] != current[key]]
        if fields:
            state['changes'].append({'path': route, 'fields': fields, 'checked_at': now.isoformat(),
                                     'previous_at': previous.get('checked_at', last),
                                     'observed': {key: current[key] for key in fields}})
        state['fingerprints'][route] = {**current, 'checked_at': now.isoformat()}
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


def timeline(history, origin, root, improvements, state=None):
    """同じページ・日本日付の項目をまとめる。公開確認日時があれば検索の集計日にも使う。"""
    rows, times = {}, {}
    if state is None:
        state = read_json(history_file(history), {})

    def add(path, day, fields, verified_at=None):
        date.fromisoformat(day)
        key = (day, path)
        row = rows.setdefault(key, {'path': path, 'date': day, 'fields': set()})
        row['fields'].update(field if field in FIELDS else 'body' for field in fields)
        if verified_at:
            times.setdefault(key, {}).setdefault(moment(verified_at), set()).update(fields)
        return row

    published, manual_days = {}, {}
    for row in read_json(root / 'site/src/data/search-intents.json', {}).get('manualPageUpdates', []):
        try:
            change = add(row['path'], row['date'], row.get('fields', []))
            # 公開値のない手動変更も、同じ項目の照合を区切る。
            for field in change['fields'] or FIELDS:
                published.setdefault((row['path'], field), []).append((moment(row['date']), ''))
                manual_days.setdefault((row['path'], field), set()).add(row['date'])
        except (KeyError, TypeError, ValueError):
            state['incomplete'] = True
    for item in improvements:
        if item.get('status') != 'updated' or not item.get('path') or item.get('origin', origin) != origin:
            continue
        proof = item.get('publication') or publication(history, item.get('cycle_id') or item['period_end'], item)
        if proof['state'] != 'verified':
            continue
        at = proof['verified_at']
        before = {**(item.get('before_display') or {}), **(item.get('before') or {})}
        fields = {key if key in FIELDS else 'body' for key, value in (item.get('after') or {}).items() if before.get(key) != value}
        row = add(item['path'], datetime.fromisoformat(at).astimezone(JST).date().isoformat(), fields, at)
        row.setdefault('verified_at', at)
        for field in fields:
            # 本文の一文や冒頭の補足も、公開時の本文全体で照合する。
            if field == 'body':
                value = proof.get('body_fingerprint', '')
            elif isinstance(item['after'][field], str):
                value = fingerprint(item['after'][field])
            else:
                continue
            published.setdefault((item['path'], field), []).append((moment(at), value))

    if state.get('origin') == origin:
        next_change, observed = {}, []
        for row in reversed(state.get('changes', [])):
            if (not isinstance(row, dict) or not isinstance(row.get('path'), str) or not row['path']
                    or not (at := moment(row.get('checked_at'))) or not isinstance(row.get('fields'), list)
                    or not all(field in FIELDS for field in row['fields']) or not isinstance(row.get('observed', {}), dict)):
                state['incomplete'] = True
                continue
            observed.append((row, at))
        windows, explained = {}, {}
        for row, at in observed:
            previous = moment(row.get('previous_at'))
            day, since = (value and value.astimezone(JST).date().isoformat() for value in (at, previous))
            for field in row['fields']:
                windows.setdefault((row['path'], field), []).append((at, since or day, day))
        # 手動変更は日付だけなので、古い順に、その日を含む最初の未使用の観測を1つずつ対応させる。
        for key, days in manual_days.items():
            for edited in sorted(days):
                if found := next((at for at, since, day in sorted(windows.get(key, ()))
                                  if since <= edited <= day and (*key, at) not in explained), None):
                    explained[*key, found] = edited
        for row, at in observed:
            # 日次観測が先のときも、同じ項目の次の変更をまたいで照合しない。
            previous, path = moment(row.get('previous_at')), row['path']
            day, fields = at.astimezone(JST).date().isoformat(), []
            for field in row['fields']:
                key = path, field
                candidates = published.get(key, ())
                latest = max((pair for pair in candidates if previous and previous < pair[0] <= at), default=None)
                following = min((pair for pair in candidates if at < pair[0] and
                                 (key not in next_change or pair[0] < next_change[key])), default=None)
                next_change[key] = at
                # 後日に見つけた手動変更は、変更した日の1件だけに数える。
                if explained.get((*key, at), day) < day:
                    continue
                value = row.get('observed', {}).get(field)
                if not value or not any(pair and pair[1] == value for pair in (latest, following)):
                    fields.append(field)
            if fields:
                add(path, day, fields, row['checked_at'])
    for key, found in times.items():
        rows[key].setdefault('verified_at', max(found).isoformat())
        # 同じ項目の再編集と、検索の集計日をまたぐ変更は時刻を残す。
        repeated = sum(map(len, found.values())) > len(set().union(*found.values()))
        if repeated or len({at.astimezone(PACIFIC).date() for at in found}) > 1:
            rows[key]['verified_ats'] = [at.isoformat() for at in sorted(found)]
    return [{**rows[key], 'fields': [field for field in FIELDS if field in rows[key]['fields']]}
            for key in sorted(rows, reverse=True)]
