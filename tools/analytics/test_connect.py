import unittest
from unittest.mock import patch, Mock

from connect import ga_match, search_match, sync_measurement


class ConnectTest(unittest.TestCase):
    @patch('connect.google_token', return_value='test')
    @patch('connect.pages')
    def test_ga_only_selects_exact_owned_domain(self, pages, _):
        pages.side_effect = [[{'propertySummaries': [{'property': 'properties/123'}]}],
                             [{'webStreamData': {'defaultUri': 'https://other.example', 'measurementId': 'G-OTHER'}},
                              {'webStreamData': {'defaultUri': 'https://senpai-lab.com/', 'measurementId': 'G-OWN'}}]]
        self.assertEqual(ga_match('https://senpai-lab.com'), {'ga_property': '123', 'measurement_id': 'G-OWN'})

    @patch('connect.google_token', return_value='test')
    @patch('connect.get')
    def test_search_requires_access_and_domain_match(self, get, _):
        get.return_value = {'siteEntry': [{'siteUrl': 'sc-domain:senpai-lab.com', 'permissionLevel': 'siteUnverifiedUser'},
                                         {'siteUrl': 'https://senpai-lab.com/', 'permissionLevel': 'siteOwner'}]}
        self.assertEqual(search_match('https://senpai-lab.com'), 'https://senpai-lab.com/')

    @patch('connect.subprocess.run')
    def test_ci_does_not_overwrite_different_measurement_id(self, execute):
        execute.side_effect = [Mock(returncode=0, stdout='https://senpai-lab.com\n'), Mock(returncode=0, stdout='G-OTHER\n')]
        self.assertIn('異なる', sync_measurement('https://senpai-lab.com', 'G-OWN'))
        self.assertEqual(execute.call_count, 2)


if __name__ == '__main__':
    unittest.main()
