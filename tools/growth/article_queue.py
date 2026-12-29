"""本人が確認した原稿と、まだ結論の出ていない編集期間を、予定日を過ぎても取りこぼさないための判定。

起動・記録・公開・未完了の台帳が同じ期間を扱うよう、対象の選び方はここだけに置く。
"""
from datetime import date, timedelta
import json

import owner_interview
from monitor_common import JST, moment, read_json, write_json
from operating_schedule import START, article_due, article_period

# 通信や評価担当の都合で終わらなかった試行の上限。不合格の判定は再試行せず、本人へ戻す。
ATTEMPTS = 3
REVISION_MESSAGE = '両者の評価で掲載を見送りました。指摘を一次情報と照合し、修正後の全文を本人が再承認してから再評価します。'
# 両AIの判断がそろわず、次の回で判断し直す試行の result。
JUDGMENT_WAIT = 'waiting'
WAITING_REVIEW = '本人が確認した原稿を、別のAIが確認するまで公開を待っています。'
# 一次情報か公開ページを取得できず、判断を始められなかった期間。状態記録の pending_reason に残す。
SOURCE_WAIT = 'sources-unavailable'
# 結論が出ていない期間の段階。次の実行で続ける・本人の回答を待つ・自動では続けず本人へ戻した。
CONTINUE, OWNER, RETURNED = 'continue', 'owner', 'returned'


def current_preview(directory, status):
    """編集中の版に対応する題名だけを返す。作成の許可と公開の許可は別に扱う。"""
    if status.get('status') != 'pending' or not status.get('recorded_at'):
        return {}
    preview = read_json(directory / 'local-preview.json', {}) or {}
    if (not isinstance(preview, dict) or preview.get('status_at') != status['recorded_at']
            or not isinstance(preview.get('title'), str) or not preview['title'].strip()):
        return {}
    return {'title': preview['title']}


def previews(history):
    for file in sorted((history / 'readings').glob('????-??-??/local-preview.json'), reverse=True):
        if preview := current_preview(file.parent, read_json(file.parent / 'status.json', {}) or {}):
            yield preview


def preparation_message(candidates, missing, *, verify=False, ask_owner=False):
    if missing:
        progress = f'記事の資料を確認しています。あと{missing}件を読み込めていません。'
    elif candidates:
        progress = f'記事に使えそうな資料を{candidates}件確認しました。'
    else:
        progress = '今回の記事に使える資料は見つかりませんでした。'
    if verify:
        return progress + '検証用に資料を確認しました。'
    if ask_owner:
        return progress + '記事で紹介してよい経験と、伏せたいことを教えてください。'
    return progress + 'AIで原稿を書く前に、費用条件をご確認ください。'


def published_readings(root):
    path = root / 'site/src/data/weekly-readings.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else []


def approved_drafts(history):
    """公開を許可された原稿のうち、期間ごとに最後に本人が確認したもの。"""
    latest = {}
    for record in owner_interview.records(history / 'owner-interviews'):
        if (record.get('kind') == 'weekly-article' and (record.get('public_scope') or {}).get('draft')
                and owner_interview.approved_context(history, record) is not None):
            current = latest.get(record['target'])
            if current is None or record['approval']['recorded_at'] > current['approval']['recorded_at']:
                latest[record['target']] = record
    return latest


def version_of(history, record):
    """本人の許可の版。許可されていなければ None。"""
    context = owner_interview.approved_context(history, record)
    return None if context is None else owner_interview.publication_version(record, context)


def approval(history, target, status):
    """この期間の本人確認の記録と、許可の版。原稿まで確認した記録があれば、それを使う。"""
    record = approved_drafts(history).get(target) or next(
        (row for row in owner_interview.records(history / 'owner-interviews') if row['id'] == status.get('interview_id')), None)
    return record, version_of(history, record) if record else None


def confirmed(history, target, status, sources, unavailable):
    """この期間の質問を作り直さずに使える本人確認と、取得を待つ出典。原稿まで許可した期間は常に使い、範囲だけの許可は、許可した出典が sources と同じ間だけ使う。

    unavailable は、今回取得できなかった出典と媒体の集合。取得できなかっただけの出典は、変わったとも消えたとも決めない。
    """
    record, version = approval(history, target, status)
    if not version or record['public_scope'].get('draft'):
        return (record if version else None), []
    scope, asked = record['public_scope']['sources'], record['context']['sources']
    waiting = [key for key in scope if key not in sources and unavailable & {key, key.split(':', 1)[0]}]
    same = all(sources.get(key) == asked[key] for key in scope if key not in waiting)
    return (record, waiting) if same else (None, [])


def _folders(history, private):
    return [*([private / 'weekly-readings'] if private else []), history / 'readings']


def last_status(history, private, target):
    """編集期間の状態の記録。共有先とこのMacの一方だけに書いて止まっても、新しいほうから続ける。"""
    rows = [read_json(folder / target / 'status.json', {}) for folder in _folders(history, private)]
    return max(rows, key=lambda row: row.get('recorded_at') or '')


def review_split(status, *, include_legacy=False):
    """旧版の理由文は状況の説明にだけ使用し、公開や終了コードの判定には使わない。"""
    from open_items import AI_WAIT
    if status.get('status') != 'pending' or status.get('pending_reason') != AI_WAIT:
        return False
    if include_legacy and 'review_disagreement' not in status:
        return str(status.get('detail')).startswith('独立評価でCodexとClaude Codeの判断が分かれました（')
    return status.get('review_disagreement') is True


def confirmed_split(history, target, status):
    """原稿の許可が今も同じ版で有効で、今回の評価結果が割れた場合に限る。"""
    if not review_split(status) or type(status.get('attempts')) is not int or not 1 <= status['attempts'] <= ATTEMPTS:
        return False
    return same_draft(history, target, status)


def confirmed_return(history, target, status):
    """本人が許可した同じ原稿に対する、両者の不合格が確定した記録に限る。"""
    if status.get('status') != 'rejected' or status.get('both_rejected') is not True:
        return False
    peers = status.get('reviewers')
    return (isinstance(peers, dict) and all(isinstance(peers.get(key), str) and peers[key].strip() for key in ('codex', 'claude'))
            and same_draft(history, target, status))


def same_draft(history, target, status):
    record, version = approval(history, target, status)
    return bool(version and record['public_scope'].get('draft') and status.get('interview_version') == version and record.get('target') == target
                and record.get('id') == status.get('interview_id') and record.get('kind') == 'weekly-article')


def interrupted(attempt, status):
    """試行が、結果を記録する前に止まったままか。"""
    begun, recorded = moment(attempt.get('at')), moment(status.get('recorded_at'))
    return not attempt.get('result') and begun is not None and (recorded is None or recorded < begun)


def standing(history, target, private=None):
    """編集期間の今の段階。結論が出た期間は None。次に扱う期間・試行の再開・未完了の台帳は、この判定だけを使う。

    private は、このMacにある試行の記録の置き場所。台帳は共有先の状態の記録だけで判定する。
    """
    from open_items import AI_WAIT
    status = last_status(history, private, target)
    attempt = read_json(private / 'weekly-readings' / target / 'attempt.json', {}) if private else {}
    record, version = approval(history, target, status)
    if version:
        # 本人が改めて許可した版は、前の版の試行と結論を引き継がない。見送った期間は、原稿まで許可したときだけ続ける。
        judged, recorded = status.get('interview_version'), status.get('recorded_at') or ''
        renewed = judged != version if judged else '' < recorded < record['approval']['recorded_at']
        if renewed and (status.get('status') != 'skipped' or record['public_scope'].get('draft')):
            status = {}
        if attempt.get('interview_version') != version:
            attempt = {}
    state, reason = status.get('status'), status.get('pending_reason')
    if state in ('updated', 'skipped', 'rejected') or attempt.get('result') == 'rejected':
        return None
    if not version and (record or reason == owner_interview.OWNER_CONFIRMATION):
        return None if record and record.get('status') == 'dismissed' else OWNER
    if not status and not attempt:
        return CONTINUE
    stopped = interrupted(attempt, status)
    if not stopped and max(row.get('attempts', 1) for row in (attempt, status)) >= ATTEMPTS:
        return None if read_later(history, target, status) else RETURNED
    if (stopped or attempt.get('result') == JUDGMENT_WAIT or reason in (AI_WAIT, SOURCE_WAIT, owner_interview.OWNER_CONFIRMATION)
            or status.get('prepared') or version and record['public_scope'].get('draft')):
        return CONTINUE
    if state == 'failed':
        return RETURNED if version else None
    return CONTINUE if version and not attempt else None


def read_later(history, target, status):
    """本人へ質問する前に取得できなかった期間の投稿を、後の期間が読み切ったか。記録で確かめられない期間は、引き継いだとみなさない。"""
    return status.get('pending_reason') == SOURCE_WAIT and not status.get('interview_id') and any(
        path.parent.name > target and (later := read_json(path, {})) and later.get('pending_reason') != SOURCE_WAIT and _covers(path.with_name('sources.json'), target)
        for path in (history / 'readings').glob('????-??-??/status.json'))


def _covers(path, target):
    """一次情報の記録が、対象の期間の投稿を、どの媒体でも残さず読んだか。壊れた記録や形の違う記録では、読んだとみなさない。

    投稿は新しい順に上限の件数まで読む。取得の漏れがなく、対象の期間より前の投稿まで届いていれば、間の投稿も読んでいる。
    """
    start = article_period(date.fromisoformat(target))[0]
    try:
        record = read_json(path, {})
        reached = {row.get('medium') for row in record.get('sources') or []
                   if (at := moment(row.get('publishedAt'))) and at.astimezone(JST).date() < start}
    except (OSError, ValueError, TypeError, AttributeError):
        return False
    return record.get('missing') == [] and {'youtube', 'note'} <= reached


def read_again(history, target):
    """本人確認の前に取得の上限に達した期間を、回数を数え直して、次の実行からもう一度取得する。"""
    status = last_status(history, None, target)
    if standing(history, target) != RETURNED or status.get('pending_reason') != SOURCE_WAIT or status.get('interview_id'):
        raise ValueError('本人確認の前に取得の上限に達した編集期間の終了日を指定してください')
    write_json(history / 'readings' / target / 'status.json',
               {**status, 'detail': '本人の指定で、もう一度取得する', 'attempts': 0, 'recorded_at': owner_interview.now()})


def periods(day, history, private=None):
    """記録のある編集期間と、始めないまま次の期間に入った編集期間の終了日。古い順。"""
    recorded = {date.fromisoformat(path.name) for folder in _folders(history, private) for path in folder.glob('????-??-??')}
    current = article_period(day)[1]
    first = max(min(recorded, default=current), START)
    passed = {first + timedelta(days=days) for days in range((current - first).days)}
    return sorted(end for end in recorded | passed if end <= day and article_due(end))


def published_ends(readings):
    return {row.get('weekEnd') for row in readings if isinstance(row, dict)}


def waiting_draft(history, readings, private):
    """公開を待っている原稿のうち、最も古い期間の本人確認記録。"""
    published = published_ends(readings)
    return next((record for target, record in sorted(approved_drafts(history).items())
                 if target not in published and standing(history, target, private) == CONTINUE), None)


def unfinished(day, history, readings, private):
    """次の実行で続ける編集期間の終了日。古い順。次の編集期間に入っても、結論が出るまで外さない。"""
    published = published_ends(readings)
    return [end for end in sorted({*periods(day, history, private), article_period(day)[1]})
            if end.isoformat() not in published and standing(history, end.isoformat(), private) == CONTINUE]


def next_end(day, history, readings, private):
    """今回扱う編集期間の終了日。本人が確認した原稿、結論の出ていない期間の順に、期間が切り替わっていても先に終える。"""
    if record := waiting_draft(history, readings, private):
        return date.fromisoformat(record['target'])
    return next(iter(unfinished(day, history, readings, private)), article_period(day)[1])


def work_due(day, history, readings, private):
    """編集予定日か、待っている原稿か、次の実行で続ける期間があるか。"""
    return article_due(day) or waiting_draft(history, readings, private) is not None or bool(unfinished(day, history, readings, private))


def record_waiting(history, private, record, reason):
    """別のAIを使えない間も、本人の確認待ちではないことを記録に残す。"""
    status = {'status': 'pending', 'detail': f'{WAITING_REVIEW}{reason}', 'interview_id': record['id'],
              'recorded_at': owner_interview.now()}
    for folder in (private / 'weekly-readings' / record['target'], history / 'readings' / record['target']):
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        write_json(folder / 'status.json', status)
