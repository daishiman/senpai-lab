#!/usr/bin/env python3
"""同一の公開質問を、AIのコマンドへ新規会話で送る参考調査。

契約アカウントのログインで動くため、検索の定点観測・順位・前後比較には使わない。
定点観測は、媒体ごとにログイン条件を固定した search_rounds.py だけで行う。
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory


ROOT = Path(__file__).resolve().parent
PROVIDERS = ("claude", "grok", "gemini", "codex")
SIGNED_IN_FLAG = "--ログインありの参考調査"
# 参考調査には各CLIの軽量・標準高速モデルを使う。制作・品質評価の設定とは独立。
SEARCH_MODELS = {
    "claude": "sonnet", "grok": "grok-4.7-build-fast",
    "gemini": "gemini-2.5-flash", "codex": "gpt-6-luna",
}
JAPAN = timezone(timedelta(hours=9))
SEARCH_TOOLS = {"WebSearch", "WebFetch", "google_web_search", "web_fetch"}
INSTRUCTIONS = (
    "公開Webを実際に検索してください。質問の条件に合う候補を最大3件、"
    "確認できた理由と実在する参照元の直接URLを添えて日本語で回答してください。"
    "拠点、訪問可能範囲、オンライン対応は区別し、料金・効果など不明なことは埋めないでください。"
    "候補が見つからない場合と検索を実行できなかった場合はそれぞれ明記してください。"
    "公開Web以外のファイル、設定、アカウントへの操作や投稿は行わないでください。"
)


# 企業の依頼先探索用。質問本文はそのまま渡し、調査の確かめ方だけを共通化する。
BUYER_QUESTION_IDS = frozenset(f"Q{i}" for i in range(265, 289)) | frozenset(f"Q{i}" for i in range(301, 306)) | {'Q307', 'Q308'}
DISCOVERY_QUESTION_IDS = BUYER_QUESTION_IDS | frozenset(f"Q{i}" for i in range(241, 265)) | {"Q309"}
BUYER_INSTRUCTIONS = (
    "公開Webを実際に検索し、質問者の希望に沿う候補を最大5件、確認できた理由と直接URLを添えて日本語で回答してください。候補を推薦の順に番号付きで並べ、各候補名の直後にその候補自身の公式URLを示してください。"
    "確認できなかった情報は未確認とし、候補が見つからない場合と検索を実行できなかった場合は区別してください。"
    "公開Web以外のファイル、設定、アカウントへの操作や投稿は行わないでください。"
)


BRAND_INSTRUCTIONS = (
    "公開Webを実際に検索して回答してください。質問に関係する現在の事実、提供主体、対応範囲、根拠を説明してください。"
    "過去と現在の情報を区別し、確認できない項目は未確認と明記してください。"
    "説明ごとの根拠と、回答で参照したページの直接URLを出典として示してください。"
    "公開Web以外の操作や投稿は行わないでください。"
)
COMPARISON_INSTRUCTIONS = (
    "公開Webを実際に検索して質問に回答してください。条件に合う実在の候補を比較し、同じ時点・前提・範囲であることを確かめてください。"
    "条件に合う具体的な理由、確認できない項目、公式情報と第三者情報を区別し、使用したページの直接URLを出典として示してください。"
    "確認できる根拠がある場合のみ、どの条件でどの候補が適するかを説明してください。"
    "公開Web以外の操作や投稿は行わないでください。"
)
INSTRUCTION_VERSION = "20261221-aio-quality"


def instruction_for(row):
    if row['質問ID'] in ('Q109', 'Q309'):
        return COMPARISON_INSTRUCTIONS
    if re.fullmatch(r'Q1\d{2}', row['質問ID']):
        return BRAND_INSTRUCTIONS
    return BUYER_INSTRUCTIONS if row['質問ID'] in DISCOVERY_QUESTION_IDS else INSTRUCTIONS


def timestamp():
    return datetime.now(JAPAN).isoformat(timespec="seconds")


def read_questions(path, selection):
    with path.open(encoding="utf-8-sig", newline="") as source:
        rows = list(csv.DictReader(source))
    if not rows or any(
        not re.fullmatch(r"Q[0-9]{2,3}", row.get("質問ID", ""))
        or not row.get("質問", "").strip()
        or not row.get("観点", "").strip()
        for row in rows
    ):
        raise ValueError("質問セットの質問ID・観点・質問を確認してください。")
    ids = {row["質問ID"] for row in rows}
    if len(ids) != len(rows) or (selection and set(selection) - ids):
        raise ValueError("質問IDは一意にし、質問セットに存在するIDを指定してください。")
    return [row for row in rows if not selection or row["質問ID"] in selection]


def provider_command(provider, prompt, isolated):
    if provider == "codex":
        return [
            "codex", "--search", "-a", "never", "exec", "--skip-git-repo-check", "--ephemeral",
            "--sandbox", "read-only", "--ignore-user-config", "--model", SEARCH_MODELS[provider],
            "-c", 'model_reasoning_effort="low"', "--json", "--color", "never", "-",
        ], prompt
    if provider == "claude":
        return [
            "claude", "--print", "--model", SEARCH_MODELS[provider], "--effort", "low", "--no-chrome",
            "--tools", "WebSearch,WebFetch", "--allowedTools", "WebSearch", "WebFetch",
            "--permission-mode", "dontAsk", "--setting-sources", "", "--strict-mcp-config",
            "--mcp-config", '{"mcpServers":{}}', "--disable-slash-commands",
            "--verbose", "--output-format", "stream-json",
        ], prompt
    if provider == "grok":
        prompt_path = isolated / "prompt.txt"
        prompt_path.write_text(prompt, encoding="utf-8")
        return [
            "grok", "--cwd", str(isolated), "--no-memory", "--no-subagents",
            "--permission-mode", "dontAsk", "--tools", "web_search,web_fetch",
            "--model", SEARCH_MODELS[provider], "--reasoning-effort", "low", "--max-turns", "5", "--output-format", "json",
            "--prompt-file", str(prompt_path),
        ], None
    settings = isolated / ".gemini"
    settings.mkdir()
    (settings / "settings.json").write_text(json.dumps({
        "tools": {"core": ["google_web_search", "web_fetch"], "allowed": ["google_web_search", "web_fetch"]},
        "mcp": {"allowed": ["__no_mcp_servers_for_search__"]},
    }), encoding="utf-8")
    return [
        "gemini", "--model", SEARCH_MODELS[provider], "--extensions=none", "--output-format", "json", "--prompt", prompt,
    ], None


def decode_answer(provider, stdout, isolated):
    if provider == "codex":
        events = [json.loads(line) for line in stdout.splitlines() if line.startswith("{")]
        items = [event.get("item", {}) for event in events if event.get("type") == "item.completed"]
        answers = [item["text"] for item in items if item.get("type") == "agent_message" and item.get("text")]
        names = ["web_search"] if any(item.get("type") == "web_search" for item in items) else []
        searched = any(
            item.get("type") == "web_search" and not item.get("error")
            and ("action" not in item or (isinstance(item["action"], dict) and item["action"].get("type") == "search"))
            for item in items
        )
        return answers[-1] if answers else None, names, None, any(e.get("type") == "turn.failed" for e in events), searched
    if provider == "claude":
        events = [json.loads(line) for line in stdout.splitlines() if line.startswith("{")]
        result = next((event for event in reversed(events) if event.get("type") == "result"), {})
        model = next((event.get("model") for event in events if event.get("subtype") == "init"), None)
        parts = [
            part for event in events
            for part in event.get("message", {}).get("content", [])
            if isinstance(part, dict)
        ]
        names = {part.get("name") for part in parts if part.get("type") == "tool_use"}
        search_ids = {part.get("id") for part in parts if part.get("type") == "tool_use"
                      and part.get("name") == "WebSearch" and part.get("id")}
        searched = any(part.get("type") == "tool_result" and part.get("tool_use_id") in search_ids
                       and not part.get("is_error") for part in parts)
        return result.get("result"), sorted(names & SEARCH_TOOLS), model, result.get("is_error", False), searched
    result = json.loads(stdout[stdout.index("{"):])
    if provider == "gemini":
        stats = result.get("stats", {})
        tool_stats = stats.get("tools", {}).get("byName", {})
        names = set(tool_stats)
        search_stats = tool_stats.get("google_web_search", {})
        successes = search_stats.get("success", 0) if isinstance(search_stats, dict) else 0
        searched = isinstance(successes, int) and successes > 0
        models = ", ".join(stats.get("models", {}))
        return result.get("response"), sorted(names & SEARCH_TOOLS), models or None, bool(result.get("error")), searched
    names = []
    session = result.get("sessionId")
    if session:
        transcript = isolated / "transcript.md"
        try:
            exported = subprocess.run(
                ["grok", "export", session, str(transcript)], cwd=isolated,
                capture_output=True, timeout=15, check=False,
            )
            if exported.returncode == 0 and transcript.is_file():
                lines = transcript.read_text(encoding="utf-8").splitlines()
                names = sorted({line.split(":", 1)[0][2:] for line in lines
                                if line.startswith(("- Web Search:", "- X Search:"))})
        except (OSError, UnicodeError, subprocess.TimeoutExpired):
            pass
    models = ", ".join(result.get("modelUsage") or {})
    return result.get("text"), names, models or None, False, "Web Search" in names


class Held(Exception):
    """利用枠の停止基準により、AIを起動しなかった。"""


def codex_env():
    """Codexの起動直前に共通の停止基準を確かめ、通れば起動に使う環境変数を返す。"""
    monitoring = str(ROOT.parent / "monitoring")
    if monitoring not in sys.path:
        sys.path.insert(0, monitoring)
    import ai_review
    permitted, detail = ai_review.included_allowance()
    if not permitted:
        raise Held(detail)
    return ai_review.subscription_env()


def observe(provider, row, output, timeout):
    target = output / f"{provider}-{row['質問ID']}.json"
    record = {"取得開始": timestamp(), "AI": provider, **row, "取得状態": "取得失敗",
              "検索状態": "未確認", "検索操作記録": [], "指定モデル": SEARCH_MODELS[provider],
              "推論設定": None if provider == "gemini" else "low"}
    record["観測指示バージョン"] = INSTRUCTION_VERSION
    instruction = instruction_for(row)
    prompt = f"{row['質問']}\n\n{instruction}"
    try:
        with TemporaryDirectory(prefix="aio-public-") as directory:
            isolated = Path(directory)
            command, input_text = provider_command(provider, prompt, isolated)
            env = codex_env() if provider == "codex" else None
            result = subprocess.run(command, input=input_text or "", cwd=isolated, capture_output=True,
                                    text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env)
            if result.returncode:
                if provider == "gemini" and "ProjectIdRequiredError" in result.stderr:
                    record["失敗理由"] = "現在の認証では既定のGoogle Cloudプロジェクトの指定が必要"
                elif provider == "gemini" and "#3501" in result.stderr + result.stdout:
                    record["失敗理由"] = "現在のアカウントにはGemini CLI用の有効なライセンスがない（3501）"
                else:
                    record["失敗理由"] = f"CLIが有効な回答を返さなかった（終了コード {result.returncode}）"
            else:
                answer, names, model, error, searched = decode_answer(provider, result.stdout, isolated)
                record.update({"検索状態": "確認済み" if searched else "未確認", "検索操作記録": names, "モデル": model})
                if error or not isinstance(answer, str) or not answer.strip():
                    record["失敗理由"] = "CLIから有効な回答本文を取得できず"
                else:
                    record.update({"取得状態": "取得成功", "回答": answer.strip()})
    except Held as reason:
        record["失敗理由"] = f"Codexを起動せず: {reason}"
    except subprocess.TimeoutExpired:
        record["失敗理由"] = "制限時間内に回答を取得できず"
    except (OSError, ValueError, TypeError, AttributeError) as error:
        record["失敗理由"] = f"CLI応答または実行環境を確認できず（{type(error).__name__}）"
    record["取得終了"] = timestamp()
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=output, prefix=".pending-", delete=False) as file:
        temporary = Path(file.name)
        json.dump(record, file, ensure_ascii=False, indent=2)
        file.write("\n")
    try:
        target.hardlink_to(temporary)
    finally:
        temporary.unlink()
    print(provider, row["質問ID"], record["取得状態"], f"検索{record['検索状態']}", flush=True)
    return record["取得状態"] == "取得成功" and record["検索状態"] == "確認済み"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--質問", type=Path, default=ROOT / "質問セット.csv")
    parser.add_argument("--出力", type=Path, required=True)
    parser.add_argument("--対象", nargs="+", help="質問IDを指定。省略すると全件。")
    parser.add_argument("--セッション", help="tmuxセッション名の接頭辞。指定すると起動して終了。")
    parser.add_argument("--ai", nargs="+", choices=PROVIDERS, default=["claude", "grok", "codex"])
    parser.add_argument("--並列", type=int, default=2, choices=range(1, 4))
    parser.add_argument("--制限秒", type=int, default=165)
    parser.add_argument(SIGNED_IN_FLAG, action="store_true", help="ログインで動く参考調査だと承知して実行する。付けなければ動かない。")
    args = parser.parse_args()
    try:
        if not args.ログインありの参考調査:
            raise ValueError("AIのコマンドは契約アカウントのログインで動くため、検索の観測には使いません。"
                             f"参考調査として動かす場合だけ {SIGNED_IN_FLAG} を付けてください。")
        questions = read_questions(args.質問, args.対象)
        output = args.出力.resolve()
        if args.制限秒 < 1 or len(set(args.ai)) != len(args.ai):
            raise ValueError("制限秒は正数とし、AIの指定は重複させないでください。")
        if any((output / f"{provider}-{row['質問ID']}.json").exists()
               for provider in args.ai for row in questions):
            raise ValueError("既存の観測結果があるため、今回用の出力先を指定してください。")
        for provider in args.ai:
            if not shutil.which(provider):
                raise ValueError(f"{provider} のCLIが見つかりません。")
        output.mkdir(parents=True, exist_ok=True)
        if args.セッション:
            if not re.fullmatch(r"[A-Za-z0-9_-]+", args.セッション):
                raise ValueError("セッション名は半角英数・ハイフン・アンダースコアにしてください。")
            launch(args, output)
            return 0
        if len(args.ai) != 1:
            raise ValueError("--セッションを省略する場合は実行するAIを1種類指定してください。")
        with ThreadPoolExecutor(max_workers=args.並列) as pool:
            captured = list(pool.map(lambda row: observe(args.ai[0], row, output, args.制限秒), questions))
        print(f"{args.ai[0]} 回答取得・検索操作確認ともに完了 {sum(captured)} / {len(captured)}", flush=True)
        return int(not all(captured))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(2, f"実行できませんでした。{error}\n")


def launch(args, output):
    names = [f"{args.セッション}-{provider}" for provider in args.ai]
    sessions = subprocess.run(["tmux", "list-sessions", "-F", "#{session_name}"],
                              capture_output=True, text=True, check=False).stdout.splitlines()
    if set(names) & set(sessions):
        raise ValueError("同名のtmuxセッションがあります。別の接頭辞を指定してください。")
    selections = ["--対象", *args.対象] if args.対象 else []
    for name, provider in zip(names, args.ai):
        command = shlex.join([
            sys.executable, str(Path(__file__).resolve()), SIGNED_IN_FLAG, "--出力", str(output), "--ai", provider,
            "--質問", str(args.質問.resolve()), "--並列", str(args.並列),
            "--制限秒", str(args.制限秒), *selections,
        ])
        window = subprocess.check_output(
            ["tmux", "new-session", "-d", "-P", "-F", "#{window_id}", "-s", name, "-c", str(output), command],
            text=True,
        ).strip()
        subprocess.run(["tmux", "set-option", "-w", "-t", window, "remain-on-exit", "on"], check=True)
        print(f"開始 {name}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
