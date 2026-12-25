"""本人が確認した原稿と、まだ始めていない編集期間を、予定日を過ぎても取りこぼさないための判定。

起動・記録・公開の3か所が同じ期間を扱うよう、対象の選び方はここだけに置く。
"""
from datetime import date
import json

import owner_interview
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


def settled(run, version):
    """この許可での処理が終わっているか。"""
    if _read(run / 'status.json').get('status') in ('updated', 'skipped'):
        return True
    attempt = _read(run / 'attempt.json')
    return attempt.get('interview_version') == version and (
        attempt.get('result') == 'rejected' or attempt.get('attempts', 1) >= ATTEMPTS)


def waiting_draft(history, readings, private):
    """公開を待っている原稿のうち、最も古い期間の本人確認記録。"""
    published = {row.get('weekEnd') for row in readings if isinstance(row, dict)}
    return next((record for target, record in sorted(approved_drafts(history).items())
                 if target not in published
                 and not settled(private / 'weekly-readings' / target, version_of(history, record))), None)


def next_end(day, history, readings, private):
    """今回扱う編集期間の終了日。本人が確認した原稿があれば、期間が切り替わっていても先に終える。"""
    record = waiting_draft(history, readings, private)
    return date.fromisoformat(record['target']) if record else article_period(day)[1]


def awaiting_ai(run):
    """両AIの判断を待っている期間か。利用枠を待って始めていない期間も含める。"""
    from open_items import AI_WAIT
    return _read(run / 'attempt.json').get('result') == JUDGMENT_WAIT or _read(run / 'status.json').get('pending_reason') == AI_WAIT


def work_due(day, history, readings, private):
    """編集予定日か、待っている原稿があるか、予定日に始められなかった期間・両AIの判断を待つ期間が残っているか。"""
    run = private / 'weekly-readings' / article_period(day)[1].isoformat()
    return (article_due(day) or waiting_draft(history, readings, private) is not None
            or not (run / 'status.json').is_file() or awaiting_ai(run))


def record_waiting(history, private, record, reason):
    """別のAIを使えない間も、本人の確認待ちではないことを記録に残す。"""
    status = {'status': 'pending', 'detail': f'{WAITING_REVIEW}{reason}', 'interview_id': record['id'],
              'recorded_at': owner_interview.now()}
    for folder in (private / 'weekly-readings' / record['target'], history / 'readings' / record['target']):
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        write_json(folder / 'status.json', status)
