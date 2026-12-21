"""定期検索と、全計測を合わせた日次改善・管理画面同期の入口。"""
from datetime import timedelta, datetime
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo
from operating_schedule import search_hours

from knowledge import save
from monitor_common import JST, write_json
from search_rounds import (settings, round_capture, summarize, daily_candidates, aggregate_metrics,
                           allowed, read, round_records)
from ai_review import subscription_env
from search_visibility import summary as visibility_summary
import brand_service_review
from search_practices import snapshot as practice_snapshot


def daily_ai_json(folder, prompt, schema, config):
    """通常利用枠が確認できるCodexを優先し、Claudeサブスクの別会話にも対応。APIは使わない。"""
    from weekly_readings import ai_json
    permitted, _ = allowed('codex', config)
    if permitted:
        return ai_json(folder, prompt, schema)
    permitted, detail = allowed('claude', config)
    if not permitted:
        raise ValueError(detail)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    write_json(folder / 'schema.json', schema)
    with TemporaryDirectory(prefix='senpai-search-review-') as isolated:
        cmd = ['claude', '--print', '--model', 'sonnet', '--effort', 'low', '--no-chrome',
               '--tools', '', '--permission-mode', 'dontAsk', '--setting-sources', '',
               '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}', '--disable-slash-commands',
               '--output-format', 'json', '--json-schema', json.dumps(schema, ensure_ascii=False)]
        process = subprocess.run(cmd, input=prompt, text=True, cwd=isolated, env=subscription_env(),
                                 capture_output=True, timeout=240)
    if process.returncode:
        raise ValueError('Claudeの通常利用枠で構造化された改善・評価結果を取得できません')
    result = json.loads(process.stdout)
    data = result.get('structured_output')
    if not isinstance(data, dict) or result.get('is_error'):
        raise ValueError('Claudeの構造化された結果が無効です')
    write_json(folder / 'result.json', data)
    write_json(folder / 'provider.json', {'provider': 'claude', 'auth': 'claude.ai サブスクリプション'})
    return data


def evaluate_service_answers(root, history, origin, now, config):
    from aio_observations import questions
    identifier = brand_service_review.QUESTION_ID
    records = []
    for folder, status in round_records(history, origin, now.date(), days=1):
        for provider, qids in status.get('provider_questions', {name: status.get('questions', []) for name in status.get('providers', [])}).items():
            if identifier in qids:
                record = read(folder / f'{provider}-{identifier}.json')
                if isinstance(record, dict) and record.get('AI') == provider and record.get('質問') == questions(root)[identifier]['質問']:
                    records.append(record)
    return brand_service_review.review_day(root, history, origin, now.date(), records,
        lambda folder, prompt, schema: daily_ai_json(folder, prompt, schema, config))


def improve_day(root, history, private, origin, now, analysis, *, prepare_only=False):
    from improve import run
    from release import clean_start, release, daily_release_path
    day = now.date()
    folder = history / 'search-cycle' / day.isoformat()
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    status_file = folder / 'status.json'
    prior = read(status_file, {}) or {}
    # 同日の改善判断・反映を重複させない。公開データ更新が完了した記録も再利用する。
    if prior.get('status') in ('updated', 'skipped', 'rejected', 'failed'):
        return prior
    config = settings(private)
    visibility = visibility_summary(history, origin, day, root)
    ready = visibility.get('index', {}).get('ready_since', {})
    signals = daily_candidates(history, origin, day, analysis, ready, root)
    observed = summarize(history, origin, day, root)
    today_runs = [row for row in observed['runs'] if row['date'] == day.isoformat()]
    # 施策判断の証跡は非公開。公開文章生成には公開済みの根拠だけを渡す。
    payload = {'origin': origin, 'date': day.isoformat(), 'started_at': now.isoformat(),
               'rounds': [{k: row.get(k) for k in ('slot','status','detail','providers','mode')} for row in today_runs],
               'planned_rounds': len(search_hours(day)), 'search_candidates': [{k:r[k] for k in ('path','scope','question_id','reason','combined')} for r in signals],
               'analytics_candidates': analysis.get('opportunities', []),
               'metrics': aggregate_metrics(analysis, '/'),
               'detail': '定点検索・検索実績・閲覧・相談導線を同時に評価', 'status': 'running'}
    # AIの通信制限を維持し、公式の公開原典だけを先に取得してデータとして渡す。
    previous = read(history / 'search-cycle' / (day - timedelta(days=1)).isoformat() / 'official-practices.json', []) or []
    practices = practice_snapshot(now, previous=previous)
    save(folder / 'official-practices.json', practices)
    payload['official_practices'] = [{key: value for key, value in row.items() if key != 'excerpt'} for row in practices]
    save(status_file, payload)
    clean = clean_start()
    # 出典や正本の評価、見た目の検収、直近の更新待ちは従来と同じ処理を使う。
    daily = {'analysis': analysis, 'signals': signals, 'settings': config, 'practices': practices,
             'generator': lambda where, prompt, schema: daily_ai_json(where, prompt, schema, config)}
    caller_ready = config.get('subscription_only') is True and (allowed('codex', config)[0] or allowed('claude', config)[0])
    try:
        run(origin, day, prepare_only=prepare_only or not caller_ready, daily=daily)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
        payload.update(status='failed', detail=f'改善実行の検査失敗（{type(error).__name__}）')
    else:
        improvement = read(history / 'improvements' / day.isoformat() / 'status.json', {}) or {}
        selected = read(history / 'improvements' / day.isoformat() / 'selection.json', {}) or {}
        payload.update(status=improvement.get('status', 'pending'), detail=improvement.get('detail', '改善記録未取得'),
                       path=improvement.get('path'), recommendation_id=improvement.get('recommendation_id'),
                       selection=selected, next_evaluation=improvement.get('next_evaluation'),
                       interview_id=improvement.get('interview_id'))
        if payload['status'] == 'updated' and not prepare_only:
            # 公開は既存のクリーンmain・検証済みビルド・CIの条件でのみ進む。
            release(clean, origin, day, daily=True)
            record = read(daily_release_path(history, day), {}) or {}
            payload['release'] = {'status': record.get('status'), 'detail': record.get('detail')}
    payload['finished_at'] = datetime.now(JST).isoformat()
    save(status_file, payload)
    return payload


def sync_dashboard(root, history, private, origin, now, *, do_sync=True):
    from knowledge import analyze
    from insights import build
    from admin_analytics import sync
    config = read(private / 'analytics.json', {}) or {}
    configured = [name for name,key in (('GA4','ga_property'), ('Search Console','search_property')) if config.get(key)]
    end = now.astimezone(ZoneInfo('America/Los_Angeles')).date() - timedelta(days=3)
    ga_end = now.date() - timedelta(days=1)
    analysis = analyze(origin, end, ga_end)
    insight = build(origin, end, analysis, configured=configured, private=private, ga_end=ga_end,
                    history=history, root=root, observation_day=now.date())
    collected = read(history / 'collection' / f'{now.date().isoformat()}.json', {}) or {}
    synchronized = sync(private / 'admin-analytics.json', root, origin, now, analysis, configured,
                        bool(collected.get('exit_code')), insight) if do_sync else None
    return analysis, synchronized


def run_cycle(root, history, private, origin, now, command, *, prepare_only=False, no_sync=False, retry_missing=False):
    config = settings(private)
    if config.get('enabled') is not True:
        print('日次検索改善は設定待ち')
        return 1
    from measurements import refresh_search
    if command == 'search-round':
        status = round_capture(root, history, private, origin, now, retry_missing=retry_missing)
        if status is None:
            print('この時間帯は定点・追加検索の対象外です。')
            return 0
        measurement_code = refresh_search(root, history, private, origin, now) if status.get('mode') != 'supplemental' else 0
        if not prepare_only:
            evaluate_service_answers(root, history, origin, now, config)
        print(status['detail'], flush=True)
        _, synchronized = sync_dashboard(root, history, private, origin, now, do_sync=not no_sync)
        folder = history / 'aio/intraday' / now.date().isoformat() / f"{status.get('slot', now.hour):02d}"
        if folder.is_dir():
            write_json(folder / 'sync.json', {'date': now.isoformat(), 'status': '未実施・未設定' if synchronized is None else '成功' if synchronized else '失敗'})
        return int(status['status'] != 'ok' or measurement_code != 0)
    # 検索の確定対象日が日次集計後に切り替わっても、古い保存値だけで施策を作らない。
    if not prepare_only:
        evaluate_service_answers(root, history, origin, now, config)
    measurement_code = refresh_search(root, history, private, origin, now)
    if measurement_code:
        path = history / 'search-cycle' / now.date().isoformat() / 'status.json'
        previous = read(path, {}) or {}
        if previous.get('status') not in ('updated', 'skipped', 'rejected', 'failed'):
            save(path, {'origin': origin, 'date': now.date().isoformat(), 'status': 'pending',
                        'detail': '検索集計の再取得待ち。取得結果を確かめてから改善を再判定します。'})
        sync_dashboard(root, history, private, origin, now, do_sync=not no_sync)
        return 1
    analysis, _ = sync_dashboard(root, history, private, origin, now, do_sync=False)
    result = improve_day(root, history, private, origin, now, analysis, prepare_only=prepare_only)
    print(result['detail'], flush=True)
    _, synchronized = sync_dashboard(root, history, private, origin, now, do_sync=not no_sync)
    folder = history / 'search-cycle' / now.date().isoformat()
    if folder.is_dir():
        write_json(folder / 'sync.json', {'date': now.isoformat(), 'status': '未実施・未設定' if synchronized is None else '成功' if synchronized else '失敗'})
    return int(result['status'] not in ('updated','skipped') or measurement_code != 0)
