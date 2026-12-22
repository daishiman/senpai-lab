"""確定したGA4計測条件の切替日を、管理画面と改善判断で共通に使う。"""

from datetime import date
import json


def ga4_comparison_start(history, origin):
    path = history.parent / 'monitoring/catalog.json'
    if not path.is_file():
        return None
    policy = json.loads(path.read_text(encoding='utf-8')).get('ga4_comparison_policy', {})
    if policy.get('origin') != origin:
        return None
    return date.fromisoformat(policy['from'])
