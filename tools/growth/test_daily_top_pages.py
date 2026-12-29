from datetime import datetime, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import daily_top_pages as t
import open_items
import reference_pages
from monitor_common import JST, write_json
from public_source import SourceRetry, SourceUnavailable
from search_rounds import select_improvement

NOW = datetime(2026, 12, 24, 19, 0, tzinfo=JST)
FACT = '初回のご相談は無料で、明石・神戸へ伺います。'
OTHER = '月額5万円から補助金に対応します。'
OWN = {'/': {'title': 'トップ', 'content': ['明石のAI業務効率化支援です。']}, '/services/': {'title': 'サービス', 'content': [FACT]}}
ALLOWED = ['/', '/services/', '/services/missing/']


def page(url):
    return {'url': url, 'text': '神戸の中小企業を支援します。' + OTHER, 'outline': {'title': '神戸のAI導入支援', 'description': '', 'headings': [{'level': 1, 'text': '支援'}], 'schema_types': []}}


def point(change='訪問できる地域を伝える', path='/services/', field='intro', quote=FACT):
    return {'path': path, 'field': field, 'change': change, 'quote': quote, 'sites': ['s1', 's99'], 'reason': '相談先か判断できる'}


class DailyTopPagesTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.history = Path(temporary.name)
        self.choose(range(1, 11))
        self.prompts = []

    def choose(self, numbers, now=NOW - timedelta(hours=1)):
        """本人が検索して選んだ他社ページを、参考にする一覧へ登録する。"""
        for number in numbers:
            reference_pages.add(self.history, f'https://other{number}.example/p{number}', '', now.date(), now)

    def forget(self):
        reference_pages.file(self.history).unlink()

    def judge(self, proposed=None, verdict=None, opened=None):
        def run(where, prompt, schema):
            data = json.loads(prompt.split('DATA:\n', 1)[1])
            self.prompts.append((where.name, data))
            if where.name == 'propose' or where.name.startswith('again'):
                sites = [{'id': row['id'], 'strength': '地域が分かる', 'quote': '神戸の中小企業を支援'} for row in data['sites']]
                return {name: {'sites': sites, 'points': (proposed or {}).get(name, [])} for name in t.REVIEWERS}
            answer = lambda name, row: {'id': row['id'], 'fit': True, 'same_as': '', 'quote': FACT, 'reason': '合う', **(verdict(name, row) if verdict else {})}
            return {name: {'points': [answer(name, row) for row in data['points']],
                           'open': [{'id': row['id'], 'state': 'waiting', 'quote': '', 'reason': '未掲載', **(opened(name) if opened else {})} for row in data['open']]}
                    for name in t.REVIEWERS}
        return run

    def review(self, judge, now=NOW, fetch=page):
        return t.review(self.history, now, OWN, ALLOWED, judge, fetch=fetch)

    def improvement(self, name, status, used=(), released=None, given=('20261224-1',)):
        write = lambda path, data: (path.parent.mkdir(parents=True, exist_ok=True), write_json(path, data))
        write(self.history / 'improvements' / name / 'status.json', {'status': status, 'top_page_points': {'given': list(given), 'used': list(used)}})
        if released:
            write(self.history / 'releases' / f'{name}-daily.json', {'status': released, 'verified_at': NOW.isoformat()})

    def state(self):
        return [row['state'] for row in t.points(self.history, NOW.date())]

    def test_reads_the_chosen_pages_up_to_the_daily_limit_and_the_rest_on_the_next_day(self):
        self.choose([11])
        result = self.review(self.judge())
        self.assertEqual([row['url'] for row in result['sites']], [f'https://other{number}.example/p{number}' for number in range(1, 11)])
        self.assertEqual((result['counts'], result['complete']), ({'read': 10, 'judged': 10, 'refused': 0, 'failed': 0}, True))
        self.assertEqual(result['sites'][0]['strengths'], {'Codex': '地域が分かる', 'Claude Code': '地域が分かる'})
        # 提案がない日は、2回目のAI実行を省く。
        self.assertEqual([name for name, _ in self.prompts], ['propose'])
        self.assertEqual([row['url'] for row in self.review(self.judge(), now=NOW + timedelta(days=1))['sites']], ['https://other11.example/p11'])

    def test_missing_prefecture_or_city_is_not_a_success_and_waits_for_retry(self):
        self.forget()
        def fetch(url):
            if t.regional_pages.AREA[url]=='明石市':
                raise SourceRetry('サイトの応答待ち')
            return page(url)
        result = t.review(self.history, NOW, OWN, ALLOWED, self.judge({'codex':[point()]}), regional=True, fetch=fetch)
        self.assertEqual(result['counts']['read'],2)
        self.assertFalse(t.settled(result))
        self.assertIn('明石市', t.shortage(result))
        self.assertFalse(result['points'])
        self.assertFalse(t.regions_verified(result))

    def test_daily_prefecture_and_city_are_refetched_once_per_day_even_without_manual_urls(self):
        self.forget()
        self.review(self.judge())
        reads = []
        def fetch(url):
            reads.append(url)
            return {**page(url), 'outline': {**page(url)['outline'], 'devtools': {'h1': 1}}}
        def run(day):
            return t.review(self.history, day, OWN, ALLOWED, self.judge({'codex':[point()]}), regional=True, fetch=fetch)
        result = run(NOW)
        self.assertTrue(result['complete'])
        self.assertEqual(result['counts']['judged'],4)
        self.assertEqual({s['area'] for s in result['sites']}, {'兵庫県','明石市'})
        self.assertTrue(all(s['devtools']['h1'] == 1 for s in result['sites']))
        self.assertEqual(result,run(NOW))
        self.assertEqual(len(reads),4)
        self.assertEqual(self.prompts[-1][1]['sites'][0]['id'],'s1')
        self.assertTrue(run(NOW+timedelta(days=1))['complete'])
        self.assertEqual(reads[:4],reads[4:])
        self.assertEqual(t.summary(self.history, NOW.date())['requested'],4)

    def test_day_without_chosen_pages_reads_nothing_and_only_checks_open_points(self):
        self.review(self.judge({'codex': [point()]}))
        self.prompts.clear()
        def closed(*_):
            raise AssertionError('他社のページを読まない')
        result = self.review(self.judge(), now=NOW + timedelta(days=1), fetch=closed)
        self.assertEqual((result['requested'], result['sites'], result['complete'], t.shortage(result)), (0, [], True, ''))
        (name, data), = self.prompts
        self.assertEqual((name, data['points'], [row['id'] for row in data['open']]), ('review', [], ['20261224-1']))
        # 管理画面には、最後に読めた日の分析を残す。
        self.assertEqual(t.summary(self.history, NOW.date() + timedelta(days=1))['date'], '2026-12-24')

    def test_only_points_supported_by_both_and_own_text_are_kept(self):
        proposed = {'codex': [point(), point('補助金を案内する', quote=OTHER), point('月額の料金を添える'), point('4件目')],
                    'claude': [point('地域を伝える'), point('トップの補足', path='/'), point('片方だけが賛成')]}
        self.assertEqual(t.proposals({'codex': {'points': [point(path='/other/')]}, 'claude': {'points': [point('')]}}, [], {'/': FACT}, ALLOWED, {}), [])
        def verdict(name, row):
            if row['change'] == '地域を伝える':
                return {'same_as': '20261224-1'}
            return {'fit': name == 'codex'} if row['change'] == '片方だけが賛成' else {}
        result = self.review(self.judge(proposed, verdict))
        self.assertEqual([(row['change'], row['field'], row['state']) for row in result['points']],
                         [('訪問できる地域を伝える', 'intro', 'fit'), ('地域を伝える', 'intro', 'duplicate'), ('トップの補足', 'site', 'fit'), ('片方だけが賛成', 'intro', 'disputed')])
        self.assertEqual(result['points'][0]['sites'], ['s1'])
        self.assertNotIn('author', self.prompts[1][1]['points'][0])
        self.assertEqual([row['id'] for row in t.points_for(self.history, '/services/', NOW.date())], ['20261224-1'])
        self.assertEqual(t.points_for(self.history, '/', NOW.date()), [])
        self.assertEqual(t.pointed_paths(self.history, NOW.date()), {'/services/'})
        shown = t.summary(self.history, NOW.date())
        self.assertEqual((len(shown['open']), len(shown['dropped'])), (2, 1))
        self.assertEqual(shown['open'][-1]['sites'], ['https://other1.example/p1'])

    def test_fabricated_support_is_not_kept(self):
        result = self.review(self.judge({'codex': [point()]}, lambda name, row: {'quote': OTHER} if name == 'claude' else {}))
        self.assertEqual(result['points'][0]['state'], 'disputed')
        # 採用しなかった提案も翌日の資料に入れ、同じ提案を繰り返させない。
        self.choose([11], NOW + timedelta(hours=1))
        self.review(self.judge(), now=NOW + timedelta(days=1))
        self.assertEqual(self.prompts[-1][1]['past'], [{'path': '/services/', 'change': '訪問できる地域を伝える', 'state': 'disputed'}])

    def test_finished_once_a_day_and_failed_review_resumes_without_reading_again(self):
        good = self.judge({'codex': [point()]})
        def broken(where, prompt, schema):
            if where.name == 'review':
                raise ValueError('回答不正')
            return good(where, prompt, schema)
        with self.assertRaises(ValueError):
            self.review(broken)
        self.assertEqual(t.summary(self.history, NOW.date()), {})
        def closed(*_):
            raise AssertionError('読み直さない')
        first = self.review(good, fetch=closed)
        self.assertEqual([row['state'] for row in first['points']], ['fit'])
        self.assertEqual(self.review(closed, fetch=closed), first)

    def test_short_day_stays_open_and_the_next_round_reads_only_the_rest(self):
        down = {'/p2', '/p3'}
        read = []
        def fetch(url):
            read.append(url)
            if any(url.endswith(name) for name in down):
                raise SourceRetry('混雑')
            return page(url)
        first = self.review(self.judge({'codex': [point()]}), fetch=fetch)
        self.assertEqual((len(first['sites']), first['complete']), (8, False))
        self.assertIn('10件のうち8件を読んだ。読めなかった2件の理由: 混雑', t.shortage(first))
        def opened(now=NOW):
            return {row['key']: row for row in open_items.update(self.history, now)['open']}
        row = opened()['top-pages:2026-12-24']
        self.assertEqual((row['reason_code'], row['detail']), ('incomplete', t.shortage(first)))
        # 何も読めなかった回は、AIを動かさず件数と理由だけを新しくする。
        read.clear()
        def unused(*_):
            raise AssertionError('新しいページがない回はAIを動かさない')
        self.assertEqual(self.review(unused, fetch=fetch)['sites'], first['sites'])
        self.assertEqual(sorted(url[-3:] for url in read), ['/p2', '/p3'])
        down.clear()
        read.clear()
        self.prompts.clear()
        second = self.review(self.judge({'claude': [point('別の点', field='description')]}), fetch=fetch)
        self.assertEqual(sorted(url[-3:] for url in read), ['/p2', '/p3'])
        self.assertEqual([len(data['sites']) for name, data in self.prompts if name == 'propose'], [2])
        self.assertEqual((len(second['sites']), second['complete'], second['unread']), (10, True, []))
        self.assertEqual(len({row['id'] for row in second['sites']}), 10)
        # 先に決めた点のIDは変えず、追加の点だけに新しいIDを付ける。
        self.assertEqual([(row['id'], row['change']) for row in second['points']],
                         [('20261224-1', '訪問できる地域を伝える'), ('20261224-2', '別の点')])
        self.assertNotIn('top-pages:2026-12-24', opened())
        self.assertEqual(self.review(unused, fetch=unused), second)

    def test_only_refusals_by_the_sites_settle_a_short_day(self):
        for reason, finished in (('robots.txtで取得が認められていません', True), ('HTTP 403 のため原文を確認できません', True),
                                 ('HTTP 404 のため原文を確認できません', False)):
            with self.subTest(reason=reason):
                for name in ('2026-12-24.json', 'reviews/2026-12-24/draft.json'):
                    (t.folder(self.history) / name).unlink(missing_ok=True)
                def fetch(url):
                    if url.endswith('/p2'):
                        raise SourceUnavailable(reason)
                    return page(url)
                result = self.review(self.judge(), fetch=fetch)
                self.assertEqual((len(result['sites']), result['complete']), (9, finished))
                self.assertEqual(result['counts'], {'read': 9, 'judged': 9, 'refused': int(finished), 'failed': int(not finished)})
                self.assertEqual(reason in t.summary(self.history, NOW.date())['shortage'], not finished)
                self.assertEqual(open_items._resolution(self.history, 'top-pages:2026-12-24', NOW), 'done' if finished else 'missed')

    def test_pages_refused_by_every_site_finish_without_ai_and_are_not_read_again(self):
        self.forget()
        self.choose([1, 2])
        def refused(url):
            raise SourceUnavailable('HTTP 403 のため原文を確認できません')
        def unused(*_):
            raise AssertionError('読めたページがない回はAIを動かさない')
        result = self.review(unused, fetch=refused)
        self.assertEqual((result['sites'], len(result['unread']), result['complete']), ([], 2, True))
        self.assertEqual(self.review(unused, fetch=unused), result)

    def misquoting(self, bad):
        """bad にあるAIとページの引用だけを、原文にない文にする。"""
        def run(where, prompt, schema):
            answers = self.judge({'codex': [point()]})(where, prompt, schema)
            for name in t.REVIEWERS:
                answers[name] = {**answers[name], **({'sites': [{**row, 'quote': '原文にない説明の抜粋です'} if (name, row['id']) in bad else row for row in answers[name]['sites']]}
                                                     if 'sites' in answers[name] else {})}
            return answers
        return run

    def test_page_without_a_real_quote_is_read_again_from_the_copy_once(self):
        def ledger(now=NOW):
            return {row['key']: row for row in open_items.update(self.history, now)['open']}
        def closed(*_):
            raise AssertionError('読み直さない')
        key = 'top-pages:2026-12-24'
        for again, count, resolution in (((), 10, 'done'), ((('claude', 's3'),), 9, 'unjudged')):
            with self.subTest(again=again):
                for name in ('2026-12-24.json', 'reviews/2026-12-24/draft.json'):
                    (t.folder(self.history) / name).unlink(missing_ok=True)
                first = self.review(self.misquoting({('codex', 's2'), ('claude', 's3')} if not again else {('claude', 's3')}))
                self.assertEqual((first['counts']['read'], first['counts']['judged'], first['complete']), (10, 9 if again else 8, False))
                row = ledger()[key]
                self.assertIn('other3.example: Claude Codeの引用を原文で確かめられない', row['detail'])
                self.assertIn('判断がそろわないページだけ', row['next_action'])
                self.prompts.clear()
                second = self.review(self.misquoting(set(again)), now=NOW + timedelta(minutes=30), fetch=closed)
                # そろわないページだけを渡し、反映点は作り直さない。
                (_, data), = self.prompts
                self.assertEqual([site['id'] for site in data['sites']], ['s3'] if again else ['s2', 's3'])
                self.assertIn('神戸の中小企業', data['sites'][0]['text'])
                self.assertEqual((second['counts']['judged'], second['complete'], second['points']), (count, True, first['points']))
                self.assertNotIn(key, ledger())
                self.assertEqual(next(row['resolution'] for row in open_items.load(self.history)['resolved'] if row['key'] == key), resolution)
                self.assertEqual(self.review(closed, now=NOW + timedelta(hours=1), fetch=closed), second)
        shown = t.summary(self.history, NOW.date())
        self.assertIn('読めた10件のうち1件は、判断できなかった', shown['unjudged'])
        self.assertIn('other3.example', shown['unjudged'])

    def test_short_day_repeats_the_analysis_before_reading_the_rest(self):
        down = {'/p9', '/p10'}
        def fetch(url):
            if any(url.endswith(name) for name in down):
                raise SourceRetry('混雑')
            return page(url)
        self.assertEqual(self.review(self.misquoting({('codex', 's1')}), fetch=fetch)['counts']['judged'], 7)
        down.clear()
        # 分析し直しが終わらない回は、試したことにしない。
        def unavailable(*_):
            raise ValueError('回答なし')
        with self.assertRaises(ValueError):
            self.review(unavailable, fetch=fetch)
        self.prompts.clear()
        result = self.review(self.misquoting({('claude', 's10')}), fetch=fetch)
        self.assertEqual([[site['id'] for site in data['sites']] for name, data in self.prompts if 'sites' in data], [['s1'], ['s9', 's10']])
        self.assertEqual((result['counts']['read'], result['counts']['judged'], result['complete']), (10, 9, False))
        # 写しが残っていないページは、判断できなかったものとして終える。
        (t.folder(self.history) / 'reviews/2026-12-24/pages.json').unlink()
        self.assertTrue(self.review(unavailable, fetch=unavailable)['complete'])

    def test_records_without_the_number_of_judged_pages_are_read_as_before(self):
        write_json(self.make('top-pages/2026-12-24.json'), {'date': '2026-12-24', 'analyzed_at': NOW.isoformat(), 'unread': [], 'points': [], 'complete': True,
                                                              'counts': {'read': 10, 'refused': 0, 'failed': 0, 'substituted': 0},
                                                              'sites': [{'id': f's{n}', 'url': f'https://other{n}.example/', 'observations': 9, 'strengths': {}} for n in range(10)]})
        shown = t.summary(self.history, NOW.date())
        self.assertEqual((shown['complete'], shown['unjudged']), (True, ''))
        self.assertNotIn('top-pages:2026-12-24', {row['key'] for row in open_items.update(self.history, NOW)['open']})
        self.assertEqual(open_items._resolution(self.history, 'top-pages:2026-12-24', NOW), 'done')

    def test_page_missing_from_one_answer_is_not_treated_as_analyzed(self):
        def partial(where, prompt, schema):
            answers = self.judge()(where, prompt, schema)
            answers['claude']['sites'].pop()
            return answers
        with self.assertRaisesRegex(ValueError, 'そろっていません'):
            self.review(partial)
        self.assertFalse(t.finished(t.on(self.history, NOW.date())))
        self.assertTrue(self.review(self.judge())['complete'])

    def test_copy_points_become_candidates_and_structure_points_stay_open(self):
        self.review(self.judge({'codex': [point(), point('見出しを分ける', field='site')]}))
        signals = t.signals(self.history, NOW.date())
        self.assertEqual([(row['scope'], row['path'], row['field'], row['point_id']) for row in signals], [('top-page', '/services/', 'intro', '20261224-1')])
        row = next(row for row in open_items.update(self.history, NOW)['open'] if row['key'] == 'top-point:20261224-2')
        self.assertEqual((row['owner'], row['next_action']), ('manual', '改修が必要。サイトの改修で反映する'))
        # 反映点から作った改善が途中のときも、台帳では反映点の1件にまとめる。
        write_json(self.make('improvements/2026-12-24-19/status.json'), {'status': 'failed', 'recommendation_id': 'top-point-20261224-1', 'path': '/services/',
                                                                      'recorded_at': NOW.isoformat()})
        keys = {row['key'] for row in open_items.update(self.history, NOW)['open']}
        self.assertIn('top-point:20261224-1', keys)
        self.assertNotIn('improvement:top-point-20261224-1', keys)
        # 公開されずに終わった変更の点は、もう一度候補に戻す。
        self.improvement('2026-12-24-19', 'updated', used=['20261224-1'])
        self.assertEqual(t.signals(self.history, NOW.date()), [])
        write_json(self.make('releases/2026-12-24-19-daily.json'), {'status': 'pending', 'resolution': {'status': 'no_unpublished_changes'}})
        self.assertEqual(len(t.signals(self.history, NOW.date())), 1)

    def test_body_points_name_one_published_sentence_and_the_rest_stay_open(self):
        text, place, target = '同じ作業を毎日繰り返している', 'services.workflows.scenarios.0', '/services/workflows/'
        site = self.make('site.json')
        service = {'slug': 'workflows', 'scenarios': [text, 'まだページに載っていない案内'], 'concern': text, 'price': '月額5万円'}
        write_json(site, {'services': [service]})
        self.enterContext(patch.object(t, 'SITE_DATA', site))
        body = lambda change, where, path=target: {**point(change, path=path, field='body'), 'place': where}
        # 複数のページに載る文は、1ページの照合では公開済みと確かめられないため、改修が必要な点として残す。
        proposed = {'codex': [body('困りごとを具体的にする', place), body('複数のページに載る文', 'services.workflows.concern', '/services/'), body('別のページ', place, '/')],
                    'claude': [body('載っていない文', 'services.workflows.scenarios.1'), point('題名を変える', field='owner'), body('月額の費用を加える', place)]}
        own = {**OWN, '/services/': {'title': 'サービス', 'content': [FACT, text]}, target: {'title': '業務の仕組み化', 'content': [FACT, text]}}
        t.review(self.history, NOW, own, [*ALLOWED, target], self.judge(proposed), fetch=page)
        shown = {row['path']: row['body_texts'] for row in self.prompts[0][1]['own']}
        self.assertEqual(shown, {'/': {}, '/services/': {}, target: {place: text}})
        self.assertEqual([(row['change'], row['field']) for row in t.points(self.history, NOW.date())],
                         [('困りごとを具体的にする', 'body'), ('複数のページに載る文', 'site'), ('別のページ', 'site'), ('載っていない文', 'site'), ('題名を変える', 'owner')])
        # 本文の点は1か所ずつ別の改善にし、説明文の改善には混ぜない。
        signal, = t.signals(self.history, NOW.date())
        self.assertEqual((signal['field'], signal['place'], signal['current'], signal['point_id']), ('body', place, text, '20261224-1'))
        self.assertEqual((t.points_for(self.history, target, NOW.date()), t.pointed_paths(self.history, NOW.date())), ([], set()))
        rows = {row['key']: (row['owner'], row['next_action']) for row in open_items.update(self.history, NOW)['open']}
        self.assertEqual(rows['top-point:20261224-1'], ('auto', '次の改善で、本文・途中の見出しに反映する'))
        self.assertEqual(rows['top-point:20261224-2'][0], 'manual')
        self.assertEqual(rows['top-point:20261224-5'], ('owner', '本人の確認が必要。題名・料金・実績などを変えてよいかを決める'))
        # 決めた後に対象の文が変わったら、別の文を書き換えず、改修が必要な点として残す。
        write_json(site, {'services': [{**service, 'scenarios': ['毎日の集計に時間がかかる']}]})
        self.assertEqual(t.signals(self.history, NOW.date()), [])
        self.assertEqual(t.open_points(self.history, NOW.date())[0]['field'], 'site')

    def make(self, name):
        path = self.history / name
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def test_missing_verdict_is_not_treated_as_a_decision(self):
        def partial(where, prompt, schema):
            answers = self.judge({'codex': [point()]})(where, prompt, schema)
            if where.name == 'review':
                answers['claude']['points'] = []
            return answers
        with self.assertRaises(ValueError):
            self.review(partial)
        self.assertEqual(t.records(self.history, NOW.date()), [])

    def test_point_stays_until_published_or_declined(self):
        self.review(self.judge({'codex': [point()]}))
        self.assertEqual(self.state(), ['waiting'])
        self.improvement('2026-12-24-19', 'skipped')
        self.assertEqual(self.state(), ['waiting'])
        self.improvement('2026-12-25-07', 'updated', used=['20261224-1'])
        self.assertEqual(self.state(), ['publishing'])
        self.assertEqual(t.points_for(self.history, '/services/', NOW.date()), [])
        self.improvement('2026-12-25-07', 'updated', used=['20261224-1'], released='published')
        self.assertEqual(self.state(), ['applied'])
        # 本番と照合した日時がない公開記録は、HPに反映したことにしない。
        write_json(self.history / 'releases/2026-12-25-07-daily.json', {'status': 'published'})
        self.assertEqual(self.state(), ['publishing'])
        self.improvement('2026-12-25-07', 'updated')
        self.assertEqual(self.state(), ['declined'])

    def test_point_used_in_a_sentence_waiting_for_the_owner_is_not_offered_again(self):
        self.review(self.judge({'codex': [point()]}))
        self.improvement('2026-12-25-07', 'pending', used=['20261224-1'])
        self.assertEqual(self.state(), ['asking'])
        self.assertEqual(t.points_for(self.history, '/services/', NOW.date()), [])
        item = {row['key']: row for row in open_items.update(self.history, NOW)['open']}['top-point:20261224-1']
        self.assertEqual((item['owner'], item['reason_code']), ('wait', 'asking'))
        # 使わずに判断待ちで終わった回は、検討した回数に数えない。
        for name in ('2026-12-25-07', '2026-12-25-13', '2026-12-25-19'):
            self.improvement(name, 'pending')
        self.assertEqual(self.state(), ['waiting'])

    def test_next_day_closes_only_what_both_find_on_the_page(self):
        self.review(self.judge({'codex': [point(field='site')]}))
        tomorrow = NOW + timedelta(days=1)
        for number, (opened, expected) in enumerate((
                (lambda name: {'state': 'settled', 'quote': FACT} if name == 'codex' else {}, 'waiting'),
                (lambda name: {'state': 'settled', 'quote': OTHER}, 'waiting'),
                (lambda name: {'state': 'settled', 'quote': FACT}, 'settled'))):
            with self.subTest(expected=expected, number=number):
                day = tomorrow + timedelta(days=number)
                self.review(self.judge(opened=opened), now=day)
                self.assertEqual([row['state'] for row in t.points(self.history, day.date())], [expected])

    def test_ledger_keeps_the_analysis_and_points_until_confirmed(self):
        keys = lambda now: {row['key'] for row in open_items.update(self.history, now)['open'] if row['key'].startswith('top-')}
        self.assertEqual(keys(NOW), {'top-pages:2026-12-24'})
        self.review(self.judge({'codex': [point()]}))
        self.assertEqual(keys(NOW), {'top-point:20261224-1'})
        self.assertEqual(keys(NOW + timedelta(days=1)), {'top-pages:2026-12-25', 'top-point:20261224-1'})
        self.improvement('2026-12-25-07', 'updated', used=['20261224-1'], released='published')
        self.assertEqual(keys(NOW + timedelta(days=2)), {'top-pages:2026-12-26'})
        resolved = {row['key']: row['resolution'] for row in open_items.load(self.history)['resolved']}
        self.assertEqual({key: resolved[key] for key in ('top-pages:2026-12-24', 'top-pages:2026-12-25', 'top-point:20261224-1')},
                         {'top-pages:2026-12-24': 'done', 'top-pages:2026-12-25': 'missed', 'top-point:20261224-1': 'done'})

    def test_page_with_waiting_points_is_selected_after_consultation_regression(self):
        target = lambda name, path, scope='aio': {'id': name, 'path': path, 'scope': scope, 'question_id': None, 'source': {}}
        rows = [target('a', '/services/training/'), target('b', '/services/')]
        chosen = lambda found, **extra: select_improvement(found, {}, (), NOW.date(), **extra)
        self.assertEqual(chosen(rows)[0]['id'], 'a')
        found, reason = chosen(rows, pointed={'/services/'})
        self.assertEqual((found['id'], reason['top_page_points']), ('b', True))
        self.assertEqual(chosen([*rows, target('cta', '/', 'ga4')], pointed={'/services/'})[0]['id'], 'cta')


if __name__ == '__main__':
    unittest.main()
