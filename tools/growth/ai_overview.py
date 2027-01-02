"""明石の順位を調べるときだけ、GoogleのAIによる概要も確認する。"""
from datetime import timedelta
from urllib.parse import urlsplit

from hyogo_areas import FIRST

# 残高は1〜2件遅れて減るため、その程度の差では止めない。
DEBIT_LIMIT, PAUSE_DAYS = 5, 7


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
    shown = broken = False
    while stack:
        key, value, depth = stack.pop()
        if isinstance(value, (list, dict)):
            remaining -= len(value)
            if remaining < 0 or depth >= 20:
                return 'unknown'
            children = value.items() if isinstance(value, dict) else enumerate(value)
            stack.extend((k, v, depth+1) for k, v in children)
        elif isinstance(value, str) and value[:8].lower().startswith(('https://', 'http://')):
            # 本文中の言及や転送先のパラメーターはリンクに含めない。
            try:
                url = urlsplit(value)
                if not url.hostname or url.username is not None or url.port == 0 or any(c.isspace() for c in value):
                    broken = True
                elif url.hostname in (own, 'www.' + own):
                    return 'cited'
                else:
                    shown = True
            except ValueError:
                broken = True
        elif key in ('url', 'link', 'href'):
            broken = True
        elif key in ('text', 'snippet', 'content') and isinstance(value, str) and value.strip():
            shown = True
    return 'shown' if shown and not broken else 'unknown'


class Observation:
    def __init__(self, state, day, topics, available):
        self.day = day
        self.terms = targets(day, topics)
        self.log = state.setdefault('ai_overview', {})
        # 追加分の記録が壊れていても通常の順位取得は続ける。
        if (not isinstance(self.log, dict) or not isinstance(self.log.get('results', {}), dict)
                or not isinstance(self.log.get('pause_until', ''), str)
                or not isinstance(self.log.get('recent', []), list)
                or not all(type(ok) is bool for ok in self.log.get('recent', []))):
            self.log = {}
            self.terms = set()
        self.check_balance(available)
        if self.log.get('day') != day.isoformat():
            self.log.update(day=day.isoformat(), results={})
        self.results = self.log.setdefault('results', {})

    def includes(self, term, city):
        return (city == FIRST and term in self.terms and term not in self.results and len(self.results) < 5
                and self.day.isoformat() > self.log.get('pause_until', ''))

    def record(self, term, result, origin, before):
        supported = any(value in ('shown', 'cited') for value in self.results.values())
        self.results[term] = classify(result, term, origin, supported=supported)
        if result is not None:
            self.log['balance_before'] = before
        # 概要が出なくても順位が取れれば成功。再開後は新しい5件で判断する。
        recent = (self.log.get('recent', []) + [result is not None])[-5:]
        if len(recent) == 5 and sum(recent) < 4:
            self.pause()
            recent = []
        self.log['recent'] = recent

    def pause(self):
        self.log['pause_until'] = (self.day + timedelta(days=PAUSE_DAYS)).isoformat()

    def check_balance(self, available):
        # 送信直後の照会に失敗したら、再開時の照会で比べる。
        before = self.log.pop('balance_before', None)
        if type(before) is int and before - available > DEBIT_LIMIT:
            self.pause()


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
