"""既存の確定日次集計に、Search Consoleの追加の検索種別・観点を収録する。"""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
import re
from urllib.error import HTTPError
from urllib.parse import quote

ROW_LIMIT = 25000
# Google公式で対応する組み合わせ。生成AI面では検索語・平均掲載順位を収集しない。
REPORTS = (
    ('web', 'overall', ('page', 'query')),
    ('web', 'overall', ('country', 'device')),
    ('web', 'overall', ('searchAppearance',)),
    ('web', 'overall', ('brandedClassification',)),
    ('web', 'generativeAi', ('page', 'country', 'device')),
    ('webMultimodal', 'overall', ('page',)),
    ('webMultimodal', 'generativeAi', ('page',)),
    ('image', 'overall', ('page',)),
    ('video', 'overall', ('page',)),
    ('news', 'overall', ('page',)),
    ('googleNews', 'overall', ('page',)),
    ('discover', 'overall', ('page',)),
    ('discover', 'generativeAi', ('page',)),
)
PLATFORMS = {'youtube', 'x', 'instagram', 'tiktok'}
WEBSITE_REPORTS = (('web', 'overall', ('country', 'device', 'query')),)


def properties(web_property, platform_properties):
    if not isinstance(platform_properties, dict):
        raise ValueError('SNS計測のプロパティを辞書で指定してください。')
    result = {'website': web_property}
    for platform, property_id in platform_properties.items():
        if platform not in PLATFORMS or not isinstance(property_id, str) or not property_id.startswith('sc-creator-profile:'):
            raise ValueError('SNS計測はSearch Consoleで確認済みのプラットフォームプロパティを指定してください。')
        result[platform] = property_id
    if len(set(result.values())) != len(result):
        raise ValueError('検索計測のプロパティが重複しています。')
    return result


def collect_extended(fetch, web_property, origin, day, platform_properties):
    targets = properties(web_property, platform_properties)

    def collect(item):
        name, property_id, (search_type, scope, dimensions) = item
        endpoint = 'https://www.googleapis.com/webmasters/v3/sites/' + quote(property_id, safe='') + '/searchAnalytics/query'
        payload = {
            'startDate': day, 'endDate': day, 'type': search_type, 'scope': scope,
            'dataState': 'final', 'dimensions': list(dimensions), 'rowLimit': ROW_LIMIT,
        }
        if name == 'website':
            payload['dimensionFilterGroups'] = [{'filters': [{
                'dimension': 'page', 'operator': 'includingRegex', 'expression': '^' + re.escape(origin) + '/',
            }]}]
        record = {'property': name, 'searchType': search_type, 'scope': scope, 'dimensions': list(dimensions)}
        try:
            response = fetch(endpoint, payload)
            rows = []
            for row in response.get('rows', []):
                keys = row['keys']
                if len(keys) != len(dimensions):
                    raise ValueError('検索レポートのキー数が一致しません。')
                entry = {'keys': keys, 'impressions': row['impressions'], 'clicks': row['clicks']}
                for metric in ('ctr', 'position'):
                    if metric in row and (metric != 'position' or (scope == 'overall' and search_type not in ('discover', 'googleNews'))):
                        entry[metric] = row[metric]
                rows.append(entry)
            return {**record, 'status': 'ok' if rows else 'no_rows', 'limited': len(rows) >= ROW_LIMIT, 'rows': rows}
        except HTTPError as error:
            return {**record, 'status': 'unavailable', 'detail': f'HTTP {error.code}'}
        except (OSError, HTTPException, ValueError, TypeError, KeyError, AttributeError):
            return {**record, 'status': 'unavailable', 'detail': '取得または応答確認に失敗'}

    jobs = [(name, property_id, spec) for name, property_id in targets.items()
            for spec in REPORTS + (WEBSITE_REPORTS if name == 'website' else ())]
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(collect, jobs))


def render_extended(records, safe_cell):
    lines = ['', '## 追加の検索・生成AI・SNS計測', '',
             '各行は独立の集計です。生成AI面は平均掲載順位と検索語を取得できません。取得行なしは表示ゼロと区別します。', '',
             '| 対象 | 種別 | 範囲 | 内訳 | 取得状態 | 行数 |', '|---|---|---|---|---|---:|']
    for record in records:
        status = {'ok': '取得済み', 'no_rows': '取得行なし', 'unavailable': '未確認'}.get(record['status'], '未確認')
        if record.get('limited'):
            status += '・取得上限'
        if record.get('detail'):
            status += '・' + record['detail']
        lines.append('| ' + ' | '.join(map(str, (record['property'], record['searchType'], record['scope'],
                     '・'.join(record['dimensions']), status, len(record['rows']) if 'rows' in record else '—'))) + ' |')
    for record in records:
        if record['dimensions'] != ['page', 'query'] or not record.get('rows'):
            continue
        lines.extend(['', f"### {record['property']} の検索語・掲載ページ（クリック順の先頭30件）", '',
                      '| ページ | 検索語 | 表示 | クリック | CTR | 平均掲載順位 |', '|---|---|---:|---:|---:|---:|'])
        for row in record['rows'][:30]:
            ctr = f"{row['ctr']:.1%}" if 'ctr' in row else '—'
            position = f"{row['position']:.1f}" if 'position' in row else '—'
            lines.append(f"| {safe_cell(row['keys'][0])} | {safe_cell(row['keys'][1])} | {row['impressions']} | {row['clicks']} | {ctr} | {position} |")
    return '\n'.join(lines)
