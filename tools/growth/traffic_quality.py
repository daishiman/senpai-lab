"""GA4の集計に、自動除外をすり抜けたボットの兆候がないかを点検する。

集計から除外はしない。区分ごとの兆候と根拠の数値を示し、除外するかどうかは人が決める。
"""
from urllib.error import HTTPError

from visitor_profile import keys_valid, numbers_valid, summarize_rows


QUALITY_REPORTS = {
    'quality_channels': ('sessionDefaultChannelGroup',),
    'quality_environments': ('country', 'operatingSystem', 'browser', 'language'),
}
# activeUsers・newUsersは日別の人数。複数日の合計は延べ人数として比率の計算だけに使う。
QUALITY_METRICS = ['sessions', 'engagedSessions', 'activeUsers', 'newUsers', 'screenPageViews', 'userEngagementDuration']
FIELDS = ('sessions', 'engaged_sessions', 'users', 'new_users', 'views', 'seconds')

# 割合は、管理画面の他の判断と同じ20セッション以上で評価する。
MIN_SESSIONS = 20
SHORT_SECONDS_PER_SESSION = 5
SINGLE_VIEWS_PER_SESSION = 1.2
SINGLE_NEW_USER_RATE = 0.9
LOW_ENGAGEMENT_RATE = 0.2
# 1訪問で多数のページを読まずに巡る動きは、少ない訪問でも閲覧数を大きく歪める。
CRAWL_MIN_VIEWS = 20
CRAWL_VIEWS_PER_SESSION = 10
CRAWL_SECONDS_PER_VIEW = 3
SURGE_RATIO = 3
RECENT_DAYS = 7
SURGE_BASE_DAYS = 7
REVIEW_SIGNS = 3


def collect_traffic_quality(report, limited):
    """任意の内訳として取得し、失敗しても基本の日次集計に影響させない。"""
    result = {}
    for name, dimensions in QUALITY_REPORTS.items():
        before = len(limited)
        try:
            rows = [[list(keys), list(metrics)] for keys, metrics in report(list(dimensions), QUALITY_METRICS, limit=5000)]
            if not all(row_valid(row, dimensions) for row in rows):
                raise ValueError('ボット点検の集計形式不一致')
            status = 'limited' if len(limited) > before else 'ok' if rows else 'no_rows'
            result[name] = {'status': status, 'rows': rows if status == 'ok' else []}
        except (HTTPError, OSError, ValueError, KeyError, TypeError, IndexError) as error:
            result[name] = {'status': 'unavailable', 'rows': [], 'detail': type(error).__name__}
        finally:
            del limited[before:]
    return result


def row_valid(row, dimensions):
    return (isinstance(row, (list, tuple)) and len(row) == 2 and keys_valid(row[0], dimensions)
            and numbers_valid(row[1], len(QUALITY_METRICS)) and row[1][1] <= row[1][0])


def quality_rows(record, name):
    profile = record.get('visitor_profile')
    data = profile.get(name) if isinstance(profile, dict) else None
    if data is None:
        return 'missing', []
    if not isinstance(data, dict):
        return 'unavailable', []
    if data.get('status') != 'ok':
        return data.get('status', 'missing'), []
    rows = data.get('rows')
    if not isinstance(rows, list) or not rows or not all(row_valid(row, QUALITY_REPORTS[name]) for row in rows):
        return 'unavailable', []
    return ('retained' if data.get('latest_status') else 'ok'), rows


def find_signs(row, surge=None):
    """1区分の集計から、成立した兆候と根拠の数値を返す。"""
    sessions, views, users, seconds = row['sessions'], row['views'], row['users'], row['seconds']
    signs = []
    if sessions >= MIN_SESSIONS:
        if seconds / sessions < SHORT_SECONDS_PER_SESSION:
            signs.append({'key': 'short', 'label': '滞在がほぼゼロ', 'evidence': f'1訪問あたり{seconds / sessions:.1f}秒'})
        if (users and views / sessions <= SINGLE_VIEWS_PER_SESSION
                and row['new_users'] / users >= SINGLE_NEW_USER_RATE):
            signs.append({'key': 'single', 'label': '新規の1ページ閲覧だけ',
                          'evidence': f'利用者{users:g}・訪問{sessions:g}・閲覧{views:g}、新規{row["new_users"] / users:.0%}'})
        if row['engaged_sessions'] / sessions < LOW_ENGAGEMENT_RATE:
            signs.append({'key': 'low_engagement', 'label': '反応率が極端に低い',
                          'evidence': f'反応のあった訪問{row["engaged_sessions"] / sessions:.1%}'})
    if (sessions and views >= CRAWL_MIN_VIEWS and views / sessions >= CRAWL_VIEWS_PER_SESSION
            and seconds / views < CRAWL_SECONDS_PER_VIEW):
        signs.append({'key': 'crawl', 'label': '読まずに多数のページを巡回',
                      'evidence': f'1訪問{views / sessions:.1f}閲覧、1閲覧{seconds / views:.1f}秒'})
    if surge:
        signs.append({'key': 'surge', 'label': '急に増えた', 'evidence': surge})
    return signs


def decide_verdict(signs):
    """巡回は単独で、他の兆候は3つ以上重なったときに '要確認' とし、それ以外は '経過観察' とする。

    短い滞在・1ページだけ・低い反応率は、すぐ帰った人でも同時に出やすい。急増は投稿や掲載でも起きる。
    """
    if len(signs) >= REVIEW_SIGNS or any(sign['key'] == 'crawl' for sign in signs):
        return '要確認'
    return '経過観察'


def assess(rows, surges=None):
    """集計行を点検し、兆候のある区分を影響の大きい順に返す。"""
    surges = surges or {}
    totals = {key: sum(row[key] for row in rows) for key in ('sessions', 'views')}
    flagged = []
    for row in rows:
        signs = find_signs(row, surges.get(tuple(row['keys'])))
        if signs:
            flagged.append({**row, 'signs': signs, 'verdict': decide_verdict(signs),
                            'session_share': row['sessions'] / totals['sessions'] if totals['sessions'] else None,
                            'view_share': row['views'] / totals['views'] if totals['views'] else None})
    flagged.sort(key=lambda row: (-max(row['session_share'] or 0, row['view_share'] or 0), row['keys']))
    return {'flagged': flagged, 'checked': len(rows),
            'insufficient': sum(row['sessions'] < MIN_SESSIONS for row in rows)}


def assess_day(record, name):
    """1日分の点検。急増は比較期間が必要なため判定しない。"""
    status, rows = quality_rows(record, name)
    return {'status': status, **assess([{'keys': list(keys), **dict(zip(FIELDS, metrics))} for keys, metrics in rows])}


def find_surges(daily, name):
    """直近7日の訪問構成比を、それ以前と比べる。サイト全体の伸びは急増と扱わない。"""
    recent = summarize_rows(daily[-RECENT_DAYS:], name, quality_rows, FIELDS)
    base = summarize_rows(daily[:-RECENT_DAYS], name, quality_rows, FIELDS)
    if not recent['total'] or base['days']['ok'] < SURGE_BASE_DAYS or base['total'] < MIN_SESSIONS:
        return {}
    before = {tuple(row['keys']): row['sessions'] / base['total'] for row in base['rows']}
    truncated = base['row_count'] > len(base['rows'])
    result = {}
    for row in recent['rows']:
        key, now = tuple(row['keys']), row['sessions'] / recent['total']
        if row['sessions'] < MIN_SESSIONS or (key not in before and truncated):
            continue
        if now >= SURGE_RATIO * before.get(key, 0):
            result[key] = f'訪問の構成比{before.get(key, 0):.1%}→{now:.1%}'
    return result


def build_quality(daily, length):
    """直近の指定日数を区分ごとに点検する。dailyは比較用に28日分を受け取る。"""
    result = {}
    for name in QUALITY_REPORTS:
        summary = summarize_rows(daily[-length:], name, quality_rows, FIELDS)
        result[name] = {'days': summary['days'], 'row_count': summary['row_count'],
                        **assess(summary['rows'], find_surges(daily, name))}
    return result
