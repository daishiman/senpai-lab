from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import site_consistency as consistency

ORIGIN = 'https://senpai-lab.com'
ROUTES = ['/', '/faq/']


class SiteConsistencyTests(TestCase):
    def reader(self, url):
        if url.endswith('/sitemap.xml'):
            sitemap = '<urlset>' + ''.join(f'<url><loc>{ORIGIN}{path}</loc></url>' for path in ROUTES) + '</urlset>'
            return sitemap.encode(), 'application/xml', []
        return '<title>公開タイトル</title><meta name="description" content="説明"><main><p>公開<span>済み</span>の<span>本文</span>を確認します。</p></main>'.encode(), 'text/html', []

    def test_public_corpus_and_coverage(self):
        with patch.object(consistency, 'required_routes', return_value=set(ROUTES)):
            pages = consistency.capture(ORIGIN, self.reader)
            self.assertEqual(list(pages), ROUTES)
            self.assertIn('公開済みの本文を確認します。', pages['/']['text'])
            self.assertEqual(pages['/']['title'], ['公開タイトル'])
        schema = consistency.review_schema({'properties': {}, 'required': []}, pages)
        self.assertEqual(set(schema['properties']['site_consistency']['required']), set(ROUTES))
        review = {'site_consistency': {path: {'status': 'PASS', 'evidence': '事業の条件を照合', 'quote': '公開済みの本文を確認します。'} for path in ROUTES}}
        self.assertTrue(consistency.passed(review, pages))
        self.assertFalse(consistency.passed(review, {}))
        self.assertFalse(consistency.passed({}, pages))
        for invalid in (None, {'status': 'FAIL', 'evidence': '矛盾', 'quote': '公開済みの本文を確認します。'}, {'status': '未確認', 'evidence': '取得失敗', 'quote': '公開済みの本文を確認します。'},
                        {'status': 'PASS', 'evidence': '', 'quote': '公開済みの本文を確認します。'}, {'status': 'PASS', 'evidence': None, 'quote': '公開済みの本文を確認します。'}, {'status': 'PASS', 'evidence': '確認', 'quote': '存在しない文章を引用します。'},
                        {'status': 'PASS'}, {'status': 'PASS', 'evidence': '根拠', 'extra': 1}):
            review['site_consistency']['/faq/'] = invalid
            self.assertFalse(consistency.passed(review, pages))
        del review['site_consistency']['/faq/']
        self.assertFalse(consistency.passed(review, pages))

    def test_missing_invalid_and_changed_pages_stop(self):
        with patch.object(consistency, 'required_routes', return_value={'/missing/'}):
            with self.assertRaises(ValueError):
                consistency.capture(ORIGIN, self.reader)
        with patch.object(consistency, 'required_routes', return_value=set(ROUTES)):
            with self.assertRaises(ValueError):
                consistency.capture(ORIGIN, lambda url: (b'bad', 'text/plain', []))
            for invalid in ((b'bad', 'text/plain', []), (b'<title>title</title>', 'text/html', [])):
                with self.assertRaises(ValueError):
                    consistency.capture(ORIGIN, lambda url: self.reader(url) if url.endswith('.xml') else invalid)
        with patch.object(consistency, 'capture', return_value={'/': 'updated'}):
            consistency.require_unchanged(ORIGIN, {'/': 'updated'})
            with self.assertRaises(ValueError):
                consistency.require_unchanged(ORIGIN, {'/': 'before'})

    def test_technical_build_keeps_all_public_words_and_titles(self):
        with TemporaryDirectory() as tmp, patch.object(consistency, 'required_routes', return_value=set(ROUTES)):
            base, head = Path(tmp) / 'base', Path(tmp) / 'head'
            for dist in (base, head):
                dist.mkdir()
                (dist / 'sitemap.xml').write_bytes(self.reader(ORIGIN + '/sitemap.xml')[0])
                for path in ROUTES:
                    target = dist / path.lstrip('/') / 'index.html'
                    target.parent.mkdir(exist_ok=True)
                    target.write_bytes(self.reader(ORIGIN + path)[0])
            self.assertEqual(consistency.compare_technical_builds(base, head, ORIGIN), 2)
            target = head / 'faq/index.html'
            original = target.read_text()
            target.write_text(original.replace('<main>', '<main class="improved">'))
            self.assertEqual(consistency.compare_technical_builds(base, head, ORIGIN), 2)
            for text in (original.replace('公開タイトル', '違うタイトル'), original.replace('本文', '新規内容'),
                         original.replace('content="説明"', 'content="新規説明"')):
                target.write_text(text)
                with self.assertRaises(ValueError):
                    consistency.compare_technical_builds(base, head, ORIGIN)
            (head / 'sitemap.xml').write_text(f'<urlset><url><loc>{ORIGIN}/</loc></url></urlset>')
            with self.assertRaises(ValueError):
                consistency.compare_technical_builds(base, head, ORIGIN)
