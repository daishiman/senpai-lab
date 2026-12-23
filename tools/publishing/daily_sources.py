"""最新の公開発信を、日次改善の一次情報として確認する。"""

from copy import deepcopy
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path

from reconcile import JST, NOTE_DIRS, note_index, post_key
from refresh import FEED_ERRORS, collect_posts, public_posts, publication_profiles


MEDIA = ('youtube', 'note')
SOURCE_ERRORS = (*FEED_ERRORS, OSError, UnicodeError, KeyError, TypeError)
WINDOW_DAYS = 30
POST_FIELDS = ('key', 'title', 'url', 'publishedAt')
VIDEO_SOURCE_KIND = '公開動画と照合した時刻付き文字起こし'


def _overall_status(packet):
    statuses = {state['status'] for state in packet['media'].values()}
    if statuses == {'complete'}:
        return 'complete'
    return 'unavailable' if statuses == {'unavailable'} else 'partial'


def _timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.utcoffset() is not None else None


def collect_latest(vault: Path | None, now: datetime, *, max_recent: int = 5) -> dict:
    """公式フィードと確認済み本文を照合し、未取得・掲載対象外も記録する。

    発信日の範囲は日本時間の当日を含む直近30日間。実行時刻より後の
    投稿は対象外。Vaultを使用できないときはYouTubeの見出しだけを
    本文として扱わず、未確認の記録にする。
    """
    # 既存の公開原典照合を共用する。週次編集から呼ばれる場合も循環参照させない。
    from weekly_readings import note_text, youtube_text

    if now.utcoffset() is None:
        raise ValueError('発信確認時刻にはタイムゾーンを指定してください')
    if type(max_recent) is not int or max_recent < 1:
        raise ValueError('媒体ごとの確認上限は正の整数にしてください')
    now = now.astimezone(JST)
    first_day = now.date() - timedelta(days=WINDOW_DAYS - 1)
    packet = {
        'observed_at': now.isoformat(),
        'window_days': WINDOW_DAYS,
        'status': 'unavailable',
        'media': {
            medium: {'status': 'unavailable', 'feed_count': 0, 'selected_count': 0,
                     'confirmed_count': 0, 'excluded_count': 0, 'missing_count': 0}
            for medium in MEDIA
        },
        'sources': [],
        'missing': [],
        'excluded': [],
    }

    def unavailable(medium, reason):
        state = packet['media'][medium]
        packet['missing'].append({'medium': medium, 'reason': reason})
        state['status'] = 'unavailable'
        state['missing_count'] += 1

    try:
        profiles = publication_profiles()
        feeds, failed = collect_posts(profiles)
    except SOURCE_ERRORS as error:
        for medium in MEDIA:
            unavailable(medium, f'公開フィードの取得元または取得結果を確認できません（{type(error).__name__}）')
        return packet

    for medium in MEDIA:
        state = packet['media'][medium]
        if medium in failed or not feeds.get(medium):
            unavailable(medium, '公式フィード未取得')
            continue
        posts = feeds[medium]
        state['feed_count'] = len(posts)
        recent = []
        for post in posts:
            try:
                if not isinstance(post, dict) or not all(
                        isinstance(post.get(field), str) for field in ('title', 'url', 'publishedAt')):
                    raise ValueError('発信の基本情報が不正です')
                timestamp = datetime.fromisoformat(post['publishedAt'])
                if timestamp.utcoffset() is None:
                    raise ValueError('公開日時のタイムゾーンを確認できません')
                published = timestamp.astimezone(JST)
                key = post_key(post['url'])
                if not key or not key.startswith(medium + ':') or not post['title'].strip():
                    raise ValueError('発信の識別情報が不正です')
            except SOURCE_ERRORS as error:
                packet['missing'].append({'medium': medium, 'reason': f'発信の識別情報を確認できません（{type(error).__name__}）'})
                state['missing_count'] += 1
                continue
            if first_day <= published.date() and published <= now:
                recent.append((published, key, post))
        selected = sorted(recent, key=lambda item: item[0], reverse=True)[:max_recent]
        state['selected_count'] = len(selected)
        by_title = None
        index_error = None
        for _, key, post in selected:
            # 公開候補のデータには、原典確認に必要な公式情報だけを持たせる。
            metadata = {name: post[name] for name in ('title', 'url', 'publishedAt')}
            metadata.update(key=key, medium=medium)
            if not public_posts([post]):
                packet['excluded'].append({**metadata, 'reason': '個人的な売上・収入目標の公開対象外'})
                state['excluded_count'] += 1
                continue
            try:
                if medium == 'youtube':
                    if vault is None:
                        raise ValueError('確認済みの時刻付き文字起こしを使用できる環境がありません')
                    if by_title is None and index_error is None:
                        try:
                            by_title, _ = note_index(vault, [Path(NOTE_DIRS['youtube'])])
                        except SOURCE_ERRORS as error:
                            index_error = type(error).__name__
                    if index_error is not None:
                        raise ValueError('文字起こしの照合先を確認できません')
                    body, _ = youtube_text(post, vault, by_title)
                    source_kind = VIDEO_SOURCE_KIND
                else:
                    body = note_text(post)
                    source_kind = '公開noteの正規URL・公式題名を照合した記事本文'
                if not isinstance(body, str) or not body.strip():
                    raise ValueError('公開本文が空です')
            except SOURCE_ERRORS as error:
                # OSErrorなどが持つVault内部のパスを返却しない。
                if medium == 'youtube' and vault is None:
                    reason = '確認済みの時刻付き文字起こしを使用できる環境がありません'
                elif medium == 'youtube' and isinstance(error, ValueError):
                    reason = '公開動画と時刻付き文字起こしの照合待ちです。保存原稿の動画URL・公開日・本文を確認してください。'
                else:
                    reason = f'公開本文を取得・照合できません（{type(error).__name__}）'
                packet['missing'].append({**metadata, 'reason': reason})
                state['missing_count'] += 1
                continue
            packet['sources'].append({
                **metadata, 'status': 'confirmed', 'sourceKind': source_kind, 'text': body,
                'textHash': sha256(body.encode('utf-8')).hexdigest(), 'confirmed_at': now.isoformat(),
            })
            state['confirmed_count'] += 1
        state['status'] = 'partial' if state['missing_count'] else 'complete'

    try:
        unchanged = publication_profiles() == profiles
    except SOURCE_ERRORS:
        unchanged = False
    if not unchanged:
        # 発信元設定が途中で変わった時は、旧設定の本文を改善根拠にしない。
        packet['sources'] = []
        for medium in MEDIA:
            packet['media'][medium]['confirmed_count'] = 0
            unavailable(medium, '発信元設定が取得前後で一致しません')
        return packet

    packet['status'] = _overall_status(packet)
    return packet


def merge_verified_videos(fresh: dict, previous: dict | None, now: datetime) -> dict:
    """今回取得した公式フィードと一致する、過去に確認済みの公開動画本文を利用する。

    最新のフィードが未取得であれば補完しない。過去の本文確認時刻と
    今回のフィード確認時刻を別々に残し、確認済みでない旧本文や
    表示情報が変わった投稿を今回の根拠として採用しない。
    """
    if not isinstance(previous, dict) or now.utcoffset() is None:
        return fresh
    fresh_at = _timestamp(fresh.get('observed_at'))
    previous_at = _timestamp(previous.get('observed_at'))
    if (fresh_at is None or previous_at is None or not previous_at <= fresh_at <= now
            or fresh_at.astimezone(JST).date() != now.astimezone(JST).date()):
        return fresh
    state = fresh['media']['youtube']
    old_sources = previous.get('sources')
    if state['status'] != 'partial' or state['feed_count'] < 1 or not isinstance(old_sources, list):
        return fresh

    result = deepcopy(fresh)
    existing = {source.get('key') for source in result['sources']}
    remaining = []
    for missing in result['missing']:
        if missing.get('medium') != 'youtube' or not all(
                isinstance(missing.get(field), str) for field in POST_FIELDS):
            remaining.append(missing)
            continue
        key = missing['key']
        # 同じ動画に複数の旧候補があるときは、確認済みの本文を一意に選べない。
        matches = [source for source in old_sources if isinstance(source, dict) and source.get('key') == key]
        published_at = _timestamp(missing['publishedAt'])
        if (key in existing or len(matches) != 1 or post_key(missing['url']) != key
                or not key.startswith('youtube:') or published_at is None or not public_posts([missing])):
            remaining.append(missing)
            continue
        source = matches[0]
        confirmed_at = _timestamp(source.get('confirmed_at'))
        if (source.get('medium') != 'youtube' or source.get('status') != 'confirmed'
                or any(source.get(field) != missing[field] for field in POST_FIELDS)
                or confirmed_at is None or not published_at <= confirmed_at <= previous_at):
            remaining.append(missing)
            continue
        body = source.get('text')
        try:
            body_hash = sha256(body.encode('utf-8')).hexdigest() if isinstance(body, str) and body.strip() else None
        except UnicodeError:
            body_hash = None
        if body_hash is None or source.get('textHash') != body_hash:
            remaining.append(missing)
            continue
        result['sources'].append({
            **{field: missing[field] for field in POST_FIELDS},
            'medium': 'youtube', 'status': 'confirmed', 'sourceKind': VIDEO_SOURCE_KIND,
            'text': body, 'textHash': body_hash, 'confirmed_at': source['confirmed_at'],
        })
        existing.add(key)

    result['missing'] = remaining
    video_state = result['media']['youtube']
    video_state['missing_count'] = sum(row.get('medium') == 'youtube' for row in remaining)
    video_state['confirmed_count'] = sum(
        source.get('medium') == 'youtube' and source.get('status') == 'confirmed'
        for source in result['sources'])
    video_state['status'] = 'partial' if video_state['missing_count'] else 'complete'
    result['status'] = _overall_status(result)
    return result
