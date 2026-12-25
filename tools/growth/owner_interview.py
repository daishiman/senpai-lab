#!/usr/bin/env python3
"""公開原稿の本人ヒアリングと公開範囲を非公開の履歴に保存する。"""

import argparse
from contextlib import contextmanager
from datetime import datetime
import fcntl
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/monitoring'))
from monitor_common import JST, write_json

HISTORY = ROOT / 'knowledge/local'
QUESTIONS = {
    'audience': 'どのような人に、どの場面・課題で役立ててほしいですか。',
    'intent': 'この対象で一番伝えたい考え・理由は何ですか。既に確認した内容から変更があれば教えてください。',
    'evidence': '実際の経験・根拠のうち使ってよいもの、条件や限界、伏せたい内容を教えてください。',
}


STANDING = 'standing-approval.json'
STANDING_SCOPE = '公開済みの本文・事業情報にある事実の言い換えに限る。新しい事実・実績・料金・事例・意図は加えない。'


class ApprovalChanged(ValueError):
    """生成・評価の間に本人の許可またはその根拠が変化した。"""


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def now():
    return datetime.now(JST).isoformat()


@contextmanager
def locked(history):
    folder = history / 'owner-interviews'
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    folder.chmod(0o700)
    with (folder / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield folder


def read(path, default=None):
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else default


def record_path(folder, identity):
    if not isinstance(identity, str) or not re.fullmatch(r'[0-9a-f]{64}', identity):
        raise ValueError('ヒアリングIDが不正です')
    return folder / f'{identity}.json'


def public_facts(history):
    facts = read(history / 'owner-interviews' / 'confirmed.json', {})
    result = {key: {'text': row['text']} for key, row in facts.items() if row.get('public') is True}
    # サイト全体で再利用してよいと本人が明示したサイト方針に限り、後続原稿で参照できる。
    policies = {}
    for row in sorted(records(history / 'owner-interviews'), key=lambda item: item['created_at']):
        if row.get('kind') == 'site':
            policies[(row['target'], row['purpose'])] = row
    for row in policies.values():
        if (row.get('status') == 'approved' and valid_scope(row, row.get('public_scope'))
                and row['public_scope'].get('reuse') is True):
            for key in (row.get('approval') or {}).get('public_answer_keys', []):
                if key in row.get('answers', {}):
                    result[f"{row['id']}:{key}"] = {'text': row['answers'][key], 'scope': row['public_scope']['description']}
    return result


def publication_holds(history):
    """本人が掲載を保留した内容だけを編集・検収へ渡す。確認経緯やほかの非公開事実は渡さない。"""
    facts = read(history / 'owner-interviews' / 'confirmed.json', {})
    return [row['text'] for _, row in sorted(facts.items()) if row.get('hold') is True and row.get('public') is False]


def record_facts(history, facts):
    """本人が確認した事実を蓄積する。公開を明示した項目だけ生成に使用する。"""
    if not isinstance(facts, dict) or not facts:
        raise ValueError('本人確認済みの事実を指定してください')
    for row in facts.values():
        if (not isinstance(row, dict) or not all(isinstance(row.get(key), str) and row[key].strip()
                                                 for key in ('text', 'evidence')) or type(row.get('public')) is not bool):
            raise ValueError('事実・本人確認の根拠・公開可否が必要です')
        if type(row.get('hold', False)) is not bool or (row.get('hold') and row['public']):
            raise ValueError('掲載の保留は、公開しない事実だけに指定してください')
    with locked(history) as folder:
        path = folder / 'confirmed.json'
        write_json(path, {**read(path, {}), **facts})


def records(folder):
    return [read(path) for path in folder.glob('*.json') if re.fullmatch(r'[0-9a-f]{64}', path.stem)]


def superseded(rows):
    """根拠の版が変わり、同じ対象・目的で新しい依頼が作られた古い回答待ち。記録は残し、本人へ同じ依頼を重ねて出さない。"""
    latest = {}
    for row in sorted(rows, key=lambda row: row.get('requested_at') or row['created_at']):
        latest[row['kind'], row['target'], row['purpose']] = row['id']
    return {row['id'] for row in rows if row.get('status') == 'pending'
            and latest[row['kind'], row['target'], row['purpose']] != row['id']}


def request(history, kind, target, purpose, context, questions=None):
    """対象・目的・根拠の版が同じなら、既存質問と回答を再利用する。"""
    identity_context = {'kind': kind, 'target': target, 'purpose': purpose, 'context': context}
    if (kind not in ('daily-copy', 'weekly-article', 'site') or not isinstance(target, str) or not target
            or not isinstance(purpose, str) or not purpose or not isinstance(context, dict)
            or (questions is not None and (not isinstance(questions, dict) or not questions
                                           or not all(isinstance(question, str) and question.strip() for question in questions.values())))):
        raise ValueError('ヒアリングの対象・目的・質問を確認してください')
    question_set = questions or QUESTIONS
    identity = fingerprint({**identity_context, 'questions': question_set})
    with locked(history) as folder:
        path = record_path(folder, identity)
        existing = read(path)
        if existing is not None:
            if existing.get('status') == 'pending' and identity in superseded(records(folder)):
                # 根拠が以前の版に戻った。今の依頼はこちらなので、一覧でも最新として扱う。
                existing['requested_at'] = now()
                write_json(path, existing)
            return existing
        prior = read(record_path(folder, fingerprint(identity_context)))
        if prior and prior.get('questions') == question_set:
            return prior  # 同一の質問で既に記録した本人回答を保全する。
        # 内容変更後の承認は別途必要。関連する過去回答は新しい質問への参照に使える。
        previous = sorted(records(folder), key=lambda row: row['created_at'], reverse=True)
        related = next((row for row in previous if row['kind'] == kind and row['target'] == target and row.get('answers')), None)
        # 同じ対象で既に本人から得た回答を引き継ぐ。質問の定義が変わった項目だけ再回答を要する。
        previous_answers = {key: value for key, value in (related or {}).get('answers', {}).items()
                            if key in question_set and question_set[key] == related['questions'].get(key)}
        record = {'id': identity, **identity_context, 'questions': question_set,
                  'created_at': now(), 'status': 'pending', 'answers': previous_answers, 'public_scope': None,
                  'approval': None, 'related_interview_id': related['id'] if related else None}
        write_json(path, record)
        return record


def valid_scope(record, scope):
    if not isinstance(scope, dict) or not isinstance(scope.get('description'), str) or not scope['description'].strip():
        return False
    # 対象に結び付いた同意を必須にする。記事はサービス・掲載先・出典を構造的に制限する。
    if record['kind'] == 'daily-copy':
        change = record['context']['change']
        defaults = ['cta'] if change == 'cta' else ['title', 'description']
        fields = scope.get('fields', defaults)
        allowed = record['context'].get('fields', defaults)
        return (scope.get('target') == record['target'] and scope.get('change') == change
                and isinstance(fields, list) and bool(fields) and all(isinstance(item, str) and item in allowed for item in fields))
    if record['kind'] == 'site':
        return scope.get('target') == record['target'] and type(scope.get('reuse', False)) is bool
    if record['kind'] == 'weekly-article':
        options = record['context']
        sources = scope.get('sources')
        draft = scope.get('draft')
        # 本人が読んで許可した原稿を添える場合は、許可したサービス・掲載先と一致させる。
        if 'draft' in scope and not (isinstance(draft, dict) and draft.get('decision') == 'publish'
                                     and draft.get('service') == scope.get('service') and draft.get('target') == scope.get('article_target')):
            return False
        return (scope.get('service') in options['services'] and 'article_target' in scope
                and (scope['article_target'] is None or options['article_targets'].get(scope['article_target']) == scope['service'])
                and isinstance(sources, list) and 0 < len(sources) <= 3
                and all(isinstance(key, str) and key in options['sources'] for key in sources)
                and len(set(sources)) == len(sources))
    return False


def record_answers(history, identity, value):
    """実際の本人回答に基づく入力のみ。未承認回答の記録と公開許可の撤回にも対応。"""
    if not isinstance(value, dict) or type(value.get('approved')) is not bool:
        raise ValueError('本人の公開可否を明示してください')
    with locked(history) as folder:
        path = record_path(folder, identity)
        record = read(path)
        if record is None:
            raise ValueError('対象のヒアリングがありません')
        identity_fields = {key: record[key] for key in ('kind', 'target', 'purpose', 'context')}
        if record['id'] != identity or identity not in (fingerprint(identity_fields), fingerprint({**identity_fields, 'questions': record['questions']})):
            raise ValueError('ヒアリング対象の不整合')
        supplied = value.get('answers', {})
        if (not isinstance(supplied, dict) or not set(supplied) <= set(record['questions'])
                or not all(isinstance(item, str) and item.strip() for item in supplied.values())):
            raise ValueError('回答の項目と内容を確認してください')
        answers = {**record['answers'], **supplied}
        approved = value['approved']
        scope = value.get('public_scope')
        keys = value.get('public_answer_keys', [])
        evidence = value.get('confirmation')
        if approved and (set(answers) != set(record['questions']) or not valid_scope(record, scope)
                         or not isinstance(keys, list) or not all(isinstance(key, str) and key in answers for key in keys)
                         or len(set(keys)) != len(keys)
                         or not isinstance(evidence, str) or not evidence.strip()):
            raise ValueError('本人からの全回答（公開利用可と確認済みの内容）、公開範囲、確認記録が必要です')
        fact_versions = {key: fingerprint(fact) for key, fact in public_facts(history).items()} if approved and record['kind'] != 'site' else {}
        # 本人が個別に判断した対象には、包括承認を適用しない。
        record['reviewed_at'] = now()
        record.update(answers=answers, status='approved' if approved else 'pending', public_scope=scope if approved else None,
                      approval={'recorded_at': now(), 'confirmation': evidence, 'public_answer_keys': keys,
                                'public_fact_versions': fact_versions} if approved else None)
        write_json(path, record)
        return record


def dismiss_request(history, identity, reason):
    """本人が取り下げた施策を確認待ちから除き、以前の回答と取り下げの記録を保持する。"""
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError('本人からの取り下げ理由を確認してください')
    with locked(history) as folder:
        path = record_path(folder, identity)
        record = read(path)
        if record is None or record.get('id') != identity:
            raise ValueError('対象のヒアリングがありません')
        record.update(status='dismissed', public_scope=None, approval=None,
                      dismissal={'recorded_at': now(), 'reason': reason})
        write_json(path, record)
        return record


def set_standing(history, confirmation):
    """公開済み事実の言い換えだけを、都度の質問なしで反映する許可。本人の言葉の記録が必須で、取り消しは None。"""
    if confirmation is not None and (not isinstance(confirmation, str) or not confirmation.strip()):
        raise ValueError('本人が許可した言葉の記録が必要です')
    with locked(history) as folder:
        value = {'enabled': confirmation is not None, 'scope': STANDING_SCOPE, 'recorded_at': now(), 'confirmation': confirmation}
        write_json(folder / STANDING, value)
        return value


def standing_context(history, record):
    """追加質問のない短文改善だけに適用する。相談ボタンと、個別に判断済み・取り下げ済みの対象には適用しない。"""
    standing = read(history / 'owner-interviews' / STANDING, {})
    if (standing.get('enabled') is not True or not standing.get('confirmation') or standing.get('scope') != STANDING_SCOPE
            or record.get('kind') != 'daily-copy' or record.get('status') != 'pending' or record.get('reviewed_at')
            or record.get('questions') != QUESTIONS or record['context']['change'] == 'cta'):
        return None
    scope = {'description': STANDING_SCOPE, 'target': record['target'], 'change': record['context']['change'],
             'fields': record['context'].get('fields')}
    if not valid_scope(record, scope):
        return None
    return {'answers': {}, 'public_scope': scope, 'confirmed_facts': {}, 'standing': fingerprint(standing)}


def approved_context(history, record):
    if record.get('status') != 'approved':
        return standing_context(history, record)
    if not valid_scope(record, record.get('public_scope')) or not isinstance(record.get('approval'), dict):
        return None
    keys = record['approval'].get('public_answer_keys', [])
    if set(record.get('answers', {})) != set(record['questions']) or any(not record['answers'].get(key) for key in keys):
        return None
    facts = public_facts(history)
    versions = record['approval'].get('public_fact_versions')
    if versions is not None:
        if any(key not in facts or fingerprint(facts[key]) != version for key, version in versions.items()):
            return None
        facts = {key: facts[key] for key in versions}
    return {'answers': {key: record['answers'][key] for key in keys}, 'public_scope': record['public_scope'], 'confirmed_facts': facts}


# 状態記録の pending_reason。本番の処理が本人の回答待ちで止まったときだけ付ける。準備実行・費用条件・取得漏れの保留には付けない。
OWNER_CONFIRMATION = 'owner_confirmation'


def awaiting_owner(history, record, kind, target):
    """保留の記録が、同じ種類・対象の、今も回答を待っている本人確認によるものか。識別子だけでは本人待ちと見なさない。"""
    if not isinstance(record, dict) or record.get('status') != 'pending' or record.get('pending_reason') != OWNER_CONFIRMATION:
        return False
    try:
        interview = read(record_path(history / 'owner-interviews', record.get('interview_id')))
        return (isinstance(interview, dict) and interview.get('id') == record['interview_id']
                and interview.get('kind') == kind and interview.get('target') == target
                and interview.get('status') in {'pending', 'approved'} and approved_context(history, interview) is None)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def require_unchanged(history, record, context):
    current = read(record_path(history / 'owner-interviews', record['id']))
    if current is None or current != record or approved_context(history, current) != context:
        raise ApprovalChanged('本人確認または公開範囲が評価中に変更されたため、再確認が必要です')


def publication_version(record, context):
    return fingerprint({'id': record['id'], 'approval': record['approval'], 'approved_context': context})


def archive_attempt(run, version):
    """操作が中断されても、失効した版の出力を上書きせずに保存する。"""
    if not isinstance(version, str) or not re.fullmatch(r'[0-9a-f]{64}', version):
        raise ValueError('過去の本人確認版が不正です')
    archive = run / 'attempt-history' / version
    archive.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name in ('draft', 'review', 'attempt.json'):
        source = run / name
        if source.exists():
            if (archive / name).exists():
                raise ValueError('以前の試行記録を上書きできません')
            source.rename(archive / name)


def publication_allowed(history, authorization):
    """生成後の撤回・変更も、公開前に同一の承認だったか照合する。"""
    if not isinstance(authorization, dict) or not authorization.get('interview_id'):
        return False
    record = read(record_path(history / 'owner-interviews', authorization['interview_id']))
    context = approved_context(history, record) if record else None
    return context is not None and publication_version(record, context) == authorization.get('interview_version')


def allowed_copy_fields(scope):
    defaults = ['cta'] if scope['change'] == 'cta' else ['title', 'description']
    return set(scope.get('fields', defaults))


def list_requests(history):
    """管理画面に出せる識別子・対象・質問のみ。本人回答は外部へ送信しない。"""
    rows = records(history / 'owner-interviews')
    replaced = superseded(rows)
    return [{**{key: record.get(key) for key in ('id', 'kind', 'target', 'purpose', 'context', 'questions',
                                                'created_at', 'related_interview_id')},
             'status': ('dismissed' if record.get('status') == 'dismissed' else
                        'approved' if approved_context(history, record) is not None else
                        'superseded' if record['id'] in replaced else 'pending'),
             'answered': list(record.get('answers', {}))}
            for record in sorted(rows, key=lambda row: row['created_at'], reverse=True)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--history', type=Path, default=HISTORY)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('list', help='ヒアリング一覧（本人回答を除く）')
    show = commands.add_parser('show', help='本人回答を含む非公開記録の確認')
    show.add_argument('id')
    save = commands.add_parser('record', help='実際の本人回答と公開可否の記録')
    save.add_argument('id')
    save.add_argument('--file', type=Path, required=True)
    dismiss = commands.add_parser('dismiss', help='本人が保留・取り下げを指定した確認待ちを一覧から除く')
    dismiss.add_argument('id')
    dismiss.add_argument('--reason', required=True)
    again = commands.add_parser('read-again', help='本人確認の前に取得の上限に達した読みものの期間を、次の実行からもう一度取得する')
    again.add_argument('period', help='編集期間の終了日')
    facts = commands.add_parser('record-facts', help='本人確認済みの事実を記録する')
    facts.add_argument('--file', type=Path, required=True)
    standing = commands.add_parser('standing', help='公開済み事実の言い換えに限る包括承認の確認・記録・取り消し')
    choice = standing.add_mutually_exclusive_group()
    choice.add_argument('--enable', metavar='CONFIRMATION', help='本人が許可した言葉をそのまま記録して有効にする')
    choice.add_argument('--revoke', action='store_true')
    create = commands.add_parser('request-site', help='自社サイトの方針・経験・対象顧客について確認する')
    create.add_argument('--file', type=Path, required=True)
    args = parser.parse_args()
    if args.command == 'list':
        print(json.dumps(list_requests(args.history), ensure_ascii=False, indent=2))
    elif args.command == 'show':
        print(json.dumps(read(record_path(args.history / 'owner-interviews', args.id)), ensure_ascii=False, indent=2))
    elif args.command == 'record':
        record = record_answers(args.history, args.id, read(args.file))
        print(f'{record["id"]} {record["status"]}')
    elif args.command == 'dismiss':
        record = dismiss_request(args.history, args.id, args.reason)
        print(f'{record["id"]} {record["status"]}')
    elif args.command == 'read-again':
        import article_queue
        article_queue.read_again(args.history, args.period)
        print(f'{args.period} の読みものを、次の実行からもう一度取得します。')
    elif args.command == 'record-facts':
        record_facts(args.history, read(args.file))
        print('本人確認済み事実を保存しました。')
    elif args.command == 'standing':
        if args.enable is not None or args.revoke:
            set_standing(args.history, None if args.revoke else args.enable)
        print('包括承認: ' + ('有効' if read(args.history / 'owner-interviews' / STANDING, {}).get('enabled') is True else '無効'))
        print(f'範囲: {STANDING_SCOPE}')
    else:
        value = read(args.file)
        record = request(args.history, 'site', value['target'], value['purpose'], value.get('context', {}), value.get('questions'))
        print(f'{record["id"]} {record["status"]}')


if __name__ == '__main__':
    main()
