"""本人が確認した原稿と、まだ始めていない編集期間を、予定日を過ぎても取りこぼさないための判定。

起動・記録・公開の3か所が同じ期間を扱うよう、対象の選び方はここだけに置く。
"""
from datetime import date
import json

import owner_interview
from connection_state import moment
from monitor_common import write_json
from operating_schedule import article_due, article_period

# 通信や評価担当の都合で終わらなかった試行の上限。不合格の判定は再試行せず、本人へ戻す。
ATTEMPTS = 3
# 両AIの判断がそろわず、次の回で判断し直す試行の result。
JUDGMENT_WAIT = 'waiting'
WAITING_REVIEW = '本人が確認した原稿を、別のAIが確認するまで公開を待っています。'


def _read(path):
    value = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    return value if isinstance(value, dict) else {}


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
    return owner_interview.publication_version(record, owner_interview.approved_context(history, record))


def last_status(history, private, target):
    """編集期間の状態の記録。共有先とこのMacの一方だけに書いて止まっても、新しいほうから続ける。"""
    rows = [_read(folder / target / 'status.json') for folder in (private / 'weekly-readings', history / 'readings')]
    return max(rows, key=lambda row: row.get('recorded_at') or '')


def _attempt(private, target):
    return _read(private / 'weekly-readings' / target / 'attempt.json')


def settled(history, private, target, version):
    """この許可での処理が終わっているか。本人が改めて許可した版は、前の版の結論では終わりにしない。"""
    status = last_status(history, private, target)
    if status.get('status') == 'skipped' or status.get('status') == 'updated' and status.get('interview_version', version) == version:
        return True
    attempt = _attempt(private, target)
    return attempt.get('interview_version') == version and (attempt.get('result') == 'rejected' or exhausted(attempt, status))


def waiting_draft(history, readings, private):
    """公開を待っている原稿のうち、最も古い期間の本人確認記録。"""
    published = published_ends(readings)
    return next((record for target, record in sorted(approved_drafts(history).items())
                 if target not in published
                 and not settled(history, private, target, version_of(history, record))), None)


def published_ends(readings):
    return {row.get('weekEnd') for row in readings if isinstance(row, dict)}


def interrupted(attempt, status):
    """試行が、結果を記録する前に止まったままか。"""
    begun, recorded = moment(attempt.get('at')), moment(status.get('recorded_at'))
    return not attempt.get('result') and begun is not None and (recorded is None or recorded < begun)


def exhausted(attempt, status):
    """試行の上限に達したか。途中で止まった試行は、本人に示す結果がないため、もう一度行う。"""
    return attempt.get('attempts', 1) >= ATTEMPTS and not interrupted(attempt, status)


def unjudged(attempt, status):
    """前の試行が、両AIの判断待ちか、途中で止まったままか。利用枠を待って始めていない期間も含める。"""
    from open_items import AI_WAIT
    return attempt.get('result') != 'rejected' and (
        attempt.get('result') == JUDGMENT_WAIT or status.get('pending_reason') == AI_WAIT or interrupted(attempt, status))


def awaiting_ai(history, private, target):
    """次の実行で両AIの判断を続ける期間か。試行の上限に達した期間と、本人の回答を待つ期間は含めない。"""
    attempt, status = _attempt(private, target), last_status(history, private, target)
    if exhausted(attempt, status) or status.get('pending_reason') == owner_interview.OWNER_CONFIRMATION and not any(
            record['id'] == status.get('interview_id') and owner_interview.approved_context(history, record) is not None
            for record in owner_interview.records(history / 'owner-interviews')):
        return False
    return unjudged(attempt, status)


def waiting_judgment(day, history, readings, private):
    """両AIの判断を待っている、最も古い編集期間の終了日。次の編集期間に入っても外さない。"""
    published = published_ends(readings)
    targets = {path.name for folder in (private / 'weekly-readings', history / 'readings') for path in folder.glob('????-??-??')}
    return next((end for end in map(date.fromisoformat, sorted(targets)) if end <= day and article_due(end)
                 and end.isoformat() not in published and awaiting_ai(history, private, end.isoformat())), None)


def next_end(day, history, readings, private):
    """今回扱う編集期間の終了日。本人が確認した原稿、両AIの判断を待つ期間の順に、期間が切り替わっていても先に終える。"""
    if record := waiting_draft(history, readings, private):
        return date.fromisoformat(record['target'])
    return waiting_judgment(day, history, readings, private) or article_period(day)[1]


def work_due(day, history, readings, private):
    """編集予定日か、待っている原稿があるか、予定日に始められなかった期間・両AIの判断を待つ期間が残っているか。"""
    return (article_due(day) or waiting_draft(history, readings, private) is not None
            or not last_status(history, private, article_period(day)[1].isoformat())
            or waiting_judgment(day, history, readings, private) is not None)


def record_waiting(history, private, record, reason):
    """別のAIを使えない間も、本人の確認待ちではないことを記録に残す。"""
    status = {'status': 'pending', 'detail': f'{WAITING_REVIEW}{reason}', 'interview_id': record['id'],
              'recorded_at': owner_interview.now()}
    for folder in (private / 'weekly-readings' / record['target'], history / 'readings' / record['target']):
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        write_json(folder / 'status.json', status)
