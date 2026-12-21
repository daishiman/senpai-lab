"""毎日の公式検索資料の取得時刻・原文差分を非公開で保存するための観測。"""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'monitoring'))
from public_checks import fetch, Page

DAILY = (
    'https://developers.google.com/search/updates',
    'https://developers.google.com/search/docs/fundamentals/ai-optimization-guide',
    'https://blogs.bing.com/webmaster/',
    'https://developers.openai.com/api/docs/bots',
)
EXCERPT_LIMIT = 5000


def capture(url, now, reader=fetch):
    result = {'url': url, 'checked_at': now.isoformat(), 'status': 'unavailable'}
    try:
        body, mime, _ = reader(url)
        if mime != 'text/html':
            raise ValueError('公式HTMLを取得できない')
        page = Page(body.decode('utf-8'))
        content = ' '.join(' '.join(page.main_text or page.public_text).split())
        if not content:
            raise ValueError('公式資料の本文が空')
        result.update(status='retrieved', digest=sha256(content.encode()).hexdigest(),
                      excerpt=content[:EXCERPT_LIMIT], truncated=len(content) > EXCERPT_LIMIT)
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return result


def snapshot(now, reader=fetch, previous=()):
    earlier = {item['url']: item.get('digest') for item in previous if item.get('digest')}
    with ThreadPoolExecutor(max_workers=len(DAILY)) as pool:
        rows = list(pool.map(lambda url: capture(url, now, reader), DAILY))
    for row in rows:
        baseline = earlier.get(row['url'])
        row['changed'] = row['digest'] != baseline if baseline and row['status'] == 'retrieved' else None
    return rows
