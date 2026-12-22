"""確認を必要とする観測を、既存の非公開履歴へ重複なく保存する。"""
from hashlib import sha256
import json

from analytics_history import upsert_review_events
from math import isfinite

KIND = 'admin_review_event'


def candidates(insights, day):
    trend = insights.get('trend', {})
    # 取得欠損・自分の検証を除外した比較開始日前・訪問ゼロは通知しない。
    for label, sessions in zip(trend.get('days', [])[-28:], trend.get('sessions', [])[-28:]):
        if isinstance(sessions, (int, float)) and not isinstance(sessions, bool) and isfinite(sessions) and sessions > 0:
            yield {'kind': 'audience', 'key': label, 'revision': '1', 'title': f'{label}の訪問者データ',
                   'description': '訪問者の端末・地域・流入元や閲覧傾向を確認できます。', 'observed_on': label}

    for row in insights.get('recommendations', []):
        if row.get('automation') not in ('manual', 'semi'):
            continue
        key = row['id']
        kind = 'system' if key == 'monitor-failure' else 'audience' if key.startswith('audience-') else 'actions'
        # 監視時刻だけが変わった場合は再通知しない。失敗内容が変われば確認が必要。
        if kind == 'system':
            basis = [value for value in row.get('evidence', []) if not value.startswith('ローカル監視記録 ')]
        else:
            basis = [row['title'], row['why']]
        revision = sha256(json.dumps(basis, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        yield {'kind': kind, 'key': key, 'revision': revision, 'title': row['title'],
               'description': row['why'], 'observed_on': day}

    for row in insights.get('owner_interviews', []):
        if row.get('status') == 'pending' and row.get('id'):
            yield {'kind': 'actions', 'key': f"interview-{row['id']}", 'revision': '1',
                   'title': '本人への確認が必要です。', 'description': row.get('purpose', ''), 'observed_on': day}

    for row in insights.get('improvements', [])[:28]:
        status = row.get('status')
        if status not in ('updated', 'failed', 'rejected') or not row.get('period_end'):
            continue
        label = {'updated': '反映した改善', 'failed': '改善の実行失敗', 'rejected': '改善案の差し戻し'}[status]
        basis = [status, row.get('after'), row.get('effect'), row.get('detail')]
        revision = sha256(json.dumps(basis, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        yield {'kind': 'improvements', 'key': row['period_end'], 'revision': revision,
               'title': f"{label}（{row.get('path') or '対象ページ未選定'}）",
               'description': '改善の記録で反映内容・判断理由・効果測定を確認してください。', 'observed_on': row['period_end']}


def record_events(history, insights, day):
    upsert_review_events(history, candidates(insights, day))
