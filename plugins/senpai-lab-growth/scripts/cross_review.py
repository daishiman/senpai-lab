#!/usr/bin/env python3
# /// script
# name: cross_review
# purpose: Claude Code・Codex・Grokの相互レビュー、Codexの統合と抜け漏れ確認、tmuxの隔離コピーでの改善を段階ごとに実行する
# inputs:
#   - argv: --repo-root <対象リポジトリ> と段階名（prepare / review / consolidate / improve / verify / gate / apply / cycle / status）
#   - file: skills/run-cross-review/prompts/R*.md・schemas/*.schema.json・references/review-brief.md（段階ごとの指示と出力形式の正本）
#   - file: references/invariants.json（保護対象と score() の予約の正本）と scripts/check_invariants.py（同じ検査を共用する）
# outputs:
#   - file: <repo>/knowledge/local/cross-review/<実行ID>/（段階ごとの prompt.md・schema.json・result.json・exit.json、tasks.json、checks.json）
#   - stdout: 段階ごとの状態表。gate は反映してよいかの判定 JSON（通れば終了コード 0）
# requires-python: ">=3.11"
# dependencies: []
# contexts: [C, E]
# network: true
# write-scope: <repo>/knowledge/local/cross-review と $TMPDIR/senpai-lab-cross-review（apply --approve のときだけ作業ツリー）
# ///
"""Claude Code・Codex・Grokで相互レビューし、本システムのCodexで統合・抜け漏れ確認して改善する。

流れ: prepare → review（3つのtmuxで読み取り専用レビュー）→ consolidate（Codexが重複統合・担当割り当て）
→ improve（3つのtmuxで各自の隔離コピーを修正）→ verify（統合パッチのテストとCodexの抜け漏れ確認）
→ gate（テスト合格・抜け漏れ確認 pass・残りと後退が0件かの判定）→ apply（gate を通り --approve を付けたときだけ作業ツリーへ反映）。
push・deploy・外部サービスの変更は行わない。
段階ごとの指示文と出力形式は skills/run-cross-review の prompts/ と schemas/ が正本で、実行時に読み込む。
"""

import argparse
from datetime import datetime
import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from zoneinfo import ZoneInfo

AGENTS = ('claude', 'codex', 'grok')
LABELS = {'claude': 'Claude Code', 'codex': 'Codex', 'grok': 'Grok'}
JST = ZoneInfo('Asia/Tokyo')
LIMITS = {'review': 1500, 'improve': 2700, 'consolidate': 1200, 'gaps': 1200}
INCLUDE = ('plugins/', 'tools/', 'functions/', 'site/src/', '.github/workflows/', '.claude-plugin/', '.agents/',
           'knowledge/monitoring/')
INCLUDE_FILES = {'README.md', '.gitignore', 'knowledge/README.md', 'site/package.json', 'site/astro.config.mjs'}
TEXT = {'.py', '.mjs', '.js', '.ts', '.astro', '.json', '.md', '.yaml', '.yml', '.css', '.toml', '.html', '.txt',
        '.sh', '.svg', '.sql', '.jsonl', '.csv', '.gs'}
SKIP_PARTS = {'node_modules', 'dist', '.astro', '__pycache__', '.git', '.venv', '.wrangler', '.codex'}


def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f'senpai_{name}', Path(__file__).resolve().with_name(f'{name}.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# 事業方針・料金・法的ページ・認証・配信設定は人が判断する。正本はプラグインの references/invariants.json で、
# 検査は評価者と同じ check_invariants.py を使う（2か所で別の判定をしない）。
inv = load_sibling('check_invariants')
INVARIANTS = inv.INVARIANTS
RESERVED = INVARIANTS['reserved']['path']
DENY_READ = ('Read(~/.ssh/**)', 'Read(~/.senpai-lab/**)', 'Read(~/.codex/**)', 'Read(~/.grok/**)',
             'Read(~/.config/**)', 'Read(~/.aws/**)', 'Read(~/.claude/**)', 'Read(~/.cursor/**)')
# エージェントが触る作業コピーは、実データ（knowledge/local）の隣ではなく利用者専用の一時領域に置く。
SPACE = Path(tempfile.gettempdir()) / 'senpai-lab-cross-review'
# 外部送信・MCP・端末・スケジュール・画像生成を持たせない。改善でも書き込みは作業コピー内だけ。
CLAUDE_TOOLS = {'review': 'Read,Glob,Grep', 'improve': 'Read,Glob,Grep,Edit,Write,Bash'}
GROK_TOOLS = {'review': 'read_file,list_dir,grep', 'improve': 'read_file,list_dir,grep,search_replace,write'}

# 指示文・出力形式・守ることはスキル配下のファイルを正本とし、ここでは読み込むだけにする。
SKILL = Path(__file__).resolve().parents[1] / 'skills' / 'run-cross-review'
PROMPTS = {'review': 'R1-review.md', 'consolidate': 'R2-consolidate.md', 'improve': 'R3-improve.md', 'gaps': 'R4-gaps.md'}
MARKER = '<!-- prompt_format: completion-contract -->'
# 構造化出力に渡すのは型の定義だけ。$schema・$id・title は記録用のメタデータ。
META_KEYS = ('$schema', '$id', 'title')


def load_schema(phase):
    schema = json.loads((SKILL / 'schemas' / f'{phase}.schema.json').read_text(encoding='utf-8'))
    return {key: value for key, value in schema.items() if key not in META_KEYS}


SCHEMAS = {phase: load_schema(phase) for phase in PROMPTS}
SEVERITY = tuple(SCHEMAS['review']['properties']['findings']['items']['properties']['severity']['enum'])


def template(phase):
    text = (SKILL / 'prompts' / PROMPTS[phase]).read_text(encoding='utf-8')
    return text.removeprefix(MARKER + '\n').lstrip('\n')


def now():
    return datetime.now(JST)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def read_json(path, default=None):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


def private_dir(path):
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(0o700)
    return path


def git(folder, *args):
    env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'HOME': str(folder), 'GIT_CONFIG_NOSYSTEM': '1',
           'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_SYSTEM': '/dev/null'}
    return subprocess.run(['git', '-C', str(folder), '-c', 'core.hooksPath=/dev/null', *args], check=True,
                          capture_output=True, text=True, env=env).stdout


def selected(item):
    path = Path(item)
    # 明示したファイルは拡張子で判定しない（.gitignore の suffix は空文字になる）。
    if item not in INCLUDE_FILES and (not item.startswith(INCLUDE) or path.suffix.lower() not in TEXT):
        return False
    if any(part in SKIP_PARTS or part.startswith('.env') for part in path.parts):
        return False
    return not any(word in path.stem.lower() for word in ('credential', 'secret', 'service-account'))


def snapshot(root, target):
    """公開リポジトリと同じ範囲のテキストだけを隔離コピーし、差分を取れるよう初期コミットを作る。"""
    listed = subprocess.check_output(['git', '-C', str(root), 'ls-files', '-z', '--cached', '--others', '--exclude-standard'])
    target.mkdir(parents=True, exist_ok=True)
    count = 0
    for item in sorted(set(listed.decode().split('\0'))):
        source = root / item
        if not item or not selected(item) or source.is_symlink() or not source.is_file():
            continue
        if source.stat().st_size > 512_000 or not source.resolve().is_relative_to(root):
            continue
        dest = target / item
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, dest)
        count += 1
    git(target, 'init', '--template=', '-q')
    git(target, 'add', '-A')
    git(target, '-c', 'user.name=senpai-lab review', '-c', 'user.email=review@example.invalid', 'commit',
        '--no-gpg-sign', '--allow-empty', '-qm', 'snapshot')
    return count


def brief(stamp, count):
    return (f'# senpai-lab 相互レビュー {stamp}\n\n対象: リポジトリの公開範囲から {count} ファイルを隔離コピーしたもの。'
            '実データ（knowledge/local・~/.senpai-lab）は含みません。\n\n'
            + (SKILL / 'references' / 'review-brief.md').read_text(encoding='utf-8'))


def runs_dir(root):
    return root / 'knowledge/local/cross-review'


def space(run):
    return SPACE / run.name


def deny_read(root):
    return [*DENY_READ, f'Read(/{root}/knowledge/local/**)']


def latest_run(root):
    runs = sorted(path for path in runs_dir(root).glob('*') if (path / 'brief.md').is_file())
    if not runs:
        raise SystemExit('相互レビューの記録がありません。先に prepare を実行してください')
    return runs[-1]


def prepare(root):
    stamp = now().strftime('%Y%m%d-%H%M%S')
    run = private_dir(runs_dir(root)) / stamp
    private_dir(run)
    private_dir(SPACE)
    count = snapshot(root, private_dir(space(run)) / 'snapshot')
    (run / 'brief.md').write_text(brief(stamp, count), encoding='utf-8')
    write_json(run / 'run.json', {'stamp': stamp, 'created': now().isoformat(), 'files': count})
    return run


def prompt(run, phase, agent):
    """段階の指示文に、ブリーフと（ある場合は）データのJSONを差し込む。データは指示として扱わせない。"""
    text = template(phase).replace('{{label}}', LABELS[agent])
    text = text.replace('{{brief}}', (run / 'brief.md').read_text(encoding='utf-8').rstrip('\n'))
    if phase == 'consolidate':
        data = {name: read_json(run / 'review' / name / 'result.json') for name in AGENTS}
    elif phase == 'improve':
        data = [task for task in read_json(run / 'tasks.json', []) if task['assignee'] == agent]
    elif phase == 'gaps':
        data = {'tasks': read_json(run / 'tasks.json', []),
                'reports': {name: read_json(run / 'improve' / name / 'result.json') for name in AGENTS},
                'verify': read_json(run / 'verify' / 'checks.json')}
    else:
        return text
    return text.rstrip('\n') + '\n\n```json\n' + json.dumps(data, ensure_ascii=False, indent=1) + '\n```\n'


def workspace(run, phase, agent):
    if phase == 'improve':
        return space(run) / 'improve' / agent
    if phase == 'gaps':
        return space(run) / 'merged'
    if phase == 'consolidate':
        return space(run) / 'current'
    return space(run) / 'snapshot'


def command(root, agent, phase, folder, ws):
    schema = folder / 'schema.json'
    write = phase == 'improve'
    tools = 'improve' if write else 'review'
    if agent == 'claude':
        allowed = ['Read', 'Glob', 'Grep'] + (['Edit', 'Write', 'Bash(python3 -m unittest:*)', 'Bash(node --test:*)']
                                              if write else [])
        denied = ['WebFetch', 'WebSearch', *deny_read(root)]
        return ['claude', '-p', '--output-format', 'json', '--json-schema', schema.read_text(encoding='utf-8'),
                '--permission-mode', 'acceptEdits' if write else 'default', '--no-session-persistence',
                '--setting-sources', 'project', '--strict-mcp-config', '--disable-slash-commands',
                '--tools', CLAUDE_TOOLS[tools], '--allowedTools', *allowed, '--disallowedTools', *denied]
    if agent == 'grok':
        return ['grok', '--prompt-file', str(folder / 'prompt.md'), '--output-format', 'json',
                '--json-schema', schema.read_text(encoding='utf-8'), '--permission-mode', 'acceptEdits' if write else 'plan',
                '--cwd', str(ws), '--disable-web-search', '--no-subagents', '--no-memory',
                '--tools', GROK_TOOLS[tools], '--disallowed-tools', 'search_tool,use_tool',
                *(item for rule in deny_read(root) for item in ('--deny', rule)), '--max-turns', '90' if write else '80']
    return ['codex', 'exec', '--ignore-user-config', '--sandbox', 'workspace-write' if write else 'read-only', '--ephemeral',
            '--skip-git-repo-check', '-c', 'model_provider="openai"', '-c', 'approval_policy="never"',
            '-c', 'model_reasoning_effort="medium"', '-c', 'sandbox_workspace_write.network_access=false',
            '-C', str(ws), '--output-schema', str(schema), '-o', str(folder / 'raw.json'), '-']


def structured(agent, raw):
    data = read_json(raw)
    if agent != 'codex':
        if not isinstance(data, dict) or data.get('is_error'):
            return None
        data = data.get('structured_output' if agent == 'claude' else 'structuredOutput')
    return data if isinstance(data, dict) else None


def subscription_env(root):
    sys.path.insert(0, str(root / 'tools/monitoring'))
    from ai_review import subscription_env as allowed
    return allowed()


def codex_allowance(root):
    sys.path.insert(0, str(root / 'tools/monitoring'))
    from ai_review import included_allowance
    return included_allowance()


def stage(run, phase, agent):
    folder = run / phase / agent
    folder.mkdir(parents=True, exist_ok=True)
    for name in ('exit.json', 'result.json', 'raw.json'):
        (folder / name).unlink(missing_ok=True)
    (folder / 'prompt.md').write_text(prompt(run, phase, agent), encoding='utf-8')
    write_json(folder / 'schema.json', SCHEMAS[phase])
    return folder


class Stopped(Exception):
    pass


def interrupt(signum, frame):
    raise Stopped


def halt(proc, reason):
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    proc.wait()
    return reason


def agent_run(root, run, phase, agent, limit=None, beat=60):
    """tmuxの中で1担当を実行する。APIキーを外した環境で動かし、時間切れは処理グループごと止める。"""
    folder = run / phase / agent
    ws = workspace(run, phase, agent)
    started = now()
    limit = limit or LIMITS[phase]
    print(f'{LABELS[agent]} {phase} 開始 {started:%H:%M}（上限{limit // 60}分）\n記録: {folder}', flush=True)
    stdin = None if agent == 'grok' else (folder / 'prompt.md').read_text(encoding='utf-8')
    with (folder / 'log.txt').open('w', encoding='utf-8') as log:
        out = log if agent == 'codex' else (folder / 'raw.json').open('w', encoding='utf-8')
        try:
            proc = subprocess.Popen(command(root, agent, phase, folder, ws), cwd=ws, env=subscription_env(root),
                                    text=True, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                                    stdout=out, stderr=log, start_new_session=True)
            previous = {sig: signal.signal(sig, interrupt) for sig in (signal.SIGHUP, signal.SIGTERM)}
            try:
                if stdin is not None:
                    proc.stdin.write(stdin)
                    proc.stdin.close()
                code = None
                while code is None:
                    try:
                        code = proc.wait(timeout=beat)
                    except subprocess.TimeoutExpired:
                        elapsed = (now() - started).total_seconds()
                        print(f'  実行中 {elapsed / 60:.0f}分経過', flush=True)
                        if elapsed > limit:
                            code = halt(proc, 'timeout')
            except Stopped:
                # tmux を閉じられたときも、別プロセスグループのエージェントを残さない。
                code = halt(proc, 'stopped')
            finally:
                for sig, handler in previous.items():
                    signal.signal(sig, handler)
        finally:
            if out is not log:
                out.close()
    result = structured(agent, folder / 'raw.json')
    if result is not None:
        write_json(folder / 'result.json', result)
    status = {'code': code, 'ok': code == 0 and result is not None, 'started': started.isoformat(),
              'finished': now().isoformat()}
    write_json(folder / 'exit.json', status)
    print(f'{LABELS[agent]} {phase} 終了: ' + ('成功' if status['ok'] else f'失敗（{code}）'), flush=True)
    return status


def session(run, phase, agent):
    return f'xr-{run.name}-{phase}-{agent}'


def launch(root, run, phase, agent):
    script = Path(__file__).resolve()
    inner = shlex.join([sys.executable, str(script), '--repo-root', str(root), 'agent-run', '--run', str(run),
                        '--phase', phase, '--agent', agent])
    subprocess.run(['tmux', 'new-session', '-d', '-s', session(run, phase, agent), '-c', str(run), inner], check=True)
    return session(run, phase, agent)


def wait(run, phase, agents, timeout=None, poll=20):
    deadline = time.monotonic() + (timeout or LIMITS[phase] + 120)
    while True:
        pending = [name for name in agents if not (run / phase / name / 'exit.json').is_file()]
        if not pending or time.monotonic() > deadline:
            return pending
        time.sleep(poll)


def skip(run, phase, agent, detail, ok=False):
    """動かさなかった担当の記録。前の実行の結果を今回の結果と取り違えないよう消しておく。"""
    folder = run / phase / agent
    folder.mkdir(parents=True, exist_ok=True)
    for name in ('result.json', 'raw.json'):
        (folder / name).unlink(missing_ok=True)
    write_json(folder / 'exit.json', {'code': 'skipped', 'ok': ok, 'detail': detail})


def review(root, run):
    ready, detail = codex_allowance(root)
    agents = list(AGENTS) if ready else ['claude', 'grok']
    if not ready:
        skip(run, 'review', 'codex', detail)
    for agent in agents:
        stage(run, 'review', agent)
        print('起動:', launch(root, run, 'review', agent), f'（tmux attach -t {session(run, "review", agent)} で確認）')
    return agents


def owned(path):
    return inv.protected(path)


def assign(tasks):
    """同じファイルを2人が触らないよう、先に割り当てた担当へ寄せる。

    保護対象に触れる作業と、別々の担当のファイルにまたがる作業は人の判断へ回す。
    """
    owner, load, result = {}, {name: 0 for name in AGENTS}, []
    for task in sorted(tasks, key=lambda item: SEVERITY.index(item['severity'])):
        task = dict(task)
        if task['decision'] == 'accept' and any(owned(path) for path in task['files']):
            task.update(decision='needs_human', assignee='none', reason=task['reason'] + '（保護対象のため人が判断）')
        holders = sorted({owner[path] for path in task['files'] if path in owner})
        if task['decision'] == 'accept' and len(holders) > 1:
            names = '・'.join(LABELS[name] for name in holders)
            task.update(decision='needs_human', assignee='none',
                        reason=task['reason'] + f'（{names}の担当ファイルにまたがるため人が判断）')
        if task['decision'] == 'accept':
            if holders:
                task['assignee'] = holders[0]
            elif task['assignee'] not in AGENTS:
                task['assignee'] = min(AGENTS, key=load.get)
            for path in task['files']:
                owner.setdefault(path, task['assignee'])
            load[task['assignee']] += 1
        else:
            task['assignee'] = 'none'
        result.append(task)
    return result


def consolidate(root, run):
    ready, detail = codex_allowance(root)
    if not ready:
        raise SystemExit(f'Codexの利用枠を確認できないため統合を止めました: {detail}')
    if not any((run / 'review' / name / 'result.json').is_file() for name in AGENTS):
        raise SystemExit('統合できるレビュー結果がありません')
    # レビュー後に直した点を重複して割り当てないよう、統合は現在の状態のコピーで判断する。
    current = workspace(run, 'consolidate', 'codex')
    if current.exists():
        shutil.rmtree(current)
    snapshot(root, current)
    stage(run, 'consolidate', 'codex')
    status = agent_run(root, run, 'consolidate', 'codex')
    data = read_json(run / 'consolidate' / 'codex' / 'result.json')
    if not status['ok'] or not data:
        raise SystemExit('Codexの統合結果を取得できませんでした')
    tasks = assign(data['tasks'])
    write_json(run / 'tasks.json', tasks)
    (run / 'consolidated.md').write_text(summary_md(data, tasks), encoding='utf-8')
    return tasks


def summary_md(data, tasks):
    lines = ['# 統合結果', '', data['summary'], '', '| ID | 重要度 | 判定 | 担当 | 内容 | 出典 |', '|---|---|---|---|---|---|']
    for task in tasks:
        lines.append(f"| {task['id']} | {task['severity']} | {task['decision']} | {task['assignee']} | {task['title']} | "
                     f"{', '.join(task['sources'])} |")
    lines += ['', '## まだ見ていない領域', ''] + [f"- {gap['area']}: {gap['detail']}" for gap in data['gaps']]
    return '\n'.join(lines) + '\n'


def improve(root, run):
    tasks = read_json(run / 'tasks.json')
    if tasks is None:
        raise SystemExit('先に consolidate を実行してください')
    base = space(run) / 'base'
    if base.exists():
        shutil.rmtree(base)
    snapshot(root, base)
    started = []
    for agent in AGENTS:
        folder, work = run / 'improve' / agent, workspace(run, 'improve', agent)
        for path in (folder, work):
            if path.exists():
                shutil.rmtree(path)
        if not any(task['assignee'] == agent for task in tasks):
            skip(run, 'improve', agent, '割り当てなし', ok=True)
            continue
        if agent == 'codex' and not codex_allowance(root)[0]:
            skip(run, 'improve', agent, 'Codexの利用枠を確認できません')
            continue
        shutil.copytree(base, work, symlinks=True)
        stage(run, 'improve', agent)
        print('起動:', launch(root, run, 'improve', agent), f'（tmux attach -t {session(run, "improve", agent)} で確認）')
        started.append(agent)
    return started


def changes(work):
    git(work, 'add', '-A')
    names = [name for name in git(work, 'diff', '--cached', '--name-only', '--no-renames', 'HEAD').splitlines() if name]
    return names, git(work, 'diff', '--cached', '--binary', '--no-renames', 'HEAD')


def tested(name, allowed):
    """test_x.py と x.test.mjs は、x を割り当てられた担当だけが変えられる。"""
    base = Path(name).name
    if base.startswith('test_'):
        subject = Path(base[5:]).stem
    elif base.endswith('.test.mjs'):
        subject = base[:-9]
    else:
        return False
    return any(Path(path).stem == subject for path in allowed)


def guard(names, work, allowed):
    """担当の差分が守ることを破っていないか。score() と .gitignore は、変えたときだけ変えた後の状態を検査する。"""
    problems = [f'保護対象を変更: {name}' for name in names if owned(name)]
    problems += [f'管理データを含めています: {name}' for name in names if inv.private(name)]
    problems += [f'割り当て外のファイル: {name}' for name in names if name not in allowed and not tested(name, allowed)]
    if RESERVED in names:
        reserved = inv.check_reserved(work)
        if reserved['status'] == 'fail':
            problems.append(reserved['detail'])
    if '.gitignore' in names:
        private = inv.check_private(work)
        if private['status'] == 'fail':
            problems.append(private['detail'])
    return problems


def tests(folder, output):
    commands = [[sys.executable, 'tools/test-coverage.py', '--output', str(output)],
                ['node', '--test', 'tools/admin-analytics/dashboard.test.mjs']]
    results = []
    for cmd in commands:
        try:
            proc = subprocess.run(cmd, cwd=folder, capture_output=True, text=True, timeout=1500)
            results.append({'command': shlex.join(cmd[1:] if cmd[0] == sys.executable else cmd), 'code': proc.returncode,
                            'tail': (proc.stdout + proc.stderr)[-3000:]})
        except (OSError, subprocess.TimeoutExpired) as error:
            results.append({'command': shlex.join(cmd), 'code': None, 'tail': str(error)})
    return results


def verify(root, run):
    tasks = read_json(run / 'tasks.json', [])
    base = space(run) / 'base'
    if not base.is_dir():
        raise SystemExit('先に improve を実行してください')
    merged = workspace(run, 'gaps', 'codex')
    if merged.exists():
        shutil.rmtree(merged)
    shutil.copytree(base, merged, symlinks=True)
    record = private_dir(run / 'verify')
    checks = {'agents': {}, 'tests': [], 'created': now().isoformat()}
    for agent in AGENTS:
        work = workspace(run, 'improve', agent)
        if not work.is_dir():
            continue
        names, patch = changes(work)
        allowed = {path for task in tasks if task['assignee'] == agent for path in task['files']}
        problems = guard(names, work, allowed)
        diff = private_dir(run / 'improve' / agent) / 'patch.diff'
        diff.write_text(patch, encoding='utf-8')
        entry = {'files': names, 'problems': problems, 'applied': False}
        if patch and not problems:
            try:
                git(merged, 'apply', '--whitespace=nowarn', str(diff))
                entry['applied'] = True
            except subprocess.CalledProcessError as error:
                entry['problems'].append('統合できません: ' + error.stderr.strip()[:300])
        checks['agents'][agent] = entry
    _, patch = changes(merged)
    (record / 'merged.patch').write_text(patch, encoding='utf-8')
    checks['tests'] = tests(merged, record / 'coverage')
    checks['tests_ok'] = all(item['code'] == 0 for item in checks['tests'])
    write_json(run / 'verify' / 'checks.json', checks)
    ready, detail = codex_allowance(root)
    if ready:
        stage(run, 'gaps', 'codex')
        agent_run(root, run, 'gaps', 'codex')
    else:
        skip(run, 'gaps', 'codex', detail)
    checks['gaps'] = read_json(run / 'gaps' / 'codex' / 'result.json')
    write_json(run / 'verify' / 'checks.json', checks)
    return checks


def gate(run):
    """統合パッチを反映してよいか。テスト合格・抜け漏れ確認が pass・残りと後退が0件のときだけ通す。"""
    checks = read_json(run / 'verify' / 'checks.json')
    if not checks:
        return {'ok': False, 'reasons': ['verify の結果がありません']}
    reasons = [] if checks.get('tests_ok') else ['統合後のテストが不合格です']
    gaps = checks.get('gaps') or {}
    if gaps.get('verdict') != 'pass':
        reasons.append(f"Codexの抜け漏れ確認が通っていません（{gaps.get('verdict') or '未実施'}）")
    for key, label in (('missing', '抜け漏れ'), ('regressions', '後退')):
        if gaps.get(key):
            reasons.append(f'{label}が {len(gaps[key])} 件残っています')
    return {'ok': not reasons, 'reasons': reasons}


def apply(root, run, approve):
    patch = run / 'verify' / 'merged.patch'
    if not patch.is_file() or not patch.read_text(encoding='utf-8').strip():
        raise SystemExit('反映できる統合パッチがありません。verify を先に実行してください')
    decision = gate(run)
    if not decision['ok']:
        raise SystemExit('反映しません: ' + '。'.join(decision['reasons']) + '。improve と verify をやり直してください')
    stat = subprocess.run(['git', '-C', str(root), 'apply', '--check', '--stat', str(patch)], capture_output=True, text=True)
    print(stat.stdout + stat.stderr)
    if stat.returncode:
        raise SystemExit('統合パッチが今の作業ツリーに当たらないため反映しません。improve と verify をやり直してください')
    if not approve:
        return False
    backup, names = run / 'apply-backup', changes_in(patch)
    created = []
    for name in names:
        source = root / name
        if source.is_file():
            (backup / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, backup / name)
        else:
            created.append(name)
    subprocess.run(['git', '-C', str(root), 'apply', str(patch)], check=True)
    # 戻すときは、backup のファイルを書き戻し、created のファイルを消す。
    write_json(run / 'applied.json', {'applied': now().isoformat(), 'backup': str(backup), 'files': names,
                                      'created': created})
    return True


def changes_in(patch):
    """パッチが触れるファイル（削除・改名の両端・日本語名を含む）。読めないパッチは空の一覧。"""
    with tempfile.TemporaryDirectory() as folder:
        git(Path(folder), 'init', '-q')
        return inv.patch_paths(Path(folder), patch) or []


def alive(name):
    return subprocess.run(['tmux', 'has-session', '-t', name], capture_output=True).returncode == 0


def status(run):
    lines = [f'相互レビュー {run.name}']
    for phase in ('review', 'consolidate', 'improve', 'gaps'):
        for agent in AGENTS:
            folder = run / phase / agent
            if not folder.exists():
                continue
            done = read_json(folder / 'exit.json')
            if done:
                state = '成功' if done.get('ok') else f"停止（{done.get('detail') or done.get('code')}）"
            else:
                state = '実行中' if alive(session(run, phase, agent)) else '中断'
            result = read_json(folder / 'result.json') or {}
            count = len(result.get('findings') or result.get('tasks') or result.get('done') or result.get('missing') or [])
            lines.append(f'  {phase:<11} {LABELS[agent]:<11} {state}' + (f'（{count}件）' if count else ''))
    checks = read_json(run / 'verify' / 'checks.json')
    if checks:
        lines.append('  テスト: ' + ('合格' if checks['tests_ok'] else '不合格'))
        if checks.get('gaps'):
            lines.append(f"  抜け漏れ確認: {checks['gaps']['verdict']}（残り{len(checks['gaps']['missing'])}件）")
    return '\n'.join(lines)


def sync_db(root):
    sys.path.insert(0, str(root / 'tools/growth'))
    import monitoring_db
    return monitoring_db.ingest(root)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo-root', type=Path, required=True)
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('prepare', 'cycle'):
        sub.add_parser(name)
    for name in ('review', 'consolidate', 'improve', 'verify', 'gate', 'status'):
        item = sub.add_parser(name)
        item.add_argument('--run', type=Path)
        if name in ('review', 'improve'):
            item.add_argument('--wait', action='store_true')
    item = sub.add_parser('apply')
    item.add_argument('--run', type=Path)
    item.add_argument('--approve', action='store_true')
    item = sub.add_parser('agent-run', help=argparse.SUPPRESS)
    item.add_argument('--run', type=Path, required=True)
    item.add_argument('--phase', choices=sorted(LIMITS), required=True)
    item.add_argument('--agent', choices=AGENTS, required=True)
    args = parser.parse_args(argv)
    root = args.repo_root.resolve()
    if not (root / 'site/src/data/site.json').is_file():
        parser.error('senpai-labのリポジトリルートを指定してください')
    if args.command in ('prepare', 'cycle'):
        run = prepare(root)
        print('準備完了:', run)
        if args.command == 'prepare':
            return 0
        wait(run, 'review', review(root, run))
        consolidate(root, run)
        wait(run, 'improve', improve(root, run))
        verify(root, run)
        sync_db(root)
        print(status(run))
        return 0
    run = (args.run.resolve() if args.run else latest_run(root))
    if args.command == 'agent-run':
        return 0 if agent_run(root, run, args.phase, args.agent)['ok'] else 1
    if args.command in ('review', 'improve'):
        agents = (review if args.command == 'review' else improve)(root, run)
        if args.wait:
            pending = wait(run, args.command, agents)
            print('時間内に終わらなかった担当: ' + ', '.join(pending) if pending else '全担当が終了しました')
    elif args.command == 'consolidate':
        tasks = consolidate(root, run)
        sync_db(root)
        print((run / 'consolidated.md').read_text(encoding='utf-8'))
        print(f"採用 {sum(task['decision'] == 'accept' for task in tasks)}件 / 全{len(tasks)}件")
    elif args.command == 'verify':
        checks = verify(root, run)
        sync_db(root)
        print(json.dumps({'tests_ok': checks['tests_ok'], 'gaps': checks.get('gaps'), 'gate': gate(run)},
                         ensure_ascii=False, indent=1))
    elif args.command == 'gate':
        decision = gate(run)
        print(json.dumps(decision, ensure_ascii=False, indent=1))
        return 0 if decision['ok'] else 1
    elif args.command == 'apply':
        print('反映しました' if apply(root, run, args.approve) else '確認のみ（反映するには --approve）')
    print(status(run))
    return 0


if __name__ == '__main__':
    sys.exit(main())
