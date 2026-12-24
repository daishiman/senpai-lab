from datetime import date, datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import competitor_review as c
from aio_competitor import CATEGORIES, valid_competitor_review
from aio_quality import evaluate, source_identity
from aio_quality_review import apply_recorded_review
from monitor_common import JST
from public_source import SourceRefused, SourceRetry, SourceUnavailable


ORIGIN = 'https://senpai-lab.com'
NOW = datetime(2026, 12, 24, 13, 30, tzinfo=JST)
URLS = [f'https://other{number}.example/service' for number in range(20)]
TEXT = '他社の支援サービス\n中小企業向けの業務支援を提供しています。月額5万円から利用できます。'
PAGES = {path: {'title': path, 'content': 'AI業務効率化を支援します。', 'faq': {}} for path in ('/', '/services/', '/services/workflows/')}


def observation(number, url):
    raw = {'AI': 'codex', '質問ID': 'Q309', '質問': '中小企業向けAI業務支援の候補を比較してください。', '取得状態': '取得成功',
           '検索状態': '確認済み', '回答': f'候補{number}です。\n1. 他社の支援サービス\n{url}'}
    return {'kind': 'ai', 'answer': raw['回答'], 'quality': evaluate(raw, ORIGIN)}


def cycle_for(rows, urls):
    queue = []
    for row, url in zip(rows, urls):
        context = {'provider': 'codex', 'query': '中小企業向けAI業務支援', 'target_path': '/services/workflows/',
                   'observation_id': row['quality']['observation_id'], 'review_reason': 'unreviewed'}
        queue.append({'source_id': source_identity(url)['source_id'], 'url': url, 'pending_contexts': [context], 'query_removed': False,
                      'observations': 1, 'citation_observations': 1, 'best_web_position': None, 'best_ai_candidate_position': len(queue) + 1})
    return {'competitor_review_queue': queue[:12], 'competitor_candidates': queue}


def same(data, *, categories=True, adopt=True):
    return {'sources': [{'n': source['n'], 'categories': [{'name': name, 'agree': categories, 'reason': '同じ対象'} for name in source['categories']],
                         'adopt_agree': adopt and bool(source['adopt']), 'adopt_reason': '同じ不足'} for source in data['sources']]}


def answer(prompt, *, quote='中小企業向けの業務支援', status='verified', present=True, adopt=('', '', ''), basis='月額5万円から利用できます'):
    data = json.loads(prompt.partition('DATA:\n')[2])
    if prompt.startswith(c.AGREEMENT_PROMPT):
        return same(data)
    return {'sources': [{'n': source['n'], 'categories': {name: {
        'quote': quote if name == 'audience_use' else '', 'finding': '中小企業向け' if name == 'audience_use' else '',
        'own': '自社も中小企業向け', 'own_present': present} for name in CATEGORIES},
        'observations': [{'observation_id': row['observation_id'], 'status': status, 'quote': basis, 'reason': '対象が一致'} for row in source['observations']],
        'adopt': dict(zip(('path', 'missing', 'change', 'own_quote'), (*adopt, 'AI業務効率化を支援します')[:4] if adopt[0] else ('',) * 4))} for source in data['sources']]}


class CompetitorReviewTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.history = Path(tmp.name)
        self.folder = self.history / 'competitor-reviews/2026-12-24/13'
        self.calls = 0

    def round(self, count=1, *, codex=None, claude=None, fetch=None, folder=None, judge=None):
        urls = URLS[:count]
        self.rows = [observation(number, url) for number, url in enumerate(urls)]

        def both(where, prompt, schema):
            self.calls += 1
            return {'codex': answer(prompt, **(codex or {})), 'claude': answer(prompt, **(claude or {}))}
        return c.review_round(self.history, NOW, cycle_for(self.rows, urls), self.rows, PAGES, judge or both, folder or self.folder,
                              fetch=fetch or (lambda url: {'url': url, 'text': TEXT}))

    def ledger(self):
        return json.loads((self.history / 'competitor-reviews/attempts.json').read_text())

    def recorded(self, number=0):
        return apply_recorded_review(self.history, self.rows[number]['quality'])

    def test_agreed_quotes_are_confirmed_and_saved_to_the_observation(self):
        result = self.round()
        entry = result['sources'][0]
        self.assertTrue(valid_competitor_review({'categories': entry['categories']}))
        self.assertEqual(entry['categories']['audience_use']['status'], 'confirmed')
        self.assertEqual(entry['categories']['audience_use']['action'], 'already_present')
        self.assertEqual(entry['categories']['expertise']['status'], 'unknown')
        self.assertEqual(entry['observations'][0]['status'], 'verified')
        source = next(row for row in self.recorded()['source_urls'] if row['url'] == URLS[0])
        self.assertEqual(source['verification'], 'verified')
        self.assertIn('Claude Code: verified', entry['observations'][0]['reason'])
        self.assertIn(TEXT, json.loads((self.folder / 'sources.json').read_text())[0]['text'])

    def test_invented_quote_or_disagreement_stays_unconfirmed(self):
        result = self.round(claude={'quote': '原文にない実績の記載です', 'status': 'mismatch'})
        entry = result['sources'][0]
        self.assertEqual(entry['categories']['audience_use']['status'], 'unknown')
        self.assertEqual(entry['observations'][0]['status'], 'unconfirmed')
        self.assertFalse(c.quoted('短い', '短い説明'))
        self.assertTrue(c.quoted('月額５万円 から利用', TEXT))

    def test_observation_needs_a_real_quote_for_every_conclusion(self):
        for number, (status, codex, claude, expected) in enumerate((('verified', '', '', 'unconfirmed'), ('mismatch', '原文にない説明です', '原文にない説明です', 'unconfirmed'),
                                                                   ('verified', '月額5万円から利用できます', '', 'unconfirmed'), ('mismatch', '月額5万円から利用できます', '中小企業向けの業務支援', 'mismatch'))):
            with self.subTest(number):
                result = self.round(codex={'status': status, 'basis': codex}, claude={'status': status, 'basis': claude}, folder=self.folder.with_name(f'q{number}'))
                self.assertEqual(result['sources'][0]['observations'][0]['status'], expected)
                self.assertEqual('判定を使わない' in result['sources'][0]['observations'][0]['reason'], expected == 'unconfirmed')

    def test_adoption_needs_a_category_confirmed_in_the_source(self):
        idea = ('/services/workflows/', '対象の説明', '冒頭で対象を示す')
        self.assertEqual(self.round(codex={'adopt': idea, 'quote': ''}, claude={'adopt': idea, 'quote': ''})['adoptions'], [])
        self.assertEqual(self.calls, 1)

        def judge(where, prompt, schema):
            if where.name != 'agreement':
                return {name: answer(prompt, adopt=idea) for name in c.REVIEWERS}
            data = json.loads(prompt.partition('DATA:\n')[2])
            return {name: same(data, categories=False) for name in c.REVIEWERS}
        self.assertEqual(self.round(judge=judge, folder=self.folder.with_name('19'))['adoptions'], [])

    def test_refused_addresses_do_not_prove_the_connection_works(self):
        def fetch(url):
            if url == URLS[0]:
                raise SourceRefused('公開ページのURLではない')
            raise SourceRetry('通信を確認できません')
        for number in range(c.FETCH_ATTEMPTS + 1):
            result = self.round(2, fetch=fetch, folder=self.folder.with_name(f'r{number}'))
            self.assertEqual([row['url'] for row in result['unavailable']], [URLS[0]])
        self.assertEqual([entry['failures'] for entry in self.ledger().values()], [0])

    def test_every_observation_of_one_source_gets_a_turn(self):
        self.rows = [observation(number, URLS[0]) for number in range(16)]
        cycle = cycle_for(self.rows, [URLS[0]] * 16)
        entry = {**cycle['competitor_candidates'][0], 'pending_contexts': [row['pending_contexts'][0] for row in cycle['competitor_candidates']]}
        asked = []

        def unanswered(where, prompt, schema):
            asked.append([row['observation_id'] for row in json.loads(prompt.partition('DATA:\n')[2])['sources'][0]['observations']])
            return {name: {'sources': []} for name in c.REVIEWERS}

        def offline(url):
            raise SourceRetry('通信を確認できません')
        for number, fetch in enumerate((None, offline, None, None)):
            c.review_round(self.history, NOW, {'competitor_candidates': [entry]}, self.rows, PAGES, unanswered, self.folder.with_name(f'o{number}'),
                           fetch=fetch or (lambda url: {'url': url, 'text': TEXT}))
        self.assertEqual([len(ids) for ids in asked], [c.CONTEXT_LIMIT] * 3)
        self.assertEqual(len({identifier for ids in asked for identifier in ids}), 16)

    def test_same_round_is_not_judged_twice(self):
        first = self.round()
        self.assertEqual(self.round(), json.loads(json.dumps(first)))
        self.assertEqual(self.calls, 2)

    def test_a_missing_judgment_leaves_the_source_for_the_next_round(self):
        def judge(where, prompt, schema):
            return {'codex': answer(prompt), 'claude': {'sources': []}}
        self.assertEqual(self.round(judge=judge)['sources'], [])
        self.assertFalse((self.history / 'aio' / 'reviews').exists())

        def failed(where, prompt, schema):
            raise ValueError('片方のAIを利用できません')
        other = self.folder.with_name('19')
        with self.assertRaises(ValueError):
            self.round(judge=failed, folder=other)
        self.assertFalse((other / 'result.json').exists())

    def test_limit_and_unavailable_source_do_not_ask_ai_about_missing_text(self):
        def fetch(url):
            if url == URLS[0]:
                raise SourceUnavailable('HTTP 403 のため原文を確認できません')
            return {'url': url, 'text': TEXT}
        result = self.round(6, fetch=fetch)
        self.assertEqual(len(result['sources']), c.SOURCE_LIMIT)
        self.assertEqual([row['url'] for row in result['unavailable']], [URLS[0]])
        self.assertIn('403', result['unavailable'][0]['observations'][0]['reason'])
        self.assertNotIn(URLS[0], [row['url'] for row in json.loads((self.folder / 'sources.json').read_text())])

    def test_retry_is_counted_only_when_other_sites_respond(self):
        def offline(url):
            raise SourceRetry('通信を確認できません')
        for number in range(4):
            result = self.round(2, fetch=offline, folder=self.folder.with_name(f'offline{number}'))
            self.assertEqual((len(result['retry']), result['unavailable']), (2, []))
        self.assertEqual([entry['failures'] for entry in self.ledger().values()], [0, 0])
        self.assertEqual(self.calls, 0)

        def partly(url):
            if url == URLS[0]:
                raise SourceRetry('HTTP 503')
            return {'url': url, 'text': TEXT}
        for number in range(c.FETCH_ATTEMPTS):
            result = self.round(2, fetch=partly, folder=self.folder.with_name(f'partly{number}'))
        self.assertIn('3回試して', result['unavailable'][0]['unavailable'])
        self.assertEqual(self.ledger(), {})

    def test_adoption_needs_support_in_own_public_text_from_both(self):
        idea = ('/services/workflows/', '補助金の案内', '補助金の説明を足す')
        for number, quote in enumerate(('補助金の申請を支援します', '')):
            with self.subTest(quote):
                folder = self.folder.with_name(f'support{number}')
                self.assertEqual(self.round(codex={'adopt': idea}, claude={'adopt': (*idea, quote)}, folder=folder)['adoptions'], [])

    def test_adoption_needs_the_same_public_page_from_both(self):
        idea = ('/services/workflows/', '対象の説明', '冒頭で対象を示す')
        result = self.round(codex={'adopt': idea}, claude={'adopt': idea})
        self.assertEqual(result['adoptions'][0]['path'], '/services/workflows/')
        found = c.adoptions_for(self.history, '/services/workflows/', date(2026, 12, 25))
        self.assertEqual(found[0]['suggestions']['claude']['missing'], '対象の説明')
        self.assertEqual(c.adoptions_for(self.history, '/', date(2026, 12, 25)), [])
        self.assertEqual(c.adoptions_for(self.history, '/services/workflows/', date(2027, 1, 20)), [])
        for other in (('/', '不足', '案'), ('/services/workflows/', '', '案'), ('', '', '')):
            with self.subTest(other):
                folder = self.folder.with_name('x' + str(abs(hash(other))))
                self.assertEqual(self.round(codex={'adopt': idea}, claude={'adopt': other}, folder=folder)['adoptions'], [])

    def test_different_conclusions_with_real_quotes_are_not_confirmed(self):
        idea = ('/services/workflows/', '対象の説明', '冒頭で対象を示す')
        for number, (left, right) in enumerate((({}, {'categories': False, 'adopt': False}), ({'categories': False, 'adopt': False}, {}))):
            asked = []

            def judge(where, prompt, schema):
                asked.append(where.name)
                if where.name != 'agreement':
                    return {name: answer(prompt, adopt=idea) for name in c.REVIEWERS}
                data = json.loads(prompt.partition('DATA:\n')[2])
                self.assertEqual(list(data['sources'][0]['categories']), ['audience_use'])
                return {'codex': same(data, **left), 'claude': same(data, **right)}
            with self.subTest(number):
                result = self.round(judge=judge, folder=self.folder.with_name(f'different{number}'))
                self.assertEqual(asked, [f'different{number}', 'agreement'])
                self.assertEqual(result['sources'][0]['categories']['audience_use']['status'], 'unknown')
                self.assertEqual(result['sources'][0]['observations'][0]['status'], 'verified')
                self.assertEqual(result['adoptions'], [])

    def test_both_conclusions_are_kept_in_the_summary(self):
        entry = self.round()['sources'][0]['categories']['audience_use']
        self.assertEqual(entry['public_summary'], 'Codex: 中小企業向け ／ Claude Code: 中小企業向け')
        self.assertLessEqual(sum(len(name) for name in c.LABELS.values()) + 2 * c.SUMMARY + 8, 240)

    def test_no_supported_quote_skips_the_agreement_question(self):
        self.round(codex={'quote': ''})
        self.assertEqual(self.calls, 1)

    def test_missing_observation_judgment_is_left_for_the_next_round(self):
        def judge(where, prompt, schema):
            found = {name: answer(prompt) for name in c.REVIEWERS}
            if where.name != 'agreement':
                found['claude']['sources'][0]['observations'] = []
            return found
        result = self.round(judge=judge)
        self.assertEqual((result['sources'], result['adoptions']), ([], []))
        self.assertFalse((self.history / 'aio' / 'reviews').exists())

    def test_queries_in_addresses_are_not_sent_to_ai(self):
        address = 'https://other.example/service?utm_source=openai&ref=abc#part'
        self.assertEqual(c.shown(address), 'https://other.example/service')
        row = {'kind': 'ai', 'answer': f'候補\n出典 {address}）とhttps://other.example/plain です'}
        text = c.excerpt(row, address, TEXT)
        self.assertNotIn('utm_source', text)
        self.assertNotIn('#part', text)
        self.assertIn('https://other.example/service）とhttps://other.example/plain', text)

    def test_failing_sites_do_not_block_the_remaining_sources(self):
        with patch.object(c, 'FETCH_LIMIT', 3):
            def fetch(url):
                if url in URLS[:3]:
                    raise SourceRetry('HTTP 503', reached=True)
                return {'url': url, 'text': TEXT}
            first = self.round(5, fetch=fetch, folder=self.folder.with_name('a'))
            self.assertEqual((len(first['retry']), first['sources']), (3, []))
            second = self.round(5, fetch=fetch, folder=self.folder.with_name('b'))
            self.assertEqual([row['url'] for row in second['sources']], URLS[3:5])
        # 相手が混雑の応答を返し続けた場合は、他に届いた相手がなくても回数に数える。
        last = self.round(1, fetch=fetch, folder=self.folder.with_name('c'))
        self.assertIn('3回試して', last['unavailable'][0]['unavailable'])

    def test_unanswered_agreement_is_left_for_the_next_round(self):
        def without_source(data):
            return {'sources': []}

        def without_category(data):
            found = same(data)
            found['sources'][0]['categories'] = []
            return found

        def contradicting(data):
            found = same(data)
            found['sources'] += same(data, categories=False)['sources']
            return found
        for incomplete in (without_source, without_category, contradicting):
            def judge(where, prompt, schema):
                if where.name != 'agreement':
                    return {name: answer(prompt) for name in c.REVIEWERS}
                data = json.loads(prompt.partition('DATA:\n')[2])
                return {'codex': same(data), 'claude': incomplete(data)}
            with self.subTest(incomplete.__name__):
                result = self.round(judge=judge, folder=self.folder.with_name(incomplete.__name__))
                self.assertEqual((result['sources'], result['adoptions']), ([], []))
                self.assertFalse((self.history / 'aio' / 'reviews').exists())
                self.assertEqual(len(self.ledger()), 1)

    def test_contradicting_duplicates_are_not_used(self):
        rows = [{'n': 0, 'x': 1}, {'n': 0, 'x': 1}, {'n': 1, 'x': 1}, {'n': 1, 'x': 2}]
        self.assertEqual(c.answers_by(rows, 'n'), {0: {'n': 0, 'x': 1}})

    def test_every_source_gets_a_turn_even_when_earlier_ones_never_finish(self):
        def offline(url):
            raise SourceRetry('通信を確認できません')
        seen = set()
        for number in range(2):
            seen |= {row['url'] for row in self.round(16, fetch=offline, folder=self.folder.with_name(f'n{number}'))['retry']}
        self.assertEqual(seen, set(URLS[:16]))

        def unanswered(where, prompt, schema):
            return {name: {'sources': []} for name in c.REVIEWERS}
        other = {source['url'] for number in range(5) for source in self.judged_sources(unanswered, f'm{number}')}
        self.assertEqual(other, set(URLS[:16]))

    def judged_sources(self, judge, name):
        folder = self.folder.with_name(name)
        self.round(16, judge=judge, folder=folder)
        return json.loads((folder / 'sources.json').read_text())

    def test_private_values_are_removed_before_ai_reads_them(self):
        prompts = []

        def judge(where, prompt, schema):
            prompts.append(prompt)
            return {name: answer(prompt) for name in c.REVIEWERS}
        text = TEXT + '\n連絡先 person@example.com HTTPS://user:pw@files.example/doc?token=abc123 です'
        self.round(judge=judge, fetch=lambda url: {'url': url, 'text': text})
        self.assertIn('files.example/doc', prompts[0])
        for value in ('person@example.com', 'user:pw', 'abc123'):
            self.assertNotIn(value, prompts[0])

    def test_web_result_has_no_answer_text(self):
        row = {'kind': 'web', 'web_sources': [{'url': URLS[0], 'official': False, 'position': 3}], 'web_observation_id': 'w'}
        self.assertIn('3番目', c.excerpt(row, URLS[0], TEXT))
        self.assertIn('w', c.observed([row]))


if __name__ == '__main__':
    unittest.main()
