import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import external_profiles as e
from knowledge import ROOT
from public_source import SourceRetry

ORIGIN = 'https://senpai-lab.com'
NOW = datetime(2026, 12, 24, 13, tzinfo=timezone(timedelta(hours=9)))
PROFILE = {'kind': 'profile', 'label': 'note', 'url': 'https://note.example/a', 'needs': ['name', 'official']}
LISTING = {'kind': 'listing', 'label': '地域媒体', 'url': 'https://media.example/a', 'needs': ['family']}


def reply(text, status=200):
    return lambda url, permitted: (url, status, {}, text.encode())


class ExternalProfilesTest(unittest.TestCase):
    def inspect(self, row, get, permitted=lambda url: True):
        return e.inspect(row, '見本 太郎', 'senpai-lab.com', permitted, get)

    def test_records_what_was_seen_without_treating_failures_as_missing(self):
        cases = [(PROFILE, reply('見本　太郎 https://senpai-lab.com/'), 'matched'),
                 (PROFILE, reply('見本太郎'), 'missing'),
                 (LISTING, reply('講師：見本 太郎'), 'matched'),
                 (LISTING, reply('AIコンサルの見本氏を招いて'), 'matched'),
                 (LISTING, reply('別の人'), 'missing'),
                 (LISTING, reply('  '), 'unconfirmed'),
                 (LISTING, reply('', 404), 'gone'),
                 (LISTING, reply('', 403), 'unconfirmed')]
        for row, get, status in cases:
            with self.subTest(status=status, row=row['label']):
                self.assertEqual(self.inspect(row, get)['status'], status)
        self.assertEqual(self.inspect(PROFILE, reply('見本太郎'))['missing'], ['official'])

        def busy(url, permitted):
            raise SourceRetry('HTTP 503', reached=True)
        self.assertEqual(self.inspect(LISTING, busy)['status'], 'unconfirmed')

    def test_never_requests_a_page_that_forbids_automated_access(self):
        def forbidden(url, permitted):
            raise AssertionError('取得してはいけない')
        self.assertEqual(self.inspect(PROFILE, forbidden, lambda url: False)['status'], 'not_permitted')

    def test_presence_is_separate_from_required_mentions(self):
        item = self.inspect(PROFILE, reply('見本　太郎 https://senpai-lab.com/'))
        self.assertEqual(item['status'], 'matched')
        self.assertEqual(item['presence'], {'name': True, 'brand': False, 'link': False})
        item = self.inspect(LISTING, reply('見本氏 ＳｅｎｐＡＩ Lab <A HREF="//SENPAI-LAB.COM/about/">紹介</A>'))
        self.assertEqual(item['status'], 'matched')
        self.assertEqual(item['presence'], {'name': False, 'brand': True, 'link': True})
        self.assertEqual(e.problems({'items': [item]}), [])
        for status in (403, 404, 503):
            self.assertNotIn('presence', self.inspect(LISTING, reply('', status)))

    def test_only_anchor_to_official_host_counts_as_link(self):
        html = ('<link href="https://senpai-lab.com/"><a data-href="https://senpai-lab.com/">文字</a>'
                '<a href="https://senpai-lab.com.example/">別サイト</a>'
                '<a href="https://senpai-lab.com:invalid/">ポート不正</a>'
                '<a href="https://example.org/?url=https://senpai-lab.com/">転送</a>'
                '<script>const link = \'<a href="https://senpai-lab.com/">\'</script>'
                '<a href="https://[">不正</a><a href="ftp://senpai-lab.com/">別の形式</a>')
        self.assertIsNone(self.inspect(LISTING, reply(html))['presence']['link'])
        linked = html + '<a href="https://senpai-lab.com/?a=1&amp;b=2">公式</a>'
        self.assertTrue(self.inspect(LISTING, reply(linked))['presence']['link'])

    def test_blocked_screens_and_undisplayed_data_are_not_missing(self):
        name, site = '<p>見本 太郎</p>', '<p>https://senpai-lab.com/</p>'
        cases = [('<title>Just a moment...</title><p>確認中</p>', 'unconfirmed', None),
                 ('<title>見本 太郎 senpai-lab.com</title>', 'unconfirmed', None),
                 ('<body><script>start()</script></body>', 'unconfirmed', None),
                 # 画面を作るためのデータにだけある。
                 ('<p>紹介</p><script>{"name":"見本 太郎","url":"https://senpai-lab.com/"}</script>', 'unconfirmed', ['name', 'official']),
                 (name + '<script>"https://senpai-lab.com/"</script>', 'unconfirmed', ['official']),
                 # 片方がどこにもなければ、記載の不足は確か。
                 ('<p>紹介</p><script>"https://senpai-lab.com/"</script>', 'missing', ['name', 'official']),
                 (name + '<p>https://senpai-lab.com.example/</p>', 'unconfirmed', ['official']),
                 (name + '<p>example.org</p>', 'missing', ['official']),
                 ('<p>見<span>本</span> <b>太</b>郎</p>' + site, 'matched', []),
                 ('<p>見本</p><p>太郎</p>' + site, 'matched', []),
                 (name + '<p>詳しくはsenpai-lab.com。</p>', 'matched', []),
                 (name + '<p>（https://senpai-lab.com/about/）</p>', 'matched', [])]
        for html, status, missing in cases:
            with self.subTest(html=html):
                item = self.inspect(PROFILE, reply(html))
                self.assertEqual((item['status'], item.get('missing')), (status, missing))
        self.assertEqual(self.inspect(PROFILE, reply(cases[5][0]))['detail'], '代表者名の記載を確認できない')

    def test_hidden_mentions_are_unknown_and_visible_text_uses_the_page_encoding(self):
        for attr in ('hidden', 'style="display:none"', 'class="hidden"'):
            text = f'<style>.hidden{{display:none}}</style>紹介<div {attr}>見本太郎 SenpAI Lab<a href="//senpai-lab.com">公式</a></div>'
            with self.subTest(attr=attr):
                item = self.inspect(PROFILE, reply(text))
                self.assertEqual(item['status'], 'unconfirmed')
                self.assertEqual(item['presence'], dict.fromkeys(('name', 'brand', 'link')))
        body = '<meta charset="Shift_JIS">見本太郎 senpai-lab.com'.encode('shift_jis')
        self.assertEqual(self.inspect(PROFILE, lambda *_: ('', 200, {}, body))['status'], 'matched')

    def test_broken_saved_rows_are_dropped_and_checked_again(self):
        with TemporaryDirectory() as folder:
            history, name = Path(folder), e.targets(ROOT)[0]
            path = history / e.FOLDER / '2026-12-24.json'
            run = lambda: e.check(ROOT, history, ORIGIN, NOW, permitted=lambda url: True, get=reply(f'{name} senpai-lab.com'))
            good = run()
            for items in ([*good['items'], None], [{**good['items'][0], 'detail': None}], [], None):
                with self.subTest(items=items):
                    path.write_text(json.dumps({**good, 'items': items}))
                    kept = e.latest(history, ORIGIN, NOW.date())
                    self.assertEqual(kept['items'], good['items'] if items and None in items else [])
                    self.assertEqual(e.problems(kept), [])
                    self.assertEqual(run()['items'], good['items'])
                    self.assertEqual(json.loads(path.read_text()), good)
            for content in ('{', '[]', json.dumps({**good, 'date': '2026-12-23'}), json.dumps({**good, 'origin': 'https://other.example'})):
                path.write_text(content)
                self.assertEqual(e.latest(history, ORIGIN, NOW.date()), {})
                self.assertEqual(e.previous(history, ORIGIN, date(2026, 12, 25)), {})

    def test_targets_are_the_links_published_on_the_official_site(self):
        name, rows = e.targets(ROOT)
        self.assertTrue(name)
        self.assertIn('https://note.com/ishida_man', [row['url'] for row in rows if row['kind'] == 'profile'])
        listings = [row for row in rows if row['kind'] == 'listing']
        self.assertEqual({row['label'] for row in listings}, set(e.MEDIA.values()))
        self.assertEqual(len({row['url'] for row in rows}), len(rows))

    def test_checks_once_a_day_and_reports_only_confirmed_problems(self):
        with TemporaryDirectory() as folder:
            history = Path(folder)
            run = lambda get: e.check(ROOT, history, ORIGIN, NOW, permitted=lambda url: True, get=get)

            def offline(url, permitted):
                raise SourceRetry('接続できない', reached=False)
            run(offline)
            self.assertFalse(list((history / e.FOLDER).glob('*.json')))
            self.assertEqual(e.problems(e.latest(history, ORIGIN, NOW.date())), [])

            name = e.targets(ROOT)[0]
            checked = run(lambda url, permitted: (url, 404 if 'harimap' in url else 200, {}, f'{name} senpai-lab.com'.encode()))
            for item in checked['items']:
                if item['status'] == 'matched':
                    self.assertEqual(item['presence'], {'name': True, 'brand': False, 'link': False})
            found = e.problems(e.latest(history, ORIGIN, NOW.date()))
            self.assertEqual(len(found), 1)
            self.assertIn('はりまっぷ', found[0]['title'])
            self.assertEqual(run(offline)['items'], json.loads((history / e.FOLDER / '2026-12-24.json').read_text())['items'])
            self.assertEqual(e.problems(e.latest(history, 'https://other.example', NOW.date())), [])
            self.assertEqual(e.problems(e.latest(history, ORIGIN, date(2026, 12, 27))), [])
            self.assertEqual(e.problems(e.latest(history, ORIGIN, date(2026, 12, 23))), [])

    def test_a_confirmed_problem_stays_until_the_same_page_is_confirmed(self):
        with TemporaryDirectory() as folder:
            history, name = Path(folder), e.targets(ROOT)[0]

            def day(offset, status, permitted=lambda url: True):
                now = NOW + timedelta(days=offset)
                e.check(ROOT, history, ORIGIN, now, permitted=permitted,
                        get=lambda url, permitted: (url, status if 'harimap' in url else 200, {}, f'{name} senpai-lab.com'.encode()))
                return e.problems(e.latest(history, ORIGIN, now.date()))
            found = day(0, 404)
            self.assertEqual(len(found), 1)
            # 途中の記録の1件が壊れても、そのURLの前回の問題は残す。
            path = history / e.FOLDER / '2026-12-25.json'
            self.assertEqual(day(1, 503), found)
            row = json.loads(path.read_text())
            row['items'] = [None if 'harimap' in item['url'] else item for item in row['items']]
            path.write_text(json.dumps(row))
            self.assertEqual(day(2, 403), found)
            self.assertEqual(day(3, 200, lambda url: 'harimap' not in url), found)
            self.assertEqual(day(4, 200), [])
            self.assertEqual(day(5, 503), [])

    def test_one_unreadable_robots_file_does_not_stop_the_others(self):
        def permitted(url):
            if 'harimap' in url:
                raise SourceRetry('robots.txtを確認できません')
            return True
        with TemporaryDirectory() as folder:
            name = e.targets(ROOT)[0]
            items = e.check(ROOT, Path(folder), ORIGIN, NOW, permitted=permitted, get=reply(f'{name} senpai-lab.com'))['items']
        self.assertEqual({item['status'] for item in items if 'harimap' in item['url']}, {'unconfirmed'})
        self.assertEqual({item['status'] for item in items if 'harimap' not in item['url']}, {'matched'})


if __name__ == '__main__':
    unittest.main()
