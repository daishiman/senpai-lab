import json
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

import weekly_readings as weekly


class WeeklyReadingTest(unittest.TestCase):
    def setUp(self):
        self.source = {'key': 'youtube:12345678901', 'medium': 'youtube', 'title': '仕組みづくりの公開動画',
                       'url': 'https://www.youtube.com/watch?v=12345678901',
                       'text': 'まずは仕事の流れを聞き、必要な成果物や完成条件を確認してから仕組みづくりを始めます。'}
        self.context = {'articles': "slug: 'existing',\n draftedOn: '2026-12-17',\n topic: 'AI',\n service: 'workflows',\n title: '既存の記事です',", 'weekly': []}
        self.draft = {'decision': 'publish', 'service': 'workflows', 'target': None, 'reason': '新しい論点',
                      'title': 'AIの仕組みの作り方を確認する', 'description': '目的と完成条件を揃えてから仕組みを設計する考え方を紹介します。',
                      'coreMessage': '仕組みを作る前に、必要な成果物と完成条件を確認する。',
                      'sections': [{'title': '最初に確認する内容', 'paragraph': '仕事の流れを聞いて、必要な成果物や完成条件を確認します。その上で仕組みづくりを始める進め方です。仕事の流れと成果物を整理しておきます。',
                                    'evidence': [{'key': self.source['key'], 'quote': '必要な成果物や完成条件を確認してから仕組みづくりを始めます'}]}]}

    def validate(self):
        return weekly.validate_draft(self.draft, [self.source], self.context, date(2026, 12, 21), date(2026, 12, 19))

    def test_validated_source_is_the_official_url(self):
        record = self.validate()
        self.assertEqual(record['sources'][0]['url'], self.source['url'])
        self.assertEqual(record['slug'], 'weekly-workflows-2026-12-21')
        self.assertEqual(record['sections'][0]['sourceIds'], [record['sources'][0]['id']])

    def test_direct_article_source_is_already_used(self):
        self.context['articles'] += "\n sources: [{id: 'direct', url: 'https://note.com/ishida_man/n/n6ae300a02a73'}]"
        self.assertIn('note:/ishida_man/n/n6ae300a02a73', weekly.used_keys(self.context))
        self.context['articles'] += "\n references: ['note-own-words-edit']"
        self.assertIn('note:/ishida_man/n/n9f1c9a1b0d92', weekly.used_keys(self.context))

    def test_public_article_source_is_actual_body_and_cannot_cite_itself(self):
        url = 'https://senpai-lab.com/articles/existing/'
        quote = self.draft['sections'][0]['evidence'][0]['quote']
        with patch.object(weekly, 'urlopen') as opener:
            response = MagicMock()
            opener.return_value.__enter__.return_value = response
            response.geturl.return_value = url
            response.read.return_value = (f'<link rel="canonical" href="{url}"><h1>既存の記事</h1>'
                                          '<nav>本文外</nav><section data-interest-section="article_part_1">'
                                          f'<p>{quote * 6}</p><ul class="reading-related"><li>関連リンク</li></ul>'
                                          '</section>').encode()
            source = weekly.read_published_article('existing')
            self.assertNotIn('本文外', source['text'])
            self.assertNotIn('関連リンク', source['text'])
            self.assertEqual(weekly.source_key(url), source['key'])
            self.source = source
            self.draft['sections'][0]['evidence'][0]['key'] = source['key']
            self.assertEqual(self.validate()['sources'][0]['url'], url)
            self.draft['target'] = 'existing'
            with self.assertRaisesRegex(ValueError, '追記先'):
                self.validate()
            response.geturl.return_value = url + 'other'
            sources, missing = weekly.published_article_sources(self.context)
            self.assertFalse(sources)
            self.assertEqual(len(missing), 1)

    def test_repeated_note_and_timed_video_keep_each_sections_evidence(self):
        work = self.draft['sections'][0]
        other_quote = '利用者がすぐに判断できるか仕事の途中で確認します'
        self.source['text'] = '2:20 ' + self.source['text'] + '\n4:20 ' + other_quote
        note = {'key': 'note:/author/n/n123456789abc', 'medium': 'note', 'title': '実際の作業の進め方',
                'url': 'https://note.com/author/n/n123456789abc', 'text': '実際の仕事で条件を確認して試してから改善します'}
        proof = {'key': note['key'], 'quote': note['text']}
        work['evidence'].append(proof)
        self.draft['sections'].append({**work, 'title': '実務で確かめること', 'evidence': [
            {'key': self.source['key'], 'quote': other_quote}, proof]})
        record = weekly.validate_draft(self.draft, [self.source, note], self.context, date(2026, 12, 21), date(2026, 12, 19))
        urls = {item['id']: item['url'] for item in record['sources']}
        self.assertEqual(len(urls), 3)
        for part, seconds in zip(record['sections'], (140, 260)):
            self.assertEqual([urls[key] for key in part['sourceIds']], [self.source['url'] + f'&t={seconds}s', note['url']])

    def test_timestamp_and_three_reviewer_gate(self):
        self.source['text'] = '1:251 分 25 秒' + self.source['text']
        record = self.validate()
        self.assertTrue(record['sources'][0]['url'].endswith('&t=85s'))
        with TemporaryDirectory() as directory:
            run = Path(directory)
            with patch('evidence_review.start') as launch, patch('evidence_review.wait_for') as wait, \
                    patch('evidence_review.summarize') as summarize:
                summarize.return_value = {'counts': {'supported': 1}, 'status': {name: {'ok': True} for name in ('claude', 'codex', 'grok')}}
                self.assertTrue(weekly.review_section_sources(run, record, [self.source]))
                corpus = json.loads((run / 'source-corpus.json').read_text())
                self.assertEqual(corpus['claims'][0]['sourceId'], record['sections'][0]['sourceIds'][0])
                self.assertEqual(corpus['claims'][0]['scope'], 'section')
                self.assertEqual(corpus['sources'][0]['text'], self.source['text'])
                launch.assert_called_once()
                wait.assert_called_once()
                summarize.return_value['status']['grok']['ok'] = False
                with self.assertRaisesRegex(weekly.AIReviewUnavailable, '終わっていません'):
                    weekly.review_section_sources(run, record, [self.source])
                launch.side_effect = FileNotFoundError('tmux')
                with self.assertRaisesRegex(weekly.AIReviewUnavailable, '終わっていません'):
                    weekly.review_section_sources(run, record, [self.source])
                # 全員の判定がそろい、原典の裏付けがない箇所があれば不合格。
                launch.side_effect = None
                summarize.return_value = {'counts': {'supported': 0}, 'status': {name: {'ok': True} for name in ('claude', 'codex', 'grok')}}
                self.assertFalse(weekly.review_section_sources(run, record, [self.source]))

    def test_technical_terms_are_kept_out_of_headings(self):
        original = self.draft['title']
        self.draft['title'] = 'AIハーネスの作り方を確認する'
        with self.assertRaisesRegex(ValueError, '専門用語'):
            self.validate()
        self.draft['title'] = original
        self.draft['sections'][0]['title'] = 'プラグインの作り方'
        with self.assertRaisesRegex(ValueError, '専門用語'):
            self.validate()

    def test_public_paragraphs_description_and_core_message_reject_removed_vocabulary(self):
        for field in ('description', 'coreMessage'):
            original = self.draft[field]
            for term in ('ハーネス', '化学工学', 'GitHub'):
                self.draft[field] = original + term
                with self.assertRaises(ValueError):
                    self.validate()
            self.draft[field] = original
        self.draft['sections'][0]['paragraph'] += 'GitHub Copilotの利用も検討します。'
        self.validate()
        self.draft['sections'][0]['paragraph'] += 'ハーネスを使った話です。'
        with self.assertRaises(ValueError):
            self.validate()

    def test_source_label_preserves_original_title_as_evidence_without_republishing_removed_words(self):
        original = 'AIハーネスについて公開した記事'
        self.source.update(title=original, publishedAt='2026-12-18T23:00:00+00:00')
        record = self.validate()
        self.assertEqual(self.source['title'], original)
        self.assertEqual(record['sources'][0]['url'], self.source['url'])
        self.assertEqual(record['sources'][0]['label'], 'YouTube（2026-12-19）｜関連する本人の発信')
        self.assertEqual(record['sources'][0]['originalTitle'], original)

    def test_invented_quote_and_unknown_source_are_rejected(self):
        self.draft['sections'][0]['evidence'][0]['quote'] = '成果が確実に向上すると言い切ることができます'
        with self.assertRaises(ValueError):
            self.validate()
        self.draft['sections'][0]['evidence'][0]['key'] = 'note:not-a-source'
        with self.assertRaises(ValueError):
            self.validate()

    def test_wrong_service_for_append_is_rejected(self):
        self.draft.update(target='existing', service='training')
        with self.assertRaises(ValueError):
            self.validate()

    def test_semantic_evaluation_requires_all_four_checks(self):
        checks = {name: True for name in weekly.CHECK_NAMES}
        rules = weekly.editorial_feedback.load_rules(weekly.ROOT, 'article')
        feedback = {rule['id']: {'passed': True, 'evidence': '原文を確認した'} for rule in rules}
        valid = {'passed': True, 'checks': checks, 'feedback_checks': feedback}
        self.assertTrue(weekly.review_passed(valid, rules))
        self.assertFalse(weekly.review_passed({**valid, 'checks': {**checks, 'source_alignment': False}}, rules))
        self.assertFalse(weekly.review_passed({**valid, 'passed': 'true'}, rules))
        self.assertFalse(weekly.review_passed({**valid, 'checks': []}, rules))
        self.assertFalse(weekly.review_passed({**valid, 'feedback_checks': {}}, rules))

    def test_core_message_is_one_sentence_and_recorded(self):
        self.assertEqual(self.validate()['coreMessage'], self.draft['coreMessage'])
        for invalid in ('短すぎる。', '一つ目の主張です。二つ目の主張も入れます。', '一行目の主張です\n二行目の主張です', None, 'あ' * 81):
            self.draft['coreMessage'] = invalid
            with self.assertRaises(ValueError, msg=repr(invalid)):
                self.validate()

    def test_x_signals_use_dated_manuscripts_only_as_hints(self):
        with TemporaryDirectory() as tmp:
            vault = Path(tmp)
            folder = vault / weekly.NOTE_DIRS['note']
            folder.mkdir(parents=True)
            body = ('# Idea Compass\n# 投稿文（短文）\n## 投稿1｜型\n**テーマ**: 作る前に目的を言葉にする\n```\n本文\n```\n'
                    '## 投稿2｜型\n**テーマ**：完成条件を先に決める\n# 投稿文（長文）\n## Aパターン（文脈改行型）\n'
                    '# 記事の題名\n## 目的が曖昧だと薄い成果物になる\n## 完成条件を先に決める\n# タイトル\n## 制作メモの見出し\n')
            (folder / 'X長文投稿-prompt作成 - 2026-12-16_作る前に足りないこと.md').write_text(body)
            (folder / 'X長文投稿-prompt作成 - 2026-12-01_対象外の週.md').write_text(body)
            (folder / 'X長文投稿-prompt作成 - 2026-99-99_未確定稿.md').write_text(body)
            (folder / '無関係なメモ.md').write_text(body)
            signals = weekly.x_signals(vault, date(2026, 12, 14), date(2026, 12, 21))
        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0]['title'], '作る前に足りないこと')
        self.assertEqual(signals[0]['themes'], ['作る前に目的を言葉にする', '完成条件を先に決める'])
        self.assertEqual(signals[0]['claims'], ['目的が曖昧だと薄い成果物になる', '完成条件を先に決める'])
        self.assertNotIn('url', signals[0])
        self.assertEqual(weekly.long_post('長文なし'), '')
        self.assertEqual(weekly.x_signals(Path(tmp) / 'missing', date(2026, 12, 14), date(2026, 12, 21)), [])

    def test_no_material_update_returns_no_article(self):
        self.draft['decision'] = 'skip'
        self.assertIsNone(self.validate())

    def test_week_bounds_allow_the_next_complete_week_only(self):
        today = date(2026, 12, 19)
        self.assertEqual(weekly.week_end(today), date(2026, 12, 14))
        self.assertEqual(weekly.week_end(date(2026, 12, 21)), date(2026, 12, 21))
        self.assertIsNone(weekly.week_rejection(date(2026, 12, 14), today))
        self.assertEqual(weekly.week_rejection(date(2026, 12, 21), today), '未来の週は公開できません')
        self.assertEqual(weekly.week_rejection(date(2026, 12, 16), today), '編集予定日ではありません')
        previous = [{'weekEnd': '2026-12-07'}, {'weekEnd': 'not-a-date'}, 'invalid', {'weekEnd': '2026-12-28'}]
        self.assertFalse(weekly.overlaps_published(date(2026, 12, 14), previous))
        self.assertTrue(weekly.overlaps_published(date(2026, 12, 14), [{'weekEnd': '2026-12-14'}]))
        self.assertTrue(weekly.overlaps_published(date(2026, 12, 16), [{'weekEnd': '2026-12-14'}]))
        self.assertIsNone(weekly.week_rejection(date(2026, 12, 24), date(2026, 12, 24)))
        self.assertFalse(weekly.overlaps_published(date(2026, 12, 24), [{'weekEnd': '2026-12-21'}], start=date(2026, 12, 21)))
        self.assertFalse(weekly.overlaps_published(date(2026, 12, 27), [{'weekEnd': '2026-12-24', 'periodStart': '2026-12-21'}], start=date(2026, 12, 24)))
        self.assertTrue(weekly.overlaps_published(date(2026, 12, 27), [{'weekEnd': '2026-12-24', 'periodStart': '2026-12-21'}], start=date(2026, 12, 23)))
        self.assertEqual(weekly.read_json_object(Path('missing-status.json')), {})
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'status.json'
            path.write_text('{壊れた', encoding='utf-8')
            self.assertEqual(weekly.read_json_object(path), {})
            path.write_text(json.dumps(['not-object']), encoding='utf-8')
            self.assertEqual(weekly.read_json_object(path), {})


if __name__ == '__main__':
    unittest.main()
