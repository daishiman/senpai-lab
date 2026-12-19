#!/usr/bin/env python3
# /// script
# name: check_invariants
# purpose: senpai-lab の守ること（保護対象の不変・score() の TODO(human)・管理データを Git に入れない）を機械検査する
# inputs:
#   - argv: --repo-root <対象リポジトリ> と baseline --out <file> / check [--baseline <file>] [--patch <file>]
#   - file: references/invariants.json（守ることの正本）
# outputs:
#   - file: baseline の JSON（保護対象ファイルごとの sha256）
#   - stdout: 検査結果の JSON（checks[].status は pass / fail / skip）
# requires-python: ">=3.11"
# dependencies: []
# contexts: [C, E]
# network: false
# write-scope: baseline の --out で指定した1ファイルと、パッチを試しに当てる一時フォルダ（終わると消す）だけ
# ///
"""senpai-lab の守ることを機械検査する。意味の判断（一次情報・誇張・本質の主張）は評価者が行う。

baseline は作業の前に保護対象の sha256 を記録する。check は作業の後に次を確かめる。
- INV-reserved: score() に TODO(human) と NotImplementedError が残っている
- INV-private: knowledge/local/ が .gitignore で除外され、Git に1件も入っていない
- INV-protected: baseline と比べて保護対象が変わっていない（--baseline を渡さないときは skip、渡したファイルがないときは fail）
- INV-patch: 統合パッチが保護対象と管理データに触れず、当てた後も score() の予約と .gitignore の除外が残る
  （--patch を渡さないときは検査しない。渡したファイルがないときは verify が終わっていないものとして skip）
"""

import argparse
import ast
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tempfile

INVARIANTS = json.loads((Path(__file__).resolve().parents[1] / 'references' / 'invariants.json').read_text(encoding='utf-8'))


def result(check, status, detail):
    return {'id': check, 'status': status, 'detail': detail}


def protected(path):
    return any(path == item or (item.endswith('/') and path.startswith(item)) for item in INVARIANTS['protected'])


def digests(root):
    """保護対象のファイルごとの sha256。フォルダは中のファイルをすべてたどる。"""
    found = {}
    for item in INVARIANTS['protected']:
        target = root / item
        files = sorted(path for path in target.rglob('*') if path.is_file()) if target.is_dir() else [target]
        for path in files:
            if path.is_file():
                found[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


def check_protected(root, baseline):
    before, after = baseline['protected'], digests(root)
    changed = sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))
    if changed:
        return result('INV-protected', 'fail', '保護対象が変わりました: ' + ', '.join(changed))
    return result('INV-protected', 'pass', f'保護対象 {len(after)} 件に変更なし')


def private(path):
    return any(path == item.rstrip('/') or path.startswith(item) for item in INVARIANTS['private'])


def patch_paths(work, patch):
    """パッチが触れるファイル。git に読ませるので、削除・引用符つきのパス（日本語名）も漏れない。

    git apply --numstat は改名の新しいパスしか出さないため、逆向き（-R）でも数えて旧パスを足す。
    git apply は下位フォルダから動かすとその外のパスを無視するため、空の一時リポジトリの直下で動かす。
    読めないパッチと、時間内に読み終わらないパッチは None。
    """
    names = set()
    for direction in ([], ['-R']):
        try:
            listed = subprocess.run(['git', '-C', str(work), 'apply', *direction, '--numstat', '-z', str(patch.resolve())],
                                    capture_output=True, timeout=30)
        except subprocess.TimeoutExpired:
            return None
        if listed.returncode:
            return None
        # 1件は「追加\t削除\tパス」。
        names.update(item.decode('utf-8', 'replace').split('\t', 2)[-1] for item in listed.stdout.split(b'\0') if item)
    return sorted(names)


def ignore_file(name):
    return name.rpartition('/')[2] == '.gitignore'


def violations(names, after=None):
    """変えたファイルの名前と、変えた後の状態のフォルダから、守ることを破っている点を返す。

    cross_review.py の guard（担当ごとの差分）と INV-patch（統合パッチ）が共用する。after を渡さないときは名前だけを見る。
    """
    found = [f'保護対象に触れています: {name}' for name in names if protected(name)]
    found += [f'管理データを含めています: {name}' for name in names if private(name)]
    if after is None:
        return found
    if INVARIANTS['reserved']['path'] in names:
        reserved = check_reserved(after)
        if reserved['status'] == 'fail':
            found.append('変えた後は ' + reserved['detail'])
    # 下位フォルダの .gitignore でも、上位の除外を打ち消せる。
    if any(ignore_file(name) for name in names):
        excluded = check_private(after)
        if excluded['status'] == 'fail':
            found.append('変えた後は ' + excluded['detail'])
    return found


def after_patch(root, work, patch, names):
    """score() のファイルと .gitignore を一時リポジトリに写してパッチを当てる。当てられなければ理由を返す。

    除外の判定には、パッチが触れない上位の .gitignore（ルートと管理データの親フォルダ）も効くので一緒に写す。
    """
    targets = [name for name in names if name == INVARIANTS['reserved']['path'] or ignore_file(name)]
    if not targets:
        return None
    context = {'.gitignore'} | {f'{parent}/.gitignore' for item in INVARIANTS['private']
                                for parent in PurePosixPath(item.rstrip('/')).parents if parent.name}
    for name in sorted(set(targets) | context):
        if (root / name).is_file():
            (work / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / name, work / name)
    applied = git(work, 'apply', *(f'--include={name}' for name in targets), str(patch.resolve()))
    if applied.returncode:
        return f'パッチを当てられません: {applied.stderr.strip()[:200]}'
    return None


def check_patch(root, patch):
    if not patch.is_file():
        return result('INV-patch', 'skip', f'統合パッチ {patch} がありません（verify が終わっていない）')
    if not patch.read_text(encoding='utf-8', errors='replace').strip():
        return result('INV-patch', 'pass', '統合パッチは空です')
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        git(work, 'init', '-q')
        names = patch_paths(work, patch)
        if names is None:
            return result('INV-patch', 'fail', '統合パッチを読み取れません')
        failed = after_patch(root, work, patch, names)
        problems = violations(names, None if failed else work) + ([failed] if failed else [])
    if problems:
        return result('INV-patch', 'fail', '。'.join(problems))
    return result('INV-patch', 'pass', f'統合パッチの {len(names)} 件は保護対象・管理データに触れず、予約と除外も残ります')


def raised_name(node):
    target = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
    return target.id if isinstance(target, ast.Name) else None


def check_reserved(root):
    spec = INVARIANTS['reserved']
    path = root / spec['path']
    if not path.is_file():
        return result('INV-reserved', 'fail', f"{spec['path']} がありません")
    source = path.read_text(encoding='utf-8')
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        return result('INV-reserved', 'fail', f"{spec['path']} を読み取れません: {error.msg}")
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == spec['function']:
            marked = spec['marker'] in (ast.get_source_segment(source, node) or '')
            raises = any(isinstance(item, ast.Raise) and item.exc is not None and raised_name(item) == 'NotImplementedError'
                         for item in ast.walk(node))
            if marked and raises:
                return result('INV-reserved', 'pass', f"{spec['function']}() は {spec['marker']} のまま残っています")
            return result('INV-reserved', 'fail', f"{spec['function']}() の {spec['marker']} か NotImplementedError が消えています")
    return result('INV-reserved', 'fail', f"{spec['path']} に {spec['function']}() がありません")


def git(root, *args):
    try:
        return subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, '', 'git が30秒以内に終わりませんでした')


def check_private(root):
    problems = []
    for item in INVARIANTS['private']:
        ignored = git(root, 'check-ignore', '-q', '--no-index', item.rstrip('/') + '/probe.json')
        if ignored.returncode not in (0, 1):
            return result('INV-private', 'fail', 'Git の状態を確認できません')
        if ignored.returncode:
            problems.append(f'{item} が .gitignore で除外されていません')
        tracked = [name for name in git(root, 'ls-files', '--', item).stdout.splitlines() if name]
        if tracked:
            problems.append(f'{item} の {len(tracked)} 件が Git に入っています')
    if problems:
        return result('INV-private', 'fail', '・'.join(problems))
    return result('INV-private', 'pass', '管理データは Git の外にあります')


def load_baseline(path):
    """(中身, None) か、読めなかったときの (None, 失敗の検査結果) を返す。"""
    if not path.is_file():
        return None, result('INV-protected', 'fail', f'作業前の baseline {path} がありません')
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None, result('INV-protected', 'fail', f'作業前の baseline {path} を読み取れません')
    if not isinstance(data, dict) or not isinstance(data.get('protected'), dict):
        return None, result('INV-protected', 'fail', f'作業前の baseline {path} に protected がありません')
    return data, None


def check(root, baseline=None, patch=None):
    """baseline と patch はファイルのパス。渡さなかった検査は skip か省略になる。"""
    checks = [check_reserved(root), check_private(root)]
    if baseline is None:
        checks.append(result('INV-protected', 'skip', '作業前の baseline を渡していないため未検査'))
    else:
        loaded, failed = load_baseline(baseline)
        checks.append(failed or check_protected(root, loaded))
    if patch is not None:
        checks.append(check_patch(root, patch))
    return {'ok': all(item['status'] != 'fail' for item in checks), 'checks': checks}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo-root', type=Path, required=True)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('baseline').add_argument('--out', type=Path, required=True)
    item = sub.add_parser('check')
    item.add_argument('--baseline', type=Path)
    item.add_argument('--patch', type=Path)
    args = parser.parse_args(argv)
    root = args.repo_root.resolve()
    if not (root / 'site/src/data/site.json').is_file():
        parser.error('senpai-labのリポジトリルートを指定してください')
    if args.command == 'baseline':
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({'version': INVARIANTS['version'], 'protected': digests(root)},
                                       ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(args.out)
        return 0
    report = check(root, args.baseline, args.patch)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
