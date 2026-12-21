import unittest
from urllib.error import HTTPError

from search_extended import REPORTS, WEBSITE_REPORTS, collect_extended, properties, render_extended


class ExtendedSearchTest(unittest.TestCase):
    def test_requested_scopes_preserve_supported_dimensions_and_metrics(self):
        calls = []
        def fetch(url, body):
            calls.append((url, body))
            if body['type'] == 'image':
                raise HTTPError(url, 403, 'fixture', None, None)
            if body['type'] == 'video':
                return {}
            return {'rows': [{'keys': ['value'] * len(body['dimensions']), 'impressions': 10, 'clicks': 2, 'ctr': 0.2, 'position': 3.4}]}
        records = collect_extended(fetch, 'sc-domain:example.com', 'https://example.com', '2026-12-20',
                                   {'youtube': 'sc-creator-profile:youtube.com/channel/example'})
        self.assertEqual(len(records), len(REPORTS)*2 + len(WEBSITE_REPORTS))
        audience = [r for r in records if r['dimensions'] == ['country', 'device', 'query']]
        self.assertEqual(len(audience), 1)
        self.assertEqual((audience[0]['property'], audience[0]['searchType'], audience[0]['scope']),
                         ('website', 'web', 'overall'))
        self.assertEqual(audience[0]['rows'][0]['clicks'], 2)
        self.assertTrue(all('dimensionFilterGroups' in body for url, body in calls if 'sc-domain' in url))
        self.assertTrue(all('dimensionFilterGroups' not in body for url, body in calls if 'sc-creator-profile' in url))
        gen = [r for r in records if r['scope'] == 'generativeAi']
        self.assertTrue(all('query' not in r['dimensions'] and all('position' not in row for row in r['rows']) for r in gen))
        self.assertTrue(all(r['status']=='no_rows' for r in records if r['searchType']=='video'))
        self.assertTrue(all(r['status']=='unavailable' and 'rows' not in r for r in records if r['searchType']=='image'))
        text = render_extended(records, str)
        self.assertIn('HTTP 403', text)
        self.assertIn('20.0% | 3.4', text)
        self.assertIn('取得行なし', text)

    def test_unregistered_properties_and_invalid_response_are_detected(self):
        for data in [[], {'youtube':'bad'}, {'other':'sc-creator-profile:youtube.com/channel/x'},
                     {'youtube':'sc-creator-profile:x', 'x':'sc-creator-profile:x'}]:
            with self.assertRaises(ValueError):
                properties('sc-domain:example.com', data)
        records = collect_extended(lambda *_: {'rows': [{'keys': []}]}, 'sc-domain:example.com',
                                   'https://example.com','2026-12-20',{})
        self.assertTrue(all(item['status']=='unavailable' for item in records))

if __name__ == '__main__':
    unittest.main()
