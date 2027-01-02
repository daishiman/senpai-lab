"""確定した計測条件の切替日を、管理画面と改善判断で共通に使う。"""

from datetime import date, timedelta
import json

SETTLING_DAYS = 3


def unsettled(day, end, reports):
    """直近の空応答は、3集計がそろい実績を確認できるまで0件としない。"""
    return day > end - timedelta(days=SETTLING_DAYS) and not any(report['rows'] for report in reports.values())


def _comparison_start(history, origin, name):
    path = history.parent / 'monitoring/catalog.json'
    if not path.is_file():
        return None
    policy = json.loads(path.read_text(encoding='utf-8')).get(name, {})
    if policy.get('origin') != origin:
        return None
    return date.fromisoformat(policy['from'])


def ga4_comparison_start(history, origin):
    return _comparison_start(history, origin, 'ga4_comparison_policy')


def search_comparison_start(history, origin):
    """画面の自動検索による表示が混ざらない、Search Consoleの最初の完全日（米国太平洋時間）。"""
    return _comparison_start(history, origin, 'search_comparison_policy')
