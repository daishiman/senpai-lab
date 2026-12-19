"""検証済みの自動更新だけを既存CI/CDに渡す。"""

import json
import re
import subprocess

from knowledge import ROOT, HISTORY, save


def command(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True, timeout=45).rstrip('\n')


def clean_start():
    try:
        return command('git', 'branch', '--show-current') == 'main' and not command('git', 'status', '--porcelain')
    except (OSError, subprocess.SubprocessError):
        return False


def release(start_clean, origin, day):
    def record(status, detail, **extra):
        save(HISTORY / 'releases' / f'{day}.json', {'status': status, 'detail': detail, **extra})
        print(detail)

    if not start_clean:
        record('pending', '公開用mainのクリーンな作業状態を確認待ち。更新はローカルに保存。')
        return
    try:
        changes = command('git', 'status', '--porcelain', '--untracked-files=all').splitlines()
        if not changes:
            return
        allowed = re.compile(r'^site/src/(?:data/(?:weekly-readings|seo-overrides)\.json|assets/youtube/[A-Za-z0-9_-]{11}\.jpg)$')
        paths = [line[3:] for line in changes if line.startswith((' M ', '?? '))]
        if len(paths) != len(changes) or not all(allowed.fullmatch(path) for path in paths) or not any(path.endswith('.json') for path in paths):
            record('pending', '自動更新以外の変更を確認したため配信を保留。')
            return
        repo = 'daishiman/senpai-lab'
        remote = command('git', 'remote', 'get-url', 'origin')
        if remote.rstrip('/') not in (f'git@github.com:{repo}.git', f'https://github.com/{repo}.git', f'https://github.com/{repo}'):
            raise ValueError('公開リポジトリが一致しません')
        variables = {key: json.loads(command('gh', 'api', f'repos/{repo}/actions/variables/{key}'))['value']
                     for key in ('SENPAI_DEPLOY_ENABLED', 'SENPAI_SITE_ORIGIN')}
        if variables['SENPAI_DEPLOY_ENABLED'] != 'true' or variables['SENPAI_SITE_ORIGIN'] != origin:
            record('pending', '公開CI/CD・独自ドメインの接続待ち。')
            return
        head = command('git', 'rev-parse', 'HEAD')
        if command('git', 'ls-remote', 'origin', 'refs/heads/main').split()[0] != head:
            record('pending', '公開mainとの同期が必要です。')
            return
        digest = command('node', str(ROOT / 'site/scripts/build-fingerprint.mjs'))
        if json.loads((ROOT / 'site/dist/build-info.json').read_text())['sourceFingerprint'] != digest:
            raise ValueError('検査済みビルドのソースが一致しません')
        branch = f'feat/weekly-{day}'
        subprocess.run(['git', 'switch', '-c', branch], cwd=ROOT, check=True, timeout=15)
        subprocess.run(['git', 'add', '--', *paths], cwd=ROOT, check=True, timeout=15)
        subprocess.run(['git', 'commit', '-m', '週次の読みものとサイト改善を反映'], cwd=ROOT, check=True, timeout=60)
        commit = command('git', 'rev-parse', 'HEAD')
        record('awaiting_push', '検証済みの更新を機能ブランチにコミットしました。', commit=commit, branch=branch)
        subprocess.run(['git', 'push', '-u', 'origin', branch], cwd=ROOT, check=True, timeout=60)
        pr = command('gh', 'pr', 'create', '--repo', repo, '--base', 'main', '--head', branch,
                     '--title', '週次の読みものとサイト改善', '--body', '検証済みの公開データを変更しました。CIの合格後にmainへ統合します。')
        subprocess.run(['git', 'switch', 'main'], cwd=ROOT, check=True, timeout=15)
        record('submitted', '検証済みの更新をPRに送信しました。CIが合格したmainの配信結果を監視します。', commit=commit, branch=branch, pr=pr)
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        record('pending', f'配信処理の確認待ち（{type(error).__name__}）。Gitの作業状態を保持。')
