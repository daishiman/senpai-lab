"""終わっていない作業を原因ごとに1件ずつ台帳へ残し、終わった事実が確かめられるまで次の回へ引き継ぐ。

項目は保存済みの観測・評価・公開の記録から毎回導く。台帳だけが持つのは、最初に見つけた時刻・確かめた回数・解決の記録。
後から観測し直せない過去の回は「欠測」として分け、完了には数えない。
"""
from datetime import date, datetime, timedelta
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'monitoring'))
import article_queue
import connection_state
import site_text
from monitor_common import JST, write_json
from operating_schedule import RETRY_TIMES, ROUND_IMPROVEMENT_START, SCREEN_SEARCH_STOP, cycle_folder, cycle_key, review_hours, search_hours
from release import CHECK_LIMIT, ENDED, publication, reading_state

ROOT = Path(__file__).resolve().parents[2]
FILE = 'open-items.json'
# 読みものの公開の項目名の先頭。日次の改善の公開と、日付だけの名前が重ならないようにする。
READING = 'reading-'
SYNC_FILE = 'sync.json'
# 公開用の作業場所は日次と読みもので別にあるため、止まった記録も作業場所ごとに分ける。
WORKSPACE_FILES = 'workspace-*.json'
# 判断の結論が出た状態。独立した評価での不合格も結論に含める。failed と pending は結論ではない。
DONE = ('updated', 'skipped', 'rejected')
# 観測の結果を評価に使える回の状態。
OBSERVED = ('ok', 'partial')
# 片方のAIを使えず、両方の判断を待っている状態。評価と改善の記録の pending_reason に残す。
AI_WAIT = 'ai-unavailable'
# 公開を始めた変更のうち、取りやめていない状態。
LIVE = ('waiting', 'verified')
OWNERS = {'auto': '自動で継続', 'owner': '本人の操作待ち', 'wait': '時期・観測待ち', 'manual': '手動対応の候補'}
WAITING = {
    'recent': ('wait', '更新直後の待ち', '本番で確かめた翌日を過ぎ次第、自動で候補に戻す'),
    'unpublished': ('auto', '前の変更の公開待ち', '公開を確かめ次第、自動で候補に戻す'),
    'registration-wait': ('wait', 'Google登録後の待ち', '登録を確かめた後の集計がそろい次第、自動で候補に戻す'),
    'owner': ('owner', '相談ボタンの文言の見直し', '相談ボタンの文言を変えてよいかを決める'),
    'brand-source-check': ('manual', '指名回答と公式情報を照合する', '回答に挙がった肩書や実績は、発信元の本文で確認する。出典のURLが不明なら次の回答で引用先を確認する'),
    'not-allowed': ('manual', '自動改善の対象外ページ', '裏付けのある不足があれば手動で改善する'),
}
KINDS = {'weekly-article': '読みもの', 'site': 'サイトの公開内容', 'daily-copy': '公開ページの改善'}
CONNECTION_STALE_DAYS = 7
RESOLVED_LIMIT = 50
# 欠測を残す日数。止まっていた間の回をさかのぼって確かめる上限にも使う。
MISSED_DAYS = 7
# まだ評価していない過ぎた回を、後の回の評価に含める日数。
RECENT_DAYS = 2
# 反映点・編集候補・見直しから作った施策のID。元の1件が台帳にある。
DERIVED = re.compile('(top-point|editorial|rereview)-')
COPY_LABELS = {'title': '題名', 'description': '検索用の説明文', 'intro': '冒頭の補足文', 'body': '本文', 'cta': '相談ボタン', 'faq': 'よくある質問の補足'}


def _read(path, default=None):
    from search_rounds import read
    value = read(path, default)
    return value if isinstance(value, type(default)) else default


def entry(owner, title, detail, next_action, *, reason=None, evidence_at=None, resume_when=None, **extra):
    return {'owner': owner, 'title': title, 'detail': detail, 'next_action': next_action, 'reason_code': reason,
            'evidence_at': evidence_at, 'resume_when': resume_when, **extra}


def _chrome_reconnected(history, checked_at, now):
    # 台帳が他の端末のものなら、この端末の応答を使わない。応答は取得成功の証明にはしない。
    from monitor_common import PRIVATE
    import chrome_observation as bridge
    if Path(history).resolve() != (PRIVATE / 'daily-site/knowledge/local').resolve():
        return False
    folder = PRIVATE / 'chrome-observation'
    pulse = _read(folder / 'heartbeat.json', {})
    seen = pulse.get('at')
    checked = connection_state.moment(checked_at)
    return (checked is not None and isinstance(seen, (int, float)) and checked.timestamp() < seen
            and 0 <= now.timestamp() - seen <= 75 and isinstance(pulse.get('build'), str) and pulse['build'] != ''
            and bridge.required_build(folder) == pulse['build'])


def screen_search_stopped(now):
    """画面の自動検索を止めた後か。止めた後は、取り直しや接続の復旧を待たない。"""
    return now.astimezone(JST).replace(tzinfo=None) >= SCREEN_SEARCH_STOP


def _connections(history, now):
    if screen_search_stopped(now):
        return {}
    from insights import provider_label
    from search_rounds import BROWSER_PROVIDERS, WEB_DIRECT_PROVIDERS
    result = {}
    rows = connection_state.load(history)
    for provider, row in rows.items():
        at = connection_state.moment(row.get('checked_at'))
        if row.get('state') == 'ok' or at is None or now - at > timedelta(days=CONNECTION_STALE_DAYS):
            continue
        if provider not in (*BROWSER_PROVIDERS, *WEB_DIRECT_PROVIDERS):
            continue
        action = row.get('required_action')
        # 保留した回は前回の確認結果を保つため、過ぎた予定時刻は次の定点に直して示す。
        probe = connection_state.moment(row.get('next_probe_at'))
        if probe and probe <= now:
            probe = connection_state.next_probe(now, row.get('reason_code'), provider)
        if provider == 'grok-web' and row.get('reason_code') == 'quota':
            action = 'この回のGrokは欠測のまま保留し、他の媒体で確認を続けます。次の定点で利用枠を再確認します'
        result[f'connection:{provider}'] = entry(
            'wait' if row.get('reason_code') == 'quota' else 'owner' if action else 'auto',
            f'{provider_label(provider)} の観測', f'{row.get("reason") or "未取得"}（{row.get("observed", 0)}/{row.get("planned", 0)}件）',
            action or '次の定点検索で、もう一度確かめる', reason=row.get('reason_code'), evidence_at=row.get('checked_at'),
            resume_when=probe.isoformat() if probe else None, provider=provider)
    # 同時に切れた接続は1操作で復旧できる。別の回やログイン待ちは混ぜない。
    offline = [row for row in result.values() if row['reason_code'] == 'chrome-unavailable']
    if len(offline) > 1 and len({row['evidence_at'] for row in offline}) == 1:
        for row in offline:
            del result[f'connection:{row["provider"]}']
        names = '、'.join(provider_label(row['provider']) for row in offline)
        action = next((row['next_action'] for row in offline if 'chrome://extensions' in row['next_action']), offline[0]['next_action'])
        recovered = _chrome_reconnected(history, offline[0]['evidence_at'], now)
        result['connection:work-chrome'] = entry(
            'wait' if recovered else 'owner', '仕事用Chromeの復旧確認' if recovered else '仕事用Chromeの接続を確認する',
            f'拡張機能が再接続しました。検索結果の取得待ちです（{names}）。' if recovered else f'検索用の拡張機能から応答がありません（{names}）。',
            '次の検索で、各媒体の回答と出典を確かめる' if recovered else action,
            reason='chrome-reconnected' if recovered else 'chrome-unavailable', evidence_at=offline[0]['evidence_at'],
            resume_when=min((row['resume_when'] for row in offline if row['resume_when']), default=None))
    return result


def _past_rounds(now, days):
    """始まった評価の回。検索していた日は検索のたび、止めた後は毎日1回。"""
    for offset in range(days, -1, -1):
        day = now.date() - timedelta(days=offset)
        if day < ROUND_IMPROVEMENT_START:
            continue
        for hour in review_hours(day):
            if day < now.date() or hour <= now.hour:
                yield day, hour


def _gaps(status):
    """一部だけ取れた回の欠測を、媒体ごとの件数で返す。内訳を残していない過去の記録は、そのことを示す。"""
    from insights import provider_label
    counts = {provider: len(identifiers) for provider, identifiers in (status.get('missing') or {}).items()}
    if not counts:
        return {'detail': '欠測あり（内訳の記録なし）'}
    return {'detail': f'欠測 {sum(counts.values())}件（{"、".join(f"{provider_label(name)} {count}件" for name, count in counts.items())}）', 'missing': counts}


def _observation(history, day, hour):
    return _read(Path(history) / 'aio/intraday' / str(day) / f'{hour:02d}' / 'status.json', {})


def settled(evaluation, improvement):
    """判断待ちの評価で選んだ施策が、本人の答えや編集での反映で終わったときは、改善の記録にある今の結論を重ねて返す。記録は書き換えない。"""
    identifier = evaluation.get('recommendation_id')
    if (evaluation.get('status') != 'pending' or not identifier or improvement.get('recommendation_id') != identifier
            or improvement.get('status') not in DONE):
        return evaluation
    return {**evaluation, 'interview_id': None, **{key: improvement.get(key) for key in ('status', 'detail', 'path', 'next_evaluation')}}


def _evaluation(history, day, hour):
    return settled(_read(cycle_folder(Path(history), day, hour) / 'status.json', {}),
                   _read(Path(history) / 'improvements' / cycle_key(day, hour) / 'status.json', {}))


def _judged(evaluation):
    """公開・見送り・不合格の結論まで進んだ評価か。候補を選んだだけの判断待ちと失敗は、まだ評価に使っていない回として残す。"""
    return evaluation.get('status') in DONE


def _taken_over(history, now, day, hour):
    """後の回の評価が、この回の結果も入力に使って判断したか。入力の回が分からない過去の記録は、同じ日の後の回が引き継いだとみなす。"""
    for later, slot in _past_rounds(now, (now.date() - day).days):
        evaluation = _evaluation(history, later, slot) if (later, slot) > (day, hour) else {}
        rounds = evaluation.get('rounds') or []
        if _judged(evaluation) and (later == day and not any(row.get('date') for row in rounds) or any(
                (row.get('date'), row.get('slot')) == (str(day), hour) and row.get('status') in OBSERVED for row in rounds)):
            return True
    return False


def unjudged_rounds(history, now):
    """観測でき、まだどの評価の入力にも使っていない回。古い順に (日付, 時刻) を返す。次の評価の入力に含める。"""
    return [(day, hour) for day, hour in _past_rounds(now, RECENT_DAYS)
            if _observation(history, day, hour).get('status') in OBSERVED
            and not _judged(_evaluation(history, day, hour)) and not _taken_over(history, now, day, hour)]


def _rounds(history, now, updated_at=None):
    """最新の回だけを再試行の対象にし、過ぎた回で取れなかった分は欠測として返す。評価は、後の回の入力に入ったと分かるまで残す。

    updated_at は前回の台帳の更新時刻。Macが止まっていた間の回も、その日から数えて欠測に残す。
    """
    result, missed = {}, []
    before = connection_state.moment(updated_at)
    stopped = (now.date() - before.astimezone(JST).date()).days if before else 0
    past = list(_past_rounds(now, max(RECENT_DAYS, min(MISSED_DAYS, stopped))))
    rounds = [(day, hour) for day, hour in past if hour in search_hours(day)]
    # 検索を止めた後は取り直さないため、最後の回も過ぎた回として扱う。
    current = None if screen_search_stopped(now) or not rounds else rounds[-1]
    for day, hour in rounds:
        status = _observation(history, day, hour)
        if status.get('status') in OBSERVED:
            if status['status'] == 'ok':
                continue
            if 'missing' not in status and status.get('provider_questions') and status.get('web_provider_queries'):
                # 旧版には内訳が無い。保存した実物を同じ検索条件で検査し、元の記録は変えない。
                from search_rounds import missing_queries, questions, web_catalog, folder_for
                status = {**status, 'missing': missing_queries(folder_for(Path(history), day, hour), status, questions(ROOT), web_catalog(ROOT))}
            gaps = _gaps(status)
            plan = {**(status.get('provider_questions') or {}), **(status.get('web_provider_queries') or {})}
            planned = {name: len(ids) for name, ids in plan.items() if isinstance(ids, list) and ids}
            empty = bool(planned) and planned == gaps.get('missing')
            label = '一部取得・欠測あり' if gaps.get('missing') else '欠測あり'
            if empty:
                label = '全件未取得'
            if (day, hour) == current:
                scheduled = any((now.hour, now.minute) < retry for retry in RETRY_TIMES)
                if scheduled and connection_state.retry_available(status):
                    action = '取り直せる分は次の再試行で続け、次の回が始まったら欠測として終える'
                else:
                    action = 'この回の再試行は終了。取得できなかった分は欠測として残し、次の定点で新たに検索する'
                result[f'round:{cycle_key(day, hour)}'] = entry(
                    'wait', f'{day} {hour}時の定点検索（{label}）', gaps['detail'], action,
                    reason='partial', evidence_at=status.get('finished_at'))
            else:
                missed.append({'date': str(day), 'slot': hour, **gaps, 'detail': f'{label}。{gaps["detail"]}。取得できなかった（終了）'})
        elif (day, hour) == current:
            result[f'round:{cycle_key(day, hour)}'] = entry(
                'auto', f'{day} {hour}時の定点検索', '観測が完了していない', '次の再試行で、未取得の検索だけを続ける',
                reason=status.get('status') or 'not-started', evidence_at=status.get('last_attempt_at') or status.get('started_at'))
        else:
            missed.append({'date': str(day), 'slot': hour, 'detail': '時間帯を過ぎたため、後から観測せず欠測として扱う'})
    answers = _answers(history)

    def carried(evaluation, action):
        # 本人の回答を待つ間は、施策の項目が本人の操作待ちとして示す。ここでは、終わらない自動の作業に数えない。
        return ('wait', '本人確認に回答があれば、次の実行で続ける') if evaluation.get('status') == 'pending' and answers.get(evaluation.get('interview_id')) == 'pending' else ('auto', action)
    for day, hour in unjudged_rounds(history, now):
        evaluation = _evaluation(history, day, hour)
        owner, action = carried(evaluation, '次の実行で評価する。次の回が始まれば、その回の評価にこの回の結果も含める')
        result[f'evaluation:{cycle_key(day, hour)}'] = entry(
            owner, f'{day} {hour}時の結果の評価・改善判断', evaluation.get('detail') or '評価が始まっていない',
            action,
            reason=evaluation.get('pending_reason') or evaluation.get('status') or 'not-started',
            evidence_at=evaluation.get('finished_at') or _observation(history, day, hour).get('finished_at'))
    # 検索のない日の確認は、毎回最新の集計から判断する。残すのは最新の1回だけで、過ぎた日の分は次の確認が引き継ぐ。
    day, hour = past[-1] if past else (None, None)
    if past and not search_hours(day) and not _judged(evaluation := _evaluation(history, day, hour)):
        owner, action = carried(evaluation, '次の実行で続ける')
        result[f'evaluation:{cycle_key(day, hour)}'] = entry(
            owner, f'{day} の確認・改善判断', evaluation.get('detail') or '確認が始まっていない', action,
            reason=evaluation.get('pending_reason') or evaluation.get('status') or 'not-started', evidence_at=evaluation.get('finished_at'))
    return result, missed


def _brand_reviews(history, now):
    """指名質問への回答の評価が、失敗か判断待ちで残る日。"""
    import brand_service_review
    return {f'brand-review:{day}': entry('auto', f'{day} の指名質問への回答の評価', report.get('detail') or '両AIの評価が終わっていない',
                                        '次の評価の回で、この日の回答をもう一度評価する', reason='pending', evidence_at=report.get('attempted_at'))
            for day, report in brand_service_review.waiting_days(Path(history), now.date(), MISSED_DAYS)}


def _latest_candidates(history):
    rows = [_read(path, {}) for path in (history / 'improvements').glob('*/candidates.json')]
    return max((row for row in rows if row.get('recorded_at')), key=lambda row: row['recorded_at'], default={})


def improvement_records(history):
    """改善の記録。鍵は回の名前。"""
    return {path.parent.name: _read(path, {}) for path in sorted((Path(history) / 'improvements').glob('*/status.json'))}


def _latest_improvements(history):
    """施策ごとの最新の記録。"""
    latest = {}
    for row in improvement_records(history).values():
        identifier = row.get('recommendation_id')
        if identifier and (row.get('recorded_at') or '') >= (latest.get(identifier, {}).get('recorded_at') or ''):
            latest[identifier] = row
    return latest


def _answers(history):
    """本人確認ごとの状態。"""
    from owner_interview import list_requests
    return {row['id']: row['status'] for row in list_requests(history)}


def owner_changes(history):
    """本人の確認へ回した文が、まだ終わっていない施策。承認された文も、編集で反映したことを本番で確かめるまで残す。"""
    answers = _answers(history)
    return {identifier for identifier, row in _latest_improvements(history).items()
            if row.get('status') == 'pending' and row.get('owner_change') and answers.get(row.get('interview_id')) != 'dismissed'}


def gone_candidates(history, origin, day, analysis, targets):
    """判断待ち・失敗のまま今回の候補から外れた施策と、その理由。理由を記録で確かめられない施策は含めず、台帳に残す。"""
    import official_signals
    from insights import IMPROVABLE_PATHS, recommendation_id
    from search_rounds import observations
    ids, records, result, rows = {target['id'] for target in targets}, improvement_records(history), [], None
    published = [(row.get('path'), connection_state.moment(state['verified_at'])) for name, row in records.items()
                 if (state := publication(Path(history), name, row)) and state['state'] == 'verified']
    for identifier, row in _latest_improvements(history).items():
        if row.get('status') not in ('pending', 'failed') or row.get('owner_change') or identifier in ids or DERIVED.match(identifier):
            continue
        path, at = row.get('path'), connection_state.moment(row.get('recorded_at'))
        change = 'cta' if identifier == 'cta-home' else 'title-description'
        merged = next((target['id'] for target in targets if (target['path'], target['change']) == (path, change)
                       and target['blocked'] not in ('owner', 'not-allowed', 'brand-source-check')), None)
        scope = 'ga4' if change == 'cta' else next((name for name in ('overall', 'generativeAi', 'queries')
                                                   if recommendation_id({'scope': name, 'path': path or ''}) == identifier), None)
        outdated = identifier.startswith(f'{official_signals.SCOPE}-') and at and (known := official_signals.latest(Path(history), day)) and known['date'] > at.date().isoformat()
        question = re.fullmatch(r'(?:aio|web)-([QS]\d+)', identifier)
        if at and any(page == path and verified > at for page, verified in published):
            reason = '同じページの後の変更を公開済み'
        elif path and not IMPROVABLE_PATHS.fullmatch(path):
            reason = '自動改善の対象外のページ'
        elif merged:
            reason = f'同じページの候補 {merged} へ統合'
        elif scope and (data := analysis.get('scopes', {}).get(scope)) and not data.get('missing') and not data.get('previous_missing'):
            reason = '集計がそろい、改善の条件の対象外になった'
        elif outdated:
            turn = identifier == recommendation_id({'scope': official_signals.SCOPE, 'kind': 'rotation', 'path': path or ''})
            reason = '読み直しの順番が、ほかのページより後になった' if turn else '検索の実績が、改善の条件の対象外になった'
        elif question and not search_hours(day):
            reason = '画面の自動検索を止めたため、根拠を更新できない'
        elif question and at:
            if rows is None:
                rows = list(observations(Path(history), origin, day, days=MISSED_DAYS + 1))
            latest = max((seen for seen in rows if seen['id'] == question[1]), key=lambda seen: seen['at'], default=None)
            if not latest or not latest['hit'] or connection_state.moment(latest['at']) <= at:
                continue
            reason = '後の検索で掲載を確かめ、改善の条件の対象外になった'
        else:
            continue
        result.append({'id': identifier, 'reason': reason, **({'merged': merged} if reason.endswith('統合') else {})})
    return result


def _gone(history):
    """候補から外れた理由の記録。鍵は施策。"""
    files = [_read(path, {}) for path in (Path(history) / 'improvements').glob('*/candidates.json')]
    return {row['id']: {**row, 'recorded_at': file['recorded_at']} for file in sorted((file for file in files if file.get('gone')), key=lambda file: file['recorded_at'])
            for row in file['gone']}


def _improvements(history, candidates):
    answers, ids, result = _answers(history), {row.get('id') for row in candidates.get('candidates', [])}, {}
    gone = _gone(history)
    for identifier, row in _latest_improvements(history).items():
        if row.get('status') not in ('pending', 'failed'):
            continue
        change = row.get('owner_change') if row['status'] == 'pending' else None
        # 候補の一覧から外れた施策は、外れた理由が記録で分かるときだけ外す。反映点・編集候補・見直しは、元の1件が引き継ぐ。本人の確認へ回した文は、結論が出るまで残す。
        left = candidates if DERIVED.match(identifier) else gone.get(identifier, {})
        if not change and identifier not in ids and (left.get('recorded_at') or '') > (row.get('recorded_at') or ''):
            continue
        answer = answers.get(row.get('interview_id')) if row['status'] == 'pending' else None
        if answer == 'dismissed':
            continue
        owner, detail, action = (('owner', row.get('detail') or '', '本人確認の質問に答え、公開してよい範囲を決める') if answer == 'pending'
                                 else ('auto', row.get('detail') or '', '次の回で、最新の観測と照合してもう一度判断する'))
        if change and answer == 'approved':
            owner, action = 'manual', '承認済み。編集で反映する。公開ページでこの文を確かめたら閉じる'
            detail = '／'.join(f'{row.get("path")} の{COPY_LABELS.get(part["field"], part["field"])}: 「{part["after"]}」' for part in change)
        result[f'improvement:{identifier}'] = entry(
            owner, f'{row.get("path") or "公開ページ"} の改善', detail, action,
            reason=row['status'], evidence_at=row.get('recorded_at'), path=row.get('path'), interview_id=row.get('interview_id'))
    return result


def considered(history, identifier, version):
    """同じ施策を、同じ入力の版で検討した記録。鍵は回の名前。"""
    return {name: row for name, row in improvement_records(history).items()
            if row.get('recommendation_id') == identifier and row.get('input_version') == version}


def concluded(records):
    """見送り・不合格の結論が、上位10ページの反映点と同じ検討の回数に達したか。対象の文がなくなった候補は1回で終える。"""
    from daily_top_pages import DECLINE_AFTER
    rows = [row for row in records if row.get('status') in ('skipped', 'rejected')]
    return len(rows) >= DECLINE_AFTER or any(row.get('target_changed') for row in rows)


def published_records(history):
    """公開を始め、取りやめていない改善の記録。"""
    return {name: row for name, row in improvement_records(history).items() if (publication(Path(history), name, row) or {}).get('state') in LIVE}


def rereviews(history):
    """公開した後の再検討で見直すと決まり、変更か見送りの結論がまだ出ていない変更。改善候補の形で返す。"""
    from daily_top_pages import body_texts
    from insights import REREVIEW, recommendation_id
    result, records = [], published_records(history)
    for path in sorted((Path(history) / 'improvements').glob('*/rereview.json')):
        review, name = _read(path, {}), path.parent.name
        # 新しい結果での再検討を待つ間は、前の結論を使わない。
        if review.get('decision') != 'revisit' or review.get('waiting') or name not in records:
            continue
        item = records[name]
        base = item.get('baseline') or {}
        changed = [{'field': field, 'before': before, 'after': after} for field, before, after in site_text.changes(item)]
        source = {'scope': REREVIEW, 'path': item.get('path'), 'question_id': None, 'cycle_id': name, 'input_version': review.get('observation_version'),
                  'reasons': review.get('reasons') or {}, 'decided_at': review.get('recorded_at'), 'fields': [row['field'] for row in changed], 'changed': changed,
                  **({'place': item['place'], 'current': body_texts().get(item['place'])} if 'place' in item else {}),
                  **({key: base.get(key) for key in ('faq_id', 'question', 'gap', 'proposal', 'evidence')} if base.get('faq_id') else {})}
        answers = considered(history, recommendation_id(source), source['input_version'])
        # 変更と見送りは1回で結論になる。公開せずに終わった変更は、結論に数えない。
        if (concluded(answers.values()) or any(row.get('status') == 'skipped' for row in answers.values())
                or any(cycle in records for cycle in answers)):
            continue
        result.append(source)
    return result


def _rereviews(history):
    waiting = {f'rereview:{name}': entry(
        'auto', f'{item.get("path")} の公開した変更の再検討', held['detail'], '次の回で、変わった検索の結果を両方のAIが確かめ、維持するか見直すかを決める',
        reason=held.get('reason'), evidence_at=held.get('attempted_at') or held['recorded_at'], path=item.get('path'))
        for name, item in published_records(history).items()
        if (held := _read(Path(history) / 'improvements' / name / 'rereview.json', {}).get('waiting'))}
    return {**waiting, **{f'rereview:{row["cycle_id"]}': entry(
        'auto', f'{row["path"]} の公開した変更の見直し', '／'.join(row['reasons'].values()), '次の回で、変更するか見送るかを決める',
        reason='revisit', evidence_at=row['decided_at'], path=row['path']) for row in rereviews(history)}}


def _interviews(history, covered):
    from owner_interview import list_requests
    return {f'interview:{row["id"][:12]}': entry('owner', f'{KINDS.get(row["kind"], "公開内容")}（{row["target"]}）の本人確認', row['purpose'],
                                               '本人確認の質問に答え、公開してよい範囲を決める', reason=row['kind'], evidence_at=row['created_at'])
            for row in list_requests(history)
            if row['status'] == 'pending' and row['id'] not in covered and row['kind'] != 'daily-copy'}


def _reading_releases(history):
    """読みものの公開記録。鍵は統合する変更を作った日付。"""
    return {path.stem: _read(path, {}) for path in sorted((history / 'releases').glob('????-??-??.json'))}


def _interview_of(row):
    """公開記録のもとになった本人確認のID。"""
    return next((approval.get('interview_id') for approval in (row.get('interview_authorizations') or {}).values()), None)


def _merged_interviews(history):
    """公開が終わった読みものの本人確認。ID ごとに、台帳から外す理由を返す。"""
    result = {}
    for row in _reading_releases(history).values():
        ended = 'done' if reading_state(row) == 'verified' else (row.get('resolution') or {}).get('status')
        if ended in ('done', *ENDED):
            result[_interview_of(row)] = ended
    return result


def _reading_step(target, row, returned):
    """結論の出ていない編集期間の、担当・今の状態・次にすること・理由。"""
    reason, detail = row.get('pending_reason'), row.get('detail')
    if reason == article_queue.SOURCE_WAIT:
        action = ('許可し直すと続きから進み、許可を取り下げるとこの期間を終える' if row.get('interview_id') else
                  f'`python3 tools/growth/owner_interview.py read-again {target}` を実行すると、次の朝8時からもう一度取得する。終えるときは、取得できた後に出る本人確認を取り下げる。後の期間がこの期間の投稿まで読めたときは、自動で閉じる')
        return ('manual', detail, f'一次情報か公開ページを取得できない理由を直す。{action}', reason) if returned else (
            'auto', detail, '毎朝8時に、もう一度取得して続ける', reason)
    if returned:
        return 'owner', detail or '両AIの判断がそろっていない', '結果の理由を読み、原稿を確認して許可するか、この期間の本人確認を取り下げるかを決める', reason or row.get('status')
    if reason == AI_WAIT:
        return 'auto', detail or '両AIの判断がそろっていない', '毎朝8時に、両AIでもう一度判断する', reason
    return 'auto', 'この期間の読みものを、まだ作成していない', '毎朝8時に、古い期間から順に進める', 'not-started'


def _drafts(history, now):
    """本人が確認した原稿は、許可した時点ではなく、本番の記事ページで確かめるまで未完了として残す。結論の出ていない編集期間も残す。"""
    merged, drafts, result = _merged_interviews(history), article_queue.approved_drafts(history), {}
    closed = {_interview_of(row): row for row in _reading_releases(history).values() if row.get('resolution')}
    for target, record in drafts.items():
        if record['id'] in merged:
            continue
        approved = record['approval']['recorded_at']
        saved = _read(history / 'readings' / target / 'status.json', {})
        row = saved if saved.get('interview_id') in (None, record['id']) and saved.get('recorded_at', '') > approved else {}
        ended = closed.get(record['id'], {})
        if ended and ended['resolution']['checked_at'] > approved:
            # 閉じたPRは自動では作り直さない。本人が改めて許可すれば、もう一度公開まで進む。
            owner, action = 'owner', '公開するなら原稿を確認して許可し直し、公開しないなら許可を取り下げる'
            row = {'status': 'closed', 'detail': ended.get('detail'), 'recorded_at': ended['resolution']['checked_at']}
        elif row.get('status') != 'updated' and article_queue.standing(history, target) != article_queue.CONTINUE:
            owner, action = 'owner', '確認の結果を読み、原稿を直して公開するかを決める'
        else:
            owner = 'auto' if row.get('status') in ('updated', 'failed') or row.get('pending_reason') in (AI_WAIT, article_queue.SOURCE_WAIT) else 'wait'
            action = '毎朝8時に、別のAIの確認から公開までを続ける'
        result[f'draft:{record["id"][:12]}'] = entry(
            owner, f'読みもの（{target}）の公開', row.get('detail') or article_queue.WAITING_REVIEW, action,
            reason=row.get('status') or 'review-wait', evidence_at=row.get('recorded_at') or approved, interview_id=record['id'])
    done = article_queue.published_ends(article_queue.published_readings(ROOT))
    for target in map(str, article_queue.periods(now.date(), history)):
        step = article_queue.standing(history, target)
        # 本人の回答を待つ期間は、本人確認の1件が示す。
        if step not in (article_queue.CONTINUE, article_queue.RETURNED) or target in drafts or target in done:
            continue
        row, returned = _read(history / 'readings' / target / 'status.json', {}), step == article_queue.RETURNED
        # 上限に達した後に本人が許可し直した期間は、始めからになる。
        owner, detail, action, reason = _reading_step(target, {} if not returned and row.get('attempts', 1) >= article_queue.ATTEMPTS else row, returned)
        result[f'reading:{target}'] = entry(owner, f'読みもの（{target}）の判断', detail, action,
                                            reason=reason, evidence_at=row.get('recorded_at'), interview_id=row.get('interview_id'))
    return result


def _waiting(candidates):
    groups = {}
    for row in candidates.get('candidates', []):
        # 本人の確認へ回した文は、改善の1件として別に示す。
        if row.get('blocked') and row['blocked'] != 'asked':
            groups.setdefault(row['blocked'], []).append(row)
    result = {}
    for blocked, rows in groups.items():
        owner, title, action = WAITING.get(blocked, ('manual', '自動では進められない候補', '停止理由を確認する'))
        until = min((row['until'] for row in rows if row.get('until')), default=None)
        paths = sorted({row['path'] for row in rows if row.get('path')})
        # 再開日のない更新直後の待ちは、日数が過ぎても観測が取れていないもの。
        unobserved = sum(not row.get('until') for row in rows) if blocked == 'recent' else 0
        result[f'waiting:{blocked}'] = entry(owner, title, f'{len(rows)}件（{"、".join(paths[:4])}{" ほか" if len(paths) > 4 else ""}）'
                                             + (f'。うち{unobserved}件は、本番で確かめた後の検索の観測がまだ取れていない' if unobserved else ''), action,
                                             reason=blocked, evidence_at=candidates.get('recorded_at'), resume_when=until, count=len(rows))
    return result


def _releases(history):
    result = {}
    rows = {path.name.removesuffix('-daily.json'): _read(path, {}) for path in (history / 'releases').glob('*-daily.json')}
    rows = {name: row for name, row in rows.items() if not (row.get('status') == 'published' and row.get('admin_synced') or row.get('resolution'))}
    # 変更ファイルの一覧がない過去の記録は、止まっていると分かるものだけを出す。
    rows.update({f'{READING}{name}': row for name, row in _reading_releases(history).items()
                 if not row or reading_state(row) == 'waiting' and (row.get('files') or row.get('check_failures'))})
    for name, row in rows.items():
        reading = name.startswith(READING)
        # 読めない記録は、再試行しても進まない。
        stopped = not row or (row.get('check_failures') or {}).get('count', 0) >= CHECK_LIMIT
        manual = ('壊れた公開記録を直すか、PRを閉じて記録を片づける' if not row
                  else '統合済み。本番のページに変更した文が載らない理由を確かめて直す' if row.get('mergedAt')
                  else 'PRの検査・競合・承認を直すか、PRを閉じる' if row.get('pr') else '送信できない理由を確かめて直す')
        result[f'release:{name}'] = entry(
            'manual' if stopped else 'auto', f'{row.get("date") or name.removeprefix(READING)} の{"読みもの" if reading else "改善"}の公開', row.get('detail') or '公開記録を読み取れない',
            manual if stopped else '毎朝8時に、検査・公開・本番との照合を続ける' if reading else '検査・公開・管理画面への反映を、次の実行で再開する',
            reason=row.get('status') or 'unreadable', evidence_at=row.get('failed_at') or row.get('verified_at') or row.get('mergedAt'),
            **({'interview_id': _interview_of(row)} if reading else {}))
    return result


def record_sync(history, now, synced, reason=None):
    """管理画面への同期の状態。どの処理から同期しても、この1件を更新する。送る前と失敗は synced を偽にし、同期先が未設定のときは reason を unset にする。"""
    path = Path(history) / 'search-cycle' / SYNC_FILE
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_json(path, {'date': now.isoformat(), 'status': '成功' if synced else '失敗', **({'reason': reason} if reason else {})})


def latest_sync(history):
    """最後に実際に同期を試した結果。日付が変わっても、成功を確かめるまで失敗を残す。"""
    if saved := _read(history / 'search-cycle' / SYNC_FILE, {}):
        return saved
    # 回ごとに分けて残した過去の記録も読む。
    paths = [path for pattern in ('aio/intraday/*/*/sync.json', 'search-cycle/*/sync.json', 'search-cycle/*/rounds/*/sync.json')
             for path in history.glob(pattern)]
    rows = [row for row in (_read(path, {}) for path in paths) if row.get('date') and row.get('status') in ('成功', '失敗')]
    return max(rows, key=lambda row: row['date'], default={})


def _editorial_rows(history, today):
    """日付ごとの、発信の照合の記録。"""
    return {path.parent.parent.name: _read(path, {}) for path in sorted((Path(history) / 'search-cycle').glob('????-??-??/editorial/status.json'))
            if path.parent.parent.name <= str(today)}


def machine_rejected(row):
    """案の文の機械検査で止まり、独立した検収まで進まなかった不合格か。原典を見た判断は出ていない。"""
    return row.get('status') == 'rejected' and not row.get('review')


def _unfinished(row):
    """発信の照合で、原典の判断が終わっていない日か。"""
    return row.get('status') in ('pending', 'failed') or machine_rejected(row)


def _unjudged(day, rows):
    """終わらなかった照合の原典を、まだ判断していないものと、一覧から消えて対象外になったものに分ける。
    本文の版が変わった原典は、新しい版の判断が引き継ぐ。"""
    def versions(row, name='sources'):
        return {(source['key'], source.get('textHash')) for source in row.get(name) or []}

    def keys(pairs):
        return {key for key, _ in pairs}
    own, gone = versions(rows[day]), set()
    left = keys(own - versions(rows[day], 'reviewed_sources'))
    for row in (rows[name] for name in sorted(rows) if name > day):
        listed = versions(row)
        # 見送りと独立検収の不合格は、その日の原典をすべて見て決めている。ほかの日の確認済みの原典には、前の版の記録も含まれる。
        left -= keys(listed if row.get('status') in ('skipped', 'rejected') and not machine_rejected(row) else versions(row, 'reviewed_sources') & (listed | own))
        if row.get('source_status') == 'complete' and 'sources' in row:
            removed = left - keys(listed) - {source.get('key') for source in row.get('invalid_sources') or []}
            left, gone = left - removed, gone | removed
    return left, gone


def editorial_actions(history):
    from insights import operator_action_history
    return [row for row in operator_action_history(history, limit=None) if row.get('recommendation_id') == 'daily-publication-review']


def _editorial_completed(day, row, actions):
    """同じ日・同じ版の、公開の確認か取り下げの記録があるか。"""
    from review_events import publication_completion
    condition = {'recorded_at': row.get('observed_at'), 'editorial_observed_on': day,
                 'input_version': row.get('input_version'), 'editorial_status': 'ready'}
    return any(publication_completion(condition, action) for action in actions)


def _source_replaced(history, day, row):
    """検収した原典が、発信側で取り下げられたか、本文が変わったか。
    一覧は新しい順の件数で区切るため、同じ媒体のもっと古い発信が載っているのに見当たらない原典だけを、取り下げとみなす。"""
    at = lambda source: connection_state.moment(source.get('publishedAt'))
    for file in sorted((Path(history) / 'search-cycle').glob('????-??-??/editorial/snapshot.json')):
        snapshot = _read(file, {}) if file.parent.parent.name >= day else {}
        listed = {source.get('key'): source for source in snapshot.get('sources') or []}
        for proof in row.get('evidence') or []:
            if source := listed.get(proof.get('key')):
                if proof.get('textHash') and source.get('textHash') != proof['textHash']:
                    return True
            elif snapshot.get('status') == 'complete' and at(proof) and any(
                    other.get('medium') == proof.get('medium') and at(other) and at(other) < at(proof) for other in listed.values()):
                return True
    return False


def editorial_closed(history, day, row, actions):
    """検収した編集候補が終わったか。自動で公開する補足は、根拠にした原典が変わったときも終え、新しい版の照合に引き継ぐ。"""
    return _editorial_completed(day, row, actions) or _is_supplement(row) and _source_replaced(history, day, row)


def _is_supplement(row):
    """両AIが検収した、既存のよくある質問への補足か。"""
    return row.get('status') == 'ready' and row.get('reviewed_by') == ['codex', 'claude'] and (row.get('proposal') or {}).get('decision') == 'existing_faq'


def _open_supplements(history):
    """公開の確認も取り下げの記録もまだない、既存のよくある質問への補足。改善候補の形と、根拠にした原典が変わったかを返す。"""
    from insights import EDITORIAL
    actions, result = editorial_actions(Path(history)), []
    for file in sorted((Path(history) / 'search-cycle').glob('????-??-??/editorial/status.json')):
        row, day = _read(file, {}), file.parent.parent.name
        if _is_supplement(row) and not _editorial_completed(day, row, actions):
            source = {'scope': EDITORIAL, 'question_id': None, 'editorial_observed_on': day, 'input_version': row.get('input_version'),
                      **{key: row['proposal'][key] for key in ('path', 'faq_id', 'question', 'gap', 'proposal')},
                      'evidence': [{key: proof[key] for key in ('title', 'url', 'quote')} for proof in row.get('evidence', [])]}
            result.append((source, _source_replaced(history, day, row)))
    return result


def faq_supplements(history):
    """まだ終わっていない、既存のよくある質問への補足。改善候補の形で返す。"""
    return [source for source, replaced in _open_supplements(history) if not replaced]


def replaced_supplements(history):
    """原典が変わって終わり、取り下げの記録がまだない補足。公開を始めたものは、公開を終えるまで含めない。"""
    keys = ('editorial_observed_on', 'input_version')
    live = [row.get('baseline') or {} for row in published_records(history).values()]
    return [source for source, replaced in _open_supplements(history)
            if replaced and not any(all(base.get(key) == source[key] for key in keys) for base in live)]


def _editorials(history, now):
    """新しい発信の照合。検収済みの候補は、同じ日の同じ候補の公開確認か取り下げまで残す。
    終わらなかった照合は、同じ原典を判断し直すまで残す。同じ原典がいくつもの日に残るときは、最も新しい日の1件にまとめる。"""
    rows = _editorial_rows(history, now.date())
    actions, result, latest, tracked = editorial_actions(history), {}, max(rows, default=None), set()
    for day, row in sorted(rows.items(), reverse=True):
        if _unfinished(row):
            left, rejected = _unjudged(day, rows)[0], machine_rejected(row)
            # 原典を残していない記録は、新しい日の1件が引き継ぐ。
            if day == latest and not rejected or left - tracked:
                result[f'editorial:{day}'] = entry('auto', '新しい発信と公開ページの照合', row.get('detail') or '照合が終わっていない',
                                                   f'{"翌日の照合" if rejected else "次の回"}で、同じ原典から照合をやり直す', reason=row['status'], evidence_at=row.get('observed_at'))
            tracked |= left
        elif day == latest and row.get('source_status', 'complete') != 'complete':
            # 原典の再取得によって、検収済みの編集候補を上書きしない。照合待ちと取得待ちを区別する。
            snapshot = _read(Path(history) / 'search-cycle' / day / 'editorial/snapshot.json', {})
            captured = connection_state.moment(snapshot.get('observed_at'))
            judged = connection_state.moment(row.get('observed_at'))
            if snapshot.get('status') == 'complete' and snapshot.get('sources') and captured and judged and judged < captured <= now:
                result['editorial-sources:unread'] = entry(
                    'auto', '再取得した発信の照合', '公式フィードと対象の公開本文を取得しました。',
                    '次の編集で、追加・更新された発信を照合する', reason='recovered', evidence_at=snapshot['observed_at'])
            else:
                # 読めた分の判断が終わっても、読めなかった発信は残っている。
                result['editorial-sources:unread'] = entry('auto', '新しい発信の取得', '一部の発信を取得できていない。取得できた分の判断は終わっている',
                                                           '次の回で、発信をもう一度取得して照合する', reason=row['source_status'], evidence_at=row.get('observed_at'))
        if row.get('status') == 'ready' and not editorial_closed(history, day, row, actions):
            owner, action = (('auto', '次の回で補足文を作り、別のAIの評価に合格したら公開する') if _is_supplement(row)
                             else ('owner', '新しい質問をFAQに載せてよいかを決める') if (row.get('proposal') or {}).get('decision') == 'new_faq'
                             else ('manual', '記事・FAQの編集経路で反映し、公開ページを照合する'))
            result[f'editorial:{day}'] = entry(owner, f'{day} に検収した編集候補の反映', row.get('detail') or '候補の検収は終わっている', action, reason='ready', evidence_at=row.get('observed_at'))
    return result


def _others(history, now):
    result = {}
    latest = latest_sync(history)
    if latest.get('reason') == 'unset':
        result['sync'] = entry('owner', '管理画面への反映', '同期先が未設定のため、結果を反映していない', '管理画面の同期先を設定する',
                               reason='unset', evidence_at=latest['date'])
    elif latest.get('status') == '失敗':
        result['sync'] = entry('auto', '管理画面への反映', '最後の結果をまだ反映できていない', '次の実行で、検索と評価を繰り返さずに反映だけをやり直す',
                               reason='failed', evidence_at=latest['date'])
    for path in sorted((history / 'search-cycle').glob(WORKSPACE_FILES)):
        workspace = _read(path, {})
        if workspace.get('status') == 'blocked':
            result[f'workspace:{path.stem.removeprefix("workspace-")}'] = entry(
                'manual', f'作業場所（{workspace["checkout"]}）に出どころ不明の変更があり反映が止まっている',
                f'{workspace["detail"]}（{"、".join(workspace["changes"]) or "変更なし"}）',
                f'公開用の作業場所（{workspace["checkout"]}）の変更を確かめ、必要な内容を別の場所へ残してから元に戻す',
                reason='unknown-change', evidence_at=workspace['recorded_at'])
    return result


def _page_gaps(history, now):
    """両AIが自社に合うと判断した差は、自社のページに載ったことを確かめるまで残す。"""
    import ranking_pages
    report = ranking_pages.summary(history, now.date())
    return {f'page-gap:{ranking_pages.fit_key(row, gap["target"])}': entry(
        'auto' if row['copy'] else 'manual', f'{gap["target"]} の改善（{row["label"]}）', next(iter(gap['fit']['reviewers'].values()))['change'],
        '次の改善で、説明文・冒頭の文に反映する' if row['copy'] else '見出し・構造化データを、サイトの改修で反映する',
        reason='fit', evidence_at=gap['fit'].get('judged_at'), path=gap['target'])
        for row, gap in ranking_pages.candidates_of(report) if (gap['fit'] or {}).get('state') == 'fit'}


def _top_pages(history, now):
    """参考にする他社ページの分析を今日終えたか。決めた反映点は、HPに載ったことか見送りを確かめるまで残す。"""
    import daily_top_pages
    day, result = now.date(), {}
    today = daily_top_pages.on(history, day)
    if not daily_top_pages.finished(today):
        result[f'top-pages:{day}'] = entry(
            'auto', '今日の他社ページの分析と、反映待ちの点の確認', '。'.join(filter(None, (daily_top_pages.shortage(today), today and daily_top_pages.doubt(today))))
            or '両AIによる今日の分析がまだ終わっていない',
            '次の回で分析し、反映する点を決める' if not today else '次の回で、判断がそろわないページだけを分析し直す' if daily_top_pages.enough(today)
            else '次の回で、足りない分だけを読んで反映する点を決める',
            reason='incomplete' if today else 'not-analyzed', evidence_at=today.get('analyzed_at'))
    for point in daily_top_pages.open_points(history, day):
        label = daily_top_pages.FIELDS[point['field']]
        owner, action = (('auto', '公開を確かめる') if point['state'] == 'publishing'
                         else ('wait', 'この点を使った文への本人の答えか、編集での反映を待つ') if point['state'] == 'asking' else ('auto', f'次の改善で、{label}に反映する') if point['field'] in daily_top_pages.AUTO
                         else ('owner', f'本人の確認が必要。{label}を変えてよいかを決める') if point['field'] == 'owner' else ('manual', '改修が必要。サイトの改修で反映する'))
        result[f'top-point:{point["id"]}'] = entry(owner, f'{point["path"]} への反映（{label}）',
                                                   point['change'], action, reason=point['state'], evidence_at=point['date'], path=point['path'])
    return result


def _practices(history):
    """検索の新しい情報のうち、両AIが採用と判断した点は、対応結果の根拠が技術判断の記録に残るまで残す。"""
    import search_practices
    report = search_practices.summary(history)
    result = {}
    for row in report['open']:
        owner, action = (('owner', '本人の確認が必要。反映してよいかを決める') if row['result'] == search_practices.OWNER
                         else ('manual', '原典を読んで反映し、技術判断の記録にこの番号・対応結果・確かめた内容を残す'))
        result[f'search-practice:{row["id"]}'] = entry(owner, f'検索の新しい情報への対応（{row["id"]}・{row["topic"]}）', f'{row["result"]}：{row["change"]}', action,
                                                       reason='adopted', evidence_at=row['date'], source_url=row['url'])
    if report['waiting']:
        result['search-practices:pending'] = entry(
            'auto', '検索の新しい情報の判断', f'増えた文のうち、両AIの判断が済んでいないものが{report["waiting"]}件ある',
            '次の回で、試した時刻の古い順に判断する', reason='undecided', evidence_at=report['checked_at'])
    if unread := [row for row in report['failed'] if row['retry']]:
        result['search-practices:unread'] = entry(
            'auto', f'検索技術の資料の取得（{len(unread)}件）', '、'.join(f'{row["topic"]}: {row["reason"]}' for row in unread[:4]) + (' ほか' if len(unread) > 4 else ''),
            '自動で次の取得機会に取り直す', reason='unread', evidence_at=report['checked_at'], sources=[row['url'] for row in unread])
    return result


def collect(history, now, extra=None, updated_at=None):
    candidates = _latest_candidates(history)
    improvements = _improvements(history, candidates)
    rounds, missed = _rounds(history, now, updated_at)
    covered = {row.get('interview_id') for row in improvements.values()}
    # 反映点・編集候補・見直しから作った改善は、2件に分けず、元の1件に今の状態を示す。
    decided = {**_top_pages(history, now), **_editorials(history, now), **_rereviews(history)}
    for key in list(improvements):
        origin = DERIVED.sub(r'\1:', key.removeprefix('improvement:'), count=1)
        if origin in decided:
            row, own = improvements.pop(key), decided[origin]
            if origin.startswith('rereview:') and own['reason_code'] != 'revisit':
                # 再検討の判断待ちを、前の結論から作った改善の状態で隠さない。本人の答えか編集での反映を待つ文だけは、同じ1件に添える。
                if row['owner'] == 'auto':
                    continue
                row = {**row, 'detail': f'{own["detail"]}{row["detail"]}', 'reason_code': own['reason_code']}
            decided[origin] = {**row, 'title': own['title']}
    drafts, releases = _drafts(history, now), _releases(history)
    for key, row in drafts.items():
        # 本人が確認した原稿の公開は2件に分けず、原稿の1件に公開の今の状態を示す。
        if release := next((name for name, item in releases.items() if item.get('interview_id') and item['interview_id'] == row['interview_id']), None):
            drafts[key] = {**releases.pop(release), 'title': row['title']}
    items = {**_connections(history, now), **rounds, **_brand_reviews(history, now), **improvements, **decided, **_interviews(history, covered), **drafts, **_waiting(candidates),
             **releases, **_page_gaps(history, now), **_practices(history), **_others(history, now), **(extra or {})}
    return items, missed


def _resolution(history, key, now, row=None):
    """台帳から外す理由。確かめた完了と、引き継ぎ・根拠の消失を混同しない。"""
    kind, _, name = key.partition(':')
    if kind == 'connection':
        row = connection_state.load(history).get(name) or {}
        return 'done' if row.get('state') == 'ok' else 'withdrawn'
    if kind in ('round', 'evaluation'):
        day, hour = name[:10], int(name[-2:])
        if kind == 'round':
            return {'ok': 'done', 'partial': 'partial'}.get(_observation(history, day, hour).get('status'), 'missed')
        evaluation = _evaluation(history, day, hour)
        reviewed = date.fromisoformat(day)
        return ('done' if _judged(evaluation) else 'carried' if not search_hours(reviewed) or _taken_over(history, now, reviewed, hour) else 'expired')
    if kind == 'brand-review':
        import brand_service_review
        report = brand_service_review.read_report(Path(history), date.fromisoformat(name))
        return ('withdrawn' if not report else 'done' if report.get('status') == 'reviewed'
                else 'expired' if now.date() - date.fromisoformat(name) > timedelta(days=MISSED_DAYS) else 'carried')
    if kind == 'rereview' and (review := _read(history / 'improvements' / name / 'rereview.json', {})).get('decision') == 'keep' and not review.get('waiting'):
        return 'done'
    if kind in ('improvement', 'rereview'):
        latest = _latest_improvements(history).get(name if kind == 'improvement' else f'rereview-{name}', {})
        if state := publication(history, latest.get('cycle_id') or latest.get('period_end'), latest):
            # 本番で確かめるまでは、公開の項目が引き継ぐ。
            return {'verified': 'done', 'waiting': 'carried'}.get(state['state'], 'withdrawn')
        return 'done' if latest.get('status') in ('skipped', 'rejected') else 'carried' if _gone(history).get(name, {}).get('merged') else 'withdrawn'
    if kind == 'release':
        reading = name.startswith(READING)
        row = _read(history / 'releases' / (f'{name.removeprefix(READING)}.json' if reading else f'{name}-daily.json'), {})
        done = reading_state(row) == 'verified' if reading else row.get('status') == 'published' and row.get('admin_synced')
        ended = (row.get('resolution') or {}).get('status')
        # 本人が確認した原稿の1件が、公開の状態を引き継ぐことがある。
        return 'done' if done else ended if ended in ENDED else 'carried' if reading and row and not ended else 'withdrawn'
    if kind == 'draft':
        return next((ended for identifier, ended in _merged_interviews(history).items() if (identifier or '').startswith(name)), 'withdrawn')
    if kind == 'reading':
        row = _read(history / 'readings' / name / 'status.json', {})
        if row.get('status') in DONE or name in article_queue.published_ends(article_queue.published_readings(ROOT)):
            return 'done'
        # 原稿を許可した期間はその公開の1件、回答待ちの期間は本人確認の1件、取得できなかった期間は後の編集期間が引き継ぐ。
        return ('carried' if name in article_queue.approved_drafts(history) or article_queue.standing(history, name)
                or article_queue.read_later(history, name, row) else 'withdrawn')
    if kind == 'page-gap':
        import ranking_pages
        return 'done' if ranking_pages.fixed(ranking_pages.summary(history, now.date()), *name.split('|')) else 'withdrawn'
    if kind == 'top-pages':
        import daily_top_pages
        record = daily_top_pages.on(history, name)
        return 'unjudged' if record and daily_top_pages.unjudged(record) else 'short' if daily_top_pages.short(record) else 'done' if daily_top_pages.finished(record) else 'missed'
    if kind == 'top-point':
        import daily_top_pages
        state = next((point['state'] for point in daily_top_pages.points(history, now.date()) if point['id'] == name), None)
        return 'done' if state in ('applied', 'settled') else 'withdrawn'
    if kind in ('search-practice', 'search-practices'):
        import search_practices
        if name == 'unread':
            # 読めたことを確かめた資料だけを完了とする。後からサイト側に拒否された資料は、読めないまま残っている。
            failed = {source['url'] for source in search_practices.summary(history)['failed']}
            return 'withdrawn' if failed & set((row or {}).get('sources', [])) else 'done'
        if kind == 'search-practices':
            return 'withdrawn' if search_practices.summary(history)['waiting'] else 'done'
        return 'done' if any(row['id'] == name and row['state'] == 'done' for row in search_practices.points(history)) else 'withdrawn'
    if kind == 'sync':
        return 'done' if latest_sync(history).get('status') == '成功' else 'withdrawn'
    if kind == 'workspace':
        return 'done'
    if kind == 'editorial':
        rows = _editorial_rows(history, now.date())
        if not name:
            return 'carried'  # 日付のない古い項目は、日付ごとの項目が引き継ぐ。
        row = rows.get(name) or {}
        if _unfinished(row):
            # 判断した原典は後の日が引き継ぐ。すべてが一覧から消えたときは、判断済みではなく対象外とする。
            gone = _unjudged(name, rows)[1]
            return 'withdrawn' if gone and gone == {source['key'] for source in row.get('sources') or []} else 'carried'
        if row.get('status') == 'ready':
            actions = editorial_actions(history)
            if _is_supplement(row) and _source_replaced(history, name, row):
                # 原典が変わったための取り下げは、公開の確認と分ける。
                actions = [action for action in actions if action.get('status') != 'withdrawn']
            return 'done' if _editorial_completed(name, row, actions) else 'withdrawn'
        return 'done' if row.get('status') else 'withdrawn'
    if kind == 'editorial-sources':
        rows = _editorial_rows(history, now.date())
        latest = rows[max(rows)] if rows else {}
        # 照合が終わっていない日は、その日の1件が引き継ぐ。
        return 'done' if latest.get('source_status') == 'complete' else 'carried' if _unfinished(latest) else 'withdrawn'
    if kind == 'interview':
        from owner_interview import list_requests
        return 'done' if any(row['id'].startswith(name) and row['status'] == 'approved' for row in list_requests(history)) else 'withdrawn'
    # 観測待ちは待つ理由がなくなっただけで、作業の完了ではない。deploy は実行側が確かめてから外す。
    return 'done' if kind == 'deploy' else 'withdrawn'


RESOLUTIONS = {'done': '完了を確認', 'carried': '次の回へ引き継ぎ', 'partial': '一部取得・欠測あり（終了）', 'short': '取得できた分で分析済み（10件に届かず）', 'unjudged': '両AIの判断がそろわないページを残して終了', 'missed': '欠測（後から観測しない）', 'expired': '評価しないまま引き継ぐ日数を過ぎた（終了）', 'withdrawn': '根拠または対象がなくなった', **ENDED}


def load(history):
    saved = _read(Path(history) / 'search-cycle' / FILE, {})
    return {'updated_at': saved.get('updated_at'), 'open': saved.get('open') or [], 'resolved': saved.get('resolved') or [],
            'missed': saved.get('missed') or [], 'notified': saved.get('notified') or {}, 'extra': saved.get('extra') or {}}


def update(history, now, *, extra=None):
    """extra は公開用コピーの版など、記録からは導けない項目。省略時は前回の値を保つ。"""
    history = Path(history)
    saved = load(history)
    extra = saved['extra'] if extra is None else extra
    items, missed = collect(history, now, extra, saved['updated_at'])
    previous = {row['key']: row for row in saved['open']}
    rows = []
    for key, item in items.items():
        before = previous.get(key, {})
        # 新しい確認結果が加わったときだけ数える。表示の更新は回数に入れない。
        checked = not before or before.get('evidence_at') != item['evidence_at']
        rows.append({'key': key, **item, 'first_seen': before.get('first_seen') or now.isoformat(),
                     'last_checked': now.isoformat(), 'attempts': before.get('attempts', 0) + int(checked)})
    resolved = [{**{name: row.get(name) for name in ('key', 'title', 'owner', 'first_seen', 'attempts')}, 'resolved_at': now.isoformat(),
                 'resolution': _resolution(history, key, now, row)} for key, row in previous.items() if key not in items]
    known = {(row['date'], row['slot']): row for row in saved['missed']}
    known.update({(row['date'], row['slot']): row for row in missed})
    since = str(now.date() - timedelta(days=MISSED_DAYS))
    order = {'owner': 0, 'auto': 1, 'wait': 2, 'manual': 3}
    ledger = {'updated_at': now.isoformat(), 'open': sorted(rows, key=lambda row: (order[row['owner']], row['first_seen'], row['key'])),
              'resolved': [*resolved, *saved['resolved']][:RESOLVED_LIMIT],
              'missed': [row for key, row in sorted(known.items()) if key[0] >= since],
              'notified': {key: at for key, at in saved['notified'].items() if key in items}, 'extra': extra}
    path = history / 'search-cycle' / FILE
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_json(path, ledger)
    return ledger


def public_view(ledger):
    """管理画面へ渡す項目。通知の記録と確認IDは含めない。画面が届いた時点で終わっている同期の項目も出さない。"""
    keys = ('key', 'owner', 'title', 'detail', 'next_action', 'reason_code', 'resume_when', 'first_seen', 'attempts', 'count')
    return {'updated_at': ledger['updated_at'], 'open': [{key: row[key] for key in keys if row.get(key) is not None}
                                                         for row in ledger['open'] if row['key'] != 'sync'],
            'resolved': [row for row in ledger['resolved'] if row['key'] != 'sync'][:10], 'missed': ledger['missed']}


def notify_owner(history, now, send):
    """本人にしかできない新しい項目だけを、1日1回まで1件にまとめて知らせる。"""
    history = Path(history)
    ledger = load(history)
    if any(at[:10] == str(now.date()) for at in ledger['notified'].values()):
        return []
    fresh = [row for row in ledger['open'] if row['owner'] == 'owner' and row['key'] not in ledger['notified']]
    if not fresh:
        return []
    send(f'検索改善で本人の操作が必要な項目 {len(fresh)}件: ' + '／'.join(dict.fromkeys(row['next_action'] for row in fresh[:3])))
    ledger['notified'].update({row['key']: now.isoformat() for row in fresh})
    write_json(history / 'search-cycle' / FILE, ledger)
    return [row['key'] for row in fresh]
