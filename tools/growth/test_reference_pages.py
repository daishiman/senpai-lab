import contextlib
from datetime import date, datetime
import io
from pathlib import Path
import tempfile
import unittest

import reference_pages
from monitor_common import JST

NOW = datetime(2026, 12, 27, 11, tzinfo=JST)


class ReferencePagesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.history = Path(folder.name)

    def add(self, url='https://example.com/a', query=' 兵庫 AI ', day=date(2026, 12, 27)):
        return reference_pages.add(self.history, url, query, day, NOW)

    def test_same_page_is_kept_once_with_the_latest_search(self):
        self.assertEqual(reference_pages.load(self.history), [])
        self.assertEqual(self.add()['query'], '兵庫 AI')
        self.add('https://example.com/b')
        self.add(query='明石 AI', day=date(2026, 12, 26))
        rows = reference_pages.load(self.history)
        self.assertEqual([(row['url'], row['query'], row['searched_on']) for row in rows],
                         [('https://example.com/b', '兵庫 AI', '2026-12-27'), ('https://example.com/a', '明石 AI', '2026-12-26')])

    def test_private_or_unreadable_addresses_and_future_days_are_refused(self):
        for url in ('file:///etc/passwd', 'https://example.com/a?token=1', 'メモ'):
            with self.subTest(url), self.assertRaises(ValueError):
                self.add(url)
        with self.assertRaises(ValueError):
            self.add(day=date(2026, 12, 28))
        self.assertEqual(reference_pages.load(self.history), [])

    def test_a_page_is_read_once_and_given_up_after_repeated_failures(self):
        for name in 'abc':
            self.add(f'https://example.com/{name}')
        urls = lambda records, day=date(2026, 12, 27): [row['url'][-1] for row in reference_pages.waiting(self.history, day, records)]
        self.assertEqual(urls([]), ['a', 'b', 'c'])
        self.assertEqual(urls([], date(2026, 12, 26)), [])
        failed = {'date': '2026-12-28', 'unread': [{'url': 'https://example.com/b'}]}
        self.assertEqual(urls([{'date': '2026-12-28', 'sites': [{'url': 'https://example.com/a'}]}, failed]), ['b', 'c'])
        self.assertEqual(urls([failed] * reference_pages.ATTEMPTS), ['a', 'c'])
        # 本人が選ぶ前に、自動検索の候補として読んだ・開けなかった記録は数えない。
        before = {'date': '2026-12-27', 'analyzed_at': '2026-12-27T10:59:00+09:00', 'sites': [{'url': 'https://example.com/a'}], 'unread': [{'url': 'https://example.com/b'}]}
        self.assertEqual(urls([before] * reference_pages.ATTEMPTS), ['a', 'b', 'c'])
        self.assertEqual(urls([{**before, 'analyzed_at': '2026-12-27T11:05:00+09:00'}]), ['b', 'c'])

    def test_command_registers_and_lists(self):
        def run(*arguments):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                reference_pages.main(arguments, self.history)
            return output.getvalue()
        self.assertIn('登録しました', run('add', 'https://example.com/a', '--query', '兵庫 AI', '--searched-on', '2026-12-01'))
        self.assertEqual(run('list'), '2026-12-01 https://example.com/a 兵庫 AI\n')


if __name__ == '__main__':
    unittest.main()
