"""公開サイトの集計・改善履歴をリポジトリ内の非公開領域に蓄積する。"""

from datetime import date, timedelta
from functools import lru_cache
import json
import math
from pathlib import Path
import re
import sys
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
HISTORY = ROOT / 'knowledge/local'
sys.path.insert(0, str(ROOT / 'tools/monitoring'))
from monitor_common import atomic_write, moment, store_json
from analytics_history import record_file, upsert_analysis, upsert_daily
from visitor_profile import GA_REPORTS, retain_measurement, profile_record, valid_ga_row
from measurement_policy import ga4_comparison_start, search_comparison_start, unsettled


def save(path, value):
    if path.resolve().is_relative_to(HISTORY.resolve()):
        HISTORY.mkdir(parents=True, exist_ok=True, mode=0o700)
        HISTORY.chmod(0o700)
    store_json(path, value)
    record_file(HISTORY, path, value)


def safe_path(value):
    """URLからquery/fragmentを落として、GA4ページパスだけを残す。"""
    return str(value).split('?', 1)[0].split('#', 1)[0]


def _public_segment(value):
    return (isinstance(value, str) and re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', value)
            and value not in {'admin', 'api', 'private', 'secret', 'internal', 'draft', 'preview', 'user', 'users'})


def _public_slugs(items):
    if not isinstance(items, list):
        return
    for item in items:
        # target 付きの週次原稿は既存記事への追記で、独立したページを生成しない。
        if (isinstance(item, dict) and _public_segment(item.get('slug'))
                and not item.get('target') and not item.get('draft') and item.get('published', True) is True
                and item.get('status', 'published') == 'published' and not item.get('private')):
            yield item['slug']


def _article_slugs(articles):
    # baseArticles の各記事直下だけを対象にし、別の配列や本文中のリンクを拾わない。
    base = re.search(r'^const baseArticles\b[^=]*=\s*\[(.*?)^\]', articles, re.M | re.S)
    if not base:
        return
    for entry in re.findall(r'^  \{\n(.*?)^  \},?', base[1], re.M | re.S):
        if re.search(r"^    (?:draft: true|private: true|published: false|status: '(?!published'))", entry, re.M):
            continue
        slug = re.search(r"""^    slug:\s*['"]([a-z0-9-]+)['"],""", entry, re.M)
        if slug and _public_segment(slug[1]):
            yield slug[1]


@lru_cache(maxsize=1)
def public_paths():
    """Analytics.astro と同じ末尾スラッシュ付きの公開パスだけを伏せ字の例外にする。"""
    source = ROOT / 'site/src'
    pages = source / 'pages'
    data = source / 'data'
    paths = set()
    try:
        for page in pages.rglob('*.astro'):
            parts = page.relative_to(pages).with_suffix('').parts
            if parts[-1] == 'index':
                parts = parts[:-1]
            if all(map(_public_segment, parts)) and page.is_file() and not page.is_symlink():
                paths.add('/' + ''.join(part + '/' for part in parts))

        site = json.loads((data / 'site.json').read_text())
        if isinstance(site, dict):
            paths.update(f'/services/{slug}/' for slug in _public_slugs(site.get('services')))

        articles = (data / 'articles.ts').read_text()
        paths.update(f'/articles/{slug}/' for slug in _article_slugs(articles))
        readings = json.loads((data / 'weekly-readings.json').read_text())
        paths.update(f'/articles/{slug}/' for slug in _public_slugs(readings))
    except (OSError, ValueError):
        return frozenset()  # 一覧を読めない場合は、伏せる側に倒す。
    return frozenset(paths)


@lru_cache(maxsize=1)
def referral_rules():
    catalog = json.loads((ROOT / 'site/src/data/interest.json').read_text(encoding='utf-8'))
    return catalog['referrerPaths']


def referral_source(value, hostname):
    """参照元のガード。旧データの自社ドメインだけの値をトップページ扱いしない。"""
    unknown = '(不明)'
    if not value or re.search(r'[\s\\]', value):
        return unknown
    try:
        ref = urlsplit(value)
        host = ref.hostname or ''
        if ref.scheme not in ('http', 'https') or ref.username is not None or ref.password is not None:
            return unknown
        if not re.fullmatch(r'(?:[a-z0-9-]{1,63}\.)+[a-z]{2,63}', host) or len(host) > 253:
            return unknown
        if host == hostname.lower():
            return ref.path if ref.path in public_paths() else '(自社・ページ不明)'
        rules = referral_rules()
        article = re.fullmatch(rules['article'], ref.path) and not re.search(rules['exclude'], ref.path)
        note = host == 'note.com' and re.fullmatch(rules['note'], ref.path)
        return host + ref.path if article or note else host
    except ValueError:
        return unknown


def page_routes(rows, hostname):
    # URLの条件違いを除いてから集計。個別のURLは日報・履歴に渡さない。
    totals = {}
    for row in rows:
        # 合算後に不正な値が相殺される前に、各行を検証する。
        if not valid_ga_row(row, GA_REPORTS['referrals'], 1):
            raise ValueError('参照元の集計形式が不正です')
        (referrer, path), (views,) = row
        path = safe_path(path)
        if path not in public_paths():
            continue
        pair = (referral_source(referrer, hostname), path)
        totals[pair] = totals.get(pair, 0) + views
    return [(pair, (views,)) for pair, views in sorted(totals.items(), key=lambda row: -row[1])]


def safe_destination(value, origin=None):
    """実測リンク先をURL識別に必要な部分だけにし、個人識別になりやすい値を伏せる。"""
    if not isinstance(value, str) or not value:
        return None
    lowered = value.lower()
    if lowered.startswith('mailto:'):
        return 'mailto:'
    if lowered.startswith('tel:'):
        return 'tel:'
    try:
        parsed = urlsplit(value)
        path = parsed.path or ('/' if parsed.netloc else '')
        if value.startswith('/') and not value.startswith('//'):
            destination = path
        elif parsed.scheme in ('http', 'https') and parsed.hostname:
            origin_parts = urlsplit(origin) if origin else None
            target_port = parsed.port if parsed.port != (443 if parsed.scheme == 'https' else 80) else None
            origin_port = (origin_parts.port if origin_parts and origin_parts.port !=
                           (443 if origin_parts.scheme == 'https' else 80) else None) if origin_parts else None
            same_origin = (origin_parts and parsed.scheme == origin_parts.scheme
                           and parsed.hostname.lower() == (origin_parts.hostname or '').lower()
                           and target_port == origin_port)
            if same_origin:
                destination = path
            else:
                destination = parsed.scheme + '://' + parsed.hostname.lower() + path
        else:
            return None
    except ValueError:
        return None
    # 自サイトの公開ページと完全に一致するパスは、個人情報ではない。
    if destination in public_paths() or (not destination.endswith('/') and destination + '/' in public_paths()):
        return destination
    segments = []
    for segment in destination.split('/'):
        try:
            decoded = unquote(segment)
        except ValueError:
            decoded = segment
        sensitive = (
            re.search(r'(?i)[\w.+-]+@[\w.-]+\.[a-z]{2,}', decoded)
            or re.search(r'(?<!\w)\+?\d[\d ()-]{7,}\d(?!\w)', decoded)
            or re.fullmatch(r'(?i)[0-9a-f]{8}-[0-9a-f-]{27,}', decoded)
            or re.fullmatch(r'[A-Za-z0-9_-]{24,}', decoded)
        )
        segments.append(':redacted' if sensitive else segment[:100])
    return '/'.join(segments)[:240]


def form_referral_path(page, referrer, origin):
    # フォームを直接案内するページが増えても、相談ページを経由する場合の直前ページと区別する。
    path = safe_destination(page, origin)
    if path == '/contact/':
        path = safe_destination(referrer, origin)
        if path == '/contact/':
            return '(不明)'
    if path and re.fullmatch(r'/(?:[a-z0-9-]+/)*', path) and not re.match(r'/(?:admin|api)/', path):
        return path
    return '(不明)'


def archive_ga(day, origin, data):
    # 同意済みの集計指標。個別ユーザーや閲覧URLのクエリは保存しない。
    content = {key: data[key] for key in ('totals', 'sources', 'entry', 'pages', 'events', 'limited')}
    for key in ('entry', 'pages', 'events', 'landing_sources', 'page_sources'):
        if key in data:
            content[key] = [((safe_path(dims[0]), *dims[1:]), metrics) for dims, metrics in data[key]]
    if 'attribution_limited' in data:
        content['attribution_limited'] = data['attribution_limited']
    for key in ('devices', 'new_returning'):
        if key in data:
            content[key] = data[key]
    previous_report = profile_record(HISTORY, day, origin, 'ga4')
    previous = previous_report.get('visitor_profile')
    previous = previous if isinstance(previous, dict) else {}
    if previous or 'visitor_profile' in data:
        content['visitor_profile'] = {**previous, **{
            key: retain_measurement(previous.get(key), record) for key, record in data.get('visitor_profile', {}).items()
        }}
    content['audience_status'] = data.get('audience_status', 'unavailable')
    content['campaign_status'] = data.get('campaign_status', 'unavailable')
    # 本人が発信リンクに付与する公開用のキャンペーン名だけを保持する。
    content['campaigns'] = [(dimensions, metrics) for dimensions, metrics in data.get('campaigns', [])
                            if len(dimensions) == 3 and all(re.fullmatch(r'[a-z][a-z0-9_-]{0,63}', value) for value in dimensions)]
    destinations = []
    for dimensions, metrics in data.get('click_destinations', []):
        if len(dimensions) != 3:
            continue
        destination = safe_destination(dimensions[2], origin)
        if destination:
            destinations.append(((safe_path(dimensions[0]), dimensions[1], destination), metrics))
    content['click_destinations'] = destinations
    content['destination_status'] = data.get('destination_status', 'unregistered_or_unavailable')
    content['destination_limited'] = bool(data.get('destination_limited', False))
    content['form_referrals_status'] = data.get('form_referrals_status', 'unavailable')
    if content['form_referrals_status'] == 'available':
        content['form_referrals'] = [((form_referral_path(page, referrer, origin), 'via_contact' if safe_destination(page, origin) == '/contact/' else 'direct'), counts)
                                     for (page, referrer), counts in data.get('form_referrals', [])]
    elif previous_report.get('form_referrals_status') == 'available':
        content['form_referrals_status'] = 'available'
        content['form_referrals'] = previous_report.get('form_referrals', [])
    else:
        content['form_referrals'] = []
    content['timezones'] = sorted(data['timezones'])
    report = {'date': day.isoformat(), 'origin': origin, **content}
    path = HISTORY / 'daily' / day.isoformat() / 'ga4.json'
    save(path, report)
    upsert_daily(HISTORY, day.isoformat(), origin, 'ga4', report)


def archive_search(day, origin, scope, data):
    report = {
        'date': day.isoformat(), 'origin': origin, 'limited': data.limited, 'rows': data.rows,
    }
    previous = profile_record(HISTORY, day, origin, scope).get('extended')
    previous = previous if isinstance(previous, list) else []
    extended = getattr(data, 'extended', None)
    if previous or extended is not None:
        def identity(record):
            return (record.get('property'), record.get('searchType'), record.get('scope'), tuple(record.get('dimensions', [])))
        by_key = {identity(record): record for record in previous if isinstance(record, dict) and isinstance(record.get('dimensions'), list)}
        for record in extended or []:
            key = identity(record)
            by_key[key] = retain_measurement(by_key.get(key), record)
        report['extended'] = list(by_key.values())
    save(HISTORY / 'daily' / day.isoformat() / f'{scope}.json', report)
    upsert_daily(HISTORY, day.isoformat(), origin, scope, report)


def numeric_values(values, minimum, *, exact=False):
    return (isinstance(values, list) and (len(values) == minimum if exact else len(values) >= minimum)
            and all(type(value) in (int, float) and math.isfinite(value) and value >= 0 for value in values))


def ga_rows(rows, dimensions, metrics):
    return isinstance(rows, list) and all(
        isinstance(row, list) and len(row) == 2 and isinstance(row[0], list) and len(row[0]) == dimensions
        and all(isinstance(value, str) for value in row[0]) and numeric_values(row[1], metrics)
        for row in rows)


def daily_report(history, day, origin, scope):
    """補完・期間比較で共通の、取得済み集計の判定。成功した空の応答も保持する。"""
    path = history / 'daily' / day.isoformat() / f'{scope}.json'
    report = json.loads(path.read_text())
    if (not isinstance(report, dict) or report.get('origin') != origin
            or report.get('date') != day.isoformat() or (report.get('limited') is not False and report.get('limited') != [])):
        raise ValueError('集計範囲不一致または取得制限')
    if scope == 'ga4':
        if not ga_rows(report.get('totals'), 1, 1):
            raise ValueError('GA4の集計形式不一致')
        if report['totals']:
            required = {'pages': (1, 2), 'sources': (2, 1), 'entry': (1, 1), 'events': (2, 1)}
            optional = {'devices': (1, 1), 'new_returning': (1, 1), 'campaigns': (3, 1),
                        'click_destinations': (3, 1), 'landing_sources': (3, 1), 'page_sources': (3, 1), 'form_referrals': (2, 1)}
            if not all(ga_rows(report.get(key), *shape) for key, shape in required.items()) or not all(
                    ga_rows(report[key], *shape) for key, shape in optional.items() if key in report):
                raise ValueError('GA4の集計行が不正です')
    else:
        rows = report.get('rows')
        if not isinstance(rows, dict):
            raise ValueError('検索の集計形式不一致')
        if scope == 'queries':
            valid = all(isinstance(queries, dict) and all(numeric_values(values, 2, exact=True) for values in queries.values()) for queries in rows.values())
        else:
            valid = all(numeric_values(values, 2, exact=True) for values in rows.values())
        if not valid:
            raise ValueError('検索の集計行が不正です')
    return report


def search_reports(history, day, origin):
    # 3集計がそろわない日は、確定した空の日と分けて先に補う。
    try:
        return {scope: daily_report(history, day, origin, scope) for scope in ('overall', 'generativeAi', 'queries')}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def settled_search(history, origin, end):
    # 同じ日を複数ページ・複数の期間で比べても、3集計を読み直さない。
    @lru_cache(maxsize=128)
    def read(day):
        found = search_reports(history, day, origin)
        return {} if unsettled(day, end, found) else found

    return read


def ga_total(report, label):
    day_key = label.replace('-', '')
    return next((metrics for key, metrics in report.get('totals', []) if key[0] == day_key), None)


def period(end, origin, scope, collection=None, search=None):
    """終了日を含む７日分。行制限・未取得の日を数値のゼロに変換しない。"""
    rows = []
    missing = []
    comparison_start = (ga4_comparison_start if scope == 'ga4' else search_comparison_start)(HISTORY, origin)
    for offset in range(6, -1, -1):
        day = end - timedelta(days=offset)
        if comparison_start and day < comparison_start:
            missing.append(day.isoformat())
            if collection is not None:
                collection.setdefault('excluded_days', []).append(day.isoformat())
            continue
        try:
            if scope == 'ga4':
                report = daily_report(HISTORY, day, origin, scope)
                if collection is not None and report.get('destination_status') == 'available' and not report.get('destination_limited'):
                    collection['destination_api_days'] += 1
                if not ga_total(report, day.isoformat()):
                    if collection is not None:
                        collection['empty_days'].append(day.isoformat())
                    raise ValueError('GA4の日別集計行がありません')
            else:
                search = search or settled_search(HISTORY, origin, end)
                report = search(day)[scope]
            rows.append(report)
        except (OSError, ValueError, KeyError, TypeError):
            missing.append(day.isoformat())
    return rows, missing


def sum_search(reports):
    totals = {}
    for report in reports:
        for path, (views, clicks) in report['rows'].items():
            total = totals.setdefault(path, [0, 0])
            total[0] += views
            total[1] += clicks
    return totals


def first_measured_destination_day(origin):
    days = []
    for path in (HISTORY / 'daily').glob('????-??-??/ga4.json'):
        try:
            report = json.loads(path.read_text(encoding='utf-8'))
            if (report.get('origin') == origin and report.get('destination_status') == 'available'
                    and not report.get('destination_limited') and report.get('click_destinations')):
                days.append(path.parent.name)
        except (OSError, ValueError, AttributeError):
            continue
    return min(days) if days else None


def sum_ga(reports, destination_since=None):
    pages, sources, events, entries = {}, {}, {}, {}
    attribution = {'landing_sources': {}, 'page_sources': {}}
    attribution_days = 0
    sessions = 0
    active_user_days = 0
    active_users_days = 0
    new_users = 0
    new_users_days = 0
    devices, new_returning = {}, {}
    device_active_user_days, new_returning_active_user_days = {}, {}
    audience_days = 0
    campaigns, campaign_days = {}, 0
    destination_totals = {}
    destination_days = 0
    form_referrals, form_via_contact, form_referral_days, form_referral_full_days = {}, {}, 0, 0
    form_start = form_tracking_start().isoformat()
    for report in reports:
        day_key = report.get('date', '').replace('-', '')
        for key, metrics in report.get('totals', []):
            if key[0] != day_key:
                continue
            sessions += metrics[0]
            if len(metrics) > 1:
                active_user_days += metrics[1]
                active_users_days += 1
            if len(metrics) > 2:
                new_users += metrics[2]
                new_users_days += 1
        for key, metrics in report['pages']:
            views, seconds = pages.setdefault(key[0], [0, 0])
            pages[key[0]] = [views + metrics[0], seconds + metrics[1]]
        for key, metrics in report['sources']:
            name = ' / '.join(key)
            sources[name] = sources.get(name, 0) + metrics[0]
        if report.get('campaign_status') == 'available':
            campaign_days += 1
            for dimensions, metrics in report.get('campaigns', []):
                label = ' / '.join(dimensions)
                campaigns[label] = campaigns.get(label, 0) + metrics[0]
        for key, metrics in report['entry']:
            entries[key[0]] = entries.get(key[0], 0) + metrics[0]
        for key, metrics in report['events']:
            name = ' / '.join(key)
            events[name] = events.get(name, 0) + metrics[0]
        if report.get('audience_status') == 'available':
            audience_days += 1
            for (device,), metrics in report.get('devices', []):
                name = device if device in ('desktop', 'mobile', 'tablet') else 'other'
                devices[name] = devices.get(name, 0) + metrics[0]
                if len(metrics) > 1:
                    device_active_user_days[name] = device_active_user_days.get(name, 0) + metrics[1]
            for (segment,), metrics in report.get('new_returning', []):
                name = segment if segment in ('new', 'returning') else '(not set)'
                new_returning[name] = new_returning.get(name, 0) + metrics[0]
                if len(metrics) > 1:
                    new_returning_active_user_days[name] = new_returning_active_user_days.get(name, 0) + metrics[1]
        if (destination_since is not None and report.get('destination_status') == 'available'
                and not report.get('destination_limited') and report.get('date', '') >= destination_since):
            destination_days += 1
            for (path, event, destination), metrics in report.get('click_destinations', []):
                key = (path, event, destination)
                destination_totals[key] = destination_totals.get(key, 0) + metrics[0]
        if report.get('form_referrals_status') == 'available':
            form_referral_days += 1
            form_referral_full_days += int(report.get('date', '') > form_start)
            for (path, route), metrics in report.get('form_referrals', []):
                form_referrals[path] = form_referrals.get(path, 0) + metrics[0]
                if route == 'via_contact':
                    form_via_contact[path] = form_via_contact.get(path, 0) + metrics[0]
        if all(key in report for key in attribution) and not report.get('attribution_limited'):
            attribution_days += 1
            for key, grouped in attribution.items():
                for (path, source, medium), metrics in report[key]:
                    if path.startswith('/'):
                        values = grouped.setdefault(path, {})
                        name = ' / '.join((source, medium))
                        values[name] = values.get(name, 0) + metrics[0]
    link_rates, section_rates = {}, {}
    for key, displays in events.items():
        for prefix, action, target in (('interest_view_', 'interest_click_', link_rates),
                                       ('interest_section_view_', 'interest_20s_', section_rates)):
            if ' / ' + prefix in key and displays > 0:
                count = events.get(key.replace(' / ' + prefix, ' / ' + action), 0)
                if count <= displays:
                    target[key] = {'views': displays, 'actions': count, 'rate': count / displays}
    return {'pages': {path: {'views': values[0], 'engagement_seconds': values[1],
                             'seconds_per_view': values[1] / values[0] if values[0] else None}
                      for path, values in pages.items()}, 'sources': sources, 'events': events, 'entries': entries,
            'link_rates': link_rates, 'section_rates': section_rates, 'sessions': sessions,
            'active_user_days': active_user_days if active_users_days else None,
            'active_users_covered_days': active_users_days,
            'active_users_daily_average': active_user_days / active_users_days if active_users_days else None,
            'new_users': new_users if new_users_days else None, 'new_users_covered_days': new_users_days,
            'devices': devices if audience_days else {}, 'new_returning': new_returning if audience_days else {},
            'device_active_user_days': device_active_user_days if audience_days else {},
            'new_returning_active_user_days': new_returning_active_user_days if audience_days else {},
            'audience_days': audience_days,
            'campaigns': campaigns, 'campaign_days': campaign_days,
            'click_destinations': ([{'source': path, 'event': event, 'destination': destination, 'clicks': count}
                                    for (path, event, destination), count in sorted(destination_totals.items())]
                                   if destination_days else None),
            'click_destination_days': destination_days,
            'destination_status': 'available' if destination_days == len(reports) and reports else
                                  'partial' if destination_days else 'unregistered_or_unavailable',
            'form_referrals': form_referrals if form_referral_days else None,
            'form_via_contact': form_via_contact if form_referral_days else None,
            'form_via_contact_clicks': sum(form_via_contact.values()) if form_referral_days else None,
            'form_referral_days': form_referral_days,
            'form_referral_full_days': form_referral_full_days,
            'form_clicks': sum(form_referrals.values()) if form_referral_days else None,
            'attribution_days': attribution_days, **attribution}


def sum_queries(reports):
    totals = {}
    for report in reports:
        for path, queries in report['rows'].items():
            output = totals.setdefault(path, {})
            for query, (impressions, clicks) in queries.items():
                counts = output.setdefault(query, [0, 0])
                counts[0] += impressions
                counts[1] += clicks
    return totals


def content_changes(start, end):
    """既存の編集・検索改善の履歴から期間中のページ別更新を取得する。"""
    import open_items
    changes = {}
    weekly = json.loads((ROOT / 'site/src/data/weekly-readings.json').read_text())
    for record in weekly:
        day = record['draftedOn']
        if start <= day <= end:
            path = '/articles/' + (record.get('target') or record['slug']) + '/'
            changes.setdefault(path, []).append({'date': day, 'label': record['title'], 'kind': '読みもの原稿'})
    for record in open_items.improvement_records(HISTORY).values():
        at = moment(record.get('recorded_at'))
        day = at.date().isoformat() if at else ''
        if record.get('status') == 'updated' and record.get('path') and start <= day <= end:
            changes.setdefault(record['path'], []).append({'date': day, 'label': '検索表示・相談導線の改善', 'kind': '改善記録'})
    return changes


def traffic_insights(scopes):
    """ページ成長・流入元・検索意図・本文の反応を同じページで照合する。"""
    ga, queries = scopes['ga4'], scopes['queries']
    current, previous = ga['current'], ga['previous']
    complete = not (ga['missing'] or ga['previous_missing'])
    attribution_complete = current['attribution_days'] == previous['attribution_days'] == 7
    query_complete = not (queries['missing'] or queries['previous_missing'])
    catalog = json.loads((ROOT / 'site/src/data/interest.json').read_text())
    end = date.fromisoformat(ga['end'])
    changes = content_changes((end - timedelta(days=13)).isoformat(), ga['end'])
    result = []
    for path, metrics in current['pages'].items():
        old_views = previous['pages'].get(path, {}).get('views', 0)
        delta = metrics['views'] - old_views if complete else None
        sources = []
        for source, count in current['page_sources'].get(path, {}).items():
            old = previous['page_sources'].get(path, {}).get(source, 0)
            sources.append({'source': source, 'views': count, 'change': count - old if attribution_complete else None})
        terms = []
        old_terms = queries['previous'].get(path, {})
        for query, (impressions, clicks) in queries['current'].get(path, {}).items():
            old = old_terms.get(query)
            terms.append({'query': query, 'impressions': impressions, 'clicks': clicks,
                          'change': clicks - old[1] if query_complete and old else None})
        sections = []
        for key, value in current['section_rates'].items():
            prefix = path + ' / interest_section_view_'
            if key.startswith(prefix):
                code = key[len(prefix):]
                article_prefix = catalog['articleSectionPrefix']
                label = catalog['sections'].get(code, catalog['articleSectionLabel'].format(id=code[len(article_prefix):]) if code.startswith(article_prefix) else code)
                old = previous['section_rates'].get(key)
                sections.append({'label': label, **value, 'change': value['actions'] - old['actions'] if complete and old else None})
        result.append({'path': path, 'views': metrics['views'], 'previous_views': old_views if complete else None,
                       'change': delta, 'seconds_per_view': metrics['seconds_per_view'], 'changes': changes.get(path, []),
                       'sources': sorted(sources, key=lambda item: (-(item['change'] if item['change'] is not None else item['views']), -item['views'], item['source']))[:10],
                       'queries': sorted(terms, key=lambda item: (-(item['change'] if item['change'] is not None else item['clicks']), -item['clicks'], -item['impressions'], item['query']))[:10],
                       'sections': sorted(sections, key=lambda item: (-item['actions'], -item['views']))[:5]})
    return sorted(result, key=lambda item: (-(item['change'] if item['change'] is not None else item['views']), -item['views'], item['path']))


def form_tracking_start():
    catalog = json.loads((ROOT / 'site/src/data/interest.json').read_text(encoding='utf-8'))
    return date.fromisoformat(catalog['formTrackingFrom'])


def home_cta_key(end):
    return '/ / interest_view_home_form' if end >= form_tracking_start() else '/ / interest_view_home_contact'


def excluded_ga_reference(origin, comparison_start, measured_since):
    """比較開始日前の取得済みの日別実測を、成果集計と別に保持する。"""
    start = comparison_start - timedelta(days=14)
    reports = []
    for offset in range(14):
        day = start + timedelta(days=offset)
        try:
            report = daily_report(HISTORY, day, origin, 'ga4')
            if ga_total(report, day.isoformat()):
                reports.append(report)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    if not reports:
        return None
    totals = sum_ga(reports, measured_since)
    return {'start': start.isoformat(), 'end': (comparison_start - timedelta(days=1)).isoformat(),
            'days': [report['date'] for report in reports],
            'click_destination_days': totals['click_destination_days'],
            'click_destinations': totals['click_destinations'],
            'contact_guide_clicks': int(sum(count for name, count in totals['events'].items()
                                           if name.endswith(' / contact_guide_click'))),
            'form_referral_days': totals['form_referral_days'],
            'form_clicks': int(totals['form_clicks']) if totals['form_clicks'] is not None else None}


def analyze(origin, end, ga_end=None):
    search = settled_search(HISTORY, origin, end)
    result = {'origin': origin, 'end': end.isoformat(), 'scopes': {}, 'opportunities': []}
    for scope in ('overall', 'generativeAi', 'ga4', 'queries'):
        scope_end = (ga_end or end) if scope == 'ga4' else end
        collection = {'empty_days': [], 'destination_api_days': 0}
        previous_collection = {'empty_days': [], 'destination_api_days': 0}
        current, missing = period(scope_end, origin, scope, collection, search)
        previous, previous_missing = period(scope_end - timedelta(days=7), origin, scope, previous_collection, search)
        if scope == 'ga4':
            measured_since = first_measured_destination_day(origin)
            current_total = sum_ga(current, measured_since)
            previous_total = sum_ga(previous, measured_since)
        else:
            total = {'queries': sum_queries}.get(scope, sum_search)
            current_total, previous_total = total(current), total(previous)
        result['scopes'][scope] = {'end': scope_end.isoformat(), 'missing': missing, 'previous_missing': previous_missing,
                                   'current': current_total, 'previous': previous_total}
        if scope == 'ga4':
            result['scopes'][scope].update(collection=collection, previous_collection=previous_collection)
            if comparison_start := ga4_comparison_start(HISTORY, origin):
                result['scopes'][scope]['comparison_start'] = comparison_start.isoformat()
                if reference := excluded_ga_reference(origin, comparison_start, measured_since):
                    result['scopes'][scope]['excluded_reference'] = reference
        elif comparison_start := search_comparison_start(HISTORY, origin):
            # 自動検索の表示が混ざった日は、取得漏れではなく比較の対象外として区別する。
            result['scopes'][scope].update(comparison_start=comparison_start.isoformat(), collection={'excluded_days': collection.get('excluded_days', [])},
                                           previous_collection={'excluded_days': previous_collection.get('excluded_days', [])})
        if missing or previous_missing or scope == 'queries':
            continue
        if scope == 'ga4':
            key = home_cta_key(scope_end)
            if key.endswith('home_form') and scope_end < form_tracking_start() + timedelta(days=14):
                continue
            current_link = result['scopes'][scope]['current']['link_rates'].get(key)
            previous_link = result['scopes'][scope]['previous']['link_rates'].get(key)
            if current_link and previous_link and min(current_link['views'], previous_link['views']) >= 100 and previous_link['rate'] - current_link['rate'] >= 0.02:
                result['opportunities'].append({'scope': 'ga4', 'path': '/', 'link_key': key, 'views': current_link['views'], 'clicks': current_link['actions'],
                                                'previous_views': previous_link['views'], 'previous_clicks': previous_link['actions']})
            continue
        for path, (views, clicks) in current_total.items():
            old_views, old_clicks = previous_total.get(path, (0, 0))
            # ２期間に十分な表示があり、低下している候補だけを抽出する。
            if views >= 100 and old_views >= 100 and old_clicks / old_views - clicks / views >= 0.01:
                result['opportunities'].append({'scope': scope, 'path': path, 'views': views, 'clicks': clicks,
                                                'previous_views': old_views, 'previous_clicks': old_clicks})
    result['opportunities'].sort(key=lambda item: item['views'], reverse=True)
    result['traffic'] = traffic_insights(result['scopes'])
    save(HISTORY / 'analysis' / f'{end.isoformat()}.json', result)
    upsert_analysis(HISTORY, end.isoformat(), origin, 'period', result)
    summary = ['# サイト改善の観測記録', '', f'検索確定日 {end.isoformat()}　対象 {origin}', '', '## 集計状況', '']
    for key, label in (('ga4', 'GA4'), ('overall', '検索全体'), ('generativeAi', '生成AI面'), ('queries', '検索語とページ')):
        data = result['scopes'][key]
        summary.append(f'- {label}（終了日 {data["end"]}）　今回 {7-len(data["missing"])}/7日、前期 {7-len(data["previous_missing"])}/7日取得')
    ga = result['scopes']['ga4']['current']
    summary.extend(['', '## 閲覧と反応', ''])
    if ga['pages']:
        for path, metric in sorted(ga['pages'].items(), key=lambda row: row[1]['views'], reverse=True)[:5]:
            seconds = metric['seconds_per_view']
            summary.append(f'- {path}　閲覧 {metric["views"]:g}回、平均アクティブ時間 {seconds:.1f}秒' if seconds is not None else f'- {path}　閲覧 {metric["views"]:g}回')
        for label, metric in sorted(ga['link_rates'].items(), key=lambda row: row[1]['rate'], reverse=True)[:5]:
            summary.append(f'- {label}　クリック率 {metric["rate"]:.1%}（{metric["actions"]:g}/{metric["views"]:g}）')
    else:
        summary.append('取得済みの閲覧データがありません。')
    summary.extend(['', '## ページ別の流入・検索意図・閲覧の変化', '',
                    f'ページ別流入元は直近 {ga["attribution_days"]}/7日取得。検索語とGA4は集計対象日と計測条件が異なります。',
                    '検索語・流入元・本文の反応と閲覧増加の関連を比較します。因果関係は追加検証が必要です。', ''])
    for page in result['traffic'][:10]:
        delta = f'{page["change"]:+g}回' if page['change'] is not None else '比較待ち'
        summary.append(f'- {page["path"]}　閲覧 {page["views"]:g}回（前期比 {delta}）')
        for item in page['sources'][:3]:
            change = f'、前期比 {item["change"]:+g}回' if item['change'] is not None else ''
            summary.append(f'  - 流入元 {item["source"]}　閲覧 {item["views"]:g}回{change}')
        for item in page['queries'][:3]:
            # Markdownとして解釈されない形で検索語を記載する。
            term = item['query'].replace('\n', ' ').replace('\r', ' ').replace('`', '｀').replace('<', '＜').replace('>', '＞')
            change = f'、前期比 {item["change"]:+g}回' if item['change'] is not None else ''
            summary.append(f'  - 検索語 `{term}`　検索結果からのクリック {item["clicks"]:g}回{change}')
        for item in page['sections'][:3]:
            summary.append(f'  - {item["label"]}　20秒以上表示 {item["actions"]:g}回／表示 {item["views"]:g}回')
        for item in page['changes']:
            summary.append(f'  - {item["date"]} {item["kind"]}　{item["label"]}（編集記録。公開日は別途確認）')
    summary.extend(['', '## 改善候補', ''])
    for item in result['opportunities'][:5]:
        summary.append(f'- {item["scope"]} {item["path"]}　今回 {item["clicks"]/item["views"]:.1%}、前期 {item["previous_clicks"]/item["previous_views"]:.1%}')
    if not result['opportunities']:
        summary.append('比較できる十分なデータまたは改善根拠を待機しています。')
    atomic_write(HISTORY / 'analysis' / f'{end.isoformat()}.md', '\n'.join(summary) + '\n')
    return result
