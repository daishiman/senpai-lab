"""公式資料の取得結果から差分、失敗、判断の履歴を維持することを確かめる。"""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import sys
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError
from urllib.request import Request

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plugins/senpai-lab-growth/scripts"))
import cloudflare_updates as updates


class CloudflareUpdatesTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.history = Path(temporary.name)
        self.configuration = self.history / 'test-sources.json'
        self.sources = [
            {'id': 'feed', 'kind': 'rss', 'url': 'https://developers.cloudflare.com/changelog/rss/test.xml', 'area': 'test'},
            {'id': 'docs', 'kind': 'document', 'url': 'https://developers.cloudflare.com/test/', 'area': 'test'},
        ]
        self.now = datetime(2026, 12, 19, 10, tzinfo=timezone.utc)
        self.data = {'feed': {}, 'docs': '料金は未変更'}
        self.calls = []
        self.folder = self.history / 'cloudflare-updates'
        self.write(self.configuration, {'sources': self.sources, 'areas': {'test': {'cost_access': '費用・権限', 'verification': ['existing-test.py']}}})

    @staticmethod
    def write(path, value):
        path.write_text(json.dumps(value, ensure_ascii=False))

    def fetch(self, source, previous):
        self.calls.append(source['id'])
        result = self.data[source['id']]
        if isinstance(result, Exception):
            raise result
        return result, {'etag': 'sample'}

    def capture(self, day=0, force=False):
        with patch.object(updates, 'SOURCES', self.configuration):
            return updates.capture(self.history, self.now + timedelta(days=day), self.write, force=force, fetcher=self.fetch)

    def test_changes_and_failures_keep_successful_snapshots(self):
        first = self.capture()
        self.assertEqual(first['status'], 'ok')
        self.assertEqual(len(first['pending']), 1)
        self.capture()
        self.assertEqual(len(self.calls), 2)
        self.data['docs'] = '新しい料金'
        self.data['feed'] = {'id': {'title': 'New feature', 'url': 'https://developers.cloudflare.com/changelog/post/id/', 'description': 'Change'}}
        second = self.capture(1)
        self.assertEqual(second['changed'], 2)
        self.assertEqual(len(second['pending']), 3)
        previous = next(source for source in second['sources'] if source['id'] == 'docs')
        self.data['docs'] = OSError('取得失敗')
        third = self.capture(2)
        self.assertEqual(third['status'], 'partial')
        failed = next(source for source in third['sources'] if source['id'] == 'docs')
        self.assertEqual(failed['snapshot'], previous['snapshot'])
        self.assertEqual(failed['last_success_at'], previous['checked_at'])
        self.assertEqual(len(third['pending']), 3)
        context = updates.review_context(self.history)
        self.assertEqual(context['pending_count'], 3)
        self.assertIn('新しい料金', json.dumps(context, ensure_ascii=False))

    def test_decision_and_304_do_not_lose_pending(self):
        first = self.capture()
        self.data = {'feed': None, 'docs': None}
        second = self.capture(1)
        self.assertEqual(second['pending'], first['pending'])
        path = self.folder / 'decisions' / f"{first['pending'][0]['id']}.json"
        path.parent.mkdir()
        self.write(path, {'state': 'verified', 'reason': '改良'})
        self.assertEqual(len(updates.latest(self.history)['pending']), 1)
        self.write(path, {'state': 'verified', 'reason': '改良', 'reviewed_at': self.now.isoformat(), 'cost_evidence': '無料枠',
                          'access_evidence': '公開', 'applied_version': 'commit', 'verification': [{'result': 'pass', 'evidence': '検収記録'}]})
        self.assertEqual(updates.latest(self.history)['pending'], [])

    def test_cross_review_uses_public_difference_and_prior_ai_decision(self):
        first = self.capture()
        identifier = first['pending'][0]['id']
        folder = self.history / 'insights' / '2026-12-20'
        folder.mkdir(parents=True)
        self.write(folder / 'ai.json', {'status': 'generated', 'cloudflare_review': [
            {'id': identifier, 'decision': 'review-code', 'reason': '非公開の検討記録'},
            {'id': 'not-a-real-change', 'decision': 'verified'},
        ]})
        old = self.history / 'insights' / '2026-12-13'
        old.mkdir()
        self.write(old / 'ai.json', {'status': 'generated', 'cloudflare_review': [{'id': identifier, 'decision': 'no-change'}]})
        bad = self.history / 'insights' / '2026-12-06'
        bad.mkdir()
        (bad / 'ai.json').write_text('broken JSON')
        failed = self.history / 'insights' / '2026-11-29'
        failed.mkdir()
        self.write(failed / 'ai.json', {'status': 'failed'})
        context = updates.review_context(self.history)
        self.assertEqual(context['changes'][0]['previous_ai_review'], {'week': '2026-12-20', 'decision': 'review-code'})
        self.assertEqual(context['changes'][0]['official_excerpt'], '料金は未変更')
        self.assertNotIn('非公開の検討記録', json.dumps(context, ensure_ascii=False))
        self.assertEqual(len(updates.pending_changes(self.folder)), 1)
        self.data['docs'] = '変更後の仕様'
        self.capture(1)
        self.assertNotEqual(updates.review_context(self.history)['changes'][0]['id'], identifier)
        self.assertEqual(updates.review_context(self.history, prefer_code_reviews=True)['changes'][0]['id'], identifier)

    def test_sample_compatibility_date_refresh_preserves_raw_snapshot_and_does_not_create_action(self):
        entry = {'title': 'Workers Example', 'url': 'https://developers.cloudflare.com/changelog/post/test/',
                 'description': 'Example: { "compatibility_date" : "2026-12-19" , "assets": {} }'}
        self.data['feed'] = {'entry': entry}
        self.sources[0]['reviewed_example_templates'] = {updates.example_template(entry, self.now.isoformat()): entry['url']}
        self.write(self.configuration, {'sources': self.sources, 'areas': {'test': {'cost_access': '費用・権限', 'verification': ['existing-test.py']}}})
        initial = self.capture()
        # 同じ本文の再取得・304応答でも原本と観測時刻を保持する。
        self.capture(1)
        self.data['feed'] = None
        self.capture(1, force=True)
        updated = {**entry, 'description': entry['description'].replace('2026-12-19', '2026-12-21')}
        self.data['feed'] = {'entry': updated}
        report = self.capture(2)
        feed = next(row for row in report['sources'] if row['id'] == 'feed')
        self.assertEqual(feed['example_date_only'], 1)
        self.assertEqual(feed['changes'], [])
        self.assertEqual(report['pending'], initial['pending'])
        self.assertEqual(updates.read_json(self.folder / feed['snapshot'], {})['data']['entry'], updated)
        self.data['feed'] = {'entry': {**updated, 'description': updated['description'].replace('2026-12-21', '2026-12-22') + ' New fee applies.'}}
        self.assertEqual(len(self.capture(3)['pending']), 2)

    def test_only_reviewed_example_template_is_normalized(self):
        before_at, after_at = '2026-12-19T15:23:08+09:00', '2026-12-22T06:40:50+09:00'
        old = {'title': 'Examples', 'url': 'https://developers.cloudflare.com/changelog/post/example/',
               'description': 'compatibilityDate: "2026-12-19", compatibility_date = "2026-12-19"'}
        new = {**old, 'description': old['description'].replace('2026-12-19', '2026-12-21')}
        signature = updates.example_template(old, before_at)
        reviewed = {signature: old['url']}
        self.assertTrue(updates.example_date_refresh(old, new, (before_at,), after_at, reviewed))
        self.assertFalse(updates.example_date_refresh(old, new, (before_at,), after_at, {}))
        for changed in ({**new, 'title': 'New title'}, {**new, 'description': new['description'] + ' Pricing changed'},
                        {**new, 'description': new['description'].replace('2026-12-21', '2026-12-20')},
                        {**new, 'description': new['description'].replace('2026-12-21', '<取得日>')}):
            self.assertFalse(updates.example_date_refresh(old, changed, (before_at,), after_at, reviewed))
        self.assertFalse(updates.example_date_refresh(old, new, ('bad',), after_at, reviewed))
        self.assertFalse(updates.example_date_refresh(old, new, (before_at,), before_at, reviewed))
        self.assertFalse(updates.example_date_refresh(old, new, ('2026-12-19T10:00:00',), after_at, reviewed))
        required = {**old, 'description': 'Required configuration: ' + old['description']}
        changed = {**required, 'description': required['description'].replace('2026-12-19', '2026-12-21')}
        self.assertFalse(updates.example_date_refresh(required, changed, (before_at,), after_at, reviewed))
        self.assertIsNone(updates.example_template({'description': 'GA from 2026-12-19'}, before_at))

    def test_document_and_rss_parsing(self):
        self.assertEqual(updates.document_text(b'---\nmetadata: value\n---\n\n# Price\n\n$25\n', 'text/markdown'), '# Price\n\n$25')
        rss = b'<rss><channel><item><title>Product</title><link>https://developers.cloudflare.com/changelog/post/id/</link><guid>id</guid><description><![CDATA[<p>New release</p>]]></description></item></channel></rss>'
        self.assertEqual(updates.rss_entries(rss)['id']['description'], 'New release')
        with self.assertRaises(ValueError):
            updates.document_text(b'<html>Access denied</html>', 'text/html')
        for raw in (b'<rss/>', b'<rss><channel><item><title>unofficial</title><link>https://example.com/</link></item></channel></rss>'):
            with self.assertRaises(ValueError):
                updates.rss_entries(raw)
        for raw in (b'---\nmissing closing marker', b'\n\n'):
            with self.assertRaises(ValueError):
                updates.document_text(raw, 'text/markdown')

    def test_fetch_restricts_urls_and_supports_conditional_get(self):
        document = self.sources[1]
        previous = {'url': document['url'], 'etag': '"old"', 'last_modified': 'yesterday', 'digest': 'old'}
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = b'# Official price\n'
        response.headers = {'Content-Type': 'text/markdown', 'ETag': '"new"'}
        with patch.object(updates, 'build_opener') as build:
            opened = build.return_value.open
            opened.return_value = response
            data, headers = updates.fetch(document, previous)
            request = opened.call_args.args[0]
            self.assertEqual(request.get_header('If-none-match'), '"old"')
            self.assertEqual(request.get_header('If-modified-since'), 'yesterday')
            self.assertEqual(data, '# Official price')
            self.assertEqual(headers['etag'], '"new"')
            opened.side_effect = HTTPError(document['url'], 304, 'not modified', {}, None)
            self.assertEqual(updates.fetch(document, previous), (None, {}))
            opened.side_effect = HTTPError(document['url'], 503, 'unavailable', {}, None)
            with self.assertRaises(HTTPError):
                updates.fetch(document, previous)
            opened.side_effect = None
            with patch.object(updates, 'MAX_BYTES', 1), self.assertRaises(ValueError):
                updates.fetch(document, {})
            response.headers = {'Content-Type': 'application/xml'}
            response.read.return_value = b'<rss><channel/></rss>'
            self.assertEqual(updates.fetch(self.sources[0], {})[0], {})
        with self.assertRaises(ValueError):
            updates.fetch({**document, 'url': 'https://example.com/'}, {})
        redirect = updates.OfficialRedirect()
        request = Request(document['url'])
        with self.assertRaises(ValueError):
            redirect.redirect_request(request, None, 302, '', {}, 'https://example.com/')
        self.assertEqual(redirect.redirect_request(request, None, 302, '', {}, document['url']).full_url, document['url'])

    def test_feed_edits_daily_force_and_error_status(self):
        self.assertEqual(updates.review_context(self.history)['status'], 'not-collected')
        self.assertIn('未取得', updates.render(None, self.now))
        self.capture()
        self.data['feed'] = {f'id{i}': {'title': f'New feature {i}', 'url': 'https://developers.cloudflare.com/changelog/post/id/', 'description': 'Change'} for i in range(6)}
        second = self.capture(force=True)
        self.assertEqual(len(second['pending']), 7)
        self.assertIn('残りの要再評価', updates.render(second, self.now))
        self.assertIn('2日以上', updates.render(second, self.now + timedelta(days=2)))
        self.data['feed']['id0']['description'] = 'Edited'
        third = self.capture(1)
        self.assertIn('rss-edited', [item['type'] for item in third['pending']])
        self.data = {'feed': OSError('offline'), 'docs': OSError('offline')}
        self.assertEqual(self.capture(2)['status'], 'error')
        self.assertTrue(updates.decision_complete({'state': 'not-applicable', 'reviewed_at': '2026-12-23', 'cost_evidence': 'not needed',
                                                   'access_evidence': 'not needed', 'reason': '対象外'}))
        self.assertFalse(updates.decision_complete({'state': 'verified', 'reviewed_at': 'today', 'cost_evidence': 'free',
                                                    'access_evidence': 'public', 'reason': '実施'}))

    def test_undecided_changes_are_not_crowded_out_by_decided_ones(self):
        rows = [{'id': f'{number:02d}', 'source_id': 's', 'source_url': 'https://developers.cloudflare.com/x/', 'type': 'rss-new', 'title': '更新',
                 'detected_at': f'2026-12-{24 - number // 5:02d}T07:00:00+09:00', 'decision': 'planned' if number < 40 else 'pending'} for number in range(42)]
        with patch.object(updates, 'latest', return_value={'status': 'ok', 'checked_at': None, 'errors': [], 'pending': rows}):
            self.assertEqual({row['id'] for row in updates.review_context(self.history, undecided=True)['changes']}, {'40', '41'})

    def test_undecided_changes_already_tried_go_to_the_back(self):
        rows = [{'id': f'{number:02d}', 'source_id': 's', 'source_url': 'https://developers.cloudflare.com/x/', 'type': 'rss-new', 'title': '更新',
                 'detected_at': '2026-12-24T07:00:00+09:00', 'decision': 'pending'} for number in range(3)]
        with patch.object(updates, 'latest', return_value={'status': 'ok', 'checked_at': None, 'errors': [], 'pending': rows}):
            order = lambda: [row['id'] for row in updates.review_context(self.history, undecided=True)['changes']]
            first = order()
            updates.record_attempts(self.history, [first[0], '判断済み'], datetime(2026, 12, 24, 13, 30, tzinfo=timezone.utc), lambda path, data: path.write_text(json.dumps(data)))
            self.assertEqual(order(), [*first[1:], first[0]])
            updates.record_attempts(self.history, [first[1]], datetime(2026, 12, 24, 13, 30, tzinfo=timezone.utc), lambda path, data: path.write_text(json.dumps(data)))
            self.assertEqual(set(updates.read_json(updates.attempts_path(self.history), {})), set(first[:2]))

    def test_new_decision_requires_both_reviewers(self):
        base = {'state': 'not-applicable', 'reviewed_at': '2026-12-24T09:00:00+09:00', 'cost_evidence': '無料',
                'access_evidence': '変更なし', 'reason': '対象外'}
        entry = {'verdict': 'not-applicable', 'evidence': '独立した判断'}
        both = {'codex': entry, 'claude': entry}
        self.assertTrue(updates.decision_complete({**base, 'reviewers': both}))
        for reviewers in (None, {'codex': entry}, {**both, 'claude': {**entry, 'evidence': ''}}, {**both, 'claude': {**entry, 'verdict': 'adopt'}}):
            with self.subTest(reviewers):
                self.assertFalse(updates.decision_complete({**base, 'reviewers': reviewers}))
        # 日付を確認できない判断を、旧来の記録として完了にしない。
        self.assertFalse(updates.decision_complete({**base, 'reviewed_at': 'today'}))
        applied = {**base, 'state': 'verified', 'applied_version': 'v1', 'verification': [{'result': 'pass', 'evidence': '本番確認'}]}
        self.assertFalse(updates.decision_complete({**applied, 'reviewers': both}))
        self.assertTrue(updates.decision_complete({**applied, 'reviewers': {'codex': {**entry, 'verdict': 'adopt'}, 'claude': {**entry, 'verdict': 'verified'}}}))


if __name__ == '__main__':
    unittest.main()
