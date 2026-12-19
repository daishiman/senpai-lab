#!/usr/bin/env python3
"""管理画面・受信API・監視Workerの本番JavaScriptを測定し、各ファイルの行・分岐を検査する。"""

import argparse
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
MINIMUM = 80
SOURCE_DIRS = ('functions/admin', 'functions/api/contact', 'tools/admin-analytics', 'tools/deployment')
TEST_TOOLS = {
    'tools/admin-analytics/browser-fixture.mjs',
    'tools/admin-analytics/contact-fixture.mjs',
    'tools/admin-analytics/fixture.mjs',
    'tools/admin-analytics/local-snapshot.mjs',
    'tools/admin-analytics/preview-snapshot.mjs',
}
COUNTERS = {'LF', 'LH', 'BRF', 'BRH'}


def required_files():
    return {
        path.relative_to(ROOT).as_posix()
        for folder in SOURCE_DIRS
        for path in (ROOT / folder).rglob('*')
        if path.suffix in ('.js', '.mjs') and not path.stem.endswith('.test')
    } - TEST_TOOLS


def parse_lcov(text):
    records = {}
    path = None
    counters = {}
    for line in text.splitlines():
        key, _, value = line.partition(':')
        if key == 'SF':
            source = (ROOT / value).resolve()
            path = source.relative_to(ROOT).as_posix() if source.is_relative_to(ROOT) else str(source)
            counters = {}
        elif path is not None and key in COUNTERS:
            counters[key] = int(value)
        elif key == 'end_of_record' and path is not None:
            if path in records:
                raise ValueError(f'重複する測定結果: {path}')
            records[path] = counters
            path = None
    return records


def rates(counts):
    if set(counts) != COUNTERS:
        raise ValueError('行・分岐の測定項目が不足しています')
    lines, covered_lines, branches, covered_branches = (counts[key] for key in ('LF', 'LH', 'BRF', 'BRH'))
    if not 0 <= covered_lines <= lines or not 0 <= covered_branches <= branches:
        raise ValueError('測定値が不正です')
    return (100 * covered_lines / lines if lines else 100,
            100 * covered_branches / branches if branches else 100)


def evaluate(records, required):
    failures = [f'未測定: {path}' for path in sorted(required - records.keys())]
    summaries = {}
    for path in sorted(required & records.keys()):
        try:
            line, branch = rates(records[path])
        except ValueError as error:
            failures.append(f'{path}: {error}')
            continue
        summaries[path] = {'line': line, 'branch': branch}
        if min(line, branch) < MINIMUM:
            failures.append(f'{path}：行{line:.2f}%・分岐{branch:.2f}%（各{MINIMUM}%以上）')
    return summaries, failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--node', default='node')
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    lcov = output / 'coverage.lcov'
    lcov.unlink(missing_ok=True)
    required = required_files()
    tests = sorted(str(path.relative_to(ROOT))
                   for folder in SOURCE_DIRS for path in (ROOT / folder).rglob('*')
                   if path.suffix in ('.js', '.mjs') and path.stem.endswith('.test'))
    result = subprocess.run([
        args.node, '--test', '--experimental-test-coverage',
        '--test-reporter=spec', '--test-reporter-destination=stdout',
        '--test-reporter=lcov', f'--test-reporter-destination={lcov}',
        '--test-coverage-lines=80', '--test-coverage-branches=80',
        *[f'--test-coverage-include={folder}/**/*{suffix}'
          for folder in SOURCE_DIRS for suffix in ('.js', '.mjs')],
        *[f'--test-coverage-exclude={folder}/**/*.test{suffix}'
          for folder in SOURCE_DIRS for suffix in ('.js', '.mjs')],
        *[f'--test-coverage-exclude={path}' for path in sorted(TEST_TOOLS)],
        *tests,
    ], cwd=ROOT, check=False)
    failures = []
    if result.returncode:
        failures.append(f'JavaScript テスト・全体基準の検査に失敗（終了コード {result.returncode}）')
    try:
        records = parse_lcov(lcov.read_text())
    except (OSError, ValueError) as error:
        records = {}
        failures.append(f'LCOV測定結果を読み取れません: {error}')
    summaries, file_failures = evaluate(records, required)
    failures.extend(file_failures)
    totals = {key: sum(records[path][key] for path in summaries) for key in COUNTERS}
    overall_line, overall_branch = rates(totals) if summaries else (0, 0)
    for path, summary in summaries.items():
        print(f'{path}: 行{summary["line"]:.2f}%・分岐{summary["branch"]:.2f}%')
    for failure in failures:
        print(failure, file=sys.stderr)
    (output / 'gate.json').write_text(json.dumps({
        'requirements': {'overall_line': MINIMUM, 'overall_branch': MINIMUM,
                         'module_line': MINIMUM, 'module_branch': MINIMUM},
        'overall': {'line': overall_line, 'branch': overall_branch},
        'expected_files': sorted(required), 'files': summaries, 'failures': failures,
    }, ensure_ascii=False, indent=2) + '\n')
    return int(bool(failures))


if __name__ == '__main__':
    raise SystemExit(main())
