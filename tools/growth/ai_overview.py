"""明石の順位を調べるときだけ、GoogleのAIによる概要も確認する。"""
from datetime import timedelta
import re
from urllib.parse import urlsplit

from hyogo_areas import FIRST

# 残高は1〜2件遅れて減る。1件ずつでは遅れに隠れるため、その日の累計で余分に減った数を見る。
DEBIT_LIMIT, PAUSE_DAYS = 5, 7
# 追加の消費が遅れて反映されても、残しておく予備の枠に届かない数。これより少ない日は概要を頼まない。
MIN_LEFT = 100
URL_FIELDS = {'url', 'link', 'href', 'target'}
LINKS = URL_FIELDS | {'ref', 'refs', 'reference', 'references', 'source', 'sources', 'citation', 'citations', 'links'}
TEXTS = {'text', 'snippet', 'content'}
IMAGE = re.compile(r'image|img|thumb|icon|logo|photo|picture|video', re.I)
IMAGE_FILE = re.compile(r'\.(?:png|jpe?g|webp|gif|svg|avif|ico)$', re.I)
RELAYS = {'google.com', 'www.google.com', 'google.co.jp', 'www.google.co.jp'}


def targets(day, topics):
    # 重点10語を交互に調べる。送信順や中断の影響を受けない。
    return {f'{FIRST} {topic}' for topic in topics[day.toordinal() % 2::2][:5]}


def classify(result, term, origin, *, supported=False):
    """指定付きで順位を取得できた応答だけを調べる。"""
    if not result or result.get('spelling', {}).get('original_empty'):
        return 'unknown'
    if 'ai_overview' not in result:
        # 同じ日の解析済み応答で概要を読めると確かめるまでは、項目の省略を区別できない。
        matched = result.get('general', {}).get('detected_query') == term
        return 'absent' if supported and matched and result.get('organic') else 'unknown'
    block = result['ai_overview']
    if block == []:
        return 'absent'
    if not isinstance(block, (list, dict)):
        return 'unknown'
    own = urlsplit(origin).hostname
    stack = [('', block, 0)]
    remaining = 1000
    shown = cited = False
    while stack:
        key, value, depth = stack.pop()
        if key in URL_FIELDS and not isinstance(value, str):
            return 'unknown'
        if isinstance(value, (list, dict)):
            remaining -= len(value)
            if remaining < 0 or depth >= 20:
                return 'unknown'
            if isinstance(value, dict):
                if value.get('error') or value.get('errors') or (key in LINKS and not value):
                    return 'unknown'
                if IMAGE.search(str(value.get('type', ''))):
                    continue
                # 画像は出典に含めない。一覧の中の値は、その一覧の項目名で判断する。
                stack.extend((str(k).lower(), v, depth+1) for k, v in value.items() if not IMAGE.search(str(k)))
            else:
                stack.extend((key, v, depth+1) for v in value)
        elif key in LINKS:
            if not isinstance(value, str) or not value.strip():
                return 'unknown'
            # 出典名だけの文字列は、リンクが壊れているとはみなさない。
            if not value.lower().startswith(('https://', 'http://')):
                if key in URL_FIELDS:
                    return 'unknown'
                continue
            try:
                url = urlsplit(value)
                if not url.hostname or url.username is not None or url.port == 0 or any(c.isspace() for c in value):
                    return 'unknown'
                elif url.hostname in RELAYS and url.path in ('/url', '/goto'):
                    # 中継リンクの先は確定できない。
                    return 'unknown'
                elif IMAGE_FILE.search(url.path):
                    continue
                elif url.hostname in (own, 'www.' + own):
                    cited = True
                else:
                    shown = True
            except ValueError:
                return 'unknown'
        elif key in TEXTS and isinstance(value, str) and value.strip():
            # 本文中のURLは言及であり、出典のリンクに数えない。
            shown = True
    return 'cited' if cited else 'shown' if shown else 'unknown'


class Observation:
    def __init__(self, state, day, topics, available, spent):
        self.day = day
        self.terms = targets(day, topics)
        self.log = state.setdefault('ai_overview', {})
        # 追加分の記録が壊れていても通常の順位取得は続ける。
        if (not isinstance(self.log, dict) or not isinstance(self.log.get('results', {}), dict)
                or not isinstance(self.log.get('pause_until', ''), str)
                or not isinstance(self.log.get('recent', []), list)
                or not all(type(ok) is bool for ok in self.log.get('recent', []))
                or not isinstance(self.log.get('balance', {}), dict)
                or ('balance' in self.log and not all(type(self.log['balance'].get(k)) is int
                                                     for k in ('left','spent','latest')))):
            self.log = {}
            self.terms = set()
        if self.log.get('day') != day.isoformat():
            # 前日の最後の消費が遅れて反映された分は、朝の残高で確かめる。
            self.check_balance(available)
            self.log.update(day=day.isoformat(), results={})
            self.log.pop('balance', None)
        else:
            self.check_balance(available, spent)
        self.now = available, spent
        self.results = self.log.setdefault('results', {})

    def includes(self, term, city, left):
        return (city == FIRST and term in self.terms and term not in self.results and len(self.results) < 5
                and left > MIN_LEFT and self.day.isoformat() > self.log.get('pause_until', ''))

    def record(self, term, result, origin):
        supported = any(value in ('shown', 'cited') for value in self.results.values())
        outcome = self.results[term] = classify(result, term, origin, supported=supported)
        # 最初に概要を頼む直前の残高と送信数を、その日の比較の基準にする。
        available, spent = self.now
        self.log.setdefault('balance', {'left': available, 'spent': spent, 'latest': spent + 1})
        # 概要が出ないだけなら成功。届いた概要を読み取れない応答は、順位が取れても失敗に数える。
        fine = result is not None and ('ai_overview' not in result or outcome != 'unknown')
        recent = (self.log.get('recent', []) + [fine])[-5:]
        if len(recent) == 5 and sum(recent) < 4:
            self.pause()
            recent = []
        self.log['recent'] = recent

    def pause(self):
        self.log['pause_until'] = (self.day + timedelta(days=PAUSE_DAYS)).isoformat()

    def check_balance(self, available, spent=None):
        """概要を頼み始めてから、送信数より余分に減った数を確かめる。"""
        self.now = available, spent
        balance = self.log.get('balance')
        if not balance:
            return
        if spent is not None:
            balance['latest'] = spent
        if balance['left'] - available - (balance['latest'] - balance['spent']) > DEBIT_LIMIT:
            self.pause()
            # 同じ差で翌日も止め直さない。
            self.log.pop('balance')


def summary(state, topics):
    # 画面に渡すのは当日の重点語と判定だけ。
    log = state.get('ai_overview', {})
    day = state['current'].get('day')
    if not day or not isinstance(log, dict) or day != log.get('day'):
        return {}
    results = log.get('results')
    if not isinstance(results, dict):
        return {}
    return {term: results[term] for term in (f'{FIRST} {topic}' for topic in topics)
            if results.get(term) in ('cited', 'shown', 'absent', 'unknown')}
