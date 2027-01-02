import csv
import io
import json
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import evidence_inventory as review
import source_identity as identity
from weekly_readings import read_youtube_transcript, youtube_text


class EvidenceInventoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dist = Path(self.tmp.name)

    def page(self, route, html):
        path = self.dist / route / 'index.html'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html, encoding='utf-8')

    def test_faq_occurrences_keep_claim_and_every_page(self):
        markup = '''<main><details class="question"><summary>どう改善する？</summary>
        <div class="answer"><p>結果を確かめながら次の仕事に生かします。</p>
        <div class="reference-body"><p class="reference-label">回答に関連する参考情報</p><p>日報は組み合わせ方の例です。</p><ul aria-label="関連する発信・出典"><li>
        <a data-source-id="video" href="https://www.youtube.com/watch?v=abcdefghijk&amp;t=22s">改善方法</a>
        </li></ul></div></div></details></main>'''
        self.page('one', markup)
        self.page('two', markup)
        _, claims, sources = review.inventory(self.dist)
        self.assertEqual(len(claims), 1)
        claim = claims[0]
        self.assertEqual(claim['sourceId'], 'youtube:abcdefghijk')
        self.assertEqual(claim['url'], 'https://www.youtube.com/watch?v=abcdefghijk&t=22s')
        self.assertEqual(claim['context'], 'どう改善する？ 結果を確かめながら次の仕事に生かします。 回答に関連する参考情報 日報は組み合わせ方の例です。')
        self.assertEqual({loc['page'] for loc in claim['locations']}, {'/one/', '/two/'})
        self.assertEqual(len(sources), 1)

    def test_bibliography_context_and_listing(self):
        self.page('reading', '''<main><article><h1>業務改善</h1>
        <section><h2>実践</h2><p>仕事で困っていることを整理する。</p></section>
        <section><h2>関連する動画・記事・資料</h2><ul aria-label="関連する発信・出典"><li>
        <a data-source-id="article" href="https://note.com/ishida_man/n/abcd">業務改善を始める理由</a>
        </li></ul></section></article><section><div><a href="https://note.com/ishida_man/n/abcd"><span class="media-title">原題</span><time datetime="2026-12-20T00:00:00+00:00">12月20日</time></a></div></section></main>
        <footer><a href="https://note.com/ishida_man">note</a></footer>''')
        with patch.object(review, 'collect_posts', side_effect=AssertionError('ネットワーク参照禁止')), patch.object(review, 'transcript_candidates', side_effect=AssertionError('Vault参照禁止')):
            corpus = review.audit(self.dist, None)
        self.assertEqual(corpus['counts']['anchors'], 3)
        self.assertEqual(corpus['counts']['confirmedSources'], 0)
        claims = {row['kind']: row for row in corpus['claims']}
        self.assertIn('仕事で困っていることを整理する。', claims['evidence']['locations'][0]['context'])
        self.assertEqual(claims['listing']['label'], '原題')
        self.assertEqual(claims['listing']['publishedAt'], '2026-12-20T00:00:00+00:00')
        self.assertEqual(claims['navigation']['sourceId'], 'account:https://note.com/ishida_man')

    def test_no_built_pages_fails(self):
        with self.assertRaisesRegex(ValueError, '公開HTML'):
            review.inventory(self.dist)

    def test_equivalent_video_labels_preserve_the_original_displays(self):
        markup = '''<main><section><h2>業務改善</h2><p>実務で試す。</p><ul aria-label="関連する発信・出典"><li>
        <a data-source-id="video" href="https://www.youtube.com/watch?v=abcdefghijk&amp;t=22s">{label}</a>
        </li></ul></section></main>'''
        labels = ['YouTube｜改善方法', '<span class="video-meta">YouTubeで見る ・0:22〜</span><span class="media-title">改善方法</span>', '<span>改善方法</span><span class="chapter-time">0:22〜</span>']
        for index, label in enumerate(labels):
            self.page(str(index), markup.format(label=label))
        _, claims, _ = review.inventory(self.dist)
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0]['label'], '改善方法')
        self.assertEqual(len(claims[0]['locations']), 3)
        self.assertEqual(len({loc['label'] for loc in claims[0]['locations']}), 3)

    def test_public_transcript_only(self):
        path = self.dist / 'video.md'
        text = '実際に業務で使った話。' * 10
        path.write_text(f'# 内部メモ\n公開しない内容\n## 文字起こし\n0:000 秒{text}\n5:545 分 54 秒{text}\n# 記録\n6:002 秒内部メモ\n', encoding='utf-8')
        transcript = read_youtube_transcript(path)
        self.assertEqual(len(transcript.splitlines()), 2)
        self.assertNotIn('内部メモ', transcript)
        self.assertIn('5:545 分 54 秒', transcript)

    def test_inline_and_disclosure_links_keep_context(self):
        self.page('one', '''<main><p>この発信を参考にします。<a href="https://youtu.be/abcdefghijk" aria-label="動画"><img src="cover.jpg"/></a></p>
        <section><h2>支援方法</h2><p>実際に試します。</p><details class="related-sources"><summary>出典</summary><a data-source-id="article" href="https://note.com/ishida_man/n/abcd">記事</a></details></section>
        <a href="https://example.com">サイト</a><span/><script>無視する文</script></main>''')
        _, claims, _ = review.inventory(self.dist)
        self.assertEqual(len(claims), 2)
        self.assertEqual(claims[0]['label'], '動画')
        self.assertIn('この発信を参考にします。', claims[0]['context'])
        self.assertIn('実際に試します。', claims[1]['context'])
        self.assertEqual(claims[1]['locations'][0]['heading'], '支援方法')
        self.assertNotIn('無視する文', claims[1]['context'])

    def test_bibliography_outside_main_does_not_invent_context(self):
        self.page('one', '<section><h2>関連する動画・記事・資料</h2><ul aria-label="関連する発信・出典"><li><a data-source-id="video" href="https://youtu.be/abcdefghijk">動画</a></li></ul></section>')
        _, claims, _ = review.inventory(self.dist)
        self.assertNotIn('context', claims[0]['locations'][0])


class EvidenceSourcesTests(unittest.TestCase):
    profiles = {'note': 'https://note.com/ishida_man', 'youtube': 'https://www.youtube.com/channel/UCxxxxxxxxxxxxxxxxxxxxxx'}
    video_id = 'abcdefghijk'
    fallback_id = 'lmnopqrstuv'
    video_url = 'https://www.youtube.com/watch?v=' + video_id
    fallback_url = 'https://www.youtube.com/watch?v=' + fallback_id
    note_url = profiles['note'] + '/n/n123'

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.vault = self.root / 'vault'
        self.video_dir = self.vault / identity.NOTE_DIRS['youtube']
        self.video_dir.mkdir(parents=True)
        self.archive = self.video_dir / '旧'
        self.archive.mkdir()

    def transcript(self, name, url='', date='2026-12-20', last='4:15', folder=None):
        path = (folder or self.video_dir) / f'Y_{date}_{name}.md'
        text = '業務で使った結果を確かめる。' * 12
        path.write_text(f'# {name}\n{url}\n## 文字起こし\n0:000 秒{text}\n{last}4 分 15 秒{text}\n', encoding='utf-8')
        return path

    def studio_csv(self, records, name='videos-2026.csv'):
        folder = self.video_dir / '分析'
        folder.mkdir(exist_ok=True)
        with (folder / name).open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(['コンテンツ', '動画のタイトル', '動画公開時刻', '長さ'])
            writer.writerows(records)

    def response(self, url, payload=None, status=200):
        response = io.BytesIO(json.dumps(payload or {}).encode())
        response.status = status
        response.geturl = lambda: url
        return response

    def source(self, video_id):
        return {'id': f'youtube:{video_id}', 'url': 'https://www.youtube.com/watch?v=' + video_id, 'medium': 'youtube', 'kind': 'post'}

    def test_full_audit_uses_public_feeds_and_saved_transcripts(self):
        video = self.transcript('業務改善', self.video_url)
        fallback = self.transcript('公開日の旧録画', date='2026-12-19', last='4:15', folder=self.archive)
        (self.video_dir / 'Y_2026-12-19_旧録画.md').symlink_to(fallback)
        (self.video_dir / 'Y_2026-12-20_メモ.md').write_text(self.video_url)
        (self.video_dir / 'Y_不明.md').write_text('公開情報とは別のファイル')
        outside = self.root / 'outside.md'
        outside.write_text('非公開資料')
        (self.video_dir / 'Y_2026-12-20_外部.md').symlink_to(outside)
        self.studio_csv([
            ('unknown', '別動画', 'Dec 20, 2026', 200),
            (self.fallback_id, '旧録画', '誤り', 280),
            (self.fallback_id, '旧録画', 'Dec 19, 2026', 280),
            (self.fallback_id, '旧録画複製', 'Dec 19, 2026', 280),
        ])
        dist = self.root / 'dist'
        dist.mkdir()
        (dist / 'index.html').write_text(f'''<main><p><a href="{self.video_url}">改善</a></p><p><a href="{self.fallback_url}">旧録画</a></p><p><a href="{self.note_url}">記事</a></p></main><footer><a href="{self.profiles['note']}">note一覧</a><a href="https://note.com/別人/n/nabcd">他者の投稿</a></footer>''')
        feeds = {'youtube': [{'url': self.video_url, 'title': '業務改善', 'publishedAt': '2026-12-19T16:00:00+00:00'}], 'note': [{'url': self.note_url, 'title': 'note原題', 'publishedAt': '2026-12-20T00:00:00+00:00'}]}

        def fake_urlopen(request, timeout):
            if '/oembed?' in request.full_url:
                title = '業務改善' if self.video_id in request.full_url else '旧録画'
                return self.response(request.full_url, {'title': title, 'author_url': self.profiles['youtube']})
            return self.response(request.full_url)

        with patch.object(review, 'publication_profiles', return_value=self.profiles), \
             patch.object(review, 'collect_posts', return_value=(feeds, [])), \
             patch.object(review, 'urlopen', side_effect=fake_urlopen), \
             patch.object(identity, 'urlopen', side_effect=fake_urlopen), \
             patch.object(review, 'read_note_source', return_value={'title': 'note原題', 'text': '記事本文', 'publishedAt': None}):
            corpus = review.audit(dist, self.vault)
        sources = {source['url']: source for source in corpus['sources']}
        self.assertEqual(corpus['counts']['confirmedSources'], 4)
        self.assertIn('公開URL・公式題名・公開日一致', sources[self.video_url]['sourceKind'])
        self.assertIn('Studioの公開日・公式題名・動画長一致', sources[self.fallback_url]['sourceKind'])
        self.assertEqual(sources[self.note_url]['feedTitle'], 'note原題')
        self.assertEqual(sources[self.profiles['note']]['status'], 'confirmed')
        self.assertEqual(len(sources[self.note_url]['textHash']), 64)
        self.assertIn('発信者本人', next(source['reason'] for source in sources.values() if source['status'] == 'unverified'))

    def test_metadata_and_account_fail_closed(self):
        with patch.object(identity, 'urlopen', return_value=self.response(self.video_url, {'title': '原題'})):
            with self.assertRaisesRegex(ValueError, '公式YouTube'):
                identity.video_metadata(self.video_url)
        invalid = {'id': 'account:wrong', 'url': 'https://note.com/wrong', 'kind': 'account', 'medium': 'note'}
        source = review.collect_source(invalid, self.vault, {}, {}, {}, self.profiles, {})
        self.assertEqual(source['status'], 'unverified')
        account = {'id': 'account:note', 'url': self.profiles['note'], 'kind': 'account', 'medium': 'note'}
        with patch.object(review, 'urlopen', return_value=self.response('https://note.com/redirected')):
            source = review.collect_source(account, self.vault, {}, {}, {}, self.profiles, {})
        self.assertIn('URLが変更された', source['reason'])

    def test_video_identity_and_transcript_fail_closed(self):
        source = self.source(self.video_id)
        with patch.object(identity, 'video_metadata', return_value={'title': '公開動画'}):
            with self.assertRaisesRegex(ValueError, '動画ID・題名'):
                review.checked_video(source, self.vault, {}, {}, {}, {})
            feeds = {self.video_url: {'title': '公開動画', 'publishedAt': '2026-12-19T16:00:00+00:00'}}
            with self.assertRaisesRegex(ValueError, '文字起こしが一意'):
                review.checked_video(source, self.vault, {}, {}, {}, feeds)
            record = {self.video_id: {'title': '公開動画', 'publishedAt': '2026-12-20', 'duration': 280}}
            missing = self.video_dir / 'Y_2026-12-20_手順.md'
            missing.write_text('文字起こしがありません')
            wrong_duration = self.transcript('短い録画', last='1:05')
            with self.assertRaisesRegex(ValueError, '動画長'):
                review.checked_video(source, self.vault, {}, {'2026-12-20': {missing, wrong_duration}}, record, {})
            correct_a = self.transcript('録画A', last='4:20')
            correct_b = self.transcript('録画B', last='4:21')
            with self.assertRaisesRegex(ValueError, '一意'):
                review.checked_video(source, self.vault, {}, {'2026-12-20': {correct_a, correct_b}}, record, {})

    def test_weekly_uses_verified_url_and_day_without_studio_export(self):
        source = self.transcript('旧題名', self.video_url, folder=self.archive)
        post = {'title': '新しい公開題名', 'url': self.video_url, 'publishedAt': '2026-12-20T00:00:00+00:00'}
        with patch.object(identity, 'video_metadata', return_value={'title': post['title']}):
            text, path = youtube_text(post, self.vault, {})
            self.assertEqual(text, read_youtube_transcript(source))
            self.assertEqual(path, str(source.relative_to(self.vault).with_suffix('')))
            source.unlink()
            self.transcript('別の動画', date='2026-12-20', folder=self.archive)
            with self.assertRaisesRegex(ValueError, '一意'):
                youtube_text(post, self.vault, {})

    def test_weekly_uses_same_confirmed_studio_fallback(self):
        source = self.transcript('旧録画', date='2026-12-19', folder=self.archive)
        self.studio_csv([(self.fallback_id, '旧録画', 'Dec 19, 2026', 280)])
        post = {'title': '旧録画', 'url': self.fallback_url, 'publishedAt': '2026-12-19T00:00:00+00:00'}
        with patch.object(identity, 'video_metadata', return_value={'title': '旧録画'}):
            text, path = youtube_text(post, self.vault, {})
            self.assertEqual(text, read_youtube_transcript(source))
            self.assertEqual(path, str(source.relative_to(self.vault).with_suffix('')))
            self.transcript('同じ長さの別録画', date='2026-12-19', folder=self.archive)
            with self.assertRaisesRegex(ValueError, '一意'):
                youtube_text(post, self.vault, {})

    def test_studio_record_and_transcript_paths_are_scoped(self):
        self.studio_csv([(self.video_id, '公開題名', 'Dec 20, 2026', 280)])
        folder = self.video_dir / '分析'
        foreign = self.root / 'foreign.csv'
        foreign.write_text('非公開資料')
        (folder / 'videos-z.csv').symlink_to(foreign)
        records = review.studio_records(self.vault, {self.video_id})
        self.assertEqual(records[self.video_id]['publishedAt'], '2026-12-20')

    def test_cli_checks_output_location_and_writes_inventory(self):
        dist = self.root / 'dist'
        dist.mkdir()
        (dist / 'index.html').write_text('<a href="https://note.com/ishida_man">note</a>')
        base = ['evidence_inventory.py', '--dist', str(dist)]
        for args in (['--inventory-only', '--output', str(dist / 'public.json')], ['--output', str(self.root / 'audit.json')]):
            with patch.object(sys, 'argv', [*base, *args]), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                review.main()
        output = self.root / 'private' / 'audit.json'
        with patch.object(sys, 'argv', [*base, '--inventory-only', '--output', str(output)]), redirect_stdout(io.StringIO()):
            review.main()
        self.assertEqual(json.loads(output.read_text())['counts']['anchors'], 1)
        with patch.object(sys, 'argv', [*base, '--vault', str(self.vault), '--output', str(output)]), \
             patch.object(review, 'audit', return_value={'counts': {}, 'sources': [{'id': 'video', 'status': 'unverified', 'reason': '未取得'}]}), redirect_stdout(io.StringIO()) as console:
            review.main()
        self.assertIn('未取得', console.getvalue())


if __name__ == '__main__':
    unittest.main()
