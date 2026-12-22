from datetime import datetime, timezone, timedelta
from unittest import TestCase
from hashlib import sha256

import search_practices as practices

NOW = datetime(2026, 12, 22, tzinfo=timezone.utc)


class PracticeTests(TestCase):
    def test_current_source_hash_and_limit(self):
        def reader(url):
            return ('<html><main>確認済みの本文' + 'x' * 6000 + '</main><script>untrusted</script></html>').encode(), 'text/html', []
        rows = practices.snapshot(NOW, reader)
        self.assertEqual(len(rows), len(practices.DAILY))
        self.assertTrue(all(row['status'] == 'retrieved' and row['truncated'] and row['changed'] is None for row in rows))
        self.assertTrue(all(len(row['excerpt']) == practices.EXCERPT_LIMIT and 'untrusted' not in row['excerpt'] for row in rows))
        self.assertTrue(all(row['changed'] is False for row in practices.snapshot(NOW, reader, rows)))
        changed = practices.snapshot(NOW, lambda _: (b'<main>new</main>', 'text/html', []), rows)
        self.assertTrue(all(row['changed'] is True for row in changed))
        self.assertEqual(changed[0]['digest'], sha256(b'new').hexdigest())

    def test_missing_and_non_html_do_not_claim_receipt(self):
        def unavailable(url):
            raise OSError('offline')
        for reader in (unavailable, lambda _: (b'not html','text/plain',[]),
                       lambda _: (b'<main></main>','text/html',[]),
                       lambda _: (b'<title>Just a moment...</title><main>Challenge</main>','text/html',[])):
            self.assertTrue(all(row['status'] == 'unavailable' and row['changed'] is None
                                for row in practices.snapshot(NOW, reader)))

    def test_weekly_only_refreshes_after_seven_days(self):
        calls = []
        def reader(url):
            calls.append(url)
            return b'<main>weekly</main>', 'text/html', []
        first = practices.weekly_snapshot(NOW, reader)
        self.assertEqual(set(calls), set(practices.WEEKLY))
        self.assertEqual(len(practices.EXPERTS), 10)
        self.assertEqual(len({row['name'] for row in first['experts']}), 10)
        self.assertTrue(all(row['source'] in calls for row in first['experts']))
        calls.clear()
        self.assertEqual(practices.weekly_snapshot(NOW + timedelta(days=6), reader, first), first)
        self.assertFalse(calls)
        later = practices.weekly_snapshot(NOW + timedelta(days=7), reader, first)
        self.assertEqual(len(calls), len(practices.WEEKLY))
        self.assertTrue(all(row['changed'] is False for row in later['sources']))
        self.assertNotEqual(practices.weekly_snapshot(NOW, reader, later), later)
        self.assertEqual(len(practices.weekly_snapshot(NOW, reader, {'date': 'invalid'})['sources']), len(practices.WEEKLY))

    def test_weekly_retries_missing_source_without_refetching_successes(self):
        missed = practices.WEEKLY[0]
        calls = []
        def reader(url):
            calls.append(url)
            if url == missed:
                raise OSError('offline')
            return b'<main>weekly</main>', 'text/html', []
        first = practices.weekly_snapshot(NOW, reader)
        calls.clear()
        def recovered(url):
            calls.append(url)
            return b'<main>recovered</main>', 'text/html', []
        later = practices.weekly_snapshot(NOW + timedelta(days=1), recovered, first)
        self.assertEqual(calls, [missed])
        self.assertEqual(later['date'], first['date'])
        self.assertEqual(later['sources'][0]['status'], 'retrieved')
        self.assertEqual(later['sources'][1:], first['sources'][1:])

    def test_weekly_catalog_expansion_reuses_existing_successful_sources(self):
        first = practices.weekly_snapshot(NOW, lambda _: (b'<main>weekly</main>', 'text/html', []))
        self.assertTrue({'Claude','Gemini','Grok (xAI)','Groq','Meta AI','Perplexity','AI search research'} <=
                        {row['topic'] for row in first['source_catalog']})
        omitted = first['sources'].pop()
        calls = []
        def reader(url):
            calls.append(url)
            return b'<main>new</main>', 'text/html', []
        later = practices.weekly_snapshot(NOW + timedelta(days=1), reader, first)
        self.assertEqual(calls,[omitted['url']])
        self.assertEqual(later['date'],first['date'])
