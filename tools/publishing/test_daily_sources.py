import json
import unittest
from copy import deepcopy
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

import daily_sources as daily
from reconcile import JST


NOW = datetime(2026, 12, 23, 13, tzinfo=JST)
PROFILES = {'youtube': 'https://www.youtube.com/channel/UC' + 'a' * 22,
            'note': 'https://note.com/example'}
VAULT = Path('/private/example-vault')


def published(medium, serial, at='2026-12-23T09:00:00+09:00', title=None):
    url = (f'https://www.youtube.com/watch?v={serial:011d}' if medium == 'youtube'
           else f'https://note.com/example/n/n{serial}')
    return {'title': title or f'発信{serial}', 'publishedAt': at, 'url': url}


class DailySourcesTest(unittest.TestCase):
    def test_recent_official_bodies_hash_and_private_path(self):
        video = published('youtube', 1)
        note = published('note', 2)
        transcript = '1:01 公開動画の文字起こしです。'
        body = '公開されたnoteの本文です。'
        with patch.object(daily, 'publication_profiles', return_value=PROFILES), \
                patch.object(daily, 'collect_posts', return_value=({'youtube': [video], 'note': [note]}, [])) as feed, \
                patch.object(daily, 'note_index', return_value=({'title': {}}, {})) as index, \
                patch('weekly_readings.youtube_text', return_value=(transcript, '/private/vault/note.md')) as youtube, \
                patch('weekly_readings.note_text', return_value=body) as read_note:
            result = daily.collect_latest(VAULT, NOW)
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(result['observed_at'], NOW.isoformat())
        self.assertEqual(result['window_days'], 30)
        self.assertEqual([source['url'] for source in result['sources']], [video['url'], note['url']])
        self.assertEqual(result['sources'][0]['textHash'], sha256(transcript.encode()).hexdigest())
        self.assertEqual(result['sources'][1]['textHash'], sha256(body.encode()).hexdigest())
        self.assertTrue(all(source['status'] == 'confirmed' for source in result['sources']))
        self.assertTrue(all(source['confirmed_at'] == NOW.isoformat() for source in result['sources']))
        self.assertEqual(result['media']['youtube']['confirmed_count'], 1)
        self.assertEqual(result['media']['note']['confirmed_count'], 1)
        self.assertNotIn('vault', json.dumps(result))
        self.assertFalse(result['missing'])
        feed.assert_called_once_with(PROFILES)
        index.assert_called_once()
        youtube.assert_called_once_with(video, VAULT, {'title': {}})
        read_note.assert_called_once_with(note)

    def test_today_included_and_future_older_posts_excluded_and_latest_first_capped(self):
        boundary = published('note', 1, '2026-11-24T00:00:00+09:00')
        old = published('note', 2, '2026-11-23T23:59:59+09:00')
        today = published('note', 3)
        current = published('note', 4, NOW.isoformat())
        future_today = published('note', 5, '2026-12-23T13:00:01+09:00')
        tomorrow = published('note', 6, '2026-12-24T00:00:00+09:00')
        posts = [boundary, old, future_today, today, tomorrow, current]
        older_video = published('youtube', 1, '2026-11-23T00:00:00+09:00')
        with patch.object(daily, 'publication_profiles', return_value=PROFILES), \
                patch.object(daily, 'collect_posts', return_value=({'youtube': [older_video], 'note': posts}, [])), \
                patch('weekly_readings.note_text', return_value='確認済み本文') as read_note:
            capped = daily.collect_latest(None, NOW, max_recent=2)
            self.assertEqual([source['url'] for source in capped['sources']], [current['url'], today['url']])
            self.assertEqual(capped['media']['note']['selected_count'], 2)
            self.assertEqual(capped['media']['note']['feed_count'], 6)
            self.assertEqual(read_note.call_count, 2)
            full = daily.collect_latest(None, NOW, max_recent=5)
            self.assertEqual([source['url'] for source in full['sources']], [current['url'], today['url'], boundary['url']])
        self.assertEqual(full['status'], 'complete')
        self.assertEqual(full['media']['youtube']['selected_count'], 0)

    def test_cloud_keeps_only_confirmed_note_and_reports_video_transcript_missing(self):
        video = published('youtube', 1)
        note = published('note', 2)
        with patch.object(daily, 'publication_profiles', return_value=PROFILES), \
                patch.object(daily, 'collect_posts', return_value=({'youtube': [video], 'note': [note]}, [])), \
                patch.object(daily, 'note_index') as index, patch('weekly_readings.youtube_text') as youtube, \
                patch('weekly_readings.note_text', return_value='確認済み公開記事'):
            result = daily.collect_latest(None, NOW)
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['media']['youtube']['status'], 'partial')
        self.assertEqual(result['media']['youtube']['confirmed_count'], 0)
        self.assertEqual(result['media']['note']['status'], 'complete')
        self.assertEqual([source['url'] for source in result['sources']], [note['url']])
        self.assertEqual(result['missing'][0]['url'], video['url'])
        self.assertIn('文字起こし', result['missing'][0]['reason'])
        index.assert_not_called()
        youtube.assert_not_called()

    def test_excluded_revenue_title_recorded_without_reading_or_using_body(self):
        forbidden = published('youtube', 1, title='年商１億円を目指す')
        note = published('note', 2, title='月商 100万円を目標にする')
        allowed = published('note', 3, title='AIの見積書作成を改善する')
        with patch.object(daily, 'publication_profiles', return_value=PROFILES), \
                patch.object(daily, 'collect_posts', return_value=({'youtube': [forbidden], 'note': [note, allowed]}, [])), \
                patch.object(daily, 'note_index') as index, patch('weekly_readings.youtube_text') as youtube, \
                patch('weekly_readings.note_text', return_value='確認済み公開記事') as read_note:
            result = daily.collect_latest(VAULT, NOW)
        self.assertEqual(result['status'], 'complete')
        self.assertEqual([source['url'] for source in result['sources']], [allowed['url']])
        self.assertEqual({source['url'] for source in result['excluded']}, {note['url'], forbidden['url']})
        self.assertEqual(result['media']['youtube']['excluded_count'], 1)
        self.assertEqual(result['media']['note']['excluded_count'], 1)
        self.assertFalse(result['missing'])
        index.assert_not_called()
        youtube.assert_not_called()
        read_note.assert_called_once_with(allowed)

    def test_one_media_feed_failure_and_body_failure_do_not_stop_other_confirmed_sources(self):
        unreadable = published('note', 1)
        readable = published('note', 2, at='2026-12-23T08:00:00+09:00')
        with patch.object(daily, 'publication_profiles', return_value=PROFILES), \
                patch.object(daily, 'collect_posts', return_value=({'note': [unreadable, readable]}, ['youtube'])), \
                patch('weekly_readings.note_text', side_effect=[URLError('通信失敗'), '確認済み本文']):
            result = daily.collect_latest(None, NOW)
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['media']['youtube']['status'], 'unavailable')
        self.assertEqual(result['media']['note']['status'], 'partial')
        self.assertEqual(result['media']['note']['missing_count'], 1)
        self.assertEqual([source['url'] for source in result['sources']], [readable['url']])
        self.assertEqual(len(result['missing']), 2)

    def test_video_identity_failure_describes_needed_source_without_error_text(self):
        video = published('youtube', 1)
        note = published('note', 2)
        with patch.object(daily, 'publication_profiles', return_value=PROFILES), \
                patch.object(daily, 'collect_posts', return_value=({'youtube': [video], 'note': [note]}, [])), \
                patch.object(daily, 'note_index', return_value=({}, {})), \
                patch('weekly_readings.youtube_text', side_effect=ValueError('private')), \
                patch('weekly_readings.note_text', return_value='確認済み公開記事'):
            result = daily.collect_latest(VAULT, NOW)
        reason = result['missing'][0]['reason']
        self.assertIn('文字起こし', reason)
        self.assertNotIn('private', reason)
        self.assertEqual(result['media']['note']['confirmed_count'], 1)

    def test_vault_read_failure_does_not_leak_path_or_stop_note(self):
        video = published('youtube', 1)
        note = published('note', 2)
        with patch.object(daily, 'publication_profiles', return_value=PROFILES), \
                patch.object(daily, 'collect_posts', return_value=({'youtube': [video], 'note': [note]}, [])), \
                patch.object(daily, 'note_index', side_effect=FileNotFoundError('/private/vault/raw-notes.md')), \
                patch('weekly_readings.youtube_text') as youtube, \
                patch('weekly_readings.note_text', return_value='確認済み公開記事'):
            result = daily.collect_latest(VAULT, NOW)
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['media']['youtube']['missing_count'], 1)
        self.assertEqual(result['media']['note']['confirmed_count'], 1)
        self.assertNotIn('/private/', json.dumps(result))
        youtube.assert_not_called()

    def test_changed_feed_profile_invalidates_all_confirmed_bodies(self):
        video = published('youtube', 1)
        note = published('note', 2)
        changed = {**PROFILES, 'note': 'https://note.com/other'}
        with patch.object(daily, 'publication_profiles', side_effect=[PROFILES, changed]), \
                patch.object(daily, 'collect_posts', return_value=({'youtube': [video], 'note': [note]}, [])), \
                patch('weekly_readings.note_text', return_value='確認済み公開記事'):
            result = daily.collect_latest(None, NOW)
        self.assertEqual(result['status'], 'unavailable')
        self.assertFalse(result['sources'])
        self.assertTrue(all(row['status'] == 'unavailable' and row['confirmed_count'] == 0 for row in result['media'].values()))
        self.assertTrue(any('発信元設定' in entry['reason'] for entry in result['missing']))

    def test_communication_failure_or_invalid_timestamp_is_not_a_success(self):
        with patch.object(daily, 'publication_profiles', return_value=PROFILES), \
                patch.object(daily, 'collect_posts', side_effect=URLError('通信失敗')):
            failed = daily.collect_latest(None, NOW)
        self.assertEqual(failed['status'], 'unavailable')
        self.assertFalse(failed['sources'])
        bad = published('note', 1, at='2026-12-23T12:00:00')
        with patch.object(daily, 'publication_profiles', return_value=PROFILES), \
                patch.object(daily, 'collect_posts', return_value=({'note': [bad]}, ['youtube'])), \
                patch('weekly_readings.note_text') as read_note:
            invalid = daily.collect_latest(None, NOW)
        self.assertEqual(invalid['status'], 'partial')
        self.assertEqual(invalid['media']['note']['missing_count'], 1)
        self.assertFalse(invalid['sources'])
        read_note.assert_not_called()

    def test_check_time_and_limit_require_explicit_conditions(self):
        with self.assertRaises(ValueError):
            daily.collect_latest(None, NOW.replace(tzinfo=None))
        for invalid in (0, -1, True, 1.5):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                daily.collect_latest(None, NOW, max_recent=invalid)


class VerifiedVideoMergeTest(unittest.TestCase):
    def setUp(self):
        self.video = published('youtube', 1)
        self.note = published('note', 2)
        self.transcript = '1:01 公開動画の文字起こしです。'
        self.checked_at = NOW - timedelta(hours=1)
        self.previous = self.capture(VAULT, self.checked_at)
        self.fresh = self.capture(None, NOW)

    def capture(self, vault, now, *, videos=None, failed=None, note_body='確認済みnote本文'):
        videos = [self.video] if videos is None else videos
        failed = [] if failed is None else failed
        feeds = {'youtube': videos, 'note': [self.note]}
        for medium in failed:
            del feeds[medium]
        with patch.object(daily, 'publication_profiles', return_value=PROFILES), \
                patch.object(daily, 'collect_posts', return_value=(feeds, failed)), \
                patch.object(daily, 'note_index', return_value=({}, {})), \
                patch('weekly_readings.youtube_text', return_value=(self.transcript, '/private/vault/source.md')), \
                patch('weekly_readings.note_text', side_effect=note_body if isinstance(note_body, Exception) else None,
                      return_value=note_body):
            return daily.collect_latest(vault, now)

    def test_merge_exact_confirmed_video_preserves_previous_body_confirmation_time(self):
        previous = deepcopy(self.previous)
        fresh = deepcopy(self.fresh)
        # D1の旧フォーマットに付随する私的な値も、補完する公開原典には引き継がない。
        previous['sources'][0]['vaultPath'] = '/private/vault/source.md'
        merged = daily.merge_verified_videos(fresh, previous, NOW)
        self.assertEqual(merged['status'], 'complete')
        self.assertEqual(merged['observed_at'], NOW.isoformat())
        self.assertEqual(merged['media']['youtube']['status'], 'complete')
        self.assertEqual(merged['media']['youtube']['confirmed_count'], 1)
        self.assertEqual(merged['media']['youtube']['missing_count'], 0)
        self.assertFalse(merged['missing'])
        video = next(source for source in merged['sources'] if source['medium'] == 'youtube')
        self.assertEqual(video['text'], self.transcript)
        self.assertEqual(video['textHash'], sha256(self.transcript.encode()).hexdigest())
        self.assertEqual(video['confirmed_at'], self.checked_at.isoformat())
        self.assertEqual(video['title'], self.video['title'])
        self.assertEqual(video['url'], self.video['url'])
        self.assertNotIn('/private/', json.dumps(merged))
        self.assertEqual(fresh, self.fresh)
        self.assertEqual(previous['sources'][0]['vaultPath'], '/private/vault/source.md')

    def test_latest_video_not_in_previous_stays_missing_and_counts_remain_partial(self):
        new_video = published('youtube', 3, at='2026-12-23T12:30:00+09:00')
        fresh = self.capture(None, NOW, videos=[new_video, self.video])
        merged = daily.merge_verified_videos(fresh, self.previous, NOW)
        self.assertEqual(merged['status'], 'partial')
        self.assertEqual(merged['media']['youtube']['selected_count'], 2)
        self.assertEqual(merged['media']['youtube']['confirmed_count'], 1)
        self.assertEqual(merged['media']['youtube']['missing_count'], 1)
        self.assertEqual([row['url'] for row in merged['missing']], [new_video['url']])

    def test_latest_feed_unavailable_never_uses_old_videos(self):
        fresh = self.capture(None, NOW, failed=['youtube'])
        self.assertEqual(fresh['media']['youtube']['status'], 'unavailable')
        self.assertEqual(daily.merge_verified_videos(fresh, self.previous, NOW), fresh)
        self.assertEqual([source['medium'] for source in fresh['sources']], ['note'])

    def test_note_missing_is_not_replaced_by_old_note(self):
        fresh = self.capture(None, NOW, note_body=URLError('本文取得失敗'))
        merged = daily.merge_verified_videos(fresh, self.previous, NOW)
        self.assertEqual(merged['status'], 'partial')
        self.assertEqual(merged['media']['note']['status'], 'partial')
        self.assertEqual([source['medium'] for source in merged['sources']], ['youtube'])
        self.assertEqual([row['medium'] for row in merged['missing']], ['note'])

    def test_changed_title_url_or_date_and_bad_hash_body_status_or_timestamp_cannot_merge(self):
        invalid_fields = (
            {'title': '変更されたタイトル'},
            {'url': 'https://youtu.be/00000000001'},
            {'publishedAt': '2026-12-23T09:01:00+09:00'},
            {'textHash': '0' * 64},
            {'text': 'ハッシュと異なる本文'},
            {'text': '', 'textHash': sha256(b'').hexdigest()},
            {'status': 'unverified'},
            {'medium': 'note'},
            {'confirmed_at': '2026-12-23T12:00:00'},
            {'confirmed_at': '2026-12-23T08:00:00+09:00'},
            {'confirmed_at': '2026-12-23T12:30:00+09:00'},
        )
        for invalid in invalid_fields:
            with self.subTest(invalid=invalid):
                previous = deepcopy(self.previous)
                previous['sources'][0].update(invalid)
                self.assertEqual(daily.merge_verified_videos(self.fresh, previous, NOW), self.fresh)

    def test_invalid_or_ambiguous_previous_snapshot_cannot_merge(self):
        previous = deepcopy(self.previous)
        previous['sources'].append(previous['sources'][0].copy())
        self.assertEqual(daily.merge_verified_videos(self.fresh, previous, NOW), self.fresh)
        self.assertEqual(daily.merge_verified_videos(self.fresh, None, NOW), self.fresh)
        for invalid_at in (None, '2026-12-23T12:00:00', '2026-12-23T14:00:00+09:00'):
            with self.subTest(invalid_at=invalid_at):
                previous = {**self.previous, 'observed_at': invalid_at}
                self.assertEqual(daily.merge_verified_videos(self.fresh, previous, NOW), self.fresh)
        self.assertEqual(daily.merge_verified_videos(self.fresh, self.previous, NOW + timedelta(days=1)), self.fresh)


if __name__ == '__main__':
    unittest.main()
