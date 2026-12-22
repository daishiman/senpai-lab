"""毎日の公式検索資料の取得時刻・原文差分を非公開で保存するための観測。"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'monitoring'))
from public_checks import fetch, Page

DAILY = (
    'https://developers.google.com/search/updates',
    'https://developers.google.com/search/docs/fundamentals/ai-optimization-guide',
    'https://blogs.bing.com/webmaster/',
    'https://developers.openai.com/api/docs/bots',
)
EXPERTS = json.loads((Path(__file__).resolve().parents[2] /
                      "plugins/senpai-lab-growth/references/search-experts.json").read_text(encoding="utf-8"))["experts"]
WEEKLY = tuple(dict.fromkeys((
    'https://developers.google.com/search/blog',
    'https://status.search.google.com/',
    'https://developers.google.com/webmaster-tools/v1/searchanalytics/query',
    'https://web.dev/blog',
    'https://searchengineland.com/',
    'https://www.seroundtable.com/',
    'https://www.perplexity.ai/hub/blog',
    *(expert['source'] for expert in EXPERTS),
)))
EXCERPT_LIMIT = 5000


def capture(url, now, reader=fetch):
    result = {'url': url, 'checked_at': now.isoformat(), 'status': 'unavailable'}
    try:
        body, mime, _ = reader(url)
        if mime != 'text/html':
            raise ValueError('公式HTMLを取得できない')
        page = Page(body.decode('utf-8'))
        content = ' '.join(' '.join(page.main_text or page.public_text).split())
        title = ' '.join(page.titles).casefold()
        if any(term in title for term in ('just a moment', 'one moment', 'access denied', 'attention required')):
            raise ValueError('取得先のアクセス確認画面')
        if not content:
            raise ValueError('公式資料の本文が空')
        result.update(status='retrieved', digest=sha256(content.encode()).hexdigest(),
                      excerpt=content[:EXCERPT_LIMIT], truncated=len(content) > EXCERPT_LIMIT)
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return result


def snapshot(now, reader=fetch, previous=(), sources=DAILY):
    earlier = {item['url']: item.get('digest') for item in previous if item.get('digest')}
    with ThreadPoolExecutor(max_workers=min(6, len(sources))) as pool:
        rows = list(pool.map(lambda url: capture(url, now, reader), sources))
    for row in rows:
        baseline = earlier.get(row['url'])
        row['changed'] = row['digest'] != baseline if baseline and row['status'] == 'retrieved' else None
    return rows


def weekly_snapshot(now, reader=fetch, previous=None):
    """毎日の判断資料に直近の週次取得記録を引き継ぐ。途中の欠測も明示する。"""
    previous = previous or {}
    try:
        last = date.fromisoformat(previous['date'])
        if (timedelta(0) <= now.date() - last < timedelta(days=7)
                and {row['url'] for row in previous['sources']} == set(WEEKLY)):
            unavailable = tuple(row['url'] for row in previous['sources'] if row.get('status') != 'retrieved')
            if not unavailable:
                return previous
            refreshed = {row['url']: row for row in snapshot(now, reader, previous['sources'], unavailable)}
            return {**previous, 'sources': [refreshed.get(row['url'], row) for row in previous['sources']]}
    except (KeyError, ValueError, TypeError):
        pass
    return {'date': now.date().isoformat(), 'experts': EXPERTS,
            'sources': snapshot(now, reader, previous.get('sources', ()), WEEKLY)}
