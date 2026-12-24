"""定点検索・各回の改善・記事更新の予定（日本時間の日付）。"""
from datetime import date, timedelta


START = date(2026, 12, 21)
# 2026-12-23の本人指定。上位表示の実測が揃うまで3回の集中観測を続ける。
# 順位・AI引用を評価して通常運用への切替日を決めたときだけ設定する。
SEARCH_DAILY_FROM = None
ARTICLE_NORMAL_FROM = START + timedelta(days=30)
ARTICLE_LAST_INTENSIVE = START + timedelta(days=27)
FIRST_WEEKLY = ARTICLE_NORMAL_FROM + timedelta(days=(-ARTICLE_NORMAL_FROM.weekday()) % 7)
SEARCH_HOURS = (7, 13, 19)
DAILY_HOUR = 13
# Googleの通常検索に東京のデバイス位置指定を加えた日。
TOKYO_SEARCH_START = date(2026, 12, 23)
# 2026-12-24の本人指定。東京を1日2回（7時・19時）、位置指定なしを1日1回（13時）に分け、どちらも全語を検索する。
ALTERNATE_LOCATION_START = date(2026, 12, 25)
# 2026-12-24の本人指定。検索のたびに評価・改善判断を行う運用を、終了日を設けずに続ける。
ROUND_IMPROVEMENT_START = date(2026, 12, 24)


def improve_each_round(day):
    return day >= ROUND_IMPROVEMENT_START


def cycle_key(day, slot=None):
    if slot is not None and slot not in SEARCH_HOURS:
        raise ValueError('検索改善の時間帯が不正です')
    return str(day) if slot is None else f'{day}-{slot:02d}'


def cycle_folder(history, day, slot=None):
    folder = history / 'search-cycle' / str(day)
    return folder if slot is None else folder / 'rounds' / f'{slot:02d}'


def search_hours(day):
    return (DAILY_HOUR,) if SEARCH_DAILY_FROM is not None and day >= SEARCH_DAILY_FROM else SEARCH_HOURS


def search_rotation_index(day, hour):
    """1日1回に移っても巡回対象を毎日一つずつ進める。"""
    if SEARCH_DAILY_FROM is None or day < SEARCH_DAILY_FROM:
        return day.toordinal() * len(SEARCH_HOURS) + SEARCH_HOURS.index(hour)
    return SEARCH_DAILY_FROM.toordinal() * len(SEARCH_HOURS) + (day - SEARCH_DAILY_FROM).days


def google_conditions(day, hour):
    """その回に行うGoogle検索の条件。google は東京指定、google-local は位置指定なし（明石の実際の所在地）。"""
    if day < TOKYO_SEARCH_START:
        return ('google',)
    if day < ALTERNATE_LOCATION_START or len(search_hours(day)) == 1:
        return ('google-local', 'google')
    return ('google-local',) if hour == DAILY_HOUR else ('google',)


def web_rotation_index(day, hour, steps):
    """steps回で一巡する検索語の順番。

    13時の位置指定なしは、同じ日に比べられるよう7時の東京と同じ語にする。19時の東京は半周先の語にして、
    東京は約steps/2日、位置指定なしはsteps日で全語を一巡する。
    """
    if day < ALTERNATE_LOCATION_START or len(search_hours(day)) == 1:
        return search_rotation_index(day, hour)
    return day.toordinal() + ((steps + 1) // 2 if hour == SEARCH_HOURS[-1] else 0)


def article_period(day):
    """直近の編集対象期間 [開始日, 終了日)。切替時も重複や欠落を作らない。"""
    if START <= day < FIRST_WEEKLY:
        elapsed = min((day - START).days, (ARTICLE_LAST_INTENSIVE - START).days)
        end = START + timedelta(days=(elapsed // 3) * 3)
        return end - timedelta(days=7 if end == START else 3), end
    end = day - timedelta(days=day.weekday())
    start = ARTICLE_LAST_INTENSIVE if end == FIRST_WEEKLY else end - timedelta(days=7)
    return start, end


def article_due(day):
    return article_period(day)[1] == day


def article_theme(day):
    if not START <= day < ARTICLE_NORMAL_FROM:
        return None
    themes = (
        'AI業務効率化・導入支援の具体的な実践',
        '建設業・事務・営業など業務別の改善方法',
        'AI導入の費用・期間・効果の測定方法',
        '法人AI研修・地域活動・導入後の改善',
    )
    return themes[min((day - START).days // 7, len(themes) - 1)]


def schedule_summary(day, *, article_decided_today=False):
    next_article = day + timedelta(days=1) if article_decided_today else day
    while not article_due(next_article):
        next_article += timedelta(days=1)
    return {
        'improvement_hours': list(search_hours(day)) if improve_each_round(day) else [21],
        'start': START.isoformat(), 'search_daily_from': SEARCH_DAILY_FROM.isoformat() if SEARCH_DAILY_FROM else None,
        'article_normal_from': ARTICLE_NORMAL_FROM.isoformat(),
        'article_interval': 3 if START <= day < ARTICLE_NORMAL_FROM else 7,
        'next_article': next_article.isoformat(), 'theme': article_theme(day),
        'review_dates': [(START + timedelta(days=days)).isoformat() for days in (30, 60, 90)],
    }
