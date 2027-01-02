from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import URLError

import akashi_events as a

NOW = datetime(2026, 12, 21, 11, tzinfo=timezone.utc)


def snapshot(when=NOW, events=None):
    return {'source': a.GROUP_URL, 'checkedAt': a.iso(when), 'events': events or []}


def item(identifier=5312372):
    return {'groupId': a.GROUP_ID, 'privacySettings': {'type': 'public'}, 'status': 'open',
            'id': identifier, 'name': 'Claude Code勉強会',
            'start': {'utc': '2026-12-23T09:30:00Z'}, 'end': {'utc': '2026-12-23T12:00:00Z'},
            'details': {'longUrl': f'https://peatix.com/event/{identifier}',
                        'description': '<p>会話で試す<br>勉強会です。</p><script>公開しない</script><h2>この回で扱うこと</h2><ul><li>実際に試す</li></ul><h2>日時</h2><p>23日</p>'},
            'locationSettings': {'venueName': 'ソラトウミ', 'venueAddress': '明石市'},
            'tickets': [{'currency': {'code': 'JPY'}, 'price': 1000}]}


class EventTests(unittest.TestCase):
    def test_public_event_fields_and_source(self):
        event = a.public_event(item(), NOW)
        self.assertEqual(event['title'], 'Claude Code勉強会')
        self.assertEqual(event['url'], 'https://peatix.com/event/5312372')
        self.assertEqual(event['intro'], ['会話で試す 勉強会です。'])
        self.assertEqual(event['topics'], ['実際に試す'])
        self.assertEqual(event['fee'], '1,000円')
        self.assertEqual(a.validate(snapshot(events=[event]))['events'], [event])

    def test_written_time_corrects_the_date_field(self):
        def event(text, start='2026-12-22T21:30:00Z', end='2026-12-23T00:00:00Z'):
            base = item()
            return a.public_event({**base, 'start': {'utc': start}, 'end': {'utc': end},
                                   'details': {**base['details'], 'description': text}}, NOW)
        written = '<p>【開催日時】</p><p>2026年12月23日（水） 18:30 〜 21:00<br>※日時欄の6:30は誤りです</p>'
        fixed = event(written)
        self.assertEqual((fixed['startAt'], fixed['endAt']), ('2026-12-23T09:30:00+00:00', '2026-12-23T12:00:00+00:00'))
        self.assertEqual(event('<p>時刻の記載なし</p>')['startAt'], '2026-12-22T21:30:00+00:00')
        # 日付まで違えば、正しいほうを決められないので載せない。
        self.assertIsNone(event(written.replace('23日', '24日')))
        with self.assertRaises(ValueError):
            event(written.replace('18:30', '25:30'))

    def test_description_limits_and_privacy(self):
        intro, topics = a.excerpt('<p>連絡 user@example.com</p><p>https://example.com</p><h2>イベント概要</h2><p>公開概要</p><p>'+'長'*221+'</p><p>二</p><p>三</p><p>四</p><h2>テーマ</h2><ul><li>ハーネス</li><li>一</li><li>二</li><li>三</li><li>四</li><li>五</li></ul>')
        self.assertEqual(intro, ['公開概要', '二', '三'])
        self.assertEqual(topics, ['一', '二', '三', '四'])

    def test_filter_private_cancelled_past_and_different_group(self):
        for field, value in [('privacySettings', {'type':'unlisted'}), ('status', 'cancelled'),
                             ('start', {'utc':'2026-12-20T09:30:00Z'})]:
            self.assertIsNone(a.public_event({**item(), field: value}, NOW))
        for change in [{'groupId': 1}, {'id': '123'}, {'end': {'utc':'2026-12-22T00:00:00Z'}},
                       {'details': {'longUrl': 'https://example.com/'}}]:
            with self.assertRaises(ValueError):
                a.public_event({**item(), **change}, NOW)

    def test_ticket_prices_and_location(self):
        for prices, expected in [([], ''), ([0], '無料'), ([0, 1500], '0円〜1,500円'), ([1000, 1500], '1,000円〜1,500円')]:
            event = a.public_event({**item(), 'locationSettings': None, 'locationType': 'online',
                         'tickets': [{'currency': {'code':'JPY'}, 'price':price} for price in prices]}, NOW)
            self.assertEqual(event['fee'], expected)
            self.assertEqual(event['venue'], 'オンライン')

    def test_invalid_snapshot(self):
        event = a.public_event(item(), NOW)
        cases = [{**snapshot(), 'source': 'https://other.example/'}, {**snapshot(), 'checkedAt': '2026-12-21'},
                 snapshot(events=[event, event]), snapshot(events=[{**event, 'id': 0}]),
                 snapshot(events=[{**event, 'title': ''}]), snapshot(events=[{**event, 'url': 'https://example.com/'}]),
                 snapshot(events=[{**event, 'fee': 100}]), snapshot(events=[{**event, 'intro': 'text'}]),
                 snapshot(events=[{**event, 'extra': 'bad'}])]
        for case in cases:
            with self.assertRaises(ValueError):
                a.validate(case)

    def test_fetch_pagination_and_empty(self):
        with patch.object(a, 'read_json', side_effect=[{'paginationInfo': {'currentPage':1,'totalPages':2}, 'data':[item(2)]},
                                                       {'paginationInfo': {'currentPage':2,'totalPages':2}, 'data':[item(3), {**item(4), 'status':'cancelled'}]}]) as read:
            events = a.fetch_events(NOW)['events']
            self.assertEqual(len(events), 2)
            self.assertIn('currentPage=2', read.call_args.args[0])
        with patch.object(a, 'read_json', return_value={'paginationInfo':{'currentPage':1,'totalPages':0},'data':[]}):
            self.assertEqual(a.fetch_events(NOW)['events'],[])
        with patch.object(a, 'read_json', return_value={'paginationInfo':{'currentPage':2,'totalPages':1},'data':[]}):
            with self.assertRaises(ValueError): a.fetch_events(NOW)

    def test_refresh_weekly_and_newer_live_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'events.json'
            a.save_snapshot(path, snapshot(NOW-timedelta(days=10)))
            with patch.object(a,'read_json',return_value=snapshot(NOW-timedelta(days=1))), patch.object(a,'fetch_events') as fetch:
                result=a.refresh(path,'https://senpai-lab.com',NOW)
                fetch.assert_not_called()
                self.assertEqual(result['checkedAt'],a.iso(NOW-timedelta(days=1)))
            with patch.object(a,'read_json',return_value=snapshot(NOW-timedelta(days=1))), patch.object(a,'fetch_events',return_value=snapshot()) as fetch:
                self.assertEqual(a.refresh(path,'https://senpai-lab.com',NOW+timedelta(days=7)),snapshot())
                fetch.assert_called_once()
            with patch.object(a,'fetch_events',side_effect=URLError('test')):
                self.assertEqual(a.refresh(path,None,NOW,force=True),snapshot())
            with patch.object(a,'read_json',side_effect=URLError('test')), patch.object(a,'fetch_events',return_value=snapshot()) as fetch:
                self.assertEqual(a.refresh(path,'https://senpai-lab.com',NOW),snapshot())
                fetch.assert_called_once()
            with self.assertRaises(ValueError): a.refresh(path,'http://bad.example',NOW)

    def test_read_json_verifies_origin_and_size(self):
        class Response(BytesIO):
            class headers:
                @staticmethod
                def get_content_type(): return 'application/json'
            def geturl(self): return 'https://example.com/'
        for value, url, valid in [(b'{}','https://example.com/',True),(b'{}','https://other.example/',False),
                                  (b' '* (a.LIMIT+1),'https://example.com/',False)]:
            with patch.object(a,'urlopen',return_value=Response(value)):
                if valid: self.assertEqual(a.read_json(url,{}),{})
                else:
                    with self.assertRaises(ValueError): a.read_json(url,{})

    def test_main(self):
        with patch.object(a,'refresh') as refresh, patch('sys.argv',['akashi_events.py','--force']):
            a.main()
            self.assertTrue(refresh.call_args.kwargs['force'])


if __name__ == '__main__':
    unittest.main()
