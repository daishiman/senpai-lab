"""確定した計測条件の切替日を、管理画面と改善判断で共通に使う。"""

from datetime import date, timedelta
import json

SETTLING_DAYS = 3


def unsettled(day, end, reports):
    """ほかの集計に実績があれば、直近の3日を過ぎても検索全体の空を0件としない。"""
    if reports and reports['overall']['rows']:
        return False
    return day > end - timedelta(days=SETTLING_DAYS) or any(report['rows'] for report in reports.values())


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
