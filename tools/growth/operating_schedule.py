"""毎日の確認・改善と記事更新の予定（日本時間）。時刻の正本で、登録スクリプト・監視・手順書はここに合わせる。"""
from datetime import date, datetime, timedelta


START = date(2026, 12, 21)
ARTICLE_NORMAL_FROM = START + timedelta(days=30)
ARTICLE_LAST_INTENSIVE = START + timedelta(days=27)
FIRST_WEEKLY = ARTICLE_NORMAL_FROM + timedelta(days=(-ARTICLE_NORMAL_FROM.weekday()) % 7)
OBSERVATION_LIMIT = 3

# 画面の自動検索（Google・Bing・各AI）の回。2026-12-26の本人の決定で、すべて止めた。
# 検索サービス・AIの規約が画面の自動操作を認めず、自分の検索がSearch Consoleの表示回数にも混ざるため。
# 時刻は、止めるまでの記録を読むために残す。
SEARCH_HOURS = (7, 13, 19)
SCREEN_SEARCH_STOP = datetime(2026, 12, 26, 14, 15)
# 毎日1回の確認。Search Console・GA4の集計（10時30分）の後に、改善の候補を選んで判断する。
REVIEW_HOUR = 11
CYCLE_HOURS = (*SEARCH_HOURS, REVIEW_HOUR)
# 位置指定なしのGoogle検索と、1日1回だけ確かめる質問を行う回。
DAILY_HOUR = 13
# ほかの定期実行の開始時刻（時, 分）。
RETRY_TIMES = ((12, 30), (15, 30), (18, 30), (21, 30))
READINGS_TIME = (8, 0)
COLLECT_TIME = (10, 30)
# 共通の鍵を使う処理の終わりを待つ上限。定点検索があった日は、次の定点の直前は待たずに次の実行機会へ回す。
LOCK_WAIT = timedelta(minutes=90)
ROUND_GUARD = timedelta(minutes=30)
# 1回の処理と、終わらない作業・本番の反映を待つ上限。どちらもその日のうちに知らせる。
WORK_LIMIT = timedelta(hours=4)
# Googleの通常検索に東京のデバイス位置指定を加えた日。
TOKYO_SEARCH_START = date(2026, 12, 23)
# 2026-12-24の本人指定。東京を1日2回（7時・19時）、位置指定なしを1日1回（13時）に分け、どちらも全語を検索する。
ALTERNATE_LOCATION_START = date(2026, 12, 25)
# 2026-12-24の本人指定。この日から、改善の判断を回ごとに記録する。2026-12-27からは毎日1回。
ROUND_IMPROVEMENT_START = date(2026, 12, 24)


def cycle_key(day, slot=None):
    if slot is not None and slot not in CYCLE_HOURS:
        raise ValueError('検索改善の時間帯が不正です')
    return str(day) if slot is None else f'{day}-{slot:02d}'


def cycle_folder(history, day, slot=None):
    folder = history / 'search-cycle' / str(day)
    return folder if slot is None else folder / 'rounds' / f'{slot:02d}'


def search_hours(day):
    """その日に予定した画面の自動検索の回。止めた後は空。"""
    if day < SCREEN_SEARCH_STOP.date():
        return SEARCH_HOURS
    return tuple(hour for hour in SEARCH_HOURS if day == SCREEN_SEARCH_STOP.date() and hour < SCREEN_SEARCH_STOP.hour)


def review_hours(day):
    """その日に、改善の候補を選んで判断する回。検索を止めるまでは検索のたび、止めた後は毎日1回。"""
    return search_hours(day) or (REVIEW_HOUR,)


def publication_week(day):
    """公開を1回までとする週（月曜〜日曜）の初日と最終日。"""
    monday = day - timedelta(days=day.weekday())
    return monday, monday + timedelta(days=6)


def last_review_run(now):
    """直近に始まる予定だった、毎日の確認（予備の時刻を含む）の時刻。"""
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    times = ((REVIEW_HOUR, 0), *RETRY_TIMES)
    return max(at for days in (0, 1) for hour, minute in times
               if (at := today - timedelta(days=days) + timedelta(hours=hour, minutes=minute)) <= now)


def lock_wait_seconds(now):
    """鍵や公開の検査を待ってよい秒数。日をまたがず、定点検索があった日は次の定点の開始も遅らせない。"""
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    rounds = [today + timedelta(hours=hour) for hour in search_hours(now.date())]
    limit = min((at - ROUND_GUARD for at in rounds if at > now), default=today + timedelta(days=1))
    return max(0, min(LOCK_WAIT, limit - now).total_seconds())


def search_rotation_index(day, hour):
    return day.toordinal() * len(SEARCH_HOURS) + SEARCH_HOURS.index(hour)


def google_conditions(day, hour):
    """その回に行うGoogle検索の条件。google は東京指定、google-local は位置指定なし（明石の実際の所在地）。"""
    if day < TOKYO_SEARCH_START:
        return ('google',)
    if day < ALTERNATE_LOCATION_START:
        return ('google-local', 'google')
    return ('google-local',) if hour == DAILY_HOUR else ('google',)


def web_rotation_index(day, hour, steps):
    """steps回で一巡する検索語の順番。

    13時の位置指定なしは、同じ日に比べられるよう7時の東京と同じ語にする。19時の東京は半周先の語にして、
    東京は約steps/2日、位置指定なしはsteps日で全語を一巡する。
    """
    if day < ALTERNATE_LOCATION_START:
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
        'start': START.isoformat(),
        'article_normal_from': ARTICLE_NORMAL_FROM.isoformat(),
        'article_interval': 3 if START <= day < ARTICLE_NORMAL_FROM else 7,
        'next_article': next_article.isoformat(), 'theme': article_theme(day),
        'review_dates': [(START + timedelta(days=days)).isoformat() for days in (30, 60, 90)],
    }
