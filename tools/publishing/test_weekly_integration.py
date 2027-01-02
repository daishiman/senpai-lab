"""週次更新の入口からローカル反映までを、外部接続なしで検証する。"""

import json
import subprocess
import sys
import unittest
from datetime import datetime
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, Mock, patch

import publish_data as publishing
import refresh
import weekly_readings as weekly

# 外部の実行を止めた試験の中で、一時フォルダのGitだけを実際に動かす。
POPEN, RUN, CHECK_OUTPUT = subprocess.Popen, subprocess.run, subprocess.check_output

class WeeklyIntegrationTest(unittest.TestCase):
    END = '2026-12-14'
    CHANNEL = 'UC' + 'a' * 22
    VIDEO = 'https://www.youtube.com/watch?v=12345678901'
    NOTE = 'https://note.com/example/n/n123'
    TITLE = '仕事の流れを確認する方法'
    QUOTE = '必要な成果物や完成条件を確認してから仕組みづくりを始めます'

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(TemporaryDirectory())).resolve()
        self.repo = self.root / 'repo'
        self.data = self.repo / 'site/src/data'
        self.data.mkdir(parents=True)
        self.private = self.root / 'private'
        self.private.mkdir()
        self.vault = self.root / 'vault'
        for directory in (*weekly.NOTE_DIRS.values(), '05_Project/X/旧'):
            (self.vault / directory).mkdir(parents=True, exist_ok=True)
        self.readings = self.data / 'weekly-readings.json'
        self.original = '[]\n'
        self.readings.write_text(self.original)
        (self.data / 'articles.ts').write_text("references: ['used-video'],\n")
        (self.data / 'faq.ts').write_text("export const faqGroups = {}\n")
        (self.data / 'evidence.ts').write_text(
            "'used-video': { label: '既存出典', url: 'https://youtu.be/abcdefghijk' },\n"
        )
        self.profiles = {'youtube': f'https://www.youtube.com/channel/{self.CHANNEL}',
                         'note': 'https://note.com/example'}
        self.write_json(self.data / 'site.json', {
            'services': [], 'profile': {'profiles': [
                {'id': key, 'url': url} for key, url in self.profiles.items()
            ]}
        })
        self.write_json(self.repo / 'site/package.json', {'volta': {'node': '24', 'npm': '11'}})
        self.live = self.repo / 'site/dist'
        self.live.mkdir()
        (self.live / 'old.txt').write_text('旧プレビュー')
        self.run_dir = self.private / 'weekly-readings' / self.END
        self.settings = self.private / 'weekly-readings.json'
        self.write_json(self.settings, {'ai_enabled': True, 'auto_reload_off_confirmed': True})
        self.write_transcript(self.TITLE, self.VIDEO)
        self.write_transcript('別の公開動画', 'https://www.youtube.com/watch?v=abcdefghijk')
        self.knowledge = self.root / 'knowledge'
        self.knowledge.mkdir()
        self.write_json(self.private / 'monitoring.json', {'knowledge_dir': str(self.knowledge)})
        self.note_page = self.note_html()
        self.draft = {
            'decision': 'publish', 'reason': '新しい論点', 'target': None,
            'service': 'workflows', 'title': '完成条件を確認する仕組みづくり',
            'description': '仕事の流れと完成条件を揃えて設計する方法を紹介します。',
            'coreMessage': '仕組みは、完成条件を確認してから作り始める。',
            'sections': [{'title': '最初に確認する内容',
                          'visual': None,
                          'paragraph': self.QUOTE + '。' + self.QUOTE + '。仕事の流れも整理します。',
                          'evidence': [{'key': 'youtube:12345678901', 'quote': self.QUOTE}]}],
        }
        feedback = self.repo / weekly.editorial_feedback.RULES_PATH
        feedback.parent.mkdir(parents=True)
        feedback.write_bytes((weekly.ROOT / weekly.editorial_feedback.RULES_PATH).read_bytes())
        self.rules = weekly.editorial_feedback.load_rules(self.repo, 'article')
        self.review = {'passed': True, 'reason': '評価結果',
                       'checks': dict.fromkeys(weekly.CHECK_NAMES, True),
                       'feedback_checks': {rule['id']: {'passed': True, 'evidence': rule['id'] + 'の適用条件を原典と照合した'} for rule in self.rules}}
        self.site_pages = {'/': {'text': ['公開済みの事業方針を紹介します。']}, '/faq/': {'text': ['公開済みのよくある質問と回答です。']}}
        self.review['site_consistency'] = {path: {'status': 'PASS', 'evidence': '候補と公開本文を照合', 'quote': self.site_pages[path]['text'][0]} for path in self.site_pages}
        stack.enter_context(patch.object(weekly.site_consistency, 'capture', return_value=self.site_pages))
        for module, values in (
            (weekly, {'ROOT': self.repo, 'DATA': self.data, 'READINGS': self.readings,
                      'PRIVATE': self.private}),
            (publishing, {'ROOT': self.repo, 'PRIVATE': self.private}),
            (refresh, {'SITE_CONFIG': self.data / 'site.json', 'VIDEO_THUMBNAILS': self.data.parent / 'assets/youtube'}),
        ):
            stack.enter_context(patch.multiple(module, **values))
        # 未定義の外部呼び出しは即座に失敗させる。
        self.feed_open = stack.enter_context(patch.object(refresh, 'urlopen', side_effect=self.open_feed))
        self.note_open = stack.enter_context(patch.object(weekly, 'urlopen', side_effect=self.open_note))
        self.thumbnails = stack.enter_context(patch.object(weekly, 'cache_video_thumbnails'))
        self.allowance = stack.enter_context(patch.object(weekly, 'included_allowance', return_value=(True, '利用可')))
        self.ai = stack.enter_context(patch.object(weekly, 'codex_run', side_effect=self.model_result))
        self.source_review = stack.enter_context(patch.object(weekly, 'review_section_sources', return_value=True))
        self.second = stack.enter_context(patch('search_cycle.daily_ai_json', side_effect=self.claude_result))
        self.second_review = self.review
        self.interview_auto_answer = True
        owner_request = weekly.owner_interview.request

        def confirmed(*args, **kwargs):
            record = owner_request(*args, **kwargs)
            if self.interview_auto_answer and record['status'] == 'pending':
                return weekly.owner_interview.record_answers(self.repo / 'knowledge/local', record['id'], {
                    'answers': {key: 'テストの本人確認済み回答' for key in record['questions']},
                    'approved': True, 'public_answer_keys': list(record['questions']),
                    'confirmation': 'テストの明示同意',
                    'public_scope': {'service': self.draft['service'], 'article_target': self.draft['target'],
                                     'sources': list(record['context']['sources'])[:3], 'description': '公開原典に基づく記事'},
                })
            return record

        stack.enter_context(patch.object(weekly.owner_interview, 'request', side_effect=confirmed))
        stack.enter_context(patch.object(publishing.shutil, 'which', return_value=None))
        self.commands = stack.enter_context(patch.object(subprocess, 'run', side_effect=self.build_command))
        self.fingerprint = stack.enter_context(patch.object(subprocess, 'check_output', return_value='fingerprint\n'))
        stack.enter_context(patch.object(subprocess, 'Popen', side_effect=AssertionError('実プロセス起動は禁止')))
        stack.enter_context(redirect_stdout(StringIO()))
        stack.enter_context(redirect_stderr(StringIO()))

        class FixedNow(datetime):
            @classmethod
            def now(cls, tz=None):
                current = datetime(2026, 12, 19, 9, 0, tzinfo=weekly.JST)
                return current.astimezone(tz) if tz else current.replace(tzinfo=None)

        stack.enter_context(patch.object(weekly, 'datetime', FixedNow))

    def write_json(self, path, value):
        path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')

    def read_json(self, path):
        return json.loads(path.read_text(encoding='utf-8'))

    def reading(self, week_end, sources=None):
        """公開済みの週次記事と同じ項目を持つ試験データ。"""
        return {
            'weekEnd': week_end, 'draftedOn': '2026-12-01', 'target': None,
            'slug': f'weekly-workflows-{week_end}', 'service': 'workflows', 'topic': '業務の仕組み化',
            'title': f'既存の読みもの（{week_end}）', 'description': '確認済みの週次の読みものです。',
            'coreMessage': '確認済みの既存の読みものの要点です。', 'sources': [] if sources is None else sources,
        }

    def write_transcript(self, title, url, filename=None):
        (self.vault / weekly.NOTE_DIRS['youtube'] / (filename or title)).with_suffix('.md').write_text(
            f'# {title}\n{url}\n## 文字起こし\n00:01 {self.QUOTE * 6}\n'
            '## 非公開メモ\n00:02 非公開の内容\n', encoding='utf-8'
        )

    def note_html(self, canonical=None, title=None):
        return (f'<link rel="canonical" href="{canonical or self.NOTE}">'
                f'<meta property="og:title" content="{title or "公開noteの題名"}">'
                f'<div id="note-body"><p>{self.QUOTE * 6}</p>'
                '<script>非公開のスクリプト</script></div><p>本文の範囲外</p>')

    def response(self, url, content):
        response = Mock()
        response.geturl.return_value = url
        response.read.return_value = content.encode('utf-8')
        manager = MagicMock()
        manager.__enter__.return_value = response
        return manager

    def open_feed(self, request, **kwargs):
        url = request.full_url
        if url == f'https://www.youtube.com/feeds/videos.xml?channel_id={self.CHANNEL}':
            # JSTの開始境界、終了境界、同題だがURLの異なる原稿を含める。
            entries = [
                ('12345678901', self.TITLE, '2026-12-06T15:00:00+00:00'),
                ('abcdefghijk', '別の公開動画', '2026-12-10T00:00:00+00:00'),
                ('11111111111', self.TITLE, '2026-12-13T15:00:00+00:00'),
            ]
            body = ''.join(f'<entry><yt:videoId>{video}</yt:videoId><yt:channelId>{self.CHANNEL}</yt:channelId>'
                           f'<title>{title}</title><published>{day}</published></entry>'
                           for video, title, day in entries)
            return self.response(url, '<feed xmlns="http://www.w3.org/2005/Atom" '
                                 'xmlns:yt="http://www.youtube.com/xml/schemas/2015">'
                                 f'<link rel="alternate" href="{self.profiles["youtube"]}"/>{body}</feed>')
        if url == self.profiles['note'] + '/rss':
            return self.response(url, f'<rss><channel><link>{self.profiles["note"]}</link>'
                                 f'<item><title>公開noteの題名</title><link>{self.NOTE}</link>'
                                 '<pubDate>Thu, 10 Dec 2026 00:00:00 GMT</pubDate></item></channel></rss>')
        raise AssertionError(f'未定義のフィード取得: {url}')

    def open_note(self, request, **kwargs):
        self.assertEqual(request.full_url, self.NOTE)
        return self.response(self.NOTE, self.note_page)

    def model_result(self, workspace, prompt, output, *, schema, raise_on_timeout=False):
        self.assertNotIn('vaultPath', prompt)
        self.assertTrue(workspace.is_dir())
        self.assertFalse(workspace.is_relative_to(self.repo))
        self.assertFalse(workspace.is_relative_to(self.vault))
        if output.parent.name == 'draft':
            self.assertEqual(self.read_json(schema), weekly.DRAFT_SCHEMA)
            result = self.draft
        else:
            self.assertEqual(output.parent.name, 'review')
            self.assertEqual(self.read_json(schema), weekly.site_consistency.review_schema(weekly.editorial_feedback.review_schema(weekly.REVIEW_SCHEMA, self.rules), self.site_pages))
            self.assertIn('feedback_rules', prompt)
            self.assertIn('feedback_checks', prompt)
            result = self.review
        self.write_json(output, result)
        return True

    def claude_result(self, folder, prompt, schema, config, *, provider):
        """原稿の独立評価。見送りの判断を受け取る試験は、返す値を個別に差し替える。"""
        self.assertEqual((folder.name, provider, config), ('second-review', 'claude', {'subscription_only': True}))
        # 2つのAIへ、同じ指示・資料・形式を渡す。
        self.assertEqual((prompt, schema), (self.ai.call_args.args[1], self.read_json(self.run_dir / 'review/schema.json')))
        return self.second_review

    def build_command(self, command, **kwargs):
        self.assertEqual(kwargs['cwd'], self.repo)
        self.assertTrue(kwargs['check'])
        self.assertNotEqual(self.readings.read_text(), self.original)
        if command[:4] == ['npm', '--prefix', 'site', 'run']:
            if command[4] == 'build':
                staging = Path(command[command.index('--outDir') + 1])
                self.assertTrue(staging.is_relative_to(self.repo / 'site'))
                staging.mkdir()
                self.write_json(staging / 'build-info.json', {'sourceFingerprint': 'fingerprint'})
                (staging / 'new.txt').write_text('新プレビュー')
            else:
                self.assertEqual(command[4], 'check')
        else:
            self.assertIn(command[1], ['tools/aio/公開前チェック.py', 'tools/site-quality/quality.py'])
            self.assertTrue(Path(command[command.index('--dist') + 1]).is_dir())
        return subprocess.CompletedProcess(command, 0)

    def run_weekly(self, *options):
        with patch.object(sys, 'argv', ['weekly_readings.py', '--vault', str(self.vault), *options]):
            return weekly.main()

    def assert_status(self, status):
        result = self.read_json(self.run_dir / 'status.json')
        self.assertEqual(result['status'], status)
        return result

    def assert_original(self):
        self.assertEqual(self.readings.read_text(), self.original)
        self.assertEqual(list(self.live.iterdir()), [self.live / 'old.txt'])
        self.assertEqual((self.live / 'old.txt').read_text(), '旧プレビュー')
        self.assertFalse(list((self.repo / 'site').glob('.site-build-*')))

    def assert_no_publish(self):
        self.thumbnails.assert_not_called()
        self.commands.assert_not_called()
        self.fingerprint.assert_not_called()
        self.assert_original()

    def test_source_review_disagreement_holds_publication(self):
        self.source_review.return_value = False
        self.assertEqual(self.run_weekly(), 0)
        self.assertIn('出典照合', self.assert_status('rejected')['detail'])
        self.assert_no_publish()

    def test_prepare_checks_official_sources_and_period(self):
        (self.vault / weekly.NOTE_DIRS['youtube'] / '別の公開動画.md').unlink()
        self.assertEqual(self.run_weekly('--prepare-only'), 0)
        report = self.read_json(self.run_dir / 'sources.json')
        self.assertEqual((report['start'], report['end']), ('2026-12-07', self.END))
        focus = report['priority_search_intents'][0]
        self.assertEqual(focus['entry'], '/services/workflows/')
        for place in ('明石', '兵庫'):
            self.assertIn(f'{place} AI 業務自動化', focus['queries'])
            self.assertIn(f'{place} 業務自動化', focus['queries'])
        self.assertIn('明石で会社の業務をAIで自動化したいです。開発や導入を依頼できる会社はありますか。', focus['questions'])
        for field in ('queries', 'questions'):
            self.assertFalse(any('議事録' in text for text in focus[field]))
        self.assertEqual([s['url'] for s in report['sources']], [self.VIDEO, self.NOTE])
        self.assertEqual(len(report['candidates']), 2)
        self.assertEqual(len(report['missing']), 1)
        self.assertIn('一意', report['missing'][0]['reason'])
        self.assertNotIn('非公開', report['sources'][0]['text'])
        self.assertNotIn('非公開', report['sources'][1]['text'])
        self.assertNotIn('本文の範囲外', report['sources'][1]['text'])
        self.assert_status('pending')
        self.allowance.assert_not_called()
        self.ai.assert_not_called()
        self.assert_no_publish()

    def test_ambiguous_transcript_and_wrong_note_canonical_are_missing(self):
        (self.vault / weekly.NOTE_DIRS['youtube'] / '別の公開動画.md').unlink()
        self.write_transcript(self.TITLE, self.VIDEO, '重複原稿')
        self.note_page = self.note_html(canonical='https://note.com/other/n/n123')
        self.assertEqual(self.run_weekly(), 0)
        report = self.read_json(self.run_dir / 'sources.json')
        self.assertEqual(report['sources'], [])
        self.assertEqual(len(report['missing']), 3)
        self.assertIn('公開本文', report['missing'][-1]['reason'])
        self.assert_status('pending')
        self.allowance.assert_not_called()
        self.ai.assert_not_called()
        self.assert_no_publish()

    def test_partial_primary_failure_holds_without_ai_attempt(self):
        (self.vault / weekly.NOTE_DIRS['youtube'] / '別の公開動画.md').unlink()
        self.assertEqual(self.run_weekly(), 0)
        self.assertEqual(len(self.read_json(self.run_dir / 'sources.json')['sources']), 2)
        self.assert_status('pending')
        self.assertFalse((self.run_dir / 'attempt.json').exists())
        self.allowance.assert_not_called()
        self.ai.assert_not_called()
        self.assert_no_publish()

    def test_prepare_preserves_final_status_and_history(self):
        for state in ('updated', 'skipped', 'rejected', 'failed'):
            for fail in (False, True):
                with self.subTest(state=state, fail=fail):
                    self.run_dir.mkdir(parents=True, exist_ok=True)
                    review = self.run_dir / 'review'
                    review.mkdir(exist_ok=True)
                    self.write_json(self.run_dir / 'status.json', {'status': state, 'checks': {'essence': True}})
                    self.write_json(self.run_dir / 'sources.json', {'original': True})
                    self.write_json(review / 'result.json', {'passed': True})
                    self.feed_open.side_effect = ValueError('失敗') if fail else self.open_feed
                    self.assertEqual(self.run_weekly('--prepare-only'), 1 if fail else 0)
                    self.assertEqual(self.read_json(self.run_dir / 'status.json'), {'status': state, 'checks': {'essence': True}})
                    self.assertEqual(self.read_json(self.run_dir / 'sources.json'), {'original': True})
                    self.assertEqual(self.read_json(review / 'result.json'), {'passed': True})
                    self.assertEqual(self.read_json(self.run_dir / 'preparation/status.json')['status'], 'failed' if fail else 'pending')

    def test_prepare_preserves_published_week_without_status(self):
        self.write_json(self.readings, [self.reading(self.END)])
        self.assertEqual(self.run_weekly('--prepare-only'), 0)
        self.assertFalse((self.run_dir / 'status.json').exists())
        self.assertEqual(self.read_json(self.run_dir / 'preparation/status.json')['status'], 'pending')

    def test_x_failure_is_separate_from_primary_failure(self):
        with patch.object(weekly, 'x_signals', side_effect=OSError('X取得失敗')):
            self.assertEqual(self.run_weekly('--prepare-only'), 0)
        report = self.read_json(self.run_dir / 'sources.json')
        self.assertEqual(report['missing'], [])
        self.assertEqual(report['signal_error'], 'X取得失敗')

    def test_x_failure_does_not_hold_complete_primary(self):
        with patch.object(weekly, 'x_signals', side_effect=OSError('X取得失敗')):
            self.assertEqual(self.run_weekly(), 0)
        report = self.read_json(self.run_dir / 'sources.json')
        self.assertEqual(report['missing'], [])
        self.assertEqual(report['signal_error'], 'X取得失敗')
        self.assert_status('updated')
        self.assertNotEqual(self.readings.read_text(), self.original)

    def test_as_of_rejects_future_and_non_boundary_without_writing(self):
        self.run_dir.mkdir(parents=True)
        self.write_json(self.run_dir / 'status.json', {'status': 'updated'})
        for value in ('2026-12-28', '2026-12-16', '2026-13-40'):
            with self.subTest(value=value):
                self.assertEqual(self.run_weekly('--as-of', value), 1)
                self.assertEqual(self.read_json(self.run_dir / 'status.json'), {'status': 'updated'})
                self.assertEqual(self.readings.read_text(), self.original)
                self.feed_open.assert_not_called()
        self.assertFalse((self.private / 'weekly-readings/verification').exists())

    def test_as_of_verification_is_separate_from_production(self):
        self.run_dir.mkdir(parents=True)
        review = self.run_dir / 'review'
        review.mkdir()
        self.write_json(self.run_dir / 'status.json', {'status': 'updated', 'checks': {'essence': True}})
        self.write_json(review / 'result.json', {'passed': True})
        self.assertEqual(self.run_weekly('--as-of', '2026-12-07'), 0)
        self.assertEqual(self.read_json(self.run_dir / 'status.json')['status'], 'updated')
        self.assertEqual(self.read_json(review / 'result.json'), {'passed': True})
        self.assertEqual(self.readings.read_text(), self.original)
        verified = self.private / 'weekly-readings/verification/2026-12-07/status.json'
        self.assertEqual(self.read_json(verified)['status'], 'pending')
        self.assertIn('検証用', self.read_json(verified)['detail'])
        self.assertFalse((self.run_dir / 'preparation').exists())
        self.ai.assert_not_called()

    def test_newer_complete_week_is_not_rejected(self):
        self.original = json.dumps([self.reading('2026-12-07')]) + '\n'
        self.readings.write_text(self.original)
        self.assertEqual(self.run_weekly(), 0)
        self.assertEqual(self.read_json(self.readings)[-1]['weekEnd'], self.END)
        self.feed_open.assert_called()

    def test_overlapping_different_end_is_not_republished(self):
        self.original = json.dumps([self.reading('2026-12-16')]) + '\n'
        self.readings.write_text(self.original)
        self.assertEqual(self.run_weekly(), 0)
        self.feed_open.assert_not_called()
        self.assertEqual(self.readings.read_text(), self.original)
        self.ai.assert_not_called()

    def test_later_nonoverlapping_week_does_not_block_current(self):
        self.original = json.dumps([self.reading('2026-12-28')]) + '\n'
        self.readings.write_text(self.original)
        self.assertEqual(self.run_weekly(), 0)
        self.assertEqual(self.read_json(self.readings)[-1]['weekEnd'], self.END)
        self.feed_open.assert_called()

    def test_feed_failure_stops_before_ai(self):
        self.feed_open.side_effect = ValueError('公式フィード不一致')
        self.assertEqual(self.run_weekly(), 1)
        self.assertIn('一次情報の取得に失敗', self.assert_status('failed')['detail'])
        self.allowance.assert_not_called()
        self.ai.assert_not_called()
        self.assert_no_publish()

    def test_cost_settings_each_required(self):
        for flag in ('ai_enabled', 'auto_reload_off_confirmed'):
            with self.subTest(flag=flag):
                self.write_json(self.settings, {'ai_enabled': True, 'auto_reload_off_confirmed': True, flag: False})
                self.assertEqual(self.run_weekly(), 0)
                self.assertIn('費用条件', self.assert_status('pending')['detail'])
                self.assertFalse((self.run_dir / 'attempt.json').exists())
        self.allowance.assert_not_called()
        self.ai.assert_not_called()
        self.assert_no_publish()

    def test_allowance_denied_before_attempt(self):
        self.allowance.return_value = (False, '利用枠不足')
        self.assertEqual(self.run_weekly(), 0)
        saved = self.assert_status('pending')
        self.assertEqual((saved['detail'], saved['pending_reason']), ('利用枠不足', weekly.AI_WAIT))
        self.assertFalse((self.run_dir / 'attempt.json').exists())
        self.ai.assert_not_called()
        self.assert_no_publish()

    def test_owner_interview_blocks_generation_and_preserves_source_inspection(self):
        self.interview_auto_answer = False
        # 準備実行は本人の回答待ちに到達した記録にしない。
        self.assertEqual(self.run_weekly('--prepare-only'), 0)
        self.assertNotIn('pending_reason', self.assert_status('pending'))
        self.assertEqual(self.run_weekly(), 0)
        first = self.assert_status('pending')
        self.assertEqual(first['pending_reason'], weekly.owner_interview.OWNER_CONFIRMATION)
        self.assertEqual(self.run_weekly(), 0)
        self.assertEqual(self.assert_status('pending')['interview_id'], first['interview_id'])
        self.assertTrue((self.run_dir / 'sources.json').exists())
        self.assertFalse((self.run_dir / 'attempt.json').exists())
        self.ai.assert_not_called()
        self.allowance.assert_not_called()
        self.assert_no_publish()
        self.interview_auto_answer = True
        self.assertEqual(self.run_weekly(), 0)
        self.assert_status('updated')

    def test_owner_revocation_during_review_requires_renewed_permission(self):
        def revoked(*args):
            record = weekly.owner_interview.list_requests(self.repo / 'knowledge/local')[0]
            weekly.owner_interview.record_answers(self.repo / 'knowledge/local', record['id'], {'approved': False})
            self.interview_auto_answer = False
            return True
        self.source_review.side_effect = revoked
        self.assertEqual(self.run_weekly(), 0)
        self.assertTrue(self.assert_status('pending')['interview_reapproval_required'])
        self.assert_no_publish()
        previous_attempt = self.read_json(self.run_dir / 'attempt.json')['interview_version']
        self.assertEqual(self.run_weekly(), 0)
        self.assertTrue(self.assert_status('pending')['interview_reapproval_required'])
        self.assertEqual(self.ai.call_count, 2)
        self.interview_auto_answer = True
        self.source_review.side_effect = None
        self.assertEqual(self.run_weekly(), 0)
        self.assert_status('updated')
        self.assertTrue((self.run_dir / 'attempt-history' / previous_attempt / 'review/result.json').is_file())

    def test_owner_hold_reaches_both_models_and_change_stops_publication(self):
        history = self.repo / 'knowledge/local'
        hold = {'text': '未確定の催しは掲載しない', 'evidence': '非公開の確認経緯', 'public': False, 'hold': True}
        weekly.owner_interview.record_facts(history, {'held': hold})
        prompts = []

        def model(workspace, prompt, output, **kwargs):
            prompts.append(prompt)
            if output.parent.name == 'review':
                weekly.owner_interview.record_facts(history, {'later': {**hold, 'text': '評価中に増えた保留'}})
            return self.model_result(workspace, prompt, output, **kwargs)

        self.ai.side_effect = model
        self.assertEqual(self.run_weekly(), 1)
        self.assertIn('保留した内容が評価中に変更', self.assert_status('failed')['detail'])
        self.assertEqual(len(prompts), 2)
        for prompt in prompts:
            self.assertIn('未確定の催しは掲載しない', prompt)
            self.assertNotIn('非公開の確認経緯', prompt)
        self.assert_no_publish()

    def approve_draft(self):
        """本人が原稿を読んで公開を許可した状態を作る。"""
        self.interview_auto_answer = False
        self.assertEqual(self.run_weekly(), 0)
        history = self.repo / 'knowledge/local'
        request = weekly.owner_interview.list_requests(history)[0]
        self.request_id = request['id']
        return self.record_approval()

    def record_approval(self, confirmation='本人が原稿を確認'):
        return weekly.owner_interview.record_answers(self.repo / 'knowledge/local', self.request_id, {
            'approved': True, 'confirmation': confirmation, 'public_answer_keys': ['intent'],
            'answers': {key: '確認済み' for key in weekly.owner_interview.QUESTIONS},
            'public_scope': {'service': self.draft['service'], 'article_target': None, 'sources': ['youtube:12345678901'],
                             'description': '本人が読んだ原稿', 'draft': self.draft}})

    def test_owner_text_without_editorial_metadata_still_requires_review(self):
        self.draft.pop('reason')
        self.draft['sections'][0].pop('visual')
        self.approve_draft()
        self.assertEqual(self.run_weekly(), 0)
        self.assert_status('updated')
        self.assertEqual(self.read_json(self.run_dir / 'draft/result.json'), self.draft)
        self.assertIn('"approved_draft_match": true', self.ai.call_args.args[1])
        self.source_review.assert_called_once()

    def test_approved_draft_is_reviewed_and_published_without_rewriting(self):
        self.approve_draft()
        self.assertEqual(self.run_weekly(), 0)
        self.assert_status('updated')
        self.assertEqual([call.args[2].parent.name for call in self.ai.call_args_list], ['review'])
        self.assertIn('"approved_draft_match": true', self.ai.call_args.args[1])
        self.assertNotIn('本人が原稿を確認', self.ai.call_args.args[1])
        published = self.read_json(self.readings)[0]
        self.assertEqual([published[key] for key in ('title', 'description', 'coreMessage')],
                         [self.draft[key] for key in ('title', 'description', 'coreMessage')])
        self.assertEqual([(row['title'], *row['paragraphs']) for row in published['sections']],
                         [(row['title'], row['paragraph']) for row in self.draft['sections']])
        # 記事の末尾で元の動画・noteを案内するため、公開日も残す。
        self.assertEqual({row['publishedAt'] for row in published['sources']}, {'2026-12-06T15:00:00+00:00'})
        self.assertEqual(self.read_json(self.run_dir / 'draft/result.json'), self.draft)

    def test_approved_draft_goes_through_to_the_verified_article_page(self):
        """本人が許可した原稿を、両AIの評価・出典照合・承認の照合・統合・本番の照合まで、実際のGitで通す。"""
        import importlib.util
        import improve
        import open_items
        import release
        import search_cycle
        spec = importlib.util.spec_from_file_location('scheduled_reading', Path(__file__).with_name('run-weekly-scheduled.py'))
        scheduled = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(scheduled)
        history, origin = self.repo / 'knowledge/local', scheduled.ORIGIN

        def git(*args):
            with patch.multiple(subprocess, Popen=POPEN, run=RUN):
                return CHECK_OUTPUT(['git', *args], cwd=self.repo, text=True).rstrip()
        (self.repo / '.gitignore').write_text('knowledge/local/\nsite/dist/\n')
        self.approve_draft()
        for args in (('init', '-q', '-b', 'main'), ('config', 'user.name', 'Test'), ('config', 'user.email', 'test@example.com'), ('add', '.'), ('commit', '-qm', 'Base')):
            git(*args)
        self.assertEqual(self.run_weekly(), 0)
        self.assertEqual([call.args[2].parent.name for call in self.ai.call_args_list], ['review'])
        self.assertEqual(self.second.call_args.args[0].name, 'second-review')
        self.source_review.assert_called_once()
        key = f'draft:{self.request_id[:12]}'
        sent = []

        def command(*args, **kwargs):
            if args[0] in ('node', 'gh') or args[1] in ('remote', 'ls-remote'):
                sent.append(args[1:3])
                return answer(args)
            return git(*args[1:])

        def answer(args):
            if args[0] == 'node':
                return 'fingerprint'
            if args[1] == 'remote':
                return f'git@github.com:{release.REPO}.git'
            if args[1] == 'ls-remote':
                return f'{git("rev-parse", "main")}\trefs/heads/main'
            merged = ('pr', 'merge') in sent
            return {'create': 'https://github.com/daishiman/senpai-lab/pull/99', 'view': json.dumps({
                'state': 'MERGED' if merged else 'OPEN', 'headRefOid': git('rev-parse', 'feat/weekly-2026-12-27'), 'headRefName': 'feat/weekly-2026-12-27', 'baseRefName': 'main',
                'files': [{'path': release.READINGS_FILE}], 'mergedAt': datetime.now(weekly.JST).isoformat() if merged else None})}.get(args[2], '')

        def run(args, **kwargs):
            if 'push' in args:
                return sent.append(('git', 'push'))
            return git(*args[1:])
        row, = self.read_json(self.readings)
        page = (f'<main><h1>{row["title"]}</h1><p class="reading-lede">{row["description"]}</p><p class="reading-core"><span>この記事で伝えたいこと</span><span class="phrase-text">{row["coreMessage"]}</span></p>'
                + ''.join(f'<section data-interest-section="article_part_{index}"><h2>{part["title"]}</h2><p>{"".join(part["paragraphs"])}</p></section>' for index, part in enumerate(row['sections'], 1)) + '</main>')
        path = history / 'releases/2026-12-27.json'
        path.parent.mkdir()
        with patch.multiple(release, ROOT=self.repo, HISTORY=history, deployment_ready=lambda origin: True, command=command), \
                patch.multiple(scheduled, ROOT=self.repo, PRIVATE=self.private, command=command, committed=lambda revision, file: git('show', f'{revision}:{file}')), \
                patch.object(scheduled, 'synchronize'), patch.object(scheduled, 'monotonic', side_effect=range(0, 10**6, 10**4)), patch.object(subprocess, 'run', side_effect=run), \
                patch.object(search_cycle, 'sync_dashboard', return_value=({}, True)), patch.object(improve, 'fetch', return_value=(page.encode(), 'text/html', [])):
            release.release(True, origin, weekly.date(2026, 12, 27))
            record = self.read_json(path)
            self.assertEqual(record['status'], 'submitted')
            self.assertEqual(record['interview_authorizations'][release.READINGS_FILE]['interview_id'], self.request_id)
            item = open_items.collect(history, weekly.datetime.now(weekly.JST))[0][key]
            self.assertEqual((item['title'], item['owner'], item['reason_code']), (f'読みもの（{self.END}）の公開', 'auto', 'submitted'))
            self.assertEqual(scheduled.resume_readings([path], weekly.date(2026, 12, 27)), [])
        record = self.read_json(path)
        self.assertEqual((record['status'], bool(record['verified_at'])), ('published', True))
        self.assertLess(sent.index(('git', 'push')), sent.index(('pr', 'merge')))
        items = open_items.collect(history, weekly.datetime.now(weekly.JST))[0]
        self.assertFalse([name for name in items if name.startswith(('draft:', 'release:', 'reading:'))])

    def test_approved_draft_survives_the_next_period_and_changed_sources(self):
        self.approve_draft()
        self.note_page = self.note_page.replace(self.QUOTE, '公開後に追記した文です。' + self.QUOTE, 1)
        with patch.object(weekly, 'week_end', return_value=weekly.date(2026, 12, 21)):
            self.assertEqual(self.run_weekly(), 0)
        self.assert_status('updated')
        self.assertEqual(self.read_json(self.readings)[0]['weekEnd'], self.END)

    def test_rejected_draft_returns_to_the_owner_without_another_attempt(self):
        self.approve_draft()
        self.review['passed'] = False
        self.assertEqual(self.run_weekly(), 0)
        self.assertEqual(self.assert_status('rejected')['interview_id'], self.request_id)
        self.assertEqual(self.read_json(self.run_dir / 'attempt.json')['result'], 'rejected')
        self.assert_no_publish()
        self.review['passed'] = True
        with patch.object(weekly.article_queue, 'article_period', return_value=(weekly.date(2026, 12, 7), weekly.date(2026, 12, 14))):
            self.assertEqual(self.run_weekly(), 0)
        self.ai.assert_called_once()
        self.assert_no_publish()
        # 本人が改めて許可した版は、前の評価を残して処理する。
        self.record_approval('直した原稿を本人が確認')
        self.assertEqual(self.run_weekly(), 0)
        self.assert_status('updated')
        self.assertEqual(len(list((self.run_dir / 'attempt-history').iterdir())), 1)

    def test_unfinished_review_is_retried_up_to_the_limit(self):
        self.approve_draft()
        self.source_review.side_effect = weekly.AIReviewUnavailable('照合が終わっていない')
        with patch.object(weekly.article_queue, 'article_period', return_value=(weekly.date(2026, 12, 7), weekly.date(2026, 12, 14))):
            for count in range(1, weekly.article_queue.ATTEMPTS + 1):
                self.assertEqual(self.run_weekly(), 0)
                saved = self.assert_status('pending')
                self.assertEqual((saved['attempts'], saved['interview_id'], saved['pending_reason']), (count, self.request_id, weekly.AI_WAIT))
            self.assertIn('本人の確認へ回します', saved['detail'])
            self.assertEqual(self.run_weekly(), 0)
        self.assertEqual(self.source_review.call_count, weekly.article_queue.ATTEMPTS)
        self.assertEqual(self.assert_status('pending'), saved)
        self.assert_no_publish()

    def test_a_review_is_concluded_only_when_both_ai_agree(self):
        failed = {**self.review, 'passed': False, 'reason': '根拠が足りない', 'checks': {**self.review['checks'], 'source_alignment': False}}
        self.approve_draft()
        for codex, claude, words in ((self.review, failed, 'Codexは合格: 評価結果／Claude Codeは不合格: 根拠が足りない'),
                                     (failed, self.review, 'Codexは不合格: 根拠が足りない／Claude Codeは合格: 評価結果')):
            with self.subTest(words=words):
                self.review, self.second_review = codex, claude
                self.assertEqual(self.run_weekly(), 0)
                saved = self.assert_status('pending')
                self.assertEqual(saved['pending_reason'], weekly.AI_WAIT)
                self.assertIn(words, saved['detail'])
                self.source_review.assert_not_called()
                self.assert_no_publish()
        self.review = self.second_review = failed
        self.assertEqual(self.run_weekly(), 0)
        saved = self.assert_status('rejected')
        self.assertEqual(saved['reviewers'], {'codex': '根拠が足りない', 'claude': '根拠が足りない'})
        self.assertFalse(saved['checks']['source_alignment'])
        self.assert_no_publish()

    def test_disagreement_is_distinct_from_unavailable_review(self):
        self.approve_draft()
        self.second_review = {**self.review, 'passed': False, 'reason': '支援期間を再確認'}
        self.assertEqual(self.run_weekly(), 0)
        self.assertTrue(self.assert_status('pending')['review_disagreement'])
        self.assert_no_publish()
        self.second.side_effect = weekly.AIReviewUnavailable('利用枠不足')
        self.assertEqual(self.run_weekly(), 0)
        self.assertNotIn('review_disagreement', self.assert_status('pending'))
        self.assert_no_publish()

    def test_a_missing_or_malformed_opinion_is_not_a_conclusion(self):
        self.approve_draft()
        self.second.side_effect = weekly.AIReviewUnavailable('利用枠不足')
        self.assertEqual(self.run_weekly(), 0)
        self.assertIn('独立評価について、Claude Codeの判断を得られていません', self.assert_status('pending')['detail'])
        self.second.side_effect, passing = self.claude_result, self.review
        for review, second, words in ((passing, {'passed': False}, 'Claude Codeの判断を確認できません'), ({'passed': 'false', 'checks': {}}, passing, 'Codexの判断を確認できません')):
            self.review, self.second_review = review, second
            self.assertEqual(self.run_weekly(), 0)
            self.assertIn(words, self.assert_status('pending')['detail'])
        self.source_review.assert_not_called()
        self.assert_no_publish()

    def test_a_reading_stopped_between_its_two_records_is_not_evaluated_again(self):
        self.approve_draft()
        write, shared = weekly.write_json, self.repo / 'knowledge/local/readings' / self.END / 'status.json'

        def stop(path, value):
            if path == self.run_dir / 'status.json' and value['status'] == 'updated':
                raise KeyboardInterrupt
            write(path, value)
        with patch.object(weekly, 'write_json', side_effect=stop), self.assertRaises(KeyboardInterrupt):
            self.run_weekly()
        # 公開の再開が照合する共有先には、検収した原稿の記録が残る。
        self.assertEqual(self.read_json(shared)['output_version'], weekly.owner_interview.fingerprint(self.read_json(self.readings)))
        self.assertIsNone(weekly.article_queue.waiting_draft(self.repo / 'knowledge/local', [], self.private))

    def test_an_attempt_stopped_before_its_result_continues_in_the_next_round(self):
        self.source_review.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.run_weekly()
        self.assertEqual(self.standing(), weekly.article_queue.CONTINUE)
        self.source_review.side_effect = None
        self.assertEqual(self.run_weekly(), 0)
        self.assert_status('updated')
        self.assertEqual(self.read_json(self.run_dir / 'attempt.json')['attempts'], 2)

    def standing(self):
        return weekly.article_queue.standing(self.repo / 'knowledge/local', self.END, self.private)

    def ledger(self, day=19):
        """台帳に残る、この編集期間の判断の1件。このMacだけの試行の記録は使わない。"""
        import open_items
        rows = open_items.collect(self.repo / 'knowledge/local', datetime(2026, 12, day, 9, tzinfo=weekly.JST))[0]
        return rows.get(f'reading:{self.END}')

    def next_period(self, day=25):
        """次の編集期間に入った日に、次に扱う期間の終了日。なければ None。"""
        local = self.repo / 'knowledge/local'
        ends = weekly.article_queue.unfinished(weekly.date(2026, 12, day), local, self.read_json(self.readings), self.private)
        return ends[0].isoformat() if ends else None

    def approve_scope(self, confirmation='掲載範囲だけを確認'):
        """原稿を添えず、サービス・掲載先・出典の範囲だけを許可する。"""
        request = weekly.owner_interview.list_requests(self.repo / 'knowledge/local')[0]
        return weekly.owner_interview.record_answers(self.repo / 'knowledge/local', request['id'], {
            'approved': True, 'confirmation': confirmation, 'public_answer_keys': ['intent'], 'answers': dict.fromkeys(request['questions'], '確認済み'),
            'public_scope': {'service': self.draft['service'], 'article_target': None, 'sources': ['youtube:12345678901'], 'description': '掲載範囲'}})

    def test_a_scope_approved_after_the_due_day_is_written_even_in_the_next_period(self):
        self.interview_auto_answer = False
        self.assertEqual(self.run_weekly(), 0)
        # 回答を待つ間は、自動では動かさず、本人確認の1件だけを示す。
        self.assertEqual((self.standing(), self.ledger()), (weekly.article_queue.OWNER, None))
        self.approve_scope()
        self.assertEqual(self.ledger()['owner'], 'auto')
        self.assertTrue(weekly.article_queue.work_due(weekly.date(2026, 12, 15), self.repo / 'knowledge/local', [], self.private))
        self.assertEqual(self.next_period(), self.END)
        with patch.object(weekly.article_queue, 'article_period', return_value=(weekly.date(2026, 12, 21), weekly.date(2026, 12, 24))), \
                patch.object(weekly, 'article_period', return_value=(weekly.date(2026, 12, 7), weekly.date(2026, 12, 14))):
            self.assertEqual(self.run_weekly(), 0)
        self.assert_status('updated')
        self.assertEqual((self.standing(), self.ledger()), (None, None))

    def test_failed_sources_are_read_again_up_to_the_limit_and_an_approval_starts_over(self):
        self.interview_auto_answer = False
        self.assertEqual(self.run_weekly(), 0)
        self.approve_scope()
        self.feed_open.side_effect = ValueError('公式フィード不一致')
        for count in range(1, weekly.article_queue.ATTEMPTS + 1):
            self.assertEqual(self.run_weekly(), 1)
            last = count == weekly.article_queue.ATTEMPTS
            self.assertEqual((self.assert_status('failed')['attempts'], self.ledger()['owner'], self.next_period() == self.END), (count, 'manual' if last else 'auto', not last))
        self.assertIn('自動では続けません', self.ledger()['detail'])
        self.approve_scope('取得できるようになったため、もう一度許可')
        self.assertEqual((self.next_period(), self.ledger()['owner']), (self.END, 'auto'))
        self.assertNotIn('自動では続けません', self.ledger()['detail'])
        self.assertEqual(self.run_weekly(), 1)
        self.assertEqual(self.assert_status('failed')['attempts'], 1)
        self.feed_open.side_effect = self.open_feed
        with patch.object(weekly.site_consistency, 'capture', side_effect=OSError('接続できません')):
            self.assertEqual(self.run_weekly(), 1)
        self.assertEqual((self.assert_status('failed')['attempts'], self.next_period()), (2, self.END))
        self.ai.assert_not_called()
        self.assertEqual(self.run_weekly(), 0)
        self.assert_status('updated')

    def test_a_missing_codex_answer_waits_and_continues_the_next_morning(self):
        def broken(workspace, prompt, output, **kwargs):
            output.write_text('{')
            return True

        def incomplete(workspace, prompt, output, **kwargs):
            self.write_json(output, {'decision': 'publish'})
            return True
        self.interview_auto_answer = False
        self.assertEqual(self.run_weekly(), 0)
        self.approve_scope()
        for number, failure in enumerate((TimeoutError('Codexの実行時間上限'), broken, incomplete), 1):
            with self.subTest(failure=failure):
                if number == 3:
                    # 上限までの回数だけを数え直し、応答の形の崩れも同じ扱いになることを確かめる。
                    self.write_json(self.run_dir / 'attempt.json', {**self.read_json(self.run_dir / 'attempt.json'), 'attempts': 1})
                self.ai.side_effect = failure
                self.assertEqual(self.run_weekly(), 0)
                saved = self.assert_status('pending')
                self.assertEqual((saved['pending_reason'], self.next_period(), self.ledger()['owner']), (weekly.AI_WAIT, self.END, 'auto'))
        self.assert_no_publish()
        self.ai.side_effect = self.model_result
        self.assertEqual(self.run_weekly(), 0)
        self.assert_status('updated')

    def test_pages_not_confirmed_before_publication_are_judged_again_up_to_the_limit(self):
        self.interview_auto_answer = False
        self.assertEqual(self.run_weekly(), 0)
        self.approve_scope()
        changed = {**self.site_pages, '/': {'text': ['評価の間に書き換えた事業方針です。']}}
        with patch.object(weekly.site_consistency, 'capture') as capture:
            for count, later in enumerate((OSError('接続できません'), changed, ValueError('/ の公開本文を取得できません')), 1):
                with self.subTest(count=count):
                    capture.side_effect = [self.site_pages, later]
                    self.assertEqual(self.run_weekly(), 0)
                    saved, last = self.assert_status('pending'), count == weekly.article_queue.ATTEMPTS
                    self.assertEqual((saved['pending_reason'], saved['attempts'], self.ledger()['owner'], self.next_period() == self.END),
                                     (weekly.AI_WAIT, count, 'owner' if last else 'auto', not last))
                    self.assertIn('公開の直前に', self.ledger()['detail'])
            self.assertIn('本人の確認へ回します', saved['detail'])
            # 前の評価のまま公開せず、毎回、両AIの評価からやり直す。
            self.assertEqual((self.ai.call_count, self.second.call_count), (6, 3))
            self.assert_no_publish()
            capture.side_effect, capture.return_value = None, self.site_pages
            self.approve_scope('もう一度許可')
            self.assertEqual(self.run_weekly(), 0)
        self.assert_status('updated')

    def skip(self):
        """両AIがそろって見送った状態を作る。"""
        self.draft['decision'] = 'skip'
        self.second.side_effect, self.second.return_value = None, {'decision': 'skip', 'reason': '掲載済みの内容と同じ'}
        self.assertEqual(self.run_weekly(), 0)
        self.draft['decision'] = 'publish'
        self.second.side_effect = self.claude_result
        return self.assert_status('skipped')

    def test_skip_without_second_reason_is_pending(self):
        self.draft['decision'] = 'skip'
        self.second.side_effect = None
        self.second.return_value = {'decision': 'skip', 'reason': '　'}
        self.assertEqual(self.run_weekly(), 0)
        self.assertEqual(self.assert_status('pending')['pending_reason'], weekly.AI_WAIT)
        self.assertEqual(self.readings.read_text(), self.original)

    def test_a_draft_approved_after_a_skip_is_published(self):
        self.interview_auto_answer = False
        self.assertEqual(self.run_weekly(), 0)
        self.request_id = weekly.owner_interview.list_requests(self.repo / 'knowledge/local')[0]['id']
        self.approve_scope()
        saved, version = self.skip(), self.read_json(self.run_dir / 'attempt.json')['interview_version']
        self.assertEqual((saved['interview_id'], saved['interview_version']), (self.request_id, version))
        calls = self.ai.call_count
        # 範囲だけの許可し直しでは、見送りを変えない。
        self.approve_scope('範囲をもう一度確認')
        self.assertEqual((self.standing(), self.ledger(), self.run_weekly(), self.ai.call_count), (None, None, 0, calls))
        self.record_approval()
        self.assertEqual((self.standing(), self.next_period()), (weekly.article_queue.CONTINUE, self.END))
        self.assertEqual(self.run_weekly(), 0)
        self.assert_status('updated')
        self.assertEqual(self.read_json(self.readings)[0]['title'], self.draft['title'])
        self.assertTrue((self.run_dir / 'attempt-history' / version / 'draft/result.json').is_file())

    def test_an_approved_draft_skipped_for_an_overlap_returns_to_the_owner(self):
        import open_items
        self.approve_draft()
        self.original = json.dumps([self.reading('2026-12-16')]) + '\n'
        self.readings.write_text(self.original)
        for _ in range(2):
            self.assertEqual(self.run_weekly(), 0)
            saved = self.assert_status('skipped')
            self.assertEqual((self.standing(), saved['interview_id']), (None, self.request_id))
            row = open_items.collect(self.repo / 'knowledge/local', datetime(2026, 12, 19, 9, tzinfo=weekly.JST))[0][f'draft:{self.request_id[:12]}']
            self.assertEqual((row['owner'], row['detail']), ('owner', saved['detail']))
        self.ai.assert_not_called()

    def test_only_the_approved_sources_decide_whether_a_scope_is_asked_again(self):
        self.interview_auto_answer = False
        self.assertEqual(self.run_weekly(), 0)
        approved, history = self.approve_scope(), self.repo / 'knowledge/local'
        # 許可していない候補の内容・増減と、事業情報が変わっても、質問は1件のまま評価へ進む。
        self.note_page = self.note_page.replace(self.QUOTE, '公開後に追記した文です。' + self.QUOTE, 1)
        (self.data / 'evidence.ts').write_text('')
        self.write_json(self.data / 'site.json', {**self.read_json(self.data / 'site.json'), 'workflowPrinciple': '課題から始めます。'})
        self.allowance.return_value = (False, '利用枠不足')
        self.assertEqual(self.run_weekly(), 0)
        self.assertEqual(self.assert_status('pending')['pending_reason'], weekly.AI_WAIT)
        self.assertEqual([row['id'] for row in weekly.owner_interview.list_requests(history)], [approved['id']])
        # 許可した出典そのものが変わったときと消えたときは、本人に確かめ直す。
        transcript, shared = self.vault / weekly.NOTE_DIRS['youtube'] / f'{self.TITLE}.md', history / 'readings' / self.END / 'status.json'
        original, status = transcript.read_text(), (self.run_dir / 'status.json').read_text()
        for name in ('変わった', '消えた'):
            with self.subTest(name=name):
                (self.run_dir / 'status.json').write_text(status)
                shared.write_text(status)
                transcript.write_text(original.replace(self.QUOTE, '書き換えた文です。' + self.QUOTE, 1) if name == '変わった' else original)
                if name == '消えた':
                    (self.data / 'evidence.ts').write_text(f"'used-video': {{ label: '既存出典', url: '{self.VIDEO}' }},\n")
                self.assertEqual(self.run_weekly(), 0)
                saved = self.assert_status('pending')
                self.assertEqual(saved['pending_reason'], weekly.owner_interview.OWNER_CONFIRMATION)
                self.assertNotEqual(saved['interview_id'], approved['id'])
        self.ai.assert_not_called()

    def case_led(self):
        """取得漏れがあっても候補から進める、2026年12月21日からの編集期間にする。"""
        class Later(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 12, 24, 9, tzinfo=weekly.JST)
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(weekly, 'datetime', Later))
        self.END = '2026-12-24'
        self.run_dir = self.private / 'weekly-readings' / self.END

    def test_an_approved_source_that_could_not_be_read_waits_without_a_new_question(self):
        self.case_led()
        self.interview_auto_answer = False
        self.assertEqual(self.run_weekly(), 0)
        approved, history = self.approve_scope(), self.repo / 'knowledge/local'
        transcript = self.vault / weekly.NOTE_DIRS['youtube'] / f'{self.TITLE}.md'
        original = transcript.read_text()

        def failed_feed(request, **kwargs):
            if 'youtube' in request.full_url:
                raise ValueError('公式フィード不一致')
            return self.open_feed(request, **kwargs)
        # 媒体の一覧の取得失敗も、投稿1件の取得失敗も、同じ許可のまま上限まで続ける。
        for count in range(1, weekly.article_queue.ATTEMPTS + 1):
            with self.subTest(count=count):
                last = count == weekly.article_queue.ATTEMPTS
                self.feed_open.side_effect = failed_feed if count == 1 else self.open_feed
                transcript.write_text(original if count == 1 else '# 本文なし\n')
                self.assertEqual(self.run_weekly(), 0)
                saved = self.assert_status('pending')
                self.assertEqual((saved['pending_reason'], saved['attempts'], saved['interview_id']), (weekly.article_queue.SOURCE_WAIT, count, approved['id']))
                self.assertIn(f'許可した出典を取得できませんでした（{self.TITLE}）', saved['detail'])
                self.assertEqual((self.ledger(25)['owner'], self.next_period() == self.END), ('manual' if last else 'auto', not last))
        self.assertIn('許可し直す', self.ledger(25)['next_action'])
        self.assertEqual([row['id'] for row in weekly.owner_interview.list_requests(history)], [approved['id']])
        self.ai.assert_not_called()
        # 取得できたうえで内容が違うときは、本人に確かめる。
        self.approve_scope('もう一度許可')
        status = (self.run_dir / 'status.json').read_text()
        transcript.write_text(original.replace(self.QUOTE, '書き換えた文です。' + self.QUOTE, 1))
        self.assertEqual(self.run_weekly(), 0)
        saved = self.assert_status('pending')
        self.assertEqual(saved['pending_reason'], weekly.owner_interview.OWNER_CONFIRMATION)
        self.assertNotEqual(saved['interview_id'], approved['id'])
        # 元の内容で取得できれば、同じ許可のまま公開まで進む。
        for folder in (self.run_dir, history / 'readings' / self.END):
            (folder / 'status.json').write_text(status)
        transcript.write_text(original)
        self.assertEqual(self.run_weekly(), 0)
        self.assertEqual(self.assert_status('updated')['interview_id'], approved['id'])

    def test_a_period_stopped_before_the_question_can_be_read_again_and_then_ended(self):
        def cli(*args):
            with patch.object(sys, 'argv', ['owner_interview.py', '--history', str(self.repo / 'knowledge/local'), *args]):
                weekly.owner_interview.main()
        self.interview_auto_answer = False
        self.feed_open.side_effect = ValueError('公式フィード不一致')
        for _ in range(weekly.article_queue.ATTEMPTS):
            self.assertEqual(self.run_weekly(), 1)
        self.assertEqual((self.standing(), self.next_period() == self.END, self.ledger()['owner']), (weekly.article_queue.RETURNED, False, 'manual'))
        self.assertIn(f'owner_interview.py read-again {self.END}', self.ledger()['next_action'])
        cli('read-again', self.END)
        self.assertEqual((self.standing(), self.next_period(), self.ledger()['owner']), (weekly.article_queue.CONTINUE, self.END, 'auto'))
        self.assertEqual(self.run_weekly(), 1)
        self.assertEqual((self.assert_status('failed')['attempts'], self.next_period()), (1, self.END))
        # 取得できれば本人確認が出て、取り下げるとこの期間を終える。
        self.feed_open.side_effect = self.open_feed
        self.assertEqual(self.run_weekly(), 0)
        self.assertEqual(self.standing(), weekly.article_queue.OWNER)
        cli('dismiss', self.assert_status('pending')['interview_id'], '--reason', '今回は作らない')
        self.assertEqual((self.standing(), self.next_period() == self.END, self.ledger()), (None, False, None))

    def test_a_draft_that_fails_the_checks_returns_to_the_owner_instead_of_waiting(self):
        self.interview_auto_answer = False
        self.assertEqual(self.run_weekly(), 0)
        self.approve_scope()
        self.draft['sections'][0]['evidence'][0]['quote'] = '一次情報に存在しない架空の引用です'
        self.assertEqual(self.run_weekly(), 1)
        self.assertNotIn('pending_reason', self.assert_status('failed'))
        self.assertEqual((self.standing(), self.next_period() == self.END, self.ledger()['owner']), (weekly.article_queue.RETURNED, False, 'owner'))
        self.assertEqual(self.run_weekly(), 0)
        self.ai.assert_called_once()

    def test_a_period_overlapping_a_published_one_leaves_the_reason(self):
        self.original = json.dumps([self.reading('2026-12-16')]) + '\n'
        self.readings.write_text(self.original)
        self.assertEqual(self.run_weekly(), 0)
        self.assertIn('重なる', self.assert_status('skipped')['detail'])
        self.assertIsNone(self.standing())

    def test_article_outside_owner_scope_is_not_published(self):
        self.interview_auto_answer = False
        self.assertEqual(self.run_weekly(), 0)
        request = weekly.owner_interview.list_requests(self.repo / 'knowledge/local')[0]
        weekly.owner_interview.record_answers(self.repo / 'knowledge/local', request['id'], {'approved': True,
            'confirmation': '本人確認', 'answers': dict.fromkeys(request['questions'], '確認済み'), 'public_answer_keys': ['intent'],
            'public_scope': {'service': 'training', 'article_target': None, 'sources': list(request['context']['sources'])[:1], 'description': '研修の記事'}})
        self.assertEqual(self.run_weekly(), 1)
        self.assertIn('範囲', self.assert_status('failed')['detail'])
        self.assert_no_publish()

    def test_allowance_denied_before_review_waits_for_the_next_round(self):
        self.allowance.side_effect = [(True, '利用可'), (True, '利用可'), (False, '利用枠不足')]
        self.assertEqual(self.run_weekly(), 0)
        saved = self.assert_status('pending')
        self.assertEqual((saved['detail'], saved['pending_reason']), ('利用枠不足', weekly.AI_WAIT))
        self.assertEqual(self.read_json(self.run_dir / 'attempt.json')['result'], weekly.article_queue.JUDGMENT_WAIT)
        self.assert_no_publish()
        self.allowance.side_effect = None
        self.assertEqual(self.run_weekly(), 0)
        self.assert_status('updated')

    def test_invalid_quote_stops_before_review(self):
        self.draft['sections'][0]['evidence'][0]['quote'] = '一次情報に存在しない架空の引用です'
        self.assertEqual(self.run_weekly(), 1)
        self.assertIn('原文に存在しない', self.assert_status('failed')['detail'])
        self.ai.assert_called_once()
        self.assert_no_publish()

    def test_rejected_review_does_not_publish_or_retry(self):
        self.review['checks']['novelty'] = False
        self.assertEqual(self.run_weekly(), 0)
        self.assertFalse(self.assert_status('rejected')['checks']['novelty'])
        self.assertEqual(self.run_weekly(), 0)
        self.assertEqual(self.ai.call_count, 2)
        self.assert_no_publish()

    def test_feedback_failure_stops_publication(self):
        check = next(iter(self.review['feedback_checks'].values()))
        check['passed'] = False
        self.assertEqual(self.run_weekly(), 0)
        self.assertEqual(self.assert_status('rejected')['feedback_checks'], self.review['feedback_checks'])
        self.source_review.assert_not_called()
        self.assert_no_publish()

    def test_feedback_changed_during_verification_stops_publication(self):
        rules_path = self.repo / weekly.editorial_feedback.RULES_PATH

        def updated_rules(*_args):
            document = self.read_json(rules_path)
            document['rules'][0]['requirement'] += '新しい条件。'
            self.write_json(rules_path, document)
            return True

        self.source_review.side_effect = updated_rules
        self.assertEqual(self.run_weekly(), 1)
        self.assertIn('再評価', self.assert_status('failed')['detail'])
        self.assert_no_publish()

    def test_used_sources_excluded_by_normalized_url(self):
        (self.vault / weekly.NOTE_DIRS['youtube'] / '別の公開動画.md').unlink()
        (self.data / 'evidence.ts').write_text(
            "'used-video': { label: '既存出典', url: 'https://youtu.be/12345678901' },\n"
        )
        self.original = json.dumps([self.reading('2026-12-07', [{'url': self.NOTE}])]) + '\n'
        self.readings.write_text(self.original)
        self.assertEqual(self.run_weekly(), 0)
        self.assertEqual(self.read_json(self.run_dir / 'sources.json')['candidates'], [])
        self.assert_status('pending')  # 未確認の動画が残るため再確認可能。
        self.allowance.assert_not_called()
        self.ai.assert_not_called()
        self.assert_no_publish()

    def test_duplicate_article_title_rejected_before_review(self):
        (self.data / 'articles.ts').write_text(f"title: '{self.draft['title']}',\n")
        self.assertEqual(self.run_weekly(), 1)
        self.assertIn('同じ見出し', self.assert_status('failed')['detail'])
        self.ai.assert_called_once()
        self.assert_no_publish()

    def test_model_skip_is_persisted_and_prevents_retry(self):
        self.draft.update(decision='skip', reason='新しい論点なし')
        self.second.side_effect = None
        self.second.return_value = {'decision': 'skip', 'reason': '掲載済みの内容と同じ'}
        self.assertEqual(self.run_weekly(), 0)
        saved = self.assert_status('skipped')
        self.assertEqual((saved['detail'], saved['reviewers']), ('新しい論点なし', {'codex': '新しい論点なし', 'claude': '掲載済みの内容と同じ'}))
        # 2つのAIへ、同じ指示と資料を渡す。
        self.assertEqual(self.second.call_args.args[1], self.ai.call_args.args[1])
        self.assertEqual(self.second.call_args.kwargs, {'provider': 'claude'})
        self.assertEqual(self.run_weekly(), 0)
        self.ai.assert_called_once()
        self.second.assert_called_once()
        self.assert_no_publish()

    def test_skip_without_agreement_waits_and_is_judged_again(self):
        self.draft.update(decision='skip', reason='新しい論点なし')
        outcomes = ((weekly.AIReviewUnavailable('利用枠不足'), '得られていません', 1), (subprocess.TimeoutExpired('claude', 240), '得られていません', 2),
                    ([{'reason': '判断なし'}], '確認できません', 1), ([{'decision': 'publish', 'reason': '具体例が新しい'}], '判断が分かれました', 2))
        for outcome, detail, number in outcomes:
            with self.subTest(detail=detail, outcome=outcome):
                if number == 1:
                    (self.run_dir / 'attempt.json').unlink(missing_ok=True)
                self.second.side_effect = outcome
                self.assertEqual(self.run_weekly(), 0)
                saved = self.assert_status('pending')
                self.assertIn(detail, saved['detail'])
                self.assertEqual(saved['pending_reason'], weekly.AI_WAIT)
                attempt = self.read_json(self.run_dir / 'attempt.json')
                self.assertEqual((attempt['result'], attempt['attempts']), (weekly.article_queue.JUDGMENT_WAIT, number))
                # 準備だけの実行は、判断待ちの記録を変えない。
                self.assertEqual(self.run_weekly('--prepare-only'), 0)
                self.assertEqual(self.assert_status('pending'), saved)
        self.assert_no_publish()
        self.draft.update(decision='publish')
        self.second.side_effect = self.claude_result
        self.assertEqual(self.run_weekly(), 0)
        self.assert_status('updated')

    def test_unfinished_source_review_waits_instead_of_being_rejected(self):
        self.source_review.side_effect = weekly.AIReviewUnavailable('出典照合が終わっていません')
        self.assertEqual(self.run_weekly(), 0)
        self.assertEqual(self.assert_status('pending')['pending_reason'], weekly.AI_WAIT)
        self.assert_no_publish()
        self.source_review.side_effect = None
        self.assertEqual(self.run_weekly(), 0)
        self.assert_status('updated')

    def test_ai_failure_stops_before_publish(self):
        self.ai.side_effect = None
        self.ai.return_value = False
        self.assertEqual(self.run_weekly(), 0)
        saved = self.assert_status('pending')
        self.assertIn('終了しません', saved['detail'])
        self.assertEqual(saved['pending_reason'], weekly.AI_WAIT)
        self.ai.assert_called_once()
        self.assert_no_publish()

    def test_publish_record_duplicate_guard(self):
        with self.assertRaisesRegex(ValueError, '当週の読みものは反映済み'):
            weekly.publish_record({'weekEnd': self.END}, [{'weekEnd': self.END}], self.run_dir)
        self.assert_no_publish()

    def test_existing_week_prevents_reprocessing(self):
        self.original = json.dumps([self.reading(self.END)]) + '\n'
        self.readings.write_text(self.original)
        self.assertEqual(self.run_weekly(), 0)
        self.feed_open.assert_not_called()
        self.ai.assert_not_called()
        self.assert_no_publish()

    def test_success_replaces_preview_and_prevents_duplicate_week(self):
        (self.vault / weekly.NOTE_DIRS['note'] / 'X長文投稿-prompt作成 - 2026-12-10_作る前に確認すること.md').write_text(
            '# 投稿文（短文）\n## 投稿1｜型\n**テーマ**: 完成条件を先に決める\n# 投稿文（長文）\n## 目的を先に言葉にする\n', encoding='utf-8')
        prompts = []
        original = self.model_result
        self.ai.side_effect = lambda workspace, prompt, output, *, schema, raise_on_timeout=False: (prompts.append(prompt), original(workspace, prompt, output, schema=schema))[1]
        self.assertEqual(self.run_weekly(), 0)
        record, = self.read_json(self.readings)
        self.assertEqual(record['weekEnd'], self.END)
        self.assertEqual(record['coreMessage'], self.draft['coreMessage'])
        # 未公開のX原稿は候補の非公開記録に残す。本人が公開範囲を認めた原典のみを生成に渡す。
        self.assertNotIn('目的を先に言葉にする', prompts[0])
        self.assertEqual(self.read_json(self.run_dir / 'sources.json')['signals'][0]['themes'], ['完成条件を先に決める'])
        self.assertIn(self.draft['coreMessage'], (self.knowledge / 'senpai-lab 週次読みもの.md').read_text())
        self.assertEqual([source['url'] for source in record['sources']], [self.VIDEO + '&t=1s'])
        self.assertEqual(record['sections'][0]['sourceIds'], [record['sources'][0]['id']])
        self.assertEqual(self.assert_status('updated')['sources'], record['sources'])
        self.assertIn(self.VIDEO, (self.knowledge / 'senpai-lab 週次読みもの.md').read_text())
        self.assertEqual((self.live / 'new.txt').read_text(), '新プレビュー')
        self.assertFalse((self.live / 'old.txt').exists())
        self.assertFalse(list((self.repo / 'site').glob('.site-build-*')))
        self.assertEqual(self.commands.call_count, 4)
        self.assertEqual(self.ai.call_count, 2)
        self.assertEqual(self.run_weekly(), 0)
        self.assertEqual(self.ai.call_count, 2)
        self.assertEqual(self.read_json(self.readings), [record])
        self.thumbnails.assert_called_once_with([{'url': self.VIDEO + '&t=1s'}])

    def test_quality_failure_restores_original_data_and_preview(self):
        def fail_quality(command, **kwargs):
            if 'tools/site-quality/quality.py' in command:
                raise subprocess.CalledProcessError(1, command)
            return self.build_command(command, **kwargs)

        self.commands.side_effect = fail_quality
        self.assertEqual(self.run_weekly(), 1)
        self.assert_status('failed')
        self.assertEqual(self.commands.call_count, 4)
        self.fingerprint.assert_not_called()
        self.assert_original()

    def test_failed_publication_leaves_no_new_image_and_keeps_existing_ones(self):
        image = refresh.VIDEO_THUMBNAILS / '12345678901.jpg'
        image.parent.mkdir(parents=True)
        self.thumbnails.side_effect = lambda videos: image.write_bytes(b'new')
        self.fingerprint.return_value = 'changed\n'
        for before in (None, b'old'):
            with self.subTest(before=before):
                if before:
                    image.write_bytes(before)
                with self.assertRaisesRegex(ValueError, 'ソースが変更'):
                    weekly.publish_record(self.reading(self.END, [{'url': self.VIDEO + '&t=1s'}]), [], self.run_dir)
                self.assertEqual(image.is_file(), before is not None)
                self.assert_original()

    def test_browser_check_uses_a_python_that_has_playwright(self):
        # 定期実行用のPythonにPlaywrightがなく、画面検査が毎回不合格になっていた。
        for installed, path, expected in ((True, '/other/python3', sys.executable), (False, '/other/python3', '/other/python3'),
                                          (False, None, sys.executable)):
            with self.subTest(installed=installed, path=path), patch.object(publishing, 'find_spec', return_value=installed or None), \
                 patch.object(publishing.shutil, 'which', side_effect=lambda name: path if name == 'python3' else None):
                self.assertEqual(publishing.browser_python(), expected)
        with patch.object(publishing, 'browser_python', return_value='/other/python3'):
            self.assertEqual(self.run_weekly(), 0)
        self.assertEqual([call.args[0][0] for call in self.commands.call_args_list if 'tools/site-quality/quality.py' in call.args[0]], ['/other/python3'])

    def test_each_build_stage_failure_restores_original(self):
        for stage in ('check', 'build', 'tools/aio/公開前チェック.py'):
            with self.subTest(stage=stage):
                def fail_stage(command, **kwargs):
                    if stage in command:
                        raise subprocess.CalledProcessError(1, command)
                    return self.build_command(command, **kwargs)

                self.commands.side_effect = fail_stage
                with self.assertRaises(subprocess.CalledProcessError):
                    publishing.publish_data(self.readings, [], [{'new': True}], self.run_dir)
                self.assert_original()
        self.fingerprint.assert_not_called()

    def test_partial_edit_keeps_the_format_and_matches_the_reviewed_data(self):
        with self.assertRaisesRegex(ValueError, '一致しません'):
            publishing.publish_data(self.readings, [], [{'new': True}], self.run_dir, text='[{"new": false}]')
        self.assert_no_publish()
        text = '[{"new":   true}]\n'
        publishing.publish_data(self.readings, [], [{'new': True}], self.run_dir, text=text)
        self.assertEqual(self.readings.read_text(), text)

    def test_fingerprint_mismatch_restores_original(self):
        self.fingerprint.return_value = 'changed\n'
        self.assertEqual(self.run_weekly(), 1)
        self.assertIn('ソースが変更', self.assert_status('failed')['detail'])
        self.assert_original()

    def test_preview_replacement_failure_restores_backup_and_data(self):
        rename = Path.rename

        def fail_replacement(path, target):
            if path.name == 'dist' and path.parent.name.startswith('.site-build-'):
                raise OSError('プレビュー差し替え失敗')
            return rename(path, target)

        with patch.object(Path, 'rename', fail_replacement):
            self.assertEqual(self.run_weekly(), 1)
        self.assertEqual(self.assert_status('failed')['detail'], 'プレビュー差し替え失敗')
        self.assert_original()

    def test_failed_backup_restore_preserves_previous_preview_for_recovery(self):
        rename = Path.rename

        def fail_replacement_and_restore(path, target):
            if (path.name == 'dist' and path.parent.name.startswith('.site-build-')) or path.name.startswith('.site-rollback-'):
                raise OSError('差し替えと復元が失敗')
            return rename(path, target)

        with patch.object(Path, 'rename', fail_replacement_and_restore):
            self.assertEqual(self.run_weekly(), 1)
        backup, = (self.repo / 'site').glob('.site-rollback-*')
        self.assertEqual((backup / 'old.txt').read_text(), '旧プレビュー')
        self.assertEqual(self.readings.read_text(), self.original)
        self.assertIn(str(backup), self.assert_status('failed')['detail'])

    def test_first_build_succeeds_without_previous_preview(self):
        (self.live / 'old.txt').unlink()
        self.live.rmdir()
        self.assertEqual(self.run_weekly(), 0)
        self.assertEqual((self.live / 'new.txt').read_text(), '新プレビュー')
        self.assertFalse(list((self.repo / 'site').glob('.site-rollback-*')))

    def test_concurrent_data_change_is_preserved(self):
        changed = '[{"other": true}]\n'

        def change_data(*args, **kwargs):
            self.readings.write_text(changed)
            return 'fingerprint\n'

        self.fingerprint.side_effect = change_data
        self.assertEqual(self.run_weekly(), 1)
        self.assert_status('failed')
        self.assertEqual(self.readings.read_text(), changed)
        self.assertEqual((self.live / 'old.txt').read_text(), '旧プレビュー')

    def test_stale_previous_data_rejected_before_build(self):
        with self.assertRaisesRegex(ValueError, '反映対象のデータが変更'):
            publishing.publish_data(self.readings, [{'stale': True}], [{'new': True}], self.run_dir)
        self.assert_no_publish()


if __name__ == '__main__':
    unittest.main()
