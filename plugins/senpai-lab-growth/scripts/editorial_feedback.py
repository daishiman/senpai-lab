"""本人の確定指摘を、記事・公開文の生成と独立評価で共用する。"""

import copy
from datetime import date
import json
from pathlib import Path
import re

RULES_PATH = Path('plugins/senpai-lab-growth/references/editorial-feedback.json')
SCOPES = {'article', 'copy', 'site'}
RULE_FIELDS = {'id', 'updated_on', 'scopes', 'finding', 'requirement', 'verification'}
REVIEW_INSTRUCTION = (
    'feedback_rulesは本人が確定した再発防止基準。全件を検証し、feedback_checksに各idのpassedと'
    '実際に照合した具体的な根拠evidenceを返す。対象外の場合も、その理由と矛盾する記述がないことを確認する。'
    '1件でも未確認・不合格の場合は総合判定を不合格とする。基準を事実や実績の出典に使わない。'
)


def load_rules(root, scope):
    if scope not in SCOPES:
        raise ValueError('再発防止基準の適用範囲が不正です')
    document = json.loads((Path(root) / RULES_PATH).read_text(encoding='utf-8'))
    if (not isinstance(document, dict) or set(document) != {'schema_version', 'rules'}
            or type(document['schema_version']) is not int or document['schema_version'] != 1):
        raise ValueError('再発防止基準の形式を確認してください')
    rules = document['rules']
    if not isinstance(rules, list) or not rules:
        raise ValueError('再発防止基準を登録してください')
    ids = set()
    covered = set()
    for rule in rules:
        if not isinstance(rule, dict) or set(rule) != RULE_FIELDS:
            raise ValueError('再発防止基準の項目が不足しています')
        identifier = rule['id']
        if not isinstance(identifier, str) or not re.fullmatch(r'[a-z][a-z0-9-]*', identifier) or identifier in ids:
            raise ValueError('再発防止基準のIDが不正または重複しています')
        ids.add(identifier)
        updated_on = rule['updated_on']
        if not isinstance(updated_on, str) or date.fromisoformat(updated_on).isoformat() != updated_on:
            raise ValueError('再発防止基準の更新日を確認してください')
        scopes = rule['scopes']
        if (not isinstance(scopes, list) or not scopes
                or any(not isinstance(item, str) or item not in SCOPES for item in scopes)
                or len(scopes) != len(set(scopes))):
            raise ValueError('再発防止基準の適用範囲を確認してください')
        covered.update(scopes)
        if not all(isinstance(rule[key], str) and rule[key].strip() for key in ('finding', 'requirement', 'verification')):
            raise ValueError('再発防止基準の指摘・改善方針・検証方法を記入してください')
    if covered != SCOPES:
        raise ValueError('再発防止基準の対象範囲が不足しています')
    return [rule for rule in rules if scope in rule['scopes']]


def review_schema(base, rules):
    schema = copy.deepcopy(base)
    item = {'type': 'object', 'additionalProperties': False, 'required': ['passed', 'evidence'],
            'properties': {'passed': {'type': 'boolean'}, 'evidence': {'type': 'string'}}}
    properties = {rule['id']: item for rule in rules}
    schema['properties']['feedback_checks'] = {'type': 'object', 'additionalProperties': False,
                                               'required': list(properties), 'properties': properties}
    schema['required'].append('feedback_checks')
    return schema


def review_complete(result, rules):
    checks = result.get('feedback_checks') if isinstance(result, dict) else None
    if not rules or not isinstance(checks, dict) or set(checks) != {rule['id'] for rule in rules}:
        return False
    return all(isinstance(check, dict) and set(check) == {'passed', 'evidence'}
               and type(check['passed']) is bool and isinstance(check['evidence'], str) and check['evidence'].strip()
               for check in checks.values())


def review_passed(result, rules):
    return review_complete(result, rules) and all(check['passed'] for check in result['feedback_checks'].values())


def require_unchanged(root, scope, rules):
    if load_rules(root, scope) != rules:
        raise ValueError('再発防止基準が評価中に更新されたため再評価が必要です')
