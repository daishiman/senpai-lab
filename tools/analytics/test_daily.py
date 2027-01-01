from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from io import StringIO
import json
import os
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import 日次レポート as daily
import 週次レポート as weekly
from 日次レポート import ga_daily, render


CATALOG = {"links": {"home_contact": "トップの相談"}, "sections": {"challenge": "現在の挑戦"}}
DAY = date(2026, 12, 17)


class DailyReportTest(unittest.TestCase):
    def test_page_reports_fetch_only_remaining_rows(self):
        calls = []

        def fetch(endpoint, payload):
            names = tuple(dim["name"] for dim in payload["dimensions"])
            if names not in (("landingPage",), ("pagePath",), ("pagePath", "eventName")):
                return {}
            if names == ("landingPage",) and len(payload["metrics"]) > 1:
                return {}  # 訪問者属性の補助集計は対象外
            calls.append(payload)
            offset = int(payload.get("offset", 0))
            total = 5001 if len(names) == 2 else 251
            return {"rowCount": total, "rows": [
                {"dimensionValues": [{"value": f"/{i}"}] + ([{"value": "faq_select"}] if len(names) == 2 else []),
                 "metricValues": [{"value": "1"} for _ in payload["metrics"]]}
                for i in range(offset, offset + int(payload["limit"]))
            ]}

        data = ga_daily(fetch, "123", "example.com", DAY, CATALOG)
        self.assertEqual(len(calls), 6)
        for key, offset in (("entry", 250), ("pages", 250), ("events", 5000)):
            self.assertEqual(data[key][-1][0][0], f"/{offset}")
            self.assertEqual(len(data[key]), offset + 1)
        for first, second in zip(calls[::2], calls[1::2]):
            self.assertEqual(second, first | {"offset": first["limit"], "limit": "1"})
            self.assertEqual(first["orderBys"][-1]["dimension"]["dimensionName"], first["dimensions"][-1]["name"])
        self.assertFalse(data["limited"])

    def test_ga_page_limits_and_inconsistent_continuations(self):
        payload = {"dimensions": [{"name": "pagePath"}], "limit": "1"}
        row = {"dimensionValues": [{"value": "/a"}]}
        first = {"rowCount": 2, "rows": [row]}
        for response in (first | {"metadata": {"subjectToThresholding": True}},
                         first | {"rows": []}, first | {"rowCount": 1}):
            fetch = Mock(return_value=response)
            self.assertEqual(weekly.ga_page_report(fetch, "mock", payload), response)
            fetch.assert_called_once()
        for extra in (first, {}, {"rowCount": 2, "rows": []}, first | {"rowCount": 3}):
            fetch = Mock(side_effect=[first, extra])
            with self.assertRaises(ValueError):
                weekly.ga_page_report(fetch, "mock", payload)
            self.assertEqual(fetch.call_count, 2)
        fetch = Mock(side_effect=[first, first | {"metadata": {"dataLossFromOtherRow": True}}])
        self.assertTrue(weekly.ga_limited(weekly.ga_page_report(fetch, "mock", payload)))

    def test_refreshes_service_account_with_only_source_scope(self):
        class AuthError(Exception):
            pass

        google = ModuleType('google')
        auth = google.auth = ModuleType('google.auth')
        errors = ModuleType('google.auth.exceptions')
        transport = ModuleType('google.auth.transport.requests')
        errors.GoogleAuthError = AuthError
        transport.Request = Mock()
        credentials = SimpleNamespace(token='fixture', refresh=Mock())
        auth.default = Mock(return_value=(credentials, None))
        modules = {'google': google, 'google.auth': auth, 'google.auth.exceptions': errors,
                   'google.auth.transport.requests': transport}
        with patch.dict(sys.modules, modules), patch.dict(os.environ, {'ANALYTICS_ACCESS_TOKEN': ''}):
            for source in ('analytics', 'search'):
                self.assertEqual(daily.google_token(source), 'fixture')
                auth.default.assert_called_with(scopes=[daily.SCOPE[source]])
            credentials.token = None
            with self.assertRaisesRegex(ConnectionError, 'アクセストークン'):
                daily.google_token('analytics')
            credentials.refresh.side_effect = AuthError('期限切れ')
            with self.assertRaisesRegex(ConnectionError, '資格情報'):
                daily.google_token('search')
        with patch.dict(os.environ, {'ANALYTICS_ACCESS_TOKEN': 'fixture'}):
            self.assertEqual(daily.google_token('analytics'), 'fixture')

    def test_invalid_config_and_unconfigured_properties_are_distinguished(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / 'analytics.json'
            base = {'origin': 'https://example.com', 'output_dir': tmp}
            cases = [([], 1), ({**base, 'origin': 123}, 1), ({**base, 'origin': 'http://example.com'}, 1),
                     ({**base, 'credentials_file': str(config)}, 1), (base, 0)]
            for value, expected in cases:
                with self.subTest(value=value):
                    if isinstance(value, dict) and 'credentials_file' in value:
                        value = {**value, 'credentials_file': str(daily.CATALOG)}
                    config.write_text(json.dumps(value))
                    with patch.object(sys, 'argv', ['daily', '--config', str(config), '--skip-unconfigured']), \
                         redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                        self.assertEqual(daily.main(), expected)

    def test_credentials_and_property_failures_preserve_previous_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            config, credential = folder / 'analytics.json', folder / 'credentials.json'
            credential.write_text('{}')
            for ga_id, search_site, timezone in (('bad', None, 'Asia/Tokyo'), ('123', None, 'UTC'),
                                                  (None, 123, 'Asia/Tokyo')):
                config.write_text(json.dumps({'origin': 'https://example.com', 'output_dir': tmp,
                                              'ga_property': ga_id, 'search_property': search_site,
                                              'credentials_file': str(credential)}))
                with self.subTest(ga=ga_id, search=search_site), \
                     patch.object(sys, 'argv', ['daily', '--config', str(config)]), \
                     patch.dict(os.environ, {}), patch.object(daily, 'google_token', return_value='fixture'), \
                     patch.object(daily, 'request_api', return_value={'metadata': {'timeZone': timezone}}), \
                     redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                    self.assertEqual(daily.main(), 1)
                    self.assertEqual(os.environ['GOOGLE_APPLICATION_CREDENTIALS'], str(credential.resolve()))
            self.assertEqual(sorted(p.name for p in folder.iterdir()), ['analytics.json', 'credentials.json'])

    def test_form_click_referrals_use_builtin_dimensions_and_event_filter(self):
        seen = []
        def fetch(endpoint, payload):
            dimensions = [column['name'] for column in payload['dimensions']]
            if dimensions == ['pagePath', 'pageReferrer']:
                seen.append(payload)
                return {'metadata': {'timeZone': 'Asia/Tokyo'}, 'rows': [{
                    'dimensionValues': [{'value': '/contact/'}, {'value': 'https://example.com/services/'}],
                    'metricValues': [{'value': '3'}]}]}
            return {'metadata': {'timeZone': 'Asia/Tokyo'}, 'rows': []}
        data = ga_daily(fetch, '123', 'example.com', DAY, {**CATALOG, 'formTrackingFrom': '2026-12-17'})
        self.assertEqual(data['form_referrals_status'], 'available')
        self.assertEqual(data['form_referrals'], [(('/contact/', 'https://example.com/services/'), (3.0,))])
        self.assertIn('consultation_form_click', json.dumps(seen[0]['dimensionFilter']))
        data['events'] = [(('/contact/', weekly.FORM_CLICK_EVENT), (3,)), (('/contact/', 'sns_follow_prompt_view'), (10,))]
        output = render(DAY, 'https://example.com', data, CATALOG)
        header = next(line for line in output.splitlines() if 'Googleフォームへのクリック' in line)
        row = next(line for line in output.splitlines() if line.startswith('| /contact/ |') and len(line.split('|')) == len(header.split('|')))
        columns = [value.strip() for value in header.split('|')[1:-1]]
        values = [value.strip() for value in row.split('|')[1:-1]]
        self.assertEqual(values[columns.index('Googleフォームへのクリック')], '3')
        self.assertEqual(values[columns.index('SNS案内の表示')], '10')
        self.assertEqual(ga_daily(fetch, '123', 'example.com', DAY, CATALOG)['form_referrals_status'], 'unavailable')

    def test_page_routes_only_use_pageviews_and_clean_both_urls_before_storage(self):
        def fetch(endpoint, payload):
            if [d['name'] for d in payload['dimensions']] != ['pageReferrer','pagePath']:
                return {}
            self.assertEqual(payload['metrics'], [{'name':'eventCount'}])
            self.assertEqual(payload['dimensionFilter']['andGroup']['expressions'][1]['filter']['inListFilter']['values'], ('page_view',))
            return {'rows': [
                {'dimensionValues':[{'value':previous},{'value':target}], 'metricValues':[{'value':str(views)}]}
                for previous, target, views in [
                    ('https://example.com/services/?secret=yes', '/contact/', 2),
                    ('https://example.com/services/#private', '/contact/?email=private', 3),
                    ('https://example.com', '/services/', 1),
                    ('https://example.com/admin/', '/services/', 1),
                    ('https://note.com/writer/n/n123456789abc?key=private', '/', 4),
                    ('https://outside.example/blog/ai-intro?email=private#private', '/', 3),
                    ('https://outside.example/account/private', '/', 2),
                    ('https://outside.example/blog/private', '/', 1),
                    ('https://outside.example/blog/reset-secret?user=1', '/', 1),
                    ('https://outside.example/posts/writer-12345', '/', 1),
                    ('https://outside.example/blog/abcdefghijklmnopqrstuvwxyz', '/', 1),
                    ('https://google.com/', '/services/', 7),
                    ('', '/', 1), ('(not set)', '/', 1), ('bad://example.com', '/', 1),
                    ('https://user:private@outside.example/', '/', 1), ('https://[bad/', '/', 1),
                    ('https://example.com/', '/admin/', 20),
                ]]}
        data = ga_daily(fetch, '123', 'example.com', DAY, CATALOG)
        report = data['visitor_profile']['referrals']
        self.assertEqual(report['status'], 'ok')
        self.assertEqual(report['rows'][0], [['google.com','/services/'], [7.0]])
        self.assertIn([['/services/', '/contact/'],[5]], report['rows'])
        self.assertIn([['note.com/writer/n/n123456789abc', '/'], [4]], report['rows'])
        self.assertIn([['outside.example/blog/ai-intro','/'], [3]], report['rows'])
        self.assertIn([['outside.example','/'], [6]], report['rows'])
        self.assertIn([['(不明)','/'], [5]], report['rows'])
        self.assertIn([['(自社・ページ不明)','/services/'], [2]], report['rows'])
        self.assertNotRegex(str(report), 'private|secret|/admin/|#|email=')
        output = render(DAY, 'https://example.com', data, CATALOG)
        self.assertIn('直前のページと閲覧先', output)
        self.assertIn('| /services/ | /contact/ | 5 |', output)

    def test_bad_referral_count_cannot_cancel_a_valid_pageview(self):
        for invalid in [-2, 'NaN', 'Infinity']:
            with self.subTest(invalid=invalid):
                def fetch(endpoint, payload):
                    if [d['name'] for d in payload['dimensions']] != ['pageReferrer', 'pagePath']:
                        return {}
                    return {'rows': [
                        {'dimensionValues':[{'value':'https://example.com/?id=private'}, {'value':'/'}],
                         'metricValues':[{'value':str(count)}]} for count in (4, invalid)
                    ]}
                data = ga_daily(fetch, '123', 'example.com', DAY, CATALOG)
                record = data['visitor_profile']['referrals']
                self.assertEqual(record['status'], 'unavailable')
                self.assertEqual(record['rows'], [])
                self.assertNotIn('private', str(record))
                self.assertEqual(data['visitor_profile']['hours']['status'], 'no_rows')

    def test_analytics_uses_native_dimensions_and_counts(self):
        def fetch(endpoint, payload):
            dimensions = [column["name"] for column in payload["dimensions"]]
            samples = {
                ("date",): [(["20261216"], [7, 6, 2]), (["20261217"], [20, 18, 4])],
                ("pageReferrer", "pagePath"): [(["https://example.com/services/?utm_test=private","/contact/"], [3])],
                ("deviceCategory",): [(["desktop"], [5, 3]), (["mobile"], [4, 4])],
                ("newVsReturning",): [(["new"], [6, 5]), (["returning"], [3, 2])],
                ("pagePath",): [(["/works/"], [10, 425.0])],
                ("pagePath", "eventName"): [
                    (["/", "interest_view_home_contact"], [10]),
                    (["/", "interest_click_home_contact"], [3]),
                    (["/works/", "interest_section_view_challenge"], [8]),
                    (["/works/", "interest_20s_challenge"], [4]),
                    (["/works/previous/", "interest_20s_challenge"], [2]),
                ],
                ("pagePath", "eventName", "customEvent:link_destination"): [
                    (["/", "interest_click_home_contact", "/contact/"], [3]),
                    (["/", "site_link_click", "/faq/"], [2]),
                ],
                ("sessionSource", "sessionMedium"): [(["note.com", "referral"], [8])],
                ("sessionSource", "sessionMedium", "sessionManualCampaignName"): [(["youtube", "social", "ai-intro"], [3])],
                ("landingPage",): [(["/works/"], [5])],
                ("landingPage", "sessionSource", "sessionMedium"): [(["/works/", "note.com", "referral"], [5])],
                ("pagePath", "sessionSource", "sessionMedium"): [(["/works/", "note.com", "referral"], [10])],
            }
            self.assertTrue(endpoint.endswith("/properties/123:runReport"))
            self.assertNotIn("landingPagePlusQueryString", dimensions)
            return {"metadata": {"timeZone": "Asia/Tokyo"}, "rows": [
                {"dimensionValues": [{"value": value} for value in names],
                 "metricValues": [{"value": str(value)} for value in metrics]}
                for names, metrics in samples[tuple(dimensions)]
            ]}

        output = render(DAY, "https://example.com", ga_daily(fetch, "123", "example.com", DAY, CATALOG), CATALOG)
        for text in ("13 件", "note.com", "42.5秒", "30.0%", "現在の挑戦 | 8 | 4 | 50.0%",
                     "現在の挑戦 | — | 2 | —", "入口ページ別の流入元", "閲覧ページ別のセッション流入元",
                     "実測クリック先", "/contact/ | 3", "/faq/ | 2"):
            self.assertIn(text, output)

    def test_bot_check_shows_evidence_and_keeps_totals(self):
        def fetch(endpoint, payload):
            names = [column["name"] for column in payload["dimensions"]]
            rows = {
                ("date",): [(["20261217"], [20, 18, 4])],
                ("country", "operatingSystem", "browser", "language"): [
                    (["Japan", "Linux", "Chrome", "English"], [4, 4, 1, 1, 60, 30]),
                    (["Japan", "iOS", "Safari", "Japanese"], [16, 12, 15, 15, 40, 500])],
                ("sessionDefaultChannelGroup",): [(["Direct"], [20, 16, 16, 16, 100, 530])] if len(payload["metrics"]) == 6 else [],
            }.get(tuple(names), [])
            return {"rows": [{"dimensionValues": [{"value": value} for value in keys],
                              "metricValues": [{"value": str(value)} for value in metrics]} for keys, metrics in rows]}
        data = ga_daily(fetch, "123", "example.com", DAY, CATALOG)
        report = render(DAY, "https://example.com", data, CATALOG)
        self.assertIn("ボット混入の点検（国・OS・ブラウザ・言語別）", report)
        self.assertIn("読まずに多数のページを巡回（1訪問15.0閲覧、1閲覧0.5秒） | 4（20%） | 60（60%）", report)
        self.assertIn("ボット混入の点検（流入チャネル別）　兆候のある区分なし", report)
        self.assertIn("セッション 20、", report)
        data["visitor_profile"]["quality_channels"] = {"status": "limited", "rows": []}
        self.assertIn("（流入チャネル別）　取得制限あり", render(DAY, "https://example.com", data, CATALOG))

    def test_unregistered_click_destination_dimension_does_not_break_daily_metrics(self):
        def fetch(endpoint, payload):
            dimensions = tuple(column["name"] for column in payload["dimensions"])
            if dimensions == ("pagePath", "eventName", "customEvent:link_destination"):
                raise HTTPError(endpoint, 400, "INVALID_ARGUMENT", {}, None)
            if dimensions == ("sessionSource", "sessionMedium", "sessionManualCampaignName"):
                raise HTTPError(endpoint, 400, "INVALID_ARGUMENT", {}, None)
            if dimensions == ("date",):
                return {"rows": [{"dimensionValues": [{"value": "20261217"}],
                                  "metricValues": [{"value": "8"}, {"value": "6"}, {"value": "2"}]}]}
            return {}

        data = ga_daily(fetch, "123", "example.com", DAY, CATALOG)
        self.assertEqual(data["destination_status"], "unregistered_or_unavailable")
        self.assertEqual(data['campaign_status'], 'unavailable')
        self.assertEqual(data["totals"][0][1], (8.0, 6.0, 2.0))
        report = render(DAY, "https://example.com", data, CATALOG)
        self.assertIn("遷移先は未登録または取得できません", report)
        self.assertNotIn("/contact/ | 3", report)

    def test_report_does_not_guess_rates_when_event_rows_are_limited(self):
        data = {
            "totals": [], "sources": [], "entry": [], "pages": [],
            "events": [(('/', 'interest_view_home_contact'), (8.0,)),
                       (('/works/', 'interest_section_view_challenge'), (8.0,))],
            "limited": ["pagePath/eventName"], "timezones": set(),
        }
        output = render(DAY, "https://example.com", data, CATALOG)
        self.assertIn("取得制限", output)
        self.assertNotIn("0.0%", output)
        self.assertIn("トップの相談 | 8 | — | —", output)
        self.assertIn("現在の挑戦 | 8 | — | —", output)

    def test_article_section_four_and_future_sections_are_queried_and_rendered(self):
        catalog = json.loads(daily.CATALOG.read_text(encoding="utf-8"))

        def fetch(endpoint, payload):
            if payload["dimensions"] == [{"name": "pagePath"}, {"name": "eventName"}]:
                expressions = payload["dimensionFilter"]["andGroup"]["expressions"][1]["orGroup"]["expressions"]
                pattern = expressions[1]["filter"]["stringFilter"]["value"]
                self.assertRegex("interest_section_view_article_part_4", pattern)
                self.assertRegex("interest_20s_article_part_17", pattern)
                names = expressions[0]["filter"]["inListFilter"]["values"]
                for key in ("home_harness_detail", "home_harness_price"):
                    self.assertIn(f"interest_view_{key}", names)
                    self.assertIn(f"interest_click_{key}", names)
                return {"rows": [
                    {"dimensionValues": [{"value": "/articles/example/"}, {"value": event}],
                     "metricValues": [{"value": str(count)}]}
                    for event, count in (("interest_section_view_article_part_4", 8),
                                         ("interest_20s_article_part_4", 3),
                                         ("interest_section_view_article_part_17", 5))]}
            return {}

        output = render(DAY, "https://example.com", ga_daily(fetch, "123", "example.com", DAY, catalog), catalog)
        self.assertIn("記事本文（計測節ID 4） | 8 | 3 | 37.5%", output)
        self.assertIn("記事本文（計測節ID 17） | 5 | 0 | 0.0%", output)

    def test_partial_failure_preserves_only_failed_sources(self):
        date_text = "2026-01-01"
        day = date.fromisoformat(date_text)
        for failure in ("analytics", "overall", "generativeAi", "queries", "search"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as temp:
                folder = Path(temp)
                config = folder / "config.json"
                config.write_text(json.dumps({"origin": "https://example.com", "ga_property": "123",
                                              "search_property": "sc-domain:example.com", "output_dir": temp}))
                outputs = {
                    "analytics": folder / f"日次 - {day} - senpai-labアクセス分析.md",
                    "overall": folder / f"日次 - {day} - Search Console（{weekly.SEARCH}）.md",
                    "generativeAi": folder / f"日次 - {day} - Search Console（{weekly.SEARCH_AI}）.md",
                    "queries": folder / f"日次 - {day} - Search Console（{weekly.SEARCH_QUERIES}）.md",
                }
                for file in outputs.values():
                    file.write_text("前回成功")

                def token(source):
                    if failure == "search" and source == "search":
                        raise ValueError("接続切れ")
                    return source

                def fetch(url, data, source):
                    is_query_report = data.get('dimensions') == ['page', 'query']
                    scope = 'queries' if is_query_report else data.get('scope')
                    if failure == source or failure == scope:
                        raise HTTPError(url, 403, "Forbidden", {}, None)
                    if source == "analytics":
                        return {"metadata": {"timeZone": "Asia/Tokyo"}}
                    keys = ['https://example.com/works/', 'AI|検索'] if is_query_report else ['https://example.com/works/']
                    return {"rows": [{"keys": keys, "impressions": 7, "clicks": 2}]}

                stdout, stderr = StringIO(), StringIO()
                with patch("sys.argv", ["daily", "--config", str(config), "--date", date_text]), \
                     patch.object(daily, "google_token", side_effect=token), \
                     patch.object(daily, "request_api", side_effect=fetch), \
                     redirect_stdout(stdout), redirect_stderr(stderr):
                    self.assertEqual(daily.main(), 1)
                self.assertIn("既存の記録を保持", stderr.getvalue())
                for source, file in outputs.items():
                    if source == failure or (failure == "search" and source != "analytics"):
                        self.assertEqual(file.read_text(), "前回成功")
                    else:
                        self.assertIn("senpai-lab", file.read_text())
                        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
                        if source == 'queries':
                            self.assertIn('AI&#124;検索', file.read_text())

    def test_unconfigured_job_is_distinguishable_from_empty_report(self):
        with tempfile.TemporaryDirectory() as temp, \
             patch("sys.argv", ["daily", "--config", str(Path(temp) / "missing.json"), "--skip-unconfigured"]), \
             redirect_stdout(StringIO()) as stdout:
            self.assertEqual(daily.main(), 0)
            self.assertIn("未設定", stdout.getvalue())
            self.assertIn("集計未実行", stdout.getvalue())
            self.assertEqual(list(Path(temp).iterdir()), [])

    def test_search_limit_and_private_output(self):
        with patch.object(weekly, "SEARCH_ROW_LIMIT", 1):
            data = weekly.search_report(lambda *_: {"rows": [
                {"keys": ["https://example.com/works/"], "impressions": 2, "clicks": 1}
            ]}, "sc-domain:example.com", "https://example.com", "2026-01-01", "2026-01-01", "overall")
        self.assertTrue(data.limited)
        output = daily.render_search(DAY, "https://example.com", weekly.SEARCH, data)
        self.assertIn("取得上限", output)
        self.assertIn("/works/ | 2 | 1", output)
        comparison = weekly.review_candidates({weekly.SEARCH: data}, {weekly.SEARCH: data})
        self.assertIn("変化の比較を省略", comparison)
        with tempfile.TemporaryDirectory() as temp:
            alias = Path(temp) / "publish"
            alias.symlink_to(weekly.WORKSPACE, target_is_directory=True)
            for target in (weekly.WORKSPACE / "report.md", alias / "report.md"):
                with self.assertRaises(ValueError):
                    weekly.private_output(target)
                with self.assertRaises(ValueError):
                    weekly.write_report("private", target)


if __name__ == "__main__":
    unittest.main()
