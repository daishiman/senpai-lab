from datetime import timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import open_items
import search_practices as s
from monitor_common import read_json, store_json
from public_source import SourceRetry, SourceUnavailable
from test_open_items import MORNING as NOW

META = 'https://developers.facebook.com/documentation/sharing/webmasters/web-crawlers'
FIRST = next(iter(s.DAILY))
OTHER = next(url for url in s.SOURCES if url not in s.DAILY)
BASE = [f'以前からある説明の文章です。番号は{number}番です。' for number in range(20)]
NEWS = 'Structured data for services is now supported in search results.'


def html(*lines):
    return 'text/html', 'utf-8', ('<title>資料</title><nav>共通の案内</nav><main>' + ''.join(f'<p>{line}</p>' for line in lines) + '</main>').encode()


class PracticeTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.history = Path(temp.name) / 'history'
        self.technology = Path(temp.name) / 'technology.json'
        self.technology.write_text('[]', encoding='utf-8')
        changed = patch.object(s, 'TECHNOLOGY', self.technology)
        changed.start()
        self.addCleanup(changed.stop)
        self.pages, self.calls = {}, []

    def fetch(self, url):
        self.calls.append(url)
        page = self.pages.get(url, html(*BASE))
        if isinstance(page, Exception):
            raise page
        return page

    def refresh(self, days=0):
        self.calls.clear()
        return s.refresh(self.history, NOW + timedelta(days=days), self.fetch)

    def with_update(self, url=FIRST, *lines):
        self.refresh()
        self.pages[url] = html(*(lines or (NEWS,)), *BASE)
        self.refresh(3)
        return s.waiting_updates(s._judgments(self.history))

    def judge(self, points=(), verdicts=None, summaries=None):
        """1段目は両者が同じ提案を返し、2段目は担当ごとの判断を返す。"""
        self.asked = []

        def answer(folder, prompt, schema):
            data = json.loads(prompt.partition('DATA:\n')[2])
            self.asked.append((folder.name, data))
            if folder.name == 'propose':
                return {name: {'updates': [{'id': row['id'], 'summary': (summaries or {}).get(name, '構造化データの対象が増えた')} for row in data['updates']],
                               'points': [dict(point) for point in points] if name == 'codex' else []} for name in s.REVIEWERS}
            return {name: {'points': [{'id': row['id'], 'same_as': '', 'reason': f'{name}の理由', **(verdicts or {}).get(name, {}).get(row['id'], {'verdict': 'adopt'})}
                                      for row in data['points'] if (verdicts or {}).get(name, {}).get(row['id'], True)]} for name in s.REVIEWERS}
        return answer

    def review(self, judge, days=3):
        return s.review(self.history, NOW + timedelta(days=days), judge, self.history / 'run', {'/': 'トップ'})

    def point(self, update, **changes):
        return {'update_id': update['id'], 'quote': NEWS, 'topic': 'サービスの構造化データ', 'change': 'サービスの構造化データを足す', 'field': 'site',
                'reason': 'サービスを正しく伝えられる', **changes}

    def test_catalog_covers_official_industry_and_expert_sources(self):
        self.assertEqual(len({row['name'] for row in s.EXPERTS}), 10)
        self.assertTrue({'Claude', 'Gemini', 'Grok (xAI)', 'Groq', 'Meta AI', 'Perplexity', 'AI search research'} <= {row['topic'] for row in s.CATALOG})
        self.assertTrue({row['source'] for row in s.EXPERTS} | {row['url'] for row in s.CATALOG} | set(s.DAILY) == set(s.SOURCES))

    def test_daily_catalog_and_initial_snapshot(self):
        urls = [row['url'] for row in s.CATALOG]
        self.assertEqual(len(urls), len(set(urls)))
        rows = s.snapshot(self.history, NOW, self.fetch)
        official = {row['url'] for row in s.CATALOG if row['tier'] == 'official'}
        self.assertEqual({row['url'] for row in rows if row.get('excerpt')}, official)
        # 既存の日次資料はカタログから取り除かれても検知する。
        self.assertLessEqual({
            'https://developers.google.com/search/updates',
            'https://developers.google.com/search/docs/fundamentals/ai-optimization-guide',
            'https://blogs.bing.com/webmaster/',
            'https://developers.openai.com/api/docs/bots',
            next(url for url in urls if '/8896518-' in url), META,
            'https://docs.perplexity.ai/docs/resources/perplexity-crawlers',
            'https://support.apple.com/en-us/119829',
            'https://docs.grok.com/developers/tools/web-search',
            'https://deploymentsafety.openai.com/expanding-dots-to-chatgpt-plus',
            'https://ai.meta.com/muse/',
            'https://support.claude.com/en/articles/18234133-how-do-anthropic-hosted-browsers-identify-themselves-when-they-browse-the-web-on-a-user-s-behalf'}, official)
        self.assertEqual(len(rows), len(official))
        self.assertTrue(any('gemini' in url for url in official))
        self.assertCountEqual(self.calls, list(s.SOURCES))

    def test_markdown_only_for_meta_as_inert_text(self):
        body = '\n'.join(['# Meta-ExternalFetcher', '[外部リンク](https://example.org/)', *BASE]).encode()
        self.pages[META] = self.pages[FIRST] = ('text/markdown', None, body)
        saved = self.refresh()
        self.assertEqual(saved[META]['excerpt'], body.decode())
        self.assertTrue(saved[FIRST]['error'])
        for bad in (b'', b' ' * 300, b'\xff' + body, b'\x00' + body, b'# Access denied\n' + body, b'x' * (s.MAX_BYTES + 1)):
            with self.assertRaises((SourceUnavailable, UnicodeError)):
                s.page_lines('text/markdown', None, bad, url=META)

    def test_new_unverified_name_on_its_own_line_is_only_a_review_candidate(self):
        self.refresh()
        self.pages[FIRST]=html(*BASE, 'FutureBot')
        self.refresh(1)
        update,=s._judgments(self.history)['updates']
        self.assertIn('FutureBot',update['text'])
        self.assertEqual(update['state'],'waiting')
        self.assertEqual(s.summary(self.history)['open'],[])

    def test_policy_disappearance_retry_replay_and_reappearance(self):
        name = 'Meta-ExternalFetcher'
        def page(*names):
            return 'text/markdown', None, '\n'.join([*BASE, *names]).encode()
        self.pages[META] = page(name)
        self.refresh()
        for day, failed in enumerate((SourceRetry('HTTP 503'), ('text/markdown', None, b'')), 1):
            self.pages[META] = failed
            row = next(row for row in s.snapshot(self.history, NOW + timedelta(days=day), self.fetch) if row['url'] == META)
            self.assertNotIn('excerpt', row)
            self.assertFalse(s._judgments(self.history)['updates'])
        path = self.history / 'search-practices/sources.json'
        before = read_json(path, {})
        self.pages[META] = page()
        self.refresh(2 + 1 / 24)
        store_json(path, before)
        self.refresh(2 + 2 / 24)
        self.refresh(3)
        update, = s.waiting_updates(s._judgments(self.history))
        self.assertIn('見当たらない', update['text'])
        self.assertTrue(update['notice'])
        self.assertEqual(self.review(self.judge([self.point(update, quote=name, field='observe')]))['adopted'], 0)
        self.assertEqual(s.open_points(self.history), [])
        self.pages[META] = page(name)
        self.refresh(4)
        self.pages[META] = page()
        self.refresh(5)
        self.assertEqual(len({row['id'] for row in s._judgments(self.history)['updates']}), 3)

    def test_pending_daily_change_cannot_use_unavailable_or_retracted_evidence(self):
        update, = self.with_update(META)
        self.pages[META] = SourceRetry('HTTP 503')
        self.refresh(4)
        self.assertEqual(self.review(self.judge([self.point(update)]), 4)['waiting'], 1)
        self.assertFalse(self.asked)
        self.pages[META] = html(*BASE)
        self.refresh(5)
        with patch.object(s, 'UPDATE_HISTORY', 1):
            self.assertEqual(self.review(self.judge([self.point(update)]), 5)['adopted'], 0)
            self.assertNotIn(update['id'], [row['id'] for row in self.asked[0][1]['updates']])
            self.assertEqual(s.open_points(self.history), [])
            self.assertEqual(s.summary(self.history)['waiting'], 0)
            self.refresh(6)
            self.pages[META] = html(NEWS, *BASE)
            self.refresh(7)
            self.review(self.judge(), 7)
        notice, = s.pending_notices(self.history)
        key = 'search-notice:' + notice['id']
        self.assertEqual(open_items._practices(self.history)[key]['owner'], 'manual')
        self.technology.write_text(json.dumps([{'updates': [notice['id']], 'result': s.UNNEEDED, 'verification': '原典で移動先を確認'}]))
        self.assertNotIn(key, open_items._practices(self.history))
        self.assertEqual(open_items._resolution(self.history, key, NOW), 'done')

    def test_missing_and_repeatedly_failing_daily_url_requires_manual_attention(self):
        key = 'search-practices:restricted'
        self.pages[FIRST] = SourceRetry('HTTP 404')
        self.refresh()
        self.assertIn(key, open_items._practices(self.history))
        del self.pages[FIRST]
        self.refresh(1)
        self.pages[FIRST] = SourceRetry('HTTP 503')
        for day in [2, 2.1, 3]:
            self.refresh(day)
            self.assertNotIn(key, open_items._practices(self.history))
        self.refresh(4)
        self.assertIn(key, open_items._practices(self.history))

    def test_short_policy_name_beyond_excerpt_and_old_baseline(self):
        url = 'https://support.apple.com/en-us/119829'
        self.pages[url] = html('x' * s.EXCERPT_LIMIT, 'Applebot')
        saved = self.refresh()
        del saved[url]['policy_names']
        store_json(self.history / 'search-practices/sources.json', saved)
        self.refresh(1)
        self.assertFalse(s._judgments(self.history)['updates'])
        self.pages[url] = html('x' * s.EXCERPT_LIMIT)
        self.refresh(2)
        update, = s.waiting_updates(s._judgments(self.history))
        self.assertIn('Applebot', update['text'])

    def test_removal_of_a_sentence_without_keywords_is_a_notice(self):
        self.pages[META] = html('All are included by default.', *BASE)
        self.refresh()
        self.pages[META] = html(*BASE)
        self.refresh(1)
        item, = s.waiting_updates(s._judgments(self.history))
        self.assertTrue(item['notice'])
        self.assertEqual(s.open_points(self.history), [])

    def test_name_stays_while_terms_change_then_return_after_outage(self):
        baseline = 'Crawlers follow robots.txt for search requests.'
        self.pages[FIRST] = html('Googlebot', baseline, *BASE)
        self.refresh()
        self.pages[FIRST] = html('Googlebot', *BASE)
        self.refresh(1)
        self.pages[FIRST] = SourceRetry('HTTP 503')
        self.refresh(2)
        self.pages[FIRST] = html('Googlebot', baseline, *BASE)
        self.refresh(3)
        changes = [item['text'] for item in s._judgments(self.history)['updates']]
        self.assertEqual(len(changes), 2)
        self.assertIn('見当たりません', changes[0])
        self.assertEqual(changes[1], baseline)

    def test_official_pages_are_read_daily_and_the_rest_every_three_days(self):
        self.refresh()
        self.assertEqual(set(self.calls), set(s.SOURCES))
        self.refresh()
        self.assertEqual(self.calls, [])
        for days, expected in ((1, set(s.DAILY)), (2, set(s.DAILY)), (3, set(s.SOURCES))):
            self.refresh(days)
            self.assertEqual(set(self.calls), expected)

    def test_unread_official_page_is_retried_the_same_day_and_never_filled_with_old_text(self):
        self.refresh()
        self.pages[FIRST] = SourceRetry('HTTP 503')
        self.pages[OTHER] = SourceRetry('HTTP 503')
        row = s.snapshot(self.history, NOW + timedelta(days=3), self.fetch)[0]
        self.assertEqual((row['status'], row['changed']), ('unavailable', None))
        self.assertNotIn('excerpt', row)
        # 同じ回の中では取りに行かず、次の回に読み直す。
        self.refresh(3)
        self.assertEqual(self.calls, [])
        self.refresh(3 + 1 / 24)
        self.assertEqual(self.calls, [FIRST])
        del self.pages[FIRST], self.pages[OTHER]
        self.refresh(4)
        self.assertEqual(set(self.calls), {*s.DAILY, OTHER})
        self.assertEqual(s.snapshot(self.history, NOW + timedelta(days=4), self.fetch)[0]['status'], 'retrieved')

    def test_unread_source_stays_open_until_read_and_refused_ones_are_only_shown(self):
        third, fourth = [url for url in s.SOURCES if url not in s.DAILY][1:3]
        self.pages = {FIRST: SourceRetry('HTTP 503'), OTHER: SourceRetry('時間切れ'), third: SourceUnavailable('HTTP 403 のため原文を確認できません'),
                      fourth: ('text/html', 'utf-8', ('<title>Just a moment...</title>' + '確認しています。' * 100).encode())}
        def ledger(hours):
            now = NOW + timedelta(hours=hours)
            s.refresh(self.history, now, self.fetch)
            saved = open_items.update(self.history, now)
            return {row['key']: row for row in saved['open']}, {row['key']: row['resolution'] for row in reversed(saved['resolved'])}
        key = 'search-practices:unread'
        item = ledger(0)[0][key]
        self.assertEqual((item['owner'], item['next_action'], set(item['detail'].split('、'))),
                         ('auto', '自動で次の取得機会に取り直す', {f'{s.SOURCES[FIRST]["topic"]}: HTTP 503', f'{s.SOURCES[OTHER]["topic"]}: 時間切れ'}))
        self.assertEqual(len(s.summary(self.history)['failed']), 4)
        del self.pages[FIRST]
        self.assertEqual(ledger(6)[0][key]['sources'], [OTHER])
        # 後からサイト側に拒否された資料は、読めたことにして閉じない。
        self.pages[OTHER] = SourceUnavailable('robots.txtで取得が認められていません')
        opened, resolved = ledger(24)
        self.assertEqual((key in opened, resolved[key]), (False, 'withdrawn'))
        self.pages[OTHER] = SourceRetry('時間切れ')
        self.assertIn(key, ledger(48)[0])
        del self.pages[OTHER]
        opened, resolved = ledger(72)
        self.assertEqual((key in opened, resolved[key]), (False, 'done'))
        # 拒否された資料は、管理画面の一覧には残す。
        self.assertEqual({row['url'] for row in s.summary(self.history)['failed']}, {third, fourth})

    def test_refused_daily_source_needs_a_manual_check_until_recovery(self):
        key = 'search-practices:restricted'
        self.pages[FIRST] = SourceRetry('HTTP 503')
        self.refresh()
        self.assertNotIn(key, open_items._practices(self.history))
        self.pages[FIRST] = SourceUnavailable('HTTP 403 のため原文を確認できません')
        self.refresh(1)
        self.assertEqual(open_items._practices(self.history)[key]['owner'], 'manual')
        del self.pages[FIRST]
        self.refresh(2)
        self.assertNotIn(key, open_items._practices(self.history))
        self.assertEqual(open_items._resolution(self.history, key, NOW), 'done')

    def test_first_read_is_only_a_baseline_and_reordering_is_not_an_update(self):
        rows = s.snapshot(self.history, NOW, self.fetch)
        self.assertTrue(all(row['changed'] is None and row['excerpt'] for row in rows))
        self.pages[FIRST] = html(*reversed(BASE[3:]))
        saved = self.refresh(1)
        self.assertIs(saved[FIRST]['changed'], True)
        self.pages[FIRST] = html(*BASE)
        self.refresh(2)
        self.assertEqual(s._judgments(self.history)['updates'], [])

    def test_only_added_text_becomes_an_update_once(self):
        update, = self.with_update()
        self.assertEqual((update['text'], 'parts' in update, update['tier']), (NEWS, False, 'official'))
        # 保存の途中で止まり、情報源の記録だけが前の状態に戻っても、同じ更新を重ねない。
        saved = read_json(self.history / 'search-practices/sources.json', {})
        saved[FIRST].update(read_at=NOW.isoformat(), seen=[s.mark(line) for line in BASE])
        store_json(self.history / 'search-practices/sources.json', saved)
        self.refresh(3)
        self.assertEqual(len(s._judgments(self.history)['updates']), 1)

    def test_large_increment_is_split_in_order_and_closed_only_when_every_part_is_judged(self):
        lines = [*(f'新しく増えた{number}番目の説明。' + 'あ' * 500 for number in range(60)), '1行だけで上限を超える説明。' + 'い' * s.UPDATE_TEXT * 2]
        updates = self.with_update(FIRST, *lines)
        total = len(updates)
        self.assertEqual([(row['part'], row['parts'], row['group']) for row in updates], [(number, total, updates[0]['id']) for number in range(1, total + 1)])
        self.assertTrue(all(len(row['text']) <= s.UPDATE_TEXT + 1 for row in updates))
        # 増えた文を、1字も落とさずに残す。
        self.assertEqual(''.join(row['text'] for row in updates).replace('\n', ''), ''.join(lines))
        self.assertGreater(total * s.UPDATE_TEXT, s.TEXT_PER_ROUND)
        self.refresh(3)
        self.assertEqual(len(s._judgments(self.history)['updates']), total)
        judged = 0
        while s.waiting_updates(s._judgments(self.history)):
            # 全部の判断が終わるまで、読んだ変化としては示さない。
            self.assertEqual(s.summary(self.history)['changes'], [])
            self.assertIn('search-practices:pending', open_items._practices(self.history))
            judged += self.review(self.judge())['judged']
            self.assertLessEqual(sum(len(row['text']) for row in self.asked[0][1]['updates']), s.TEXT_PER_ROUND + s.UPDATE_TEXT)
        self.assertEqual(judged, total)
        change, = s.summary(self.history)['changes']
        self.assertEqual((change['parts'], change['truncated'], change['summary']), (total, False, '構造化データの対象が増えた'))

    def test_old_cut_update_is_still_read_and_shown_as_partial(self):
        update, = self.with_update()
        path = self.history / 'search-practices/updates.json'
        store_json(path, {'updates': [{**update, 'truncated': True}], 'points': []})
        self.review(self.judge())
        self.assertTrue(self.asked[0][1]['updates'][0]['truncated'])
        self.assertTrue(s.summary(self.history)['changes'][0]['truncated'])

    def test_challenge_empty_and_unknown_formats_are_not_read(self):
        self.pages = {FIRST: ('text/html', 'utf-8', ('<title>Just a moment...</title>' + '確認しています。' * 100).encode()),
                      OTHER: html('短い'), list(s.DAILY)[1]: ('image/png', None, b'x'), list(s.DAILY)[2]: ('text/plain', 'utf-8', ('文章です。' * 100).encode())}
        saved = self.refresh()
        self.assertTrue(all(saved[url]['error'] and 'read_at' not in saved[url] for url in (FIRST, OTHER, list(s.DAILY)[1])))
        self.assertIsNone(saved[list(s.DAILY)[2]]['error'])
        report = s.summary(self.history)
        self.assertEqual((report['read'], len(report['failed'])), (len(s.SOURCES) - 3, 3))

    def test_short_main_falls_back_to_the_whole_page(self):
        body = ('<main><p>見出しだけ</p></main><section>' + ''.join(f'<p>{line}</p>' for line in BASE) + '</section>').encode()
        self.assertIn(BASE[0], s.page_lines('text/html', 'utf-8', body))
        self.assertNotIn('共通の案内', s.page_lines(*html(*BASE, *(line * 3 for line in BASE))))

    def test_no_update_means_no_ai(self):
        self.refresh()
        self.assertEqual(self.review(lambda *_: self.fail('AIを呼ばない')), {'judged': 0, 'adopted': 0, 'waiting': 0})

    def test_update_without_a_proposal_is_closed_after_one_step(self):
        self.with_update()
        self.assertEqual(self.review(self.judge()), {'judged': 1, 'adopted': 0, 'waiting': 0})
        self.assertEqual([name for name, _ in self.asked], ['propose'])
        self.assertEqual(s.summary(self.history)['changes'][0]['summary'], '構造化データの対象が増えた')

    def test_both_reviewers_must_adopt_and_the_point_stays_until_recorded(self):
        update, = self.with_update()
        self.assertEqual(self.review(self.judge([self.point(update)]))['adopted'], 1)
        # 提案したAIの名前は、判断する側へ伝えない。
        self.assertNotIn('proposed_by', self.asked[1][1]['points'][0])
        point, = s.open_points(self.history)
        self.assertEqual((point['id'], point['url']), ('20261227-1', FIRST))
        self.assertEqual((s.open_points(self.history, 'copy'), len(s.open_points(self.history, 'site'))), ([], 1))
        key = f'search-practice:{point["id"]}'
        item = open_items._practices(self.history)[key]
        self.assertEqual((item['owner'], item['detail']), ('manual', f'対応待ち：{point["change"]}'))
        self.assertIn(point['id'], item['title'])
        def record(**outcome):
            self.technology.write_text(json.dumps([{'topic': 't', 'decision': 'd', 'implementation': 'i', 'updates': [point['id']], **outcome}]), encoding='utf-8')
            return s.summary(self.history)
        # 番号だけ・根拠のない結果・決めた日より前の確認では、閉じない。
        for outcome in ({}, {'verification': '確認'}, {'result': '変更不要'}, {'result': '本番確認済み', 'verification': '本番の構造化データ'},
                        {'result': '本番確認済み', 'verification': '本番の構造化データ', 'verifiedOn': '2026-12-26'}):
            with self.subTest(outcome=outcome):
                self.assertEqual(record(**outcome)['open'][0]['result'], '対応待ち')
        self.assertEqual(record(result='本人の確認')['open'][0]['result'], '本人の確認')
        self.assertEqual(open_items._practices(self.history)[key]['owner'], 'owner')
        for outcome in ({'result': '変更不要', 'verification': '既に載っている'}, {'result': '本番確認済み', 'verification': '本番の構造化データ', 'verifiedOn': '2026-12-28'}):
            with self.subTest(outcome=outcome):
                shown, = record(**outcome)['closed']
                self.assertEqual((shown['id'], shown['result'], shown['evidence']), (point['id'], outcome['result'], outcome['verification']))
                self.assertEqual((s.open_points(self.history), open_items._practices(self.history)), ([], {}))
                self.assertEqual(open_items._resolution(self.history, key, NOW), 'done')
        self.assertEqual(open_items._resolution(self.history, 'search-practice:なし', NOW), 'withdrawn')

    def test_disagreement_and_duplicates_are_not_adopted(self):
        update, = self.with_update()
        verdicts = {'claude': {'p1': {'verdict': 'watch'}, 'p3': {'verdict': 'adopt', 'same_as': 'p2'}}}
        points = [self.point(update, change=change) for change in ('一つ目', '二つ目', '三つ目')]
        self.review(self.judge(points, verdicts))
        rows = s.points(self.history)
        self.assertEqual([row['state'] for row in rows], ['disputed', 'adopt', 'duplicate'])
        self.assertEqual(rows[2]['same_as'], rows[1]['id'])

    def test_unsupported_proposals_are_dropped(self):
        update, = self.with_update()
        points = [self.point(update, quote='原文にない引用です。確認できません'), self.point(update, update_id='なし'), self.point(update, change=' ')]
        self.assertEqual(self.review(self.judge(points)), {'judged': 0, 'adopted': 0, 'waiting': 1})
        self.assertEqual(len(self.asked), 1)
        for days in (4, 5):
            self.review(self.judge(points), days)
        self.assertEqual(open_items._practices(self.history)['search-practices:pending']['owner'], 'manual')
        self.assertEqual(self.review(self.judge(), 6)['waiting'], 0)

    def test_missing_answer_or_failure_leaves_the_update_waiting(self):
        update, = self.with_update()
        self.assertEqual(self.review(self.judge(summaries={'claude': ''}))['waiting'], 1)
        self.assertEqual(self.review(self.judge([self.point(update)], {'claude': {'p1': None}})), {'judged': 0, 'adopted': 0, 'waiting': 1})

        def broken(*_):
            raise ValueError('利用枠の上限')
        with self.assertRaises(ValueError):
            self.review(broken)
        self.assertEqual(s.points(self.history), [])
        pending = open_items._practices(self.history)
        self.assertEqual(pending['search-practices:pending']['owner'], 'manual')
        self.assertEqual(open_items._resolution(self.history, 'search-practices:pending', NOW), 'withdrawn')
        self.review(self.judge())
        self.assertEqual(open_items._resolution(self.history, 'search-practices:pending', NOW), 'done')

    def test_oldest_attempt_is_judged_first_within_the_limits(self):
        self.refresh()
        for number, url in enumerate(s.SOURCES):
            self.pages[url] = html(f'新しく増えた説明の文章 {number}番', *BASE)
        self.refresh(3)
        self.review(self.judge())
        self.assertEqual(len(self.asked[0][1]['updates']), s.UPDATES_PER_ROUND)
        with patch.object(s, 'TEXT_PER_ROUND', 1):
            self.review(self.judge())
        self.assertEqual(len(self.asked[0][1]['updates']), 1)
        with self.assertRaises(ValueError), patch.object(s, 'UPDATES_PER_ROUND', 1):
            self.review(lambda *_: (_ for _ in ()).throw(ValueError()), days=4)
        tried = [row['id'] for row in s._judgments(self.history)['updates'] if row['state'] == 'waiting' and row['tried_at']]
        self.review(self.judge(), days=4)
        self.assertNotIn(tried[0], [row['id'] for row in self.asked[0][1]['updates']])
