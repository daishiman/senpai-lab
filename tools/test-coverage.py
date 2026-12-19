#!/usr/bin/env python3
"""サイト運用のユニット・統合テストをまとめ、行と分岐のカバレッジを検査する。

1つのスイートが落ちても、残りのスイートとカバレッジの集計は最後まで行う。
落ちたスイートと基準に届かないファイルは gate.json の failures と failed_ids にまとめ、1つでもあれば終了コード1を返す。
"""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
SUITES = ('publishing', 'analytics', 'aio', 'monitoring', 'growth', 'deployment')
SOURCES = tuple(f'tools/{suite}' for suite in SUITES) + ('plugins/senpai-lab-growth/scripts',)
MINIMUM = 80
# ブラウザー点検スクリプト自身は検査基盤であり、実ブラウザーで実行する。
TEST_TOOLS = {'tools/analytics/ブラウザー計測点検.py'}


def rates(summary):
    statements, branches = summary['num_statements'], summary['num_branches']
    return (100 * summary['covered_lines'] / statements if statements else 100,
            100 * summary['covered_branches'] / branches if branches else 100)


def omit_option():
    return '--omit=' + ','.join(['*/test_*.py', '*/test-coverage.py', *sorted(TEST_TOOLS)])


def run_suites(command, env, run=None):
    """全スイートを最後まで実行し、スイートごとの終了コードを返す。失敗で止めない。"""
    # 実行の関数は呼ぶ時点で引く。定義の時点で固定すると、テストの模擬が効かず本物のスイートが入れ子で動く。
    run = run or subprocess.run
    codes = {}
    for suite in SUITES:
        proc = run([*command, 'run', '--branch', '--append', '--source=' + ','.join(SOURCES), omit_option(),
                    '-m', 'unittest', 'discover', '-s', f'tools/{suite}'], cwd=ROOT, env=env, check=False)
        codes[suite] = proc.returncode
    return codes


def coverage_failures(report, required):
    """カバレッジの基準に届かない項目。(ID, 説明) の一覧と、全体の行・分岐の率を返す。"""
    summaries = {Path(name).as_posix(): value['summary'] for name, value in report['files'].items()}
    failures = [(f'missing:{name}', f'未測定: {name}') for name in sorted(required - summaries.keys())]
    line, branch = rates(report['totals'])
    if min(line, branch) < MINIMUM:
        failures.append(('overall', f'全体の基準未達（行・分岐各{MINIMUM}%）：行{line:.1f}%・分岐{branch:.1f}%'))
    for name in sorted(required):
        if name in summaries:
            module_line, module_branch = rates(summaries[name])
            if min(module_line, module_branch) < MINIMUM:
                failures.append((f'coverage:{name}', f'{name}：行{module_line:.1f}%・分岐{module_branch:.1f}%（各{MINIMUM}%以上）'))
    return failures, line, branch, len(summaries)


def required_files():
    modules = {path.relative_to(ROOT).as_posix()
               for source in SOURCES for path in (ROOT / source).rglob('*.py')
               if not path.name.startswith('test_')}
    return modules - TEST_TOOLS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, 'COVERAGE_FILE': str(output / '.coverage')}
    command = [sys.executable, '-m', 'coverage']
    omit = omit_option()
    subprocess.run([*command, 'erase'], cwd=ROOT, env=env, check=True)
    suites = run_suites(command, env)
    failures = [(f'suite:{suite}', f'テスト失敗: tools/{suite}（終了コード {code}）') for suite, code in suites.items() if code]
    json_file = output / 'coverage.json'
    json_file.unlink(missing_ok=True)
    collected = subprocess.run([*command, 'json', omit, '-o', str(json_file)], cwd=ROOT, env=env, check=False)
    line = branch = 0.0
    files = 0
    if collected.returncode or not json_file.is_file():
        failures.append(('coverage-report', 'カバレッジを集計できません'))
    else:
        subprocess.run([*command, 'report', omit, '-m'], cwd=ROOT, env=env, check=False)
        found, line, branch, files = coverage_failures(json.loads(json_file.read_text()), required_files())
        failures += found
    print(f'全体の行 {line:.1f}%、分岐 {branch:.1f}%')
    for _, failure in failures:
        print(failure, file=sys.stderr)
    (output / 'gate.json').write_text(json.dumps({
        'line': line, 'branch': branch, 'files': files, 'suites': suites,
        'failures': [text for _, text in failures], 'failed_ids': [key for key, _ in failures],
        'requirements': {'overall_line': MINIMUM, 'overall_branch': MINIMUM, 'module_line_branch': MINIMUM}},
        ensure_ascii=False, indent=2) + '\n')
    return int(bool(failures))


if __name__ == '__main__':
    raise SystemExit(main())
