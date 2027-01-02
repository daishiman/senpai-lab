"""同意済みの日次集計結果を管理者画面専用の非公開KVへ同期する。"""

import json
from collections import Counter
from copy import deepcopy
from datetime import date, datetime
import re
import sqlite3
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import URLError


INSIGHT_KEYS = ('end', 'recommendations', 'acquisition', 'audience', 'aio', 'regional_routes', 'owner_interviews', 'readings', 'improvements', 'essence', 'system', 'ai', 'history', 'operator_actions')


def search_summary(memory):
    """日次の判定結果だけを同期する。条件の指紋・質問原文・回答・内部メモは送らない。"""
    result = {key: memory[key] for key in ('as_of', 'search_end', 'days', 'min_impressions', 'missing_periods') if key in memory}
    result['missing_by_scope'] = {key: value for key, value in memory.get('missing_by_scope', {}).items()
                                  if key in ('ai', 'web') and isinstance(value, int)}
    for group, keys in (
        ('active', ('scope', 'provider', 'id', 'path', 'dates', 'state', 'placement', 'shared_hosts')),
        ('review', ('scope', 'provider', 'id', 'path', 'dates', 'state', 'placement', 'previous_placement', 'shared_hosts')),
        ('metrics', ('scope', 'path', 'previous', 'current')),
        ('pages', ('path', 'indexed', 'ga4')),
    ):
        result[group] = [{key: row[key] for key in keys if key in row} for row in memory.get(group, [])]
    if 'api_comparison' in memory:
        result['api_comparison'] = [{key: row[key] for key in ('profile', 'provider', 'paired', 'unmatched',
                                                              'target_known', 'target_same', 'google_only', 'api_only') if key in row}
                                    for row in memory['api_comparison']]
    return result


def citation_summary(history, prompts):
    """CLIの参考値だけを組み立てる。壊れた記録があっても従来の表示を保つ。"""
    from ai_citation import PAGE, PROVIDERS, REASONS
    from monitor_common import JST, read_json
    try:
        state = read_json(history / 'ai-citation/latest.json', {})
        if not state:
            return None
        day = date.fromisoformat(state['day'])
        updated = datetime.fromisoformat(state['updated_at'])
        if updated.tzinfo is None:
            return None
        known = {prompt['id'] for prompt in prompts}
        results, completed = [], set()
        for key, row in state['results'].items():
            identifier, provider = key.split(':')
            if identifier not in known or provider not in PROVIDERS:
                continue
            checked = date.fromisoformat(row['checked_on'])
            outcome, found = row['outcome'], row['found']
            if checked > day or outcome not in ('cited', 'named', 'absent') or (found is not None and type(found) is not bool):
                return None
            result = {'prompt_id': identifier, 'provider': provider, 'checked_on': checked.isoformat(),
                      'outcome': outcome, 'found': found}
            if outcome == 'cited' and PAGE.fullmatch(row.get('cited_path', '')):
                result['cited_path'] = row['cited_path']
            results.append(result)
            if checked == day:
                completed.add(key)
        issues = Counter()
        for key, trial in state['attempts'].items():
            identifier, provider = key.split(':')
            if identifier in known and provider in PROVIDERS and key not in completed:
                issues[provider, REASONS[trial['reason']]] += 1
        return {'day': day.isoformat(), 'updated_at': updated.astimezone(JST).isoformat(timespec='seconds'),
                'providers': [{'key': key, 'name': name} for key, name in PROVIDERS.items()],
                'target': len(completed) + issues.total(), 'done': len(completed),
                'issues': [{'provider': key, 'reason': reason, 'count': count} for (key, reason), count in issues.items()],
                'results': results}
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        return None


def load_sync_credentials(config_path, root, origin):
    """日次同期と復元後の同期で、同じ非公開設定・認証情報を照合する。"""
    config_path = config_path.resolve(strict=True)
    if config_path.is_relative_to(root.resolve()) or config_path.stat().st_mode & 0o077:
        raise ValueError('非公開設定ではありません')
    config = json.loads(config_path.read_text(encoding='utf-8'))
    if origin != 'https://senpai-lab.com' or config['origin'] != origin:
        raise ValueError('対象ドメイン不一致')
    account, namespace = config['account_id'], config['namespace_id']
    if not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{32}', value) for value in (account, namespace)):
        raise ValueError('同期先の設定不正')
    token_path = Path(config['token_file']).expanduser().resolve(strict=True)
    if not token_path.is_file() or token_path.is_relative_to(root.resolve()) or token_path.stat().st_mode & 0o077:
        raise ValueError('秘密の保存先を確認してください')
    token = token_path.read_text(encoding='utf-8').strip()
    if not token or '\n' in token or '\r' in token:
        raise ValueError('同期資格情報が不正')
    return config, token


def sync(config_path, root, origin, now, analysis, configured, collection_failed, insights=None, *, history=None, progressed=True):
    """未設定なら None、成功時 True、失敗時 False。実績や資格情報はログに出さない。

    insights（tools/growth/insights.py の統合結果）がない回は送らず、画面の前回の表示を保つ。
    progressed は未完了の台帳を更新できたか。できなかった回は、集計を送っても成功とはしない。
    送る前に未同期と記録する。止まった回・失敗・未設定は open_items.record_sync に残り、次の定期処理が同期だけをやり直す。
    """
    from open_items import record_sync
    history = history or root / 'knowledge/local'
    if not config_path.exists():
        print('管理画面の同期先が未設定のため、同期は終わっていません。', flush=True)
        record_sync(history, now, False, reason='unset')
        return None
    record_sync(history, now, False)
    if insights:
        synced = _send(config_path, root, origin, now, analysis, configured, collection_failed, insights, history=history) and progressed
    else:
        print('施策の統合に失敗したため、管理者画面の前回の表示を保ちます。', flush=True)
        synced = False
    if synced:
        record_sync(history, now, True)
    return synced


def _send(config_path, root, origin, now, analysis, configured, collection_failed, insights, *, history=None):
    try:
        if analysis['origin'] != origin:
            raise ValueError('対象ドメイン不一致')
        config, token = load_sync_credentials(config_path, root, origin)
        account, namespace = config['account_id'], config['namespace_id']
        # 既存の集計済み比較値だけを送信し、日次の生ファイルや認証情報は含めない。
        snapshot = {
            'version': 3, 'origin': origin, 'updated_at': now.isoformat(),
            'configured': configured, 'collection_failed': bool(collection_failed),
            'scopes': {},
        }
        for source in ('ga4', 'overall', 'generativeAi', 'queries'):
            if source not in analysis['scopes'] and source == 'queries':
                continue
            scope = analysis['scopes'][source]
            snapshot['scopes'][source] = {key: deepcopy(scope[key]) for key in ('end', 'missing', 'previous_missing', 'current', 'previous')}
            if source == 'queries':
                # 実績のある検索語の照合先と、取得行のない語も確認するための重点語を分ける。
                from regional_discovery import regional_report
                from search_rounds import web_catalog, SCREEN_SEARCH_STOP
                catalog = web_catalog()
                watch, answers = regional_report(history or root / 'knowledge/local', origin, scope)
                snapshot['scopes'][source]['watch'] = watch
                from free_rank import summary as rank_summary
                from rank_drops import summary as rank_drops
                from rank_review import findings
                report = rank_summary(history or root / 'knowledge/local')
                snapshot['scopes'][source]['organic_check'] = {**report, 'reviews': findings(report)}
                try:
                    snapshot['scopes'][source]['organic_check']['drops'] = rank_drops(report)
                except (ValueError, KeyError, TypeError, AttributeError) as error:
                    # 順位の変化を読めなくても、ほかの集計の同期は続ける。
                    print(f'順位の変化は未確認です（{type(error).__name__}）', flush=True)
                # 非公開画面で比較する統計の確定版。集計時の外部アクセスを増やさない。
                area = json.loads(Path(__file__).with_name('hyogo-market-2024.json').read_text(encoding='utf-8'))
                examples = (history or root / 'knowledge/local') / 'regional-sales/hyogo-samples.json'
                if examples.is_file():
                    area['examples'] = json.loads(examples.read_text(encoding='utf-8'))
                snapshot['scopes'][source]['hyogo'] = area
                snapshot['regional_ai'] = {**answers, 'archive_end': SCREEN_SEARCH_STOP.date().isoformat()}
                if auto := citation_summary(history or root / 'knowledge/local', answers['prompts']):
                    snapshot['regional_ai']['auto'] = auto
                observed = {term for rows in scope['current'].values() for term in rows}
                destinations = {}
                for row in catalog.values():
                    if row['検索語'] in observed:
                        destinations.setdefault(row['検索語'], set()).add(row['照合先'])
                snapshot['scopes'][source]['targets'] = {term: sorted(paths) for term, paths in destinations.items()}
            for collection_key in ('collection', 'previous_collection'):
                if collection_key in scope:
                    snapshot['scopes'][source][collection_key] = {key: scope[collection_key][key] for key in ('empty_days', 'destination_api_days', 'excluded_days') if key in scope[collection_key]}
            if scope.get('comparison_start'):
                snapshot['scopes'][source]['comparison_start'] = scope['comparison_start']
            if source == 'ga4':
                if 'GA4' in configured and scope.get('excluded_reference'):
                    reference = scope['excluded_reference']
                    snapshot['scopes'][source]['excluded_reference'] = {
                        key: deepcopy(reference[key]) for key in ('start', 'end', 'days', 'click_destination_days',
                            'click_destinations', 'contact_guide_clicks', 'form_referral_days', 'form_clicks')}
                for period in ('current', 'previous'):
                    metrics = snapshot['scopes'][source][period]
                    if 'GA4' not in configured:
                        metrics['destination_status'] = 'not_configured'
                        metrics['click_destinations'] = None
                    else:
                        metrics.setdefault('destination_status', 'unregistered_or_unavailable')
                        metrics.setdefault('click_destinations', None)
                        metrics.setdefault('click_destination_days', 0)
        snapshot['traffic'] = analysis.get('traffic', [])
        if insights['origin'] != origin:
            raise ValueError('対象ドメイン不一致')
        # 日次推移と施策・記録の要約だけを送る。第三者AIの回答本文や一次情報の本文は含めない。
        snapshot['trend'] = insights['trend']
        snapshot['insights'] = {key: insights[key] for key in INSIGHT_KEYS if key in insights}
        if isinstance(insights.get('page_changes'), dict):
            from page_comparisons import summary
            snapshot['insights']['page_changes'] = summary(insights['page_changes'])
        if isinstance(insights.get('search_memory'), dict):
            snapshot['insights']['search_memory'] = search_summary(insights['search_memory'])
        # D1には非公開SQLiteの匿名集計・期間分析・監視状態を履歴として同期する。
        # KVは画面の最新スナップショットを提供する。
        if config.get('history_database_id'):
            from d1_history_sync import sync_history
            from review_events import record_events
            try:
                snapshot['insights']['recommendations'] = record_events(
                    root / 'knowledge/local', insights, now.date().isoformat()
                )
            except (OSError, ValueError, KeyError, TypeError, AttributeError, sqlite3.Error):
                snapshot['review_state'] = 'unavailable'
                print('確認待ちの新規保存に失敗しました。既存の集計同期を継続します。', flush=True)
            sync_history(root / 'knowledge/local', account, config['history_database_id'], token, urlopen)
            if isinstance(snapshot['insights'].get('history', {}).get('database'), dict):
                snapshot['insights']['history'] = {**snapshot['insights']['history'], 'database': {**snapshot['insights']['history']['database'], 'd1_status': '同期済み'}}
        body = json.dumps(snapshot, ensure_ascii=False, allow_nan=False).encode('utf-8')
        if len(body) > 5_000_000:
            raise ValueError('管理画面用の集計が大きすぎます')
        endpoint = f'https://api.cloudflare.com/client/v4/accounts/{account}/storage/kv/namespaces/{namespace}/values/latest'
        request = Request(endpoint, data=body, method='PUT', headers={
            'Authorization': 'Bearer ' + token, 'Content-Type': 'application/octet-stream',
        })
        with urlopen(request, timeout=20) as result:
            if not json.load(result).get('success'):
                raise ValueError('同期に失敗')
    except (OSError, URLError, ValueError, KeyError, TypeError, AttributeError, sqlite3.Error):
        print('管理者画面への集計同期に失敗しました。既存の集計記録を保持します。', flush=True)
        return False
    print('管理者画面への集計を同期しました。', flush=True)
    return True
