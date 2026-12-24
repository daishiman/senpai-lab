from datetime import date, datetime, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import open_items
import page_structure
import ranking_pages as r
from monitor_common import JST
from public_source import SourceRetry, SourceUnavailable
from test_public_source import headers, site


ORIGIN = 'https://senpai-lab.com'
NOW = datetime(2026, 12, 24, 21, 30, tzinfo=JST)
BODY = '中小企業の業務をAIで支援します。' * 20
OWN = {'/': {'content': ['AI業務効率化支援を明石で提供します。', '初回無料相談を受け付けます。']},
       '/services/': {'content': ['明石・神戸の企業向けのAI業務効率化支援です。']},
       '/services/ai-adoption/': {'content': ['AI導入支援 本文へ移動', '明石・神戸の企業向けにAI導入支援を行います。']},
       '/articles/one/': {'content': ['AI導入支援の記事']}}


def html(title='', description='', h1='', body=BODY, schema=(), extra=''):
    data = ''.join(f'<script type="application/ld+json">{json.dumps(value)}</script>' for value in schema)
    return f'<html lang="ja"><head><title>{title}</title><meta name="description" content="{description}">{data}</head><body><h1>{h1}</h1>{extra}<p>{body}</p></body></html>'


GOOD = html('神戸のAI導入支援', '神戸の中小企業向け。無料相談あり', 'AI導入支援', schema=[{'@type': 'Service', 'provider': {'@type': 'PostalAddress'}}], extra='<p>補助金にも対応</p>')
PLAIN = html('会社案内', '', 'ようこそ')
OWN_HTML = html('明石のAI導入支援', '明石の会社', '一緒に見つける', schema=[{'@type': 'Service'}])


def candidate(number, observations):
    return {'source_id': f's{number}', 'url': f'https://other{number}.example/service', 'query_removed': False, 'observations': observations,
            'best_web_position': 1, 'best_ai_candidate_position': None, 'contexts': [{'provider': 'codex', 'query': '神戸 AI導入'}]}


def source(url, markup):
    return page_structure.fetch_page(url, lambda _: True, send=site({url: (200, headers(), markup.encode())}))


class PageStructureTest(unittest.TestCase):
    def test_reads_tags_and_visible_headings(self):
        markup = html('題名', '説明', '見出し', schema=[{'@graph': [{'@type': ['Service', 'https://schema.org/Offer'], 'dateModified': '2026-12-01T00:00'}]}],
                      extra='<h2 hidden>隠れた見出し</h2><h2><span>流れ</span></h2><img src="a" alt=""><img src="b"><script type="application/ld+json">{壊れた</script><p>最終更新日：2026年12月3日</p>')
        found = source('https://a.example/', markup)['outline']
        self.assertEqual((found['title'], found['description'], found['lang']), ('題名', '説明', 'ja'))
        self.assertEqual(found['headings'], [{'level': 1, 'text': '見出し'}, {'level': 2, 'text': '流れ'}])
        self.assertEqual((found['schema_types'], found['schema_broken'], found['updated']), (['Offer', 'Service'], 1, '2026-12-03'))
        # alt="" は飾りの画像の正しい書き方なので、不備として数えない。
        self.assertEqual((found['images'], found['images_without_alt']), (2, 1))

    def test_document_without_tags_and_short_page(self):
        send = site({'https://a.example/x': (200, headers('text/plain'), BODY.encode()), 'https://a.example/y': (200, headers(), b'<p>a</p>')})
        self.assertIsNone(page_structure.fetch_page('https://a.example/x', lambda _: True, send=send)['outline'])
        with self.assertRaises(SourceUnavailable):
            page_structure.fetch_page('https://a.example/y', lambda _: True, send=send)


class RankingPagesTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.history = Path(tmp.name)
        self.candidates = [candidate(n, 20) for n in range(6)] + [candidate(n, 2) for n in range(6, 12)]
        self.markup = {row['url']: GOOD if row['observations'] >= r.FREQUENT else PLAIN for row in self.candidates}
        self.markup.update({ORIGIN + path: OWN_HTML for path in ('/', '/services/', '/services/ai-adoption/')})
        self.seen = []

    def fetch(self, url):
        self.seen.append(url)
        found = self.markup[url]
        if isinstance(found, Exception):
            raise found
        return source(url, found)

    def review(self, now=NOW, candidates=None, pages=OWN):
        return r.review(self.history, ORIGIN, now, self.candidates if candidates is None else candidates, pages, fetch=self.fetch)

    def states(self, result):
        return {row['key']: row['state'] for row in result['traits']}

    def test_only_supported_and_distinctive_differences_become_candidates(self):
        states = self.states(self.review())
        self.assertEqual(states['h1_service'], 'candidate')
        self.assertEqual(states['title_service'], 'present')
        self.assertEqual(states['schema_address'], 'owner')
        self.assertEqual(states['subsidy'], 'excluded')
        self.assertEqual(states['section_voice'], 'uncommon')
        # 所在地は市までを公開しているときだけ、構造化データの候補にする。
        located = {path: {'content': [*page['content'], '所在地：兵庫県明石市']} for path, page in OWN.items()}
        self.assertEqual(self.states(self.review(pages=located))['schema_address'], 'candidate')
        # 自社の公開文に裏付けがなければ、上位に多くても候補にしない。
        bare = {path: {'content': ['会社の案内']} for path in OWN}
        self.assertEqual(self.states(self.review(pages=bare))['h1_service'], 'owner')
        # 表示が少ないページにも同じだけ多ければ、差として扱わない。
        for row in self.candidates:
            self.markup[row['url']] = GOOD
        later = NOW + timedelta(days=r.REFRESH_DAYS)
        self.assertEqual(self.states(self.review(later))['h1_service'], 'no_difference')

    def test_small_difference_is_not_treated_as_a_gap(self):
        trait = next(trait for trait in r.TRAITS if trait.key == 'h1_service')
        for rare, state in ((27, 'no_difference'), (20, 'candidate')):
            self.assertEqual(r.judge(trait, {'have': 25, 'pages': 44}, {'have': rare, 'pages': 48}, ['/services/'], {'/services/': {}}), state)

    def test_too_few_pages_and_unread_own_page_give_no_conclusion(self):
        self.assertEqual(self.states(self.review(candidates=self.candidates[:4]))['h1_service'], 'insufficient')
        (self.history / f'ranking-pages/{NOW.date()}.json').unlink()
        for path in ('/', '/services/', '/services/ai-adoption/'):
            self.markup[ORIGIN + path] = SourceRetry('混雑')
        self.assertEqual(self.states(self.review())['title_service'], 'insufficient')

    def test_unread_own_page_keeps_the_last_reading_and_the_open_item(self):
        self.review()
        self.judge()
        key = 'page-gap:h1_service|/services/ai-adoption/'
        opened = lambda now: {row['key']: row for row in open_items.update(self.history, now)['open']}
        self.assertEqual(opened(NOW)[key]['owner'], 'manual')
        self.markup[ORIGIN + '/services/ai-adoption/'] = SourceRetry('混雑')
        day = NOW + timedelta(days=1)
        self.assertEqual(self.review(day)['closed'], [])
        self.assertIn(key, opened(day))
        self.markup[ORIGIN + '/services/ai-adoption/'] = GOOD
        day += timedelta(days=1)
        self.assertTrue(self.review(day)['closed'])
        self.assertNotIn(key, opened(day))
        self.assertEqual({row['key']: row['resolution'] for row in open_items.load(self.history)['resolved']}[key], 'done')

    def test_evidence_skips_the_title_line(self):
        row = next(row for row in self.review()['traits'] if row['key'] == 'h1_service')
        found = next(entry for entry in row['evidence'] if entry['target'] == '/services/ai-adoption/')
        self.assertEqual(found['quote'], '明石・神戸の企業向けにAI導入支援を行います。')

    def test_each_round_advances_and_old_records_are_not_starved(self):
        many = [candidate(n, 100 - n) for n in range(60)]
        self.markup.update({row['url']: GOOD for row in many})
        self.assertEqual(self.review(candidates=many)['inspected_total'], r.FETCH_LIMIT)
        self.assertEqual(self.seen[0], many[0]['url'])
        self.seen.clear()
        self.assertEqual(self.review(candidates=many)['waiting'], 60 - 2 * r.FETCH_LIMIT)
        self.assertNotIn(many[0]['url'], self.seen)
        self.seen.clear()
        self.review(NOW + timedelta(days=r.REFRESH_DAYS), many)
        self.assertEqual(sum(url in {row['url'] for row in many[:48]} for url in self.seen), 12)

    def test_failures_are_recorded_and_do_not_erase_the_last_reading(self):
        url = self.candidates[0]['url']
        self.markup[self.candidates[1]['url']] = SourceUnavailable('robots.txt')
        self.assertEqual(self.review()['unavailable'], 1)
        self.markup[url] = SourceRetry('混雑')
        self.assertEqual(self.review(NOW + timedelta(days=r.REFRESH_DAYS))['inspected_total'], 11)
        self.markup[url] = SourceUnavailable('HTTP 404')
        self.assertEqual(self.review(NOW + timedelta(days=2 * r.REFRESH_DAYS))['inspected_total'], 10)

    def test_page_kinds_are_counted_apart(self):
        outline = {'title': '支援'}
        for url, title, kind in (('https://web.pref.hyogo.lg.jp/a', '支援', 'public'), ('https://a.example/x', 'おすすめ10選', 'listing'),
                                 ('https://a.example/blog/x', '支援', 'article'), ('https://note.com/x', '支援', 'article'), ('https://a.example/ai', '支援', 'business')):
            with self.subTest(url):
                self.assertEqual(r.page_kind(url, {**outline, 'title': title}), kind)
        self.assertEqual(r.page_kind('https://a.example/x.pdf', None), 'document')

    def test_closed_gap_is_reported_after_the_own_page_changes(self):
        self.review()
        self.markup[ORIGIN + '/services/ai-adoption/'] = GOOD
        closed = self.review(NOW + timedelta(days=1))['closed']
        self.assertIn('/services/ai-adoption/', next(row['pages'] for row in closed if row['label'] == '一番大きな見出しにサービス名がある'))

    def judge(self, codex=None, claude=None):
        base = {'fit': True, 'quote': '企業向けにAI導入支援を行います', 'change': '見出しにサービス名を入れる', 'reason': '相談先を判断しやすい'}

        def answers(where, prompt, schema):
            self.prompts = getattr(self, 'prompts', 0) + 1
            rows = json.loads(prompt.partition('DATA:\n')[2])['items']
            return {name: {'items': [{'id': row['id'], **base, **(extra or {})} for row in rows]} for name, extra in (('codex', codex), ('claude', claude))}
        return r.judge_fit(self.history, NOW, answers, OWN, self.history / 'where')

    def test_both_ais_must_find_the_difference_fitting(self):
        for codex, claude, state in (({}, {}, 'fit'), ({}, {'fit': False}, 'disputed'), ({'fit': False}, {'fit': False}, 'unfit'),
                                     ({}, {'quote': '補助金の申請を支援します'}, 'disputed'), ({'change': ''}, {}, 'disputed')):
            with self.subTest(state=state, codex=codex, claude=claude):
                self.review()
                (self.history / 'ranking-pages/fit.json').unlink(missing_ok=True)
                self.assertEqual({row['state'] for row in self.judge(codex, claude).values()}, {state})

    def test_judgment_is_reused_until_the_own_page_changes(self):
        self.review()
        self.assertTrue(self.judge())
        self.assertEqual(self.judge(), {})
        self.assertEqual(self.prompts, 1)
        self.markup[ORIGIN + '/services/ai-adoption/'] = OWN_HTML.replace('一緒に見つける', '一緒に考える')
        self.review()
        self.assertEqual({key.partition('|')[2] for key in self.judge()}, {'/services/ai-adoption/'})

    def test_improvement_receives_only_agreed_copy_differences(self):
        for path in ('/', '/services/', '/services/ai-adoption/'):
            self.markup[ORIGIN + path] = html('明石のAI導入支援', '一緒に進めます', 'AI導入支援')
        self.review()
        day = NOW.date()
        self.assertEqual(r.gaps_for(self.history, '/services/', day), [])
        self.judge(claude={'fit': False})
        self.assertEqual(r.gaps_for(self.history, '/services/', day), [])
        (self.history / 'ranking-pages/fit.json').unlink()
        self.judge()
        found = r.gaps_for(self.history, '/services/', day)
        self.assertIn('検索用の説明文に対応地域がある', [row['feature'] for row in found])
        self.assertNotIn('サービスの構造化データがある', [row['feature'] for row in found])
        self.assertEqual(r.gaps_for(self.history, '/unknown/', day), [])
        self.assertEqual(r.summary(self.history, date(2027, 3, 1)), {})


if __name__ == '__main__':
    unittest.main()
