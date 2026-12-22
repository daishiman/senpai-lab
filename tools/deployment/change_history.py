"""配信に成功した版に含まれるmainの変更を、管理画面用の非公開D1へ記録する。

根拠はGitのfirst-parent履歴と、同じ実行の配信成功記録だけを使う。
個々の変更の初回公開日時や、コミット本文に記載のない目的・検証結果は推定しない。
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.error import URLError

from cloudflare import DATABASE, ROOT, Cloudflare, required

REPOSITORY = 'daishiman/senpai-lab'
KIND = 'change_history'
RECORD_KEY = 'main'
VERSION = 1
# ワークフローの fetch-depth は、最古の変更の差分も取れるようにこの件数+1とする。
LIMIT = 100
MAX_FILES = 30
MAX_SECTION = 1500
# 管理画面の1回の表示で読む1行。D1の1行の上限(2MB)とPages Functionsの処理時間に余裕を残す。
MAX_BYTES = 500_000
SHA = re.compile(r'[0-9a-f]{40}')

PR_SUFFIX = re.compile(r'\s*\(#(\d{1,7})\)$')
PR_MERGE = re.compile(r'Merge pull request #(\d{1,7}) ')
HEADING = re.compile(r'#{1,6}\s+(.+?)\s*#*')
# 見出しが完全に一致する場合だけ分類する。それ以外の本文は「記載の説明」として原文の順に残す。
SECTIONS = {
    'purpose': re.compile(r'(?:本人(?:の|からの))?要望|目的|背景|理由|課題|背景と目的|目的と背景'),
    'before': re.compile(r'変更前|修正前|改善前'),
    'after': re.compile(r'変更後|修正後|改善後'),
    'changes': re.compile(r'対応|対応内容|改善内容|変更内容|変更点|実装内容'),
    'verification': re.compile(r'確認|検証|確認内容|検証内容|検証結果|確認結果|テスト|検収'),
}
TRAILER = re.compile(r'(?:co-authored-by|signed-off-by|reviewed-by|acked-by|tested-by|reported-by|claude-session)\s*:|🤖 Generated with', re.I)
REDACTIONS = (
    (re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+'), '[メールアドレス]'),
    (re.compile(r'(?:/Users|/home)/[^/\s]+'), '~'),
    (re.compile(r'\bBearer\s+\S+', re.I), '[認証情報]'),
    (re.compile(r'\b(?:gh[pousr]_|github_pat_|sk-|xox[a-z]-|AKIA|AIza|ya29\.|eyJ)[\w.-]{10,}'), '[認証情報]'),
    (re.compile(r'\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b', re.I), '[識別子]'),
    (re.compile(r'\b[0-9a-f]{32,}\b', re.I), '[識別子]'),
    (re.compile(r'(?<![\d-])(?:\+81[- ]?\d{1,4}|0\d{1,4})-\d{1,4}-\d{3,4}(?![\d-])'), '[電話番号]'),
)
AREAS = (
    ('公開サイト', ('site/',)),
    ('管理画面', ('functions/admin/', 'tools/admin-analytics/')),
    ('受信API', ('functions/',)),
    ('データベース', ('migrations/',)),
    ('配信・稼働監視', ('.github/', 'tools/deployment/', 'tools/monitoring/')),
    ('検索・計測・改善の処理', ('tools/',)),
    ('運用手順・調査記録', ('plugins/', 'knowledge/', 'docs/')),
)
PAGES = 'site/src/pages/'


def git(*args, root=ROOT):
    result = subprocess.run(['git', *args], cwd=root, check=True, capture_output=True)
    return result.stdout.decode('utf-8', errors='replace')


def redact(text):
    for pattern, replacement in REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


def shorten(text):
    return text if len(text) <= MAX_SECTION else text[:MAX_SECTION].rstrip() + '…（以下省略）'


def parse_message(message):
    """件名・PR番号・本文の区分を取り出す。見出しのない説明を目的や検証とみなさない。"""
    subject, _, body = message.strip().partition('\n')
    subject = subject.strip()
    found = PR_SUFFIX.search(subject) or PR_MERGE.match(subject)
    title = PR_SUFFIX.sub('', subject)
    collected = {}
    current = 'note'
    for raw in body.splitlines():
        line = raw.rstrip()
        if TRAILER.match(line.strip()):
            continue
        heading = HEADING.fullmatch(line.strip())
        if heading:
            current = next((name for name, pattern in SECTIONS.items() if pattern.fullmatch(heading[1])), 'note')
            if current == 'note':
                collected.setdefault(current, []).append(heading[1])
            continue
        # squash時に自動で入る、件名と同じ箇条書きは重複として省く。
        if PR_SUFFIX.sub('', re.sub(r'^[-*]\s+', '', line.strip())) == title:
            continue
        collected.setdefault(current, []).append(line)
    sections = {}
    for name, lines in collected.items():
        text = re.sub(r'\n{2,}', '\n', '\n'.join(lines)).strip()
        if text:
            sections[name] = shorten(redact(text))
    return {'title': shorten(redact(title)) or '件名なし', 'pr': int(found[1]) if found else None, 'sections': sections}


def public_path(name):
    """ページのソースから公開URLが一意に決まる場合だけ返す。共通部品やデータからは推測しない。"""
    if not name.startswith(PAGES) or '[' in name:
        return None
    route = name.removeprefix(PAGES)
    if route.endswith('.astro'):
        route = route.removesuffix('.astro')
        route = '' if route == 'index' else route.removesuffix('/index') + '/'
        return '/' + route
    return '/' + route.rsplit('.', 1)[0] if route.endswith(('.ts', '.js')) else None


def area(name):
    return next((label for label, prefixes in AREAS if name.startswith(prefixes)), 'その他')


def parse_diff(output):
    """`diff-tree -z --raw --numstat` を読む。バイナリの行数は不明(None)のまま残す。"""
    statuses, rows = {}, []
    tokens = iter(output.split('\0'))
    for token in tokens:
        if token.startswith(':'):
            statuses[next(tokens)] = token.rsplit(' ', 1)[1][:1]
        elif token:
            added, deleted, name = token.split('\t', 2)
            rows.append({'path': name, 'status': statuses.get(name, 'M'),
                         'additions': None if added == '-' else int(added),
                         'deletions': None if deleted == '-' else int(deleted)})
    return rows


def describe_diff(rows, current_pages):
    counts = {}
    for row in rows:
        counts[area(row['path'])] = counts.get(area(row['path']), 0) + 1
    paths = sorted({path for path in (public_path(row['path']) for row in rows) if path})
    # 変更行の多いファイルを優先して残し、件数と合計は全ファイルから求める。
    largest = sorted(rows, key=lambda row: (-(row['additions'] or 0) - (row['deletions'] or 0), row['path']))[:MAX_FILES]
    return {
        'stats': {'files': len(rows), 'additions': sum(row['additions'] or 0 for row in rows),
                  'deletions': sum(row['deletions'] or 0 for row in rows),
                  'binary': sum(row['additions'] is None for row in rows)},
        'areas': [{'name': name, 'files': count} for name, count in sorted(counts.items(), key=lambda item: -item[1])],
        'pages': [{'path': path, 'current': path in current_pages} for path in paths],
        'files': [{**row, 'path': redact(row['path'])} for row in largest],
    }


def collect(commit, root=ROOT, limit=LIMIT):
    """配信したコミットから見たfirst-parentの変更を新しい順に返す。"""
    fields = git('log', '--first-parent', '-z', f'--max-count={limit + 1}', '--format=%H%x00%P%x00%cI%x00%B', commit, root=root).split('\0')
    commits = list(zip(*[iter(fields)] * 4))
    # 浅い取得の境界では親が無いように見える。全ファイルの新規追加と誤認しないよう区別する。
    shallow_file = Path(root) / git('rev-parse', '--git-path', 'shallow', root=root).strip()
    shallow = set(shallow_file.read_text().split()) if shallow_file.is_file() else set()
    tree = git('ls-tree', '-r', '-z', '--name-only', commit, '--', PAGES, root=root).split('\0')
    current_pages = {path for path in map(public_path, tree) if path}
    changes = []
    for sha, parents, committed_at, message in commits[:limit]:
        entry = {'sha': sha, 'committed_at': committed_at, **parse_message(message)}
        if sha in shallow:
            entry.update(stats=None, areas=[], pages=[], files=[])
        else:
            base = [parents.split()[0], sha] if parents else ['--root', '--no-commit-id', sha]
            diff = git('diff-tree', '-r', '-z', '--no-renames', '--raw', '--numstat', *base, root=root)
            entry.update(describe_diff(parse_diff(diff), current_pages))
        changes.append(entry)
    return changes, len(commits) > limit or bool(changes and changes[-1]['sha'] in shallow)


def build_payload(env, root=ROOT, limit=LIMIT):
    commit = required(env, 'GITHUB_SHA', SHA)
    run_id = required(env, 'GITHUB_RUN_ID', re.compile(r'\d+'))
    attempt = int(required(env, 'GITHUB_RUN_ATTEMPT', re.compile(r'\d+')))
    if env.get('GITHUB_REPOSITORY') != REPOSITORY or env.get('GITHUB_REF') != 'refs/heads/main':
        raise ValueError('変更履歴は本番リポジトリのmainだけを記録します')
    if git('rev-parse', 'HEAD', root=root).strip() != commit:
        raise ValueError('取得したソースと配信したコミットが一致しません')
    changes, truncated = collect(commit, root, limit)
    payload = {'version': VERSION, 'repository': REPOSITORY,
               'release': {'sha': commit, 'run_id': run_id, 'attempt': attempt,
                           'recorded_at': datetime.now(timezone.utc).isoformat()},
               'truncated': truncated, 'changes': changes}
    while len(encode(payload).encode()) > MAX_BYTES and len(changes) > 1:
        changes.pop()
        payload['truncated'] = True
    return payload


def encode(payload):
    return json.dumps(payload, ensure_ascii=False, separators=(',', ':'))


def save(env, client, payload):
    """同じ実行・コミットの配信成功がD1にある場合だけ、最新の1行を置き換える。"""
    database = required(env, 'HISTORY_DATABASE_ID', DATABASE)
    release = payload['release']
    result = client.request('POST', f'd1/database/{database}/query', {'sql': '''INSERT INTO monitor_snapshots(kind,record_key,payload_json,updated_at)
      SELECT ?,?,?,? WHERE EXISTS(SELECT 1 FROM operation_runs WHERE run_id=? AND attempt=CAST(? AS INTEGER) AND kind='deployment'
        AND commit_sha=? AND status='success' AND stage='complete')
      ON CONFLICT(kind,record_key) DO UPDATE SET payload_json=excluded.payload_json,updated_at=excluded.updated_at
      RETURNING record_key''', 'params': [KIND, RECORD_KEY, encode(payload), release['recorded_at'],
                                          release['run_id'], str(release['attempt']), release['sha']]})
    if not isinstance(result, list) or not result or result[0].get('success') is not True or not result[0].get('results'):
        raise ValueError('配信成功の記録を確認できないため、変更履歴を保存しませんでした')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='D1へ送信せず、記録内容をローカルのファイルで確認する')
    args = parser.parse_args()
    try:
        payload = build_payload(os.environ)
        if args.output:
            args.output.write_text(encode(payload) + '\n', encoding='utf-8')
        else:
            save(os.environ, Cloudflare(), payload)
    except (OSError, URLError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        # 本文や接続先を公開ログに出さない。配信自体の成否は別に記録済み。
        print(f'変更履歴を記録できませんでした（{type(error).__name__}）。前回の記録を維持します。', file=sys.stderr)
        return 1
    print(f'mainの変更 {len(payload["changes"])}件の記録を{"ファイルへ出力" if args.output else "非公開DBへ保存"}しました。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
