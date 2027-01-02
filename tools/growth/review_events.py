"""確認を必要とする観測を、既存の非公開履歴へ重複なく保存する。"""
from collections import Counter
from hashlib import sha256
from datetime import date, datetime, timedelta, timezone
import json
import re

from analytics_history import _database, upsert_review_events
from owner_interview import OWNER_CONFIRMATION
from math import isfinite

# 同じ課題の観測時刻・件数だけが変わっても、確認をやり直す必要はない。
VOLATILE_DATE = re.compile(r'\d{4}-\d{2}-\d{2}(?:T[\d:.]+(?:Z|[+-]\d{2}:\d{2})?)?')
VOLATILE_COUNT = re.compile(r'(?<![A-Za-z])\d+(?:[.,:]\d+)*(?:%|％)?')
VOLATILE_DURATION = re.compile(r'\d+(?:\.\d+)?\s*(?:ms|秒|分)(?![A-Za-z])')


def normalize_observation(text):
    return VOLATILE_COUNT.sub('数値', VOLATILE_DATE.sub('日付', text))


def monitor_basis(evidence):
    return sorted(VOLATILE_DURATION.sub('所要時間', VOLATILE_DATE.sub('日付', value))
                  for value in evidence if not value.startswith('ローカル監視記録 '))


def revision_of(basis):
    return sha256(json.dumps(basis, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def recommendation_kind(key):
    return 'system' if key == 'monitor-failure' else 'audience' if key.startswith('audience-') else 'actions'


def needs_review(row):
    return row.get('automation') in ('manual', 'semi') and not row.get('waiting')


def candidates(insights, day):
    trend = insights.get('trend', {})
    # 取得欠損・自分の検証を除外した比較開始日前・訪問ゼロは通知しない。
    for label, sessions in zip(trend.get('days', [])[-28:], trend.get('sessions', [])[-28:]):
        if isinstance(sessions, (int, float)) and not isinstance(sessions, bool) and isfinite(sessions) and sessions > 0:
            yield {'kind': 'audience', 'key': label, 'revision': '1', 'title': f'{label}の訪問者データ',
                   'description': '訪問者の端末・地域・流入元や閲覧傾向を確認できます。', 'observed_on': label}

    for row in insights.get('recommendations', []):
        if not needs_review(row):
            continue
        key = row['id']
        kind = recommendation_kind(key)
        # 監視時刻だけが変わった場合は再通知しない。失敗内容が変われば確認が必要。
        if kind == 'system':
            basis = monitor_basis(row.get('evidence', []))
        else:
            basis = [row['title'], row.get('review_basis', [
                normalize_observation(row['why']),
                sorted(set(normalize_observation(value) for value in row.get('evidence', []))),
            ])]
        if key == 'daily-publication-review' and isinstance(basis[1], list) and basis[1]:
            target = basis[1][0]
            if isinstance(target, dict) and target.get('input_version'):
                basis = [basis[0], [{name: value for name, value in target.items() if name != 'recorded_at'}, *basis[1][1:]]]
        condition = {}
        if key == 'measurement-diagnosis' and row.get('review_basis'):
            system = insights.get('system') or {}
            condition = {'issues': row['review_basis']}
            if configuration := system.get('measurement_configuration'):
                # 正常に戻すべきなのは、診断した時点ではなく、通知した時点で使っている設定。
                # 同じ項目でも別の設定での失敗は別の通知にし、前の設定の通知を後の設定の正常で閉じない。
                condition['configuration'] = configuration
                basis = [*basis, configuration]
        revision = revision_of(basis)
        if kind == 'system':
            latest = ((insights.get('history') or {}).get('monitoring') or {}).get('latest') or {}
            failures = [check['label'] for check in latest.get('checks', []) if check.get('status') == 'fail']
            if failures and latest.get('checked_at'):
                condition = {'failed_labels': failures, 'checked_at': latest['checked_at']}
        elif key.startswith('gap-'):
            gap = row.get('review_basis')
            if isinstance(gap, list) and len(gap) == 2 and isinstance(gap[1], list):
                condition = {'scope': gap[0], 'missing_days': gap[1]}
        elif key == 'daily-publication-review':
            basis_record = row.get('review_basis')
            if isinstance(basis_record, list) and basis_record:
                condition = basis_record[0] if isinstance(basis_record[0], dict) else {'recorded_at': basis_record[0]}
        yield {'kind': kind, 'key': key, 'revision': revision, 'title': row['title'],
               'description': row['why'], 'observed_on': day, **({'completion_condition': condition} if condition else {})}

    for row in insights.get('owner_interviews', []):
        if row.get('status') == 'pending' and row.get('id'):
            yield {'kind': 'actions', 'key': f"interview-{row['id']}", 'revision': '1',
                   'title': '本人への確認が必要です。', 'description': row.get('purpose') or '', 'observed_on': day}

    for row in insights.get('improvements', [])[:28]:
        status = row.get('status')
        if status not in ('updated', 'failed', 'rejected') or not row.get('period_end'):
            continue
        # 変更した改善は、公開の進み具合をそのまま示す。本番で確かめる前に反映済みと知らせない。
        published = (row.get('publication') or {}).get('label') or '公開待ち'
        label = {'updated': f'改善の変更・{published}', 'failed': '改善の実行失敗', 'rejected': '改善案の差し戻し'}[status]
        basis = [status, row.get('after'), row.get('effect'), row.get('detail')]
        revision = sha256(json.dumps(basis, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        yield {'kind': 'improvements', 'key': row.get('cycle_id', row['period_end']), 'revision': revision,
               'title': f"{label}（{row.get('path') or '対象ページ未選定'}）",
               'description': '改善の記録で反映内容・判断理由・効果測定を確認してください。', 'observed_on': row['period_end']}


def verified_at(value):
    try:
        stamp = datetime.fromisoformat(value)
        return stamp if stamp.utcoffset() is not None else None
    except (ValueError, TypeError):
        return None


def publication_condition(row):
    """日次発信の処理対象日は実行日時と区別する。旧記録は実行当日を使用する。"""
    stamp = verified_at(row.get('recorded_at'))
    if stamp is None:
        return {}
    observed_on = row.get('editorial_observed_on') or stamp.date().isoformat()
    try:
        observed_on = date.fromisoformat(observed_on).isoformat()
    except (TypeError, ValueError):
        return {}
    return {'recorded_at': row['recorded_at'], 'editorial_observed_on': observed_on,
            **{key: row[key] for key in ('input_version', 'editorial_status') if row.get(key)}}


def publication_completion(condition, row, revision=None):
    """別日の観測や同日の別候補では、元の公開待ちを完了させない。同じ候補の明示的な取り下げは終わりとする。"""
    before = verified_at(condition.get('recorded_at'))
    stamp = verified_at(row.get('recorded_at'))
    target = publication_condition(row)
    if (before is None or stamp is None or stamp <= before or not target
            or row.get('status') not in ('completed', 'withdrawn') or not recorded(row, 'verification', 'detail')):
        return False
    observed_on = condition.get('editorial_observed_on') or before.date().isoformat()
    if target['editorial_observed_on'] != observed_on:
        return False
    expected_version, actual_version = condition.get('input_version'), target.get('input_version')
    if expected_version != actual_version:
        if ((expected_version and actual_version) or not revision or row.get('review_revision') != revision
                or not row.get('editorial_observed_on')):
            return False
    elif not expected_version:
        # 対象の版が明記された記録は、同じ日でも別の版の通知を閉じない。
        if revision and row.get('review_revision') and row['review_revision'] != revision:
            return False
        if stamp.date() != before.date() and not (revision and row.get('review_revision') and row.get('editorial_observed_on')):
            return False
    return row['status'] == 'withdrawn' or condition.get('editorial_status') != 'ready' or target.get('editorial_status') == 'published'


def monitor_resolution(history, insights, event):
    latest = ((insights.get('history') or {}).get('monitoring') or {}).get('latest') or {}
    stamp = verified_at(latest.get('checked_at'))
    if stamp is None:
        return None
    condition = event.get('completion_condition') or {}
    labels, before = condition.get('failed_labels'), verified_at(condition.get('checked_at'))
    if not labels or before is None:
        # 旧版は失敗項目を通知の指紋と元の監視記録から復元する。
        for path in sorted(history.glob('monitor/*.json'), reverse=True):
            try:
                report = json.loads(path.read_text(encoding='utf-8'))
                checked = verified_at(report.get('date'))
                if checked is None or checked >= stamp or checked.date().isoformat() > event['observed_on']:
                    continue
                failed = [row for row in report['checks'] if row.get('status') == 'fail']
                evidence = [f'{row["label"]}: {row["detail"]}' for row in failed[:8]]
                if failed and revision_of(monitor_basis(evidence)) == event.get('fingerprint', event['revision']):
                    labels, before = [row['label'] for row in failed], checked
                    break
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                continue
    checks = {row['label']: row for row in latest.get('checks', [])}
    if not labels or before is None or stamp <= before:
        return None
    waiting = []
    for label in labels:
        check = checks.get(label) or {}
        rerun = verified_at(check.get('evidence_at'))
        if check.get('status') == 'pending' and check.get('reason') == OWNER_CONFIRMATION and rerun and before < rerun <= stamp:
            # 失敗より後にやり直した処理が、正常に終わって本人の回答だけを待っている。
            waiting.append(label)  # 故障は解消済み。本人の回答は本人確認の項目として別に残る。
        elif check.get('status') != 'ok':
            return None
    normal = [label for label in labels if label not in waiting]
    results = [f'{"・".join(normal)}の正常'] if normal else []
    if waiting:
        results.append(f'{"・".join(waiting)}は故障ではなく本人の確認待ちであること')
    return {'verified_at': stamp.isoformat(), 'evidence': f'{before.isoformat()}の失敗項目を再点検し、{"、".join(results)}を確認しました。'}


def gap_resolution(history, insights, event):
    from knowledge import daily_report
    scope = event['key'].removeprefix('gap-')
    system = insights.get('system') or {}
    if scope not in ('overall', 'generativeAi', 'queries', 'ga4'):
        return None
    if ('GA4' if scope == 'ga4' else 'Search Console') not in system.get('configured', []):
        return None
    origin = insights.get('origin')
    condition = event.get('completion_condition') or {}
    days = condition.get('missing_days') if condition.get('scope') == scope else None
    try:
        if days:
            dates = sorted({date.fromisoformat(day) for day in days})
        elif scope != 'ga4':
            # 旧通知に欠損日の情報がない場合、通常の日次収集の集計終了日が
            # 日本時間と太平洋時間の時差で取り得る両方の14日間を原記録で照合する。
            observed = date.fromisoformat(event['observed_on'])
            end = observed - timedelta(days=3)
            if date.fromisoformat(insights['end']) < end - timedelta(days=1):
                return None
            dates = [end - timedelta(days=offset) for offset in range(14, -1, -1)]
        else:
            return None
        if not dates or not origin:
            return None
        for day in dates:
            daily_report(history, day, origin, scope)
    except (OSError, ValueError, TypeError, KeyError):
        return None
    return {'verified_at': datetime.now(timezone.utc).isoformat(),
            'evidence': f'{dates[0]}〜{dates[-1]}の対象{len(dates)}日について、該当する集計の原記録を照合し、取得制限のない正常な取得を確認しました。'}


def diagnosis_condition(history, event, configured, before):
    """旧版の通知は、当日の失敗した診断記録と通知の指紋が一致する場合だけ、対象の項目と設定を復元する。

    同じ失敗が複数の設定で記録されていれば、どの設定の通知かを決められないため復元しない。
    """
    from measurements import diagnosis_issues
    found = {}
    for path in sorted((history / 'measurement-checks').glob('????-??-??T??????.json'), reverse=True):
        try:
            report = json.loads(path.read_text(encoding='utf-8'))
            checked = verified_at(report['checked_at'])
            issues = sorted(diagnosis_issues(configured, report, True))
            if (checked is not None and checked < before and checked.date().isoformat() == event['observed_on'] and issues and report.get('configuration')
                    and revision_of([event['title'], issues]) == event.get('fingerprint', event['revision'])):
                found[report['configuration']] = issues
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
    if len(found) != 1:
        return {}
    (configuration, issues), = found.items()
    return {'issues': issues, 'configuration': configuration}


def diagnosis_resolution(history, insights, event):
    """通知した項目が、同じ設定での後の診断ですべて正常になった場合だけ閉じる。"""
    from measurements import DIAGNOSIS_CHECKS, DIAGNOSIS_FAILED, DIAGNOSIS_LABELS, DIAGNOSIS_UNVERIFIED, diagnosis_issues
    system = insights.get('system') or {}
    diagnosis, configured = system.get('measurement_diagnosis') or {}, system.get('configured') or []
    checked = verified_at(diagnosis.get('checked_at'))
    if (not configured or checked is None or checked.date().isoformat() < event['observed_on']
            or diagnosis_issues(configured, diagnosis, system.get('measurement_diagnosis_state') == 'current')):
        return None
    condition = event.get('completion_condition') or diagnosis_condition(history, event, configured, checked)
    issues = set(condition.get('issues') or [])
    confirmed = {DIAGNOSIS_LABELS[name] for source in configured for name in DIAGNOSIS_CHECKS.get(source, {})}
    # 計測の設定から外れた項目は、正常を確かめたことにしない。
    if not issues or not issues <= confirmed | {DIAGNOSIS_FAILED, DIAGNOSIS_UNVERIFIED}:
        return None
    # 個別の失敗は、通知した時点の設定での正常だけを回復とする。
    # 設定や鮮度を確認できないことだけが理由だったときは、現在の設定での正常を完了とする。
    if issues != {DIAGNOSIS_UNVERIFIED} and (not condition.get('configuration') or condition['configuration'] != diagnosis.get('configuration')):
        return None
    return {'verified_at': checked.isoformat(), 'evidence': f'{checked.isoformat()}の読み取り診断で、通知した{len(issues)}項目（{"、".join(sorted(issues))}）の正常を確認しました。'}


def brand_source_resolution(history, event):
    """通知した日と、その後に同じページへ指摘が出たすべての日で、公式原文との照合が済んだ場合だけ閉じる。回答側の判定は変えない。

    同じ日に評価をやり直した場合は、作り直す前の指摘も対象に残し、同じ回答・同じ項目・同じページの照合だけを根拠にする。
    """
    from brand_service_review import cited_source_checks, reviewed_reports, verified_source_checks
    from insights import recommendation_id
    confirmed, corrected, unsupported, unread = {}, 0, 0, 0
    for folder in sorted((history / 'aio' / 'brand-service-review').glob('????-??-??')):
        if folder.name < event['observed_on']:
            continue
        try:
            day = date.fromisoformat(folder.name)
            reports = reviewed_reports(history, day)
            findings = {(row['observation_id'], check['field'], check['path']) for report in reports for row in report['rows']
                        for check in row['checks'] if check['status'] != 'correct' and check['public_status'] != 'gap'
                        and recommendation_id({'scope': 'aio', 'path': check['path'], 'purpose': 'brand-source-check'}) == event['key']}
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return None
        if not findings:
            continue
        verified, cited = set(), {}
        for report in reports:
            paths = {(row['observation_id'], check['field']): check['path'] for row in report['rows'] for check in row['checks']}
            verified |= {(*identity, paths[identity]) for identity in verified_source_checks(history, day, report) if identity in paths}
            cited |= {(*identity, paths[identity]): claims for identity, claims in cited_source_checks(history, day, report).items() if identity in paths}
        # やり直した評価が、同じページの公式原文を引用して正しいと判定し直した指摘は、照合の対象がなくなっている。
        settled = {(row['observation_id'], check['field'], check['path']) for row in reports[-1]['rows'] for check in row['checks']
                   if check['status'] == 'correct' and check['public_status'] == 'clear'}
        if not findings <= verified | settled:
            return None
        confirmed[folder.name] = findings
        corrected += len(findings - verified)
        claims = [claim for finding in findings for claim in cited.get(finding, ())]
        unsupported += sum(claim['result'] != 'supported' for claim in claims)
        unread += sum(claim['result'] == 'not_found' and bool(claim.get('unread_sources')) for claim in claims)
    # 後の日の照合だけで、通知した日の未照合の指摘を閉じない。
    if event['observed_on'] not in confirmed:
        return None
    total, path = sum(map(len, confirmed.values())), next(iter(confirmed[event['observed_on']]))[2]
    results = [f'{total - corrected}件は公式原文または回答が示した出典との照合記録を確認'] if total > corrected else []
    if corrected:
        results.append(f'{corrected}件は同じページの公式原文を引用した評価のやり直しで正しいと判定が変わったことを確認')
    return {'verified_at': datetime.now(timezone.utc).isoformat(),
            'evidence': f'{"・".join(confirmed)}の指名回答の指摘{total}件（{path}）のうち、{"、".join(results)}しました。回答側の不足・誤りの判定は、自動検索を止める前の記録として残します。'
                        + (f'示された出典で裏付けられなかった説明{unsupported}件は、未確認のまま残します。' if unsupported else '')
                        + (f'うち{unread}件には、取得が認められず読めない出典があり、そこに記載があるかは確かめられていません。' if unread else '')}


def resolve_review(history, insights, event):
    # 現行の施策が残る限り、対象の確認だけで解決扱いにしない。
    current = next((row for row in insights.get('recommendations', []) if row.get('id') == event['key']), None)
    if current:
        if current.get('blocked') == 'recent' and current.get('waiting'):
            # 同一の課題に対して公開更新による効果測定待ちが成立した場合だけ、行動の通知を解決する。
            comparable = {key: value for key, value in current.items() if key != 'waiting'}
            candidate = next(candidates({'recommendations': [comparable]}, event['observed_on']), None)
            if candidate and candidate['revision'] == event.get('fingerprint', event['revision']):
                return {'verified_at': datetime.now(timezone.utc).isoformat(), 'evidence': current['waiting']['reason']}
        if event['key'] != 'daily-publication-review':
            # 自動で続ける照合は対象が入れ替わりながら残る。確認を求めた版だけは、その版の完了記録で閉じる。
            return explicit_completion(insights, event) if current.get('automation') == 'auto' else None
        condition = event.get('completion_condition') or {}
        basis = current.get('review_basis') or []
        if not basis or not isinstance(basis[0], dict):
            return None
        target = basis[0]
        if (target.get('editorial_observed_on'), target.get('input_version')) == (
                condition.get('editorial_observed_on'), condition.get('input_version')):
            return None
    if event['key'] == 'monitor-failure' and event['kind'] == 'system':
        return monitor_resolution(history, insights, event)
    if event['kind'] == 'actions' and event['key'].startswith('gap-'):
        return gap_resolution(history, insights, event)
    if event['kind'] == 'actions' and event['key'] == 'measurement-diagnosis':
        return diagnosis_resolution(history, insights, event) or explicit_completion(insights, event)
    if event['kind'] == 'actions' and event['key'].startswith('aio-brand-'):
        return brand_source_resolution(history, event) or explicit_completion(insights, event)
    if event['kind'] == 'actions' and event['key'] == 'search-evidence-review':
        return explicit_completion(insights, event) or evidence_resolution(history, insights, event)
    return explicit_completion(insights, event)


def evidence_resolution(history, insights, event):
    """比較調査に不足が残らず、通知した日以降の掲載の照合でも問題がないときだけ閉じる。"""
    from external_profiles import latest, problems
    # 推奨が消えただけでは、比較調査の記録を読めなかった場合と区別できない。
    if not ((insights.get('aio') or {}).get('visibility') or {}).get('findings', {}).get('items'):
        return None
    record = latest(history, insights.get('origin'), date.today())
    if not record.get('complete') or any(item['status'] == 'unconfirmed' for item in record['items']):
        return None
    matched = [item for item in record['items'] if item['status'] == 'matched']
    if not matched or problems(record) or record['date'] < event['observed_on']:
        return None
    return {'verified_at': record['checked_at'],
            'evidence': f'本人のプロフィールと第三者の掲載 {len(matched)}件で、代表者名などの記載を照合。記載の不足とページの消失は0件'}


def recorded(row, *keys):
    return all(isinstance(row.get(key), str) and row[key].strip() for key in keys)


def explicit_completion(insights, event):
    """人またはAIが明示的に記録した完了も、通知の版と根拠が一致する場合だけ扱う。"""
    # 発信の候補は、取り下げの記録でも終わる。
    ended = ('completed', 'withdrawn') if event['key'] == 'daily-publication-review' else ('completed',)
    for row in insights.get('operator_actions', []):
        if (row.get('recommendation_id') != event['key'] or row.get('status') not in ended
                or not recorded(row, 'verification', 'detail')
                or (stamp := verified_at(row.get('recorded_at'))) is None):
            continue
        if event['key'] == 'daily-publication-review':
            if publication_completion(event.get('completion_condition') or {}, row, event['revision']):
                return {'verified_at': stamp.isoformat(), 'evidence': row['verification']}
            continue
        if row.get('review_revision') == event['revision'] and stamp.date().isoformat() >= event['observed_on']:
            return {'verified_at': stamp.isoformat(), 'evidence': row['verification']}
    return None


def saved_review(db, kind, key):
    saved = db.execute("SELECT payload_json FROM monitor_snapshots WHERE kind='admin_review_event' AND record_key=?",
                       (f'{kind}:{key}',)).fetchone()
    return json.loads(saved[0]) if saved else None


def recommendations_with_reviews(history, recommendations, events):
    """再発時は判定条件が同じでも保存された版が異なる。今回の候補と照合してから画面へ渡す。"""
    rows = [row.copy() for row in recommendations]
    if not rows:
        return rows
    counts = Counter(row['id'] for row in rows)
    with _database(history) as db:
        for row in rows:
            row.pop('review_revision', None)
            key = row['id']
            kind = recommendation_kind(key)
            event = events.get((kind, key))
            if not event or counts[key] != 1 or not needs_review(row):
                continue
            payload = saved_review(db, kind, key)
            if not payload:
                continue
            detail = payload['detail']
            if (payload['status'] == 'pending_review' and detail.get('active') is True and not detail.get('resolution')
                    and (detail['kind'], detail['key']) == (kind, key)
                    and detail.get('fingerprint') == event['revision'] and detail.get('revision')):
                row['review_revision'] = detail['revision']
    return rows


def pending_recommendations(history, insights, day):
    """入口の点検は同じ流入元・地域とページの検証後、次の7日分を待つ。対象変更や再発は再通知する。"""
    rows = insights.get('recommendations', [])
    completed = {}
    for row in insights.get('operator_actions', []):
        key = row.get('recommendation_id')
        if key in ('audience-channel_landings', 'audience-region_landings'):
            completed.setdefault(key, row)
    if not completed:
        return rows
    pending = []
    events = {(event['kind'], event['key']): event for event in candidates(insights, day)}
    with _database(history) as db:
        for row in rows:
            key = row['id']
            event = events.get(('audience', key))
            payload = saved_review(db, 'audience', key) if key in completed and event else None
            if not payload or not row.get('review_basis'):
                pending.append(row)
                continue
            detail = payload['detail']
            proof = explicit_completion({'operator_actions': [completed[key]]}, detail)
            if (proof and detail.get('fingerprint') == event['revision']
                    and (detail.get('active') or detail.get('resolution'))):
                checked = date.fromisoformat(completed[key]['recorded_at'][:10])
                if checked <= date.fromisoformat(day) < checked + timedelta(days=7):
                    continue
            pending.append(row)
    return pending


def record_events(history, insights, day):
    """確認待ちを保存し、画面用に現行版を付けた施策のコピーを返す。"""
    from insights import operator_action_history
    # 画面の表示件数に関わらず、完了した版の原記録を照合する。
    actions = operator_action_history(history, limit=None)
    evidence = {**insights, 'operator_actions': [*actions, *insights.get('operator_actions', [])]}
    # 同一キーの二重保存で再発時の版が初版に戻るのを防ぐ。
    events = {(event['kind'], event['key']): event for event in candidates(insights, day)}
    upsert_review_events(history, events.values(),
                         resolve=lambda event: resolve_review(history, evidence, event))
    return recommendations_with_reviews(history, insights.get('recommendations', []), events)
