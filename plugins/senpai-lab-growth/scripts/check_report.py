#!/usr/bin/env python3
# /// script
# name: check_report
# purpose: run-maintain-site の運用報告（report.json）を、knowledge/local/ の記録と突き合わせて機械検査する
# inputs:
#   - argv: --repo-root <対象リポジトリ> <report.json>
#   - file: skills/run-maintain-site/schemas/run-report.schema.json（報告の形の正本。入れ子の項目まで検査する）
#   - file: knowledge/local/insights/<日付>.json（最新の施策の記録）
# outputs:
#   - stdout: 検査結果の JSON（checks[].status は pass / fail）
# requires-python: ">=3.11"
# dependencies: []
# contexts: [C, E]
# network: false
# write-scope: なし（読み取りだけ）
# ///
"""run-maintain-site の運用報告を記録と突き合わせる。意味の判断（観測と見解の分け方・本質の主張）は評価者が行う。

- REP-shape: 入れ子の項目までスキーマどおり（型・必須・余計な項目・列挙値・件数）。commands は定期ジョブの処理を含まない
- REP-actions: next_actions が最新の insights の recommendations を上位から順に写し、id・title・priority・evidence・metric が
  一語一句同じで、owner が automation から決まる担当（auto は定期ジョブ、semi と manual は利用者）で、source がそのファイルを指す
- REP-sources: observed・ai_views・next_actions の source がリポジトリ内（リンク先の記録を含む）に実在する
"""

import argparse
import json
from pathlib import Path
import sys

SCHEMA = json.loads((Path(__file__).resolve().parents[1] / 'skills/run-maintain-site/schemas/run-report.schema.json')
                    .read_text(encoding='utf-8'))
# この検査が解釈するスキーマの語。これ以外の語をスキーマに足したら、黙って無視せずテストで気づけるようにする。
SUPPORTED = {'$schema', '$id', 'title', 'description', 'type', 'enum', 'required', 'properties', 'additionalProperties',
             'items', 'maxItems'}
TYPES = {'object': lambda value: isinstance(value, dict), 'array': lambda value: isinstance(value, list),
         'string': lambda value: isinstance(value, str), 'null': lambda value: value is None,
         'integer': lambda value: isinstance(value, int) and not isinstance(value, bool)}
# 記録の automation から決まる担当。施策を誰が進めるかを報告の書き手が選び直さない。
OWNER = {'auto': 'scheduled-job', 'semi': 'user', 'manual': 'user'}
COPIED = ('title', 'priority', 'evidence', 'metric')


def result(check, status, detail):
    return {'id': check, 'status': status, 'detail': detail}


def items(report, key):
    value = report.get(key)
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def validate(value, schema, path=''):
    """スキーマの SUPPORTED の語だけで value を確かめ、問題を path つきで返す。"""
    where = path or '報告'
    kinds = schema.get('type')
    if kinds is not None:
        kinds = [kinds] if isinstance(kinds, str) else kinds
        if not any(TYPES[kind](value) for kind in kinds):
            return [f"{where} の型が {'・'.join(kinds)} ではありません"]
    problems = []
    if 'enum' in schema and value not in schema['enum']:
        problems.append(f"{where} の {value!r} は列挙値にありません（使えるのは {', '.join(map(str, schema['enum']))}）")
    if isinstance(value, dict):
        fields = schema.get('properties', {})
        join = (lambda key: f'{path}.{key}') if path else (lambda key: key)
        problems += [f'{join(key)} がありません' for key in schema.get('required', []) if key not in value]
        if schema.get('additionalProperties') is False:
            problems += [f'{join(key)} はスキーマにない項目です' for key in sorted(set(value) - set(fields))]
        for key, sub in fields.items():
            if key in value:
                problems += validate(value[key], sub, join(key))
    if isinstance(value, list):
        if len(value) > schema.get('maxItems', len(value)):
            problems.append(f"{where} が {len(value)} 件あります（最大 {schema['maxItems']} 件）")
        for index, item in enumerate(value):
            problems += validate(item, schema.get('items', {}), f'{path}[{index}]')
    return problems


def check_shape(report):
    problems = validate(report, SCHEMA)
    return result('REP-shape', 'fail' if problems else 'pass', '。'.join(problems) or '入れ子の項目までスキーマどおり')


def latest_insights(root):
    files = sorted((root / 'knowledge/local/insights').glob('????-??-??.json'))
    return files[-1] if files else None


def check_actions(root, report):
    actions = items(report, 'next_actions')
    latest = latest_insights(root)
    if latest is None:
        if not actions:
            return result('REP-actions', 'pass', '施策の記録がなく、次の施策もなし')
        return result('REP-actions', 'fail', '施策の記録（knowledge/local/insights/）がないのに next_actions があります')
    try:
        ordered = [item for item in json.loads(latest.read_text(encoding='utf-8'))['recommendations'] if item['id']]
    except (OSError, ValueError, KeyError, TypeError):
        return result('REP-actions', 'fail', f'{latest.relative_to(root)} を読み取れません')
    records = {item['id']: item for item in ordered}
    source = latest.relative_to(root).as_posix()
    if not actions:
        # 施策があるのに空で報告すると、利用者は「次にやることがない」と読み違える。
        if ordered:
            return result('REP-actions', 'fail', f'{source} に施策が {len(ordered)} 件あるのに next_actions が空です')
        return result('REP-actions', 'pass', f'{source} に施策がなく、次の施策もなし')
    problems = []
    # 並べ替えと取捨選択は優先度の判断（score() の役目）なので、報告では上位から順に写すだけにする。
    expected = [item['id'] for item in ordered[:len(actions)]]
    if [action.get('id') for action in actions] != expected:
        problems.append(f"next_actions は記録の上位から順に写してください（記録の順: {', '.join(expected)}）")
    for action in actions:
        record = records.get(action.get('id'))
        if record is None:
            problems.append(f"{action.get('id')!r} は最新の記録にない施策です")
            continue
        problems += [f"{action['id']} の {key} が記録と違います" for key in COPIED if action.get(key) != record.get(key)]
        owner = OWNER.get(record.get('automation'))
        if owner is None:
            problems.append(f"{action['id']} の記録の automation {record.get('automation')!r} から担当を決められません")
        elif action.get('owner') != owner:
            problems.append(f"{action['id']} の owner は記録の automation {record['automation']} から {owner} です")
        if action.get('source') != source:
            problems.append(f"{action['id']} の source が最新の記録 {source} ではありません")
    return result('REP-actions', 'fail' if problems else 'pass', '。'.join(problems) or f'{len(actions)}件すべて {source} と一致')


def check_sources(root, report):
    cited = [item.get('source') for key in ('observed', 'ai_views', 'next_actions') for item in items(report, key)]
    missing = []
    # knowledge/local は共有の置き場へのリンクのことがある。その実体の中も、リポジトリの記録として認める。
    allowed = (root, (root / 'knowledge/local').resolve())
    for name in cited:
        path = (root / name).resolve() if isinstance(name, str) and name else None
        if path is None or not any(path.is_relative_to(place) for place in allowed) or not path.exists():
            missing.append(repr(name))
    return result('REP-sources', 'fail' if missing else 'pass',
                  f"実在しない source: {', '.join(missing)}" if missing else f'{len(cited)}件すべて実在')


def check(root, report):
    if not isinstance(report, dict):
        checks = [result('REP-shape', 'fail', '報告が JSON のオブジェクトではありません')]
    else:
        checks = [check_shape(report), check_actions(root, report), check_sources(root, report)]
    return {'ok': all(item['status'] == 'pass' for item in checks), 'checks': checks}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo-root', type=Path, required=True)
    parser.add_argument('report', type=Path)
    args = parser.parse_args(argv)
    root = args.repo_root.resolve()
    if not (root / 'site/src/data/site.json').is_file():
        parser.error('senpai-labのリポジトリルートを指定してください')
    try:
        report = json.loads(args.report.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        parser.error(f'報告を読み取れません: {error}')
    outcome = check(root, report)
    print(json.dumps(outcome, ensure_ascii=False, indent=1))
    return 0 if outcome['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
