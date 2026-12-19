#!/usr/bin/env python3
"""サイト運用のユニット・統合テストをまとめ、行と分岐のカバレッジを検査する。"""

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
    omit = '--omit=' + ','.join(['*/test_*.py', '*/test-coverage.py', *sorted(TEST_TOOLS)])
    subprocess.run([*command, 'erase'], cwd=ROOT, env=env, check=True)
    for suite in SUITES:
        subprocess.run([*command, 'run', '--branch', '--append', '--source=' + ','.join(SOURCES), omit,
                        '-m', 'unittest', 'discover', '-s', f'tools/{suite}'], cwd=ROOT, env=env, check=True)
    json_file = output / 'coverage.json'
    subprocess.run([*command, 'json', omit, '-o', str(json_file)], cwd=ROOT, env=env, check=True)
    subprocess.run([*command, 'report', omit, '-m'], cwd=ROOT, env=env, check=True)
    report = json.loads(json_file.read_text())
    summaries = {Path(name).as_posix(): value['summary'] for name, value in report['files'].items()}
    missing = sorted(required_files() - summaries.keys())
    line, branch = rates(report['totals'])
    failures = [f'未測定: {name}' for name in missing]
    if min(line, branch) < MINIMUM:
        failures.append(f'全体の基準未達（行・分岐各{MINIMUM}%）：行{line:.1f}%・分岐{branch:.1f}%')
    for name in sorted(required_files()):
        if name in summaries:
            module_line, module_branch = rates(summaries[name])
            if min(module_line, module_branch) < MINIMUM:
                failures.append(f'{name}：行{module_line:.1f}%・分岐{module_branch:.1f}%（各{MINIMUM}%以上）')
    print(f'全体の行 {line:.1f}%、分岐 {branch:.1f}%')
    for failure in failures:
        print(failure, file=sys.stderr)
    (output / 'gate.json').write_text(json.dumps({'line': line, 'branch': branch, 'files': len(summaries), 'failures': failures,
                                                'requirements': {'overall_line': MINIMUM, 'overall_branch': MINIMUM, 'module_line_branch': MINIMUM}}, ensure_ascii=False, indent=2) + '\n')
    return int(bool(failures))


if __name__ == '__main__':
    raise SystemExit(main())
