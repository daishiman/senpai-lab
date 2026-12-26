"""公開パスの照合と伏せ字の境界を架空の原稿で検証する。"""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

with patch.object(sys, 'path', [str(Path(__file__).resolve().parent), *sys.path]):
    import knowledge


class PublicPathsTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        source = root / 'site/src'
        self.data = source / 'data'
        self.data.mkdir(parents=True)
        for name in (
            'index', 'services/index', 'services/[slug]', 'articles/[slug]',
            'guide/new-public-information/index', 'guide/another-public-information',
            'topic/[id]/index', 'admin/index', 'api/test', 'private/index', 'secret', '_draft',
        ):
            page = source / 'pages' / (name + '.astro')
            page.parent.mkdir(parents=True, exist_ok=True)
            page.touch()
        (self.data / 'site.json').write_text(json.dumps({
            'services': [{'slug': 'new-public-consulting-service'}, {'slug': 'hidden', 'published': False},
                         {'slug': '../other'}, {'slug': 'https://outside.invalid'}, {'slug': None}],
            'other': [{'slug': 'unlisted'}],
        }))
        (self.data / 'articles.ts').write_text("""const baseArticles: Article[] = [
  {
    slug: 'new-public-explanation-article',
    draftedOn: '2026-01-01',
  },
  {
    slug: 'unpublished',
    draft: true,
  },
]
const pending = {
    slug: 'unlisted',
}
""")
        (self.data / 'weekly-readings.json').write_text(json.dumps([
            {'slug': 'weekly-public-reading-2026-01-01', 'target': None},
            {'slug': 'append-only', 'target': 'new-public-explanation-article'},
            {'slug': 'future', 'status': 'draft'}, {'slug': 'abc/def'}, {},
        ]))
        replacement = patch.object(knowledge, 'ROOT', root)
        replacement.start()
        self.addCleanup(replacement.stop)
        knowledge.public_paths.cache_clear()
        self.addCleanup(knowledge.public_paths.cache_clear)

    def test_generated_paths(self):
        self.assertEqual(knowledge.public_paths(), {
            '/', '/services/', '/guide/new-public-information/', '/guide/another-public-information/',
            '/services/new-public-consulting-service/', '/articles/new-public-explanation-article/',
            '/articles/weekly-public-reading-2026-01-01/',
        })

    def test_only_exact_internal_paths_bypass_redaction(self):
        origin = 'https://example.invalid'
        for path in knowledge.public_paths():
            with self.subTest(path=path):
                self.assertEqual(knowledge.safe_destination(path), path)
                self.assertEqual(knowledge.safe_destination(origin + path + '?q=test#part', origin), path)
        slug = 'new-public-consulting-service'
        for url in (f'/services/{slug}//', f'/users/{slug}/', f'/admin/{slug}/', f'/secret/{slug}/',
                    '/services/unregistered-consulting-service/', '/articles/unregistered-explanation-article/',
                    f'https://outside.invalid/services/{slug}/', '/services/new%2Dpublic-consulting-service/'):
            with self.subTest(url=url):
                self.assertIn(':redacted', knowledge.safe_destination(url, origin))
        self.assertIsNone(knowledge.safe_destination(f'//outside.invalid/services/{slug}/', origin))

    def test_invalid_source_fails_closed(self):
        (self.data / 'site.json').write_text('{')
        self.assertEqual(knowledge.public_paths(), frozenset())
        self.assertEqual(knowledge.safe_destination('/services/new-public-consulting-service/'),
                         '/services/:redacted/')


if __name__ == '__main__':
    unittest.main()
