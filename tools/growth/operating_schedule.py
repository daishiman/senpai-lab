"""毎日の確認・改善と記事更新の予定（日本時間）。時刻の正本で、登録スクリプト・監視・手順書はここに合わせる。"""
from datetime import date, datetime, timedelta


START = date(2026, 12, 21)
ARTICLE_NORMAL_FROM = START + timedelta(days=30)
ARTICLE_LAST_INTENSIVE = START + timedelta(days=27)
FIRST_WEEKLY = ARTICLE_NORMAL_FROM + timedelta(days=(-ARTICLE_NORMAL_FROM.weekday()) % 7)

# 画面の自動検索（Google・Bing・各AI）の回。2026-12-26の本人の決定で、すべて止めた。
# 検索サービス・AIの規約が画面の自動操作を認めず、自分の検索がSearch Consoleの表示回数にも混ざるため。
# 時刻は、止めるまでの記録を読むために残す。
SEARCH_HOURS = (7, 13, 19)
SCREEN_SEARCH_STOP = datetime(2026, 12, 26, 14, 15)
# 9時の作業開始までに管理画面で確認できるよう、集計から30分空けて判断を始める。
COLLECT_TIME = (7, 0)
REVIEW_TIME = (7, 30)
CYCLE_HOURS = tuple(sorted({*SEARCH_HOURS, REVIEW_TIME[0]}))
# ほかの定期実行の開始時刻（時, 分）。
RETRY_TIMES = ((12, 30), (15, 30), (18, 30), (21, 30))
READINGS_TIME = (8, 0)
# 共通の鍵を使う処理の終わりを待つ上限。
LOCK_WAIT = timedelta(minutes=90)
# 1回の処理と、終わらない作業・本番の反映を待つ上限。どちらもその日のうちに知らせる。
WORK_LIMIT = timedelta(hours=4)
# Googleの通常検索に東京のデバイス位置指定を加えた日。
TOKYO_SEARCH_START = date(2026, 12, 23)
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
    return search_hours(day) or (REVIEW_TIME[0],)


def review_minute(day):
    """停止前の記録は正時。毎日の確認は集計後に始まる。"""
    return 0 if day <= SCREEN_SEARCH_STOP.date() else REVIEW_TIME[1]


def due_review_hours(now):
    return tuple(hour for hour in review_hours(now.date())
                 if (hour, review_minute(now.date())) <= (now.hour, now.minute))


def publication_week(day):
    """公開を1回までとする週（月曜〜日曜）の初日と最終日。"""
    monday = day - timedelta(days=day.weekday())
    return monday, monday + timedelta(days=6)


def last_review_run(now):
    """直近に始まる予定だった、毎日の確認（予備の時刻を含む）の時刻。"""
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    times = (REVIEW_TIME, *RETRY_TIMES)
    return max(at for days in (0, 1) for hour, minute in times
               if (at := today - timedelta(days=days) + timedelta(hours=hour, minutes=minute)) <= now)


def lock_wait_seconds(now):
    """鍵や公開の検査を待ってよい秒数。日をまたがない。"""
    tomorrow = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    return min(LOCK_WAIT, tomorrow - now).total_seconds()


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
