"""公開フィードとObsidianの原稿を照合し、公開内容の見直し候補を手元に記録する。"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
import unicodedata
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from refresh import FEED_ERRORS, collect_posts, publication_profiles, save_snapshot


JST = ZoneInfo("Asia/Tokyo")
PUBLIC_REPO = Path(__file__).resolve().parents[2]
NOTE_DIRS = {
    "youtube": "05_Project/YouTube",
    # noteと同じ題名の長文原稿も、このフォルダに保存されている。
    "note": "05_Project/X",
}
LABELS = {"youtube": "YouTube", "note": "note"}
NAME_PREFIX = re.compile(r"^(?:Y_|X長文投稿.*? - )\d{4}-\d{2}-\d{2}[_ -]+")
URL = re.compile(r"https://[^\s<>\]\[)\"']+")


def title_key(title: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFKC", title).casefold() if char.isalnum())


def post_key(url: str) -> str | None:
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.hostname == "youtu.be":
        video = parsed.path.lstrip("/")
    elif parsed.hostname in {"www.youtube.com", "youtube.com"} and parsed.path == "/watch":
        video = parse_qs(parsed.query).get("v", [""])[0]
    elif parsed.hostname == "note.com" and re.fullmatch(r"/[\w-]+/n/[\w-]+", parsed.path):
        return f"note:{parsed.path}"
    else:
        return None
    if re.fullmatch(r"[a-zA-Z0-9_-]{11}", video):
        return f"youtube:{video}"
    return None


def note_index(vault: Path, directories: list[Path]) -> tuple[dict[str, dict[str, set[str]]], dict[str, set[str]]]:
    vault = vault.resolve()
    by_title = defaultdict(dict)
    by_url = defaultdict(set)
    for directory in directories:
        resolved = (vault / directory).resolve()
        if not resolved.is_relative_to(vault) or not resolved.is_dir():
            raise ValueError(f"ノートのフォルダを確認してください（{directory}）")
        for path in sorted(resolved.glob("*.md")):
            if path.is_symlink() or path.stat().st_size > 2_000_000:
                continue
            content = path.read_text(encoding="utf-8-sig")
            keys = {
                title_key(NAME_PREFIX.sub("", path.stem)),
                *(title_key(heading) for heading in re.findall(r"^#\s+([^\n]+)", content, re.MULTILINE)),
            }
            urls = {key for match in URL.finditer(content) if (key := post_key(match.group()))}
            local_path = path.relative_to(vault).with_suffix("").as_posix()
            for key in keys - {""}:
                by_title[key][local_path] = urls
            for key in urls:
                by_url[key].add(local_path)
    return by_title, by_url


def render_report(vault: Path, published: dict[str, list[dict[str, str]]], extra_note_dirs: list[Path]) -> str:
    lines = [
        "# senpai-lab 発信の照合とサイト更新候補",
        "",
        f"確認日時 {datetime.now(JST):%Y年%m月%d日 %H:%M}（日本時間）",
        "",
        "公式フィード取得範囲の公開投稿を照合しています。投稿と原稿の組み合わせを確認し、"
        "支援方法・価値観・現在の活動としてサイトに残す内容を選んでください。このノートは日次で作り直します。",
    ]
    for key, posts in published.items():
        directories = [Path(NOTE_DIRS[key])]
        if key == "note":
            directories.extend(extra_note_dirs)
        by_title, by_url = note_index(vault, directories)
        lines.extend(["", f"## {LABELS[key]}", ""])
        for post in posts:
            matches = by_title.get(title_key(post["title"]), {})
            identifier = post_key(post["url"])
            exact = [path for path, urls in matches.items() if identifier and identifier in urls]
            relevant = exact or sorted(matches)
            if len(relevant) > 1:
                review = "複数候補・原稿を選択"
            elif exact:
                review = "題名と公開URLが一致・本文を確認"
            elif relevant:
                review = "題名が一致・投稿内容と照合"
            elif identifier and identifier in by_url:
                relevant = sorted(by_url[identifier])
                review = "公開URLの参照あり・投稿との関係を確認"
            else:
                review = "該当ノート未特定"
            date = datetime.fromisoformat(post["publishedAt"]).astimezone(JST).date()
            title = post["title"].replace("[", r"\[").replace("]", r"\]").replace("\n", " ")
            lines.append(f"- {date} [{title}]({post['url']})　{review}")
            lines.extend(f"  - [[{path}]]" for path in relevant)
    lines.extend(["", "## サイトへの反映", "", "- 新着一覧は公式フィードで更新します。",
                  "- 事業紹介・FAQ・読みもの・活動事例は、公開投稿の該当箇所と照合してから原稿を更新します。", ""])
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", required=True, type=Path, help="Obsidian Vaultのルート")
    parser.add_argument("--output", required=True, type=Path, help="Vault内の更新候補ファイル。日次で上書きします")
    parser.add_argument("--note-dir", action="append", type=Path, default=[], help="Vaultからの相対パスで追加するnote原稿フォルダ")
    parser.add_argument("--refresh-preview", action="store_true", help="同じ取得結果から確認用の発信欄も更新します")
    args = parser.parse_args()
    vault = args.vault.expanduser().resolve()
    output = args.output.expanduser().resolve()
    if not output.is_relative_to(vault) or not output.parent.is_dir():
        parser.error("出力先にはVault内の既存フォルダを指定してください。")
    if output.is_relative_to(PUBLIC_REPO):
        parser.error("照合結果の保存先には公開用ワークツリーの外を指定してください。")

    try:
        profiles = publication_profiles()
        published, failed = collect_posts(profiles)
        if failed:
            print("発信の照合に失敗しました。以前の確認結果と表示データを保持します。", file=sys.stderr)
            return 1
        report = render_report(vault, published, args.note_dir)
        with NamedTemporaryFile(dir=output.parent, mode="w", encoding="utf-8", delete=False) as file:
            temporary = Path(file.name)
            try:
                file.write(report)
                file.close()
                if args.refresh_preview:
                    save_snapshot(profiles, published)
                temporary.replace(output)
            finally:
                temporary.unlink(missing_ok=True)
    except (*FEED_ERRORS, OSError, KeyError, TypeError) as error:
        print(f"発信の照合または保存に失敗しました。{error}", file=sys.stderr)
        return 1
    print(f"公開投稿{sum(map(len, published.values()))}件を照合し、Vault内の更新候補を更新しました。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
