import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import weekly_readings as weekly

feedback = weekly.editorial_feedback


class EditorialFeedbackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / feedback.RULES_PATH
        self.path.parent.mkdir(parents=True)
        self.document = json.loads((weekly.ROOT / feedback.RULES_PATH).read_text())
        self.write(self.document)

    def write(self, value):
        self.path.write_text(json.dumps(value, ensure_ascii=False))

    def test_current_rules_and_new_rule_are_required(self):
        rules = feedback.load_rules(self.root, 'article')
        checks = {rule['id']: {'passed': True, 'evidence': '対象を照合した'} for rule in rules}
        result = {'feedback_checks': checks}
        self.assertTrue(feedback.review_passed(result, rules))
        self.assertFalse(feedback.review_passed(None, rules))
        self.assertFalse(feedback.review_passed({'feedback_checks': {}}, []))
        new = copy.deepcopy(self.document)
        new['rules'].append({**new['rules'][0], 'id': 'added-rule'})
        self.write(new)
        with self.assertRaisesRegex(ValueError, '再評価'):
            feedback.require_unchanged(self.root, 'article', rules)
        expanded = feedback.load_rules(self.root, 'article')
        schema = feedback.review_schema(weekly.REVIEW_SCHEMA, expanded)
        self.assertIn('added-rule', schema['properties']['feedback_checks']['required'])
        self.assertFalse(feedback.review_passed(result, expanded))
        checks['added-rule'] = {'passed': False, 'evidence': '不合格'}
        self.assertTrue(feedback.review_complete(result, expanded))
        self.assertFalse(feedback.review_passed(result, expanded))
        checks['added-rule'] = {'passed': True, 'evidence': ' '}
        self.assertFalse(feedback.review_passed(result, expanded))
        checks['added-rule']['evidence'] = '確認した'
        self.assertTrue(feedback.review_passed(result, expanded))
        feedback.require_unchanged(self.root, 'article', expanded)

    def test_rejects_invalid_rule_documents(self):
        with self.assertRaises(ValueError):
            feedback.load_rules(self.root, 'unknown')
        for change in (
            {'schema_version': 2}, {'schema_version': True}, {'rules': []}, {'rules': [{}]},
            {'rules': [self.document['rules'][0]] * 2},
            {'rules': [{**self.document['rules'][0], 'scopes': ['unknown']}]},
            {'rules': [{**self.document['rules'][0], 'scopes': [{}]}]},
            {'rules': [{**self.document['rules'][0], 'updated_on': 20261220}]},
            {'rules': [{**self.document['rules'][0], 'updated_on': '20261220'}]},
            {'rules': [{**self.document['rules'][0], 'requirement': ''}]},
            {'rules': [{**self.document['rules'][0], 'scopes': ['article']}]},
        ):
            with self.subTest(change=change):
                self.write({**self.document, **change})
                with self.assertRaises(ValueError):
                    feedback.load_rules(self.root, 'article')
