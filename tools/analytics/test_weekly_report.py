import io
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from unittest.mock import Mock, patch

import 週次レポート as report


def row(dims, metrics):
    return {'dimensionValues': [{'value': value} for value in dims], 'metricValues': [{'value': str(value)} for value in metrics]}


def response(url, payload, token):
    if 'searchAnalytics' in url:
        return {'rows': [{'keys': ['https://senpai-lab.com/services/'], 'impressions': 100, 'clicks': 4},
                         {'keys': ['https://other.invalid/'], 'impressions': 99, 'clicks': 77}]}
    dimensions = [dimension['name'] for dimension in payload.get('dimensions', [])]
    if not dimensions:
        return {'rows': [row([], [20, 25])], 'metadata': {'subjectToThresholding': True}}
    if dimensions == ['sessionSource']:
        return {'rows': [row(['youtube.com'], [4]), row(['www.youtube.com'], [6]), row(['noise'], [99])], 'rowCount': 4}
    return {'rows': [row(['/services/', 'page_view'], [8]), row(['/services/', 'youtube_link_impression'], [3]),
                     row(['/services/', 'youtube_outbound_click'], [1]), row(['bad', 'page_view'], [99]), row(['/services/', 'bad'], [99])],
            'metadata': {'timeZone': 'Asia/Tokyo', 'dataLossFromOtherRow': True}}


class WeeklyReportFlowTest(unittest.TestCase):
    @patch.object(report, 'SEARCH_ROW_LIMIT', 2)
    def test_search_pages_only_and_bounded_requests(self):
        origin = 'https://example.com'

        def sample(path):
            return {'keys': [origin + path], 'impressions': 3, 'clicks': 1}

        first = {'rows': [sample('/a'), sample('/b')]}
        for scope in ('overall', 'generativeAi'):
            for more, limited in (([], False), (['/new'], False), (['/a'], True),
                                  (['/new', '/next'], True), (['/a?x=1'], False)):
                with self.subTest(scope=scope, more=more):
                    fetch = Mock(side_effect=[first, {'rows': [sample(path) for path in more]}])
                    data = report.search_report(fetch, 'example.com', origin, '2026-01-01', '2026-01-07', scope)
                    self.assertEqual(fetch.call_count, 2)
                    initial, following = (call.args[1] for call in fetch.call_args_list)
                    self.assertEqual(following, initial | {'startRow': 2})
                    self.assertEqual(data.limited, limited)
                    self.assertEqual(data.rows['/a'], (6, 2) if '/a?x=1' in more else (3, 1))
                    self.assertEqual('/new' in data.rows, '/new' in more)
        queries = [sample('/a') | {'keys': [origin + '/a', term]} for term in ('one', 'two')]
        fetch = Mock(return_value={'rows': queries})
        self.assertTrue(report.search_report(fetch, 'example.com', origin, '2026-01-01', '2026-01-01', 'queries').limited)
        fetch.assert_called_once()

    @patch.object(report, 'SEARCH_ROW_LIMIT', 1)
    def test_search_continuation_failure_propagates_without_retry(self):
        origin = 'https://example.com'
        first = {'rows': [{'keys': [origin + '/a'], 'impressions': 2, 'clicks': 1}]}
        for failure in ({}, {'rows': None}, OSError('fixture')):
            fetch = Mock(side_effect=[first, failure])
            with self.assertRaises((ValueError, OSError)):
                report.search_report(fetch, 'example.com', origin, '2026-01-01', '2026-01-01', 'overall')
            self.assertEqual(fetch.call_count, 2)

    def test_weekly_page_events_use_full_dimension_key(self):
        first = {'rows': [row(['/a', 'page_view'], [2]), row(['/b', 'page_view'], [1])], 'rowCount': 4}
        extra = {'rows': [row(['/a', 'faq_select'], [1]), row(['/new', 'page_view'], [1])], 'rowCount': 4}
        fetch = Mock(side_effect=[{}, first, extra])
        with patch.object(report, 'GA_PAGE_LIMIT', 2):
            data = report.ga_reports(fetch, '123', 'example.com', '2026-01-01', '2026-01-07')
        self.assertEqual(data.activity['/new']['page_view'], 1)
        self.assertEqual(data.activity['/a']['faq_select'], 1)
        self.assertFalse(data.activity_limited)
        self.assertEqual(fetch.call_args.args[1]['offset'], '2')
        first, extra = (page | {'rowCount': 5} for page in (first, extra))
        fetch = Mock(side_effect=[{}, first, extra])
        with patch.object(report, 'GA_PAGE_LIMIT', 2):
            data = report.ga_reports(fetch, '123', 'example.com', '2026-01-01', '2026-01-07')
        self.assertTrue(data.activity_limited)
        self.assertEqual(fetch.call_count, 3)

    def test_form_click_and_sns_columns_stay_aligned(self):
        ga = report.GaReport([1, 1], 'Asia/Tokyo', {'/contact/': {report.FORM_CLICK_EVENT: 3, 'sns_follow_prompt_view': 10}}, False, False)
        output = report.report_period('今週', '2026-12-22', '2026-12-28', {'GA4': ga}, [])
        lines = output.splitlines()
        header = next(line for line in lines if line.startswith('| ページ |'))
        row = next(line for line in lines if line.startswith('| /contact/ |'))
        columns = [value.strip() for value in header.split('|')[1:-1]]
        values = [value.strip() for value in row.split('|')[1:-1]]
        self.assertEqual(len(columns), len(values))
        self.assertEqual(values[columns.index('Googleフォームへのクリック')], '3')
        self.assertEqual(values[columns.index('SNS案内の表示')], '10')

    def test_report_compares_two_complete_periods_and_excludes_other_sites(self):
        with TemporaryDirectory() as tmp:
            file = Path(tmp) / 'report.md'
            args = ['weekly', '--ga-property', '123', '--search-property', 'sc-domain:senpai-lab.com', '--origin',
                    'https://senpai-lab.com', '--start', '2026-12-07', '--end', '2026-12-13', '--output', str(file)]
            with patch('sys.argv', args), patch.dict(os.environ, {'ANALYTICS_ACCESS_TOKEN': 'fixture'}), patch.object(report, 'request_api', side_effect=response) as request:
                self.assertEqual(report.main(), 0)
            text = file.read_text()
            self.assertIn('アクティブユーザー 20、セッション 25', text)
            self.assertIn('| YouTube | 10 | 3 | 1 |', text)
            self.assertIn('2026-11-30〜2026-12-06', text)
            self.assertIn('取得制限', text)
            self.assertNotIn('other.invalid', text)
            self.assertEqual(len(request.call_args_list), 10)

    def test_failed_sources_do_not_overwrite_existing_report(self):
        def fail_search(url, payload, token):
            if 'searchAnalytics' in url:
                if payload['scope'] == 'overall':
                    raise HTTPError(url, 403, 'fixture', None, None)
                raise OSError('fixture')
            return response(url, payload, token)
        with TemporaryDirectory() as tmp:
            file = Path(tmp) / 'report.md'
            file.write_text('保持する旧レポート')
            argv = ['weekly', '--search-property', 'sc-domain:senpai-lab.com', '--origin', 'https://senpai-lab.com', '--output', str(file)]
            with patch('sys.argv', argv), patch.dict(os.environ, {'ANALYTICS_ACCESS_TOKEN': 'fixture'}), patch.object(report, 'request_api', side_effect=fail_search), patch('sys.stdout', new_callable=io.StringIO) as output:
                self.assertEqual(report.main(), 1)
                self.assertIn('HTTP 403', output.getvalue())
                self.assertIn('OSError', output.getvalue())
            self.assertEqual(file.read_text(), '保持する旧レポート')

    def test_search_comparison_handles_missing_and_limited_rows(self):
        current = {report.SEARCH: report.SearchReport({'/a': (100, 4), '/new': (1, 0)}, False), report.SEARCH_AI: report.SearchReport({}, True)}
        old = {report.SEARCH: report.SearchReport({'/a': (70, 2), '/old': (10, 1)}, False), report.SEARCH_AI: report.SearchReport({}, False)}
        result = report.review_candidates(current, old)
        self.assertIn('+30', result)
        self.assertIn('/new', result)
        self.assertIn('/old', result)
        self.assertIn('比較を省略', result)
        self.assertIn('そろっていません', report.review_candidates({}, {}))
        stable = {report.SEARCH: current[report.SEARCH]}
        self.assertIn('表示回数の差はありません', report.review_candidates(stable, stable))

    def test_invalid_dates_origin_and_credentials_fail_before_requests(self):
        valid = ['weekly', '--ga-property', '123', '--origin', 'https://senpai-lab.com']
        cases = [valid[:1] + valid[3:], [*valid[:2], 'not-id', *valid[3:]], [*valid[:-1], 'http://senpai-lab.com'],
                 [*valid, '--start', '2026-12-13'], [*valid, '--start', '2026-12-13', '--end', '2026-12-07'], valid]
        with patch.dict(os.environ, {'ANALYTICS_ACCESS_TOKEN': ''}), patch.object(report, 'request_api') as request, patch('sys.stderr', new_callable=io.StringIO):
            for argv in cases:
                with self.subTest(argv=argv), patch('sys.argv', argv), self.assertRaises(SystemExit):
                    report.main()
            request.assert_not_called()

    def test_http_uses_post_and_readonly_token_without_printing_it(self):
        with patch('週次レポート.urlopen', return_value=io.BytesIO(b'{"rows": []}')) as opened:
            self.assertEqual(report.request_api('https://example.invalid', {'data': 1}, 'fixture'), {'rows': []})
            req = opened.call_args.args[0]
            self.assertEqual(req.method, 'POST')
            self.assertEqual(json.loads(req.data), {'data': 1})


if __name__ == '__main__':
    unittest.main()
