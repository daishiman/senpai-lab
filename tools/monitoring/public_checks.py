"""公開HTTPとGitHub Actionsの状態を検査する。"""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit

from monitor_common import Check, ROOT

sys.path.insert(0, str(ROOT / "tools/aio"))
sys.path.insert(0, str(ROOT / "tools/publishing"))
from 公開前チェック import (INTEREST_CATALOG, Page, link_issues, page_issues,
                    public_sitemap_routes, required_routes, robots_issues, same_origin_reference, service_content_issues, sitemap_urls, yen_amounts)
from verify_deployed import BLOCKED_ROBOTS, asset_content_types, read_response


MAX_RESPONSE = 4_000_000
MAX_ROUTES = 200
MAX_ASSETS = 500


def fetch(url):
    body, content_type, headers = read_response(url, MAX_RESPONSE)
    if not body:
        raise ValueError(f"{urlsplit(url).path} 応答が空です。")
    return body, content_type, headers


def published_paths(origin, reader):
    body, mime, _ = reader(origin + "/sitemap.xml")
    if mime not in {"application/xml", "text/xml"}:
        raise ValueError("サイトマップの形式")
    paths = public_sitemap_routes(sitemap_urls(body), origin)
    if "/" not in paths or len(paths) > MAX_ROUTES:
        raise ValueError("公開サイトマップを確認できません")
    return paths


def public_page(origin, route, catalog=None):
    body, mime, headers = fetch(origin + route)
    if mime != "text/html" or any(BLOCKED_ROBOTS.search(header) for header in headers):
        raise ValueError(f"{route} HTMLまたは検索掲載・スニペットの応答ヘッダーを確認")
    page = Page(body.decode("utf-8"))
    catalog = catalog if catalog is not None else json.loads(INTEREST_CATALOG.read_text(encoding="utf-8"))
    issues = page_issues(page, route, origin, catalog)
    if issues:
        raise ValueError(issues[0])
    return page


def asset_dependencies(url, body, mime):
    """ビルドしたCSS・JavaScriptの静的参照と遅延importをたどる。"""
    if mime == "text/css":
        refs = re.findall(r"url\(\s*['\"]?([^\s'\")]+)", body.decode("utf-8"))
    elif mime in {"text/javascript", "application/javascript"}:
        refs = re.findall(r"(?:\bimport\s*\(\s*|\bimport\s*|\bfrom\s*)[\"'`]((?:\./|\.\./|/)[^\"'`]+)[\"'`]", body.decode("utf-8"))
    else:
        refs = []
    base = urlsplit(url)
    origin = f"{base.scheme}://{base.netloc}"
    dependencies = set()
    for reference in refs:
        target = same_origin_reference(origin, base.path, reference)
        if target is not None:
            dependencies.add(target._replace(fragment="").geturl())
    return dependencies


def verify_assets(assets, pool):
    inspected = set()

    def verify_asset(url):
        path = urlsplit(url).path
        body, actual, _ = fetch(url)
        if actual not in asset_content_types(path):
            raise ValueError(f"{path} 配信資産の形式が一致しません。")
        return asset_dependencies(url, body, actual)

    while assets:
        if len(inspected) + len(assets) > MAX_ASSETS:
            raise ValueError("同一オリジンの確認対象資産が上限を超えています。")
        inspected.update(assets)
        dependencies = list(pool.map(verify_asset, sorted(assets)))
        assets = set().union(*dependencies) - inspected
    return len(inspected)


def released_config(repo, root=ROOT):
    """本番へ配信済みの版の公開設定を返す。確かめられなければ None。作業ツリーとブランチは変えない。"""
    if not repo:
        return None

    def run(*command):
        return subprocess.run(command, cwd=root, text=True, capture_output=True, timeout=30)

    try:
        response = run("gh", "api", f"repos/{repo}/actions/workflows/publishing-refresh.yml/runs?branch=main&status=success&per_page=1")
        if response.returncode:
            return None
        revision = json.loads(response.stdout)["workflow_runs"][0]["head_sha"]
        if not re.fullmatch(r"[0-9a-f]{40}", revision):
            return None
        show = ("git", "show", f"{revision}:site/src/data/site.json")
        shown = run(*show)
        if shown.returncode:
            # 手元にない版だけを取得する。ほかの作業が使うブランチの位置は動かさない。
            if run("git", "fetch", "--quiet", "--no-tags", "origin", revision).returncode:
                return None
            shown = run(*show)
        config = json.loads(shown.stdout) if not shown.returncode else None
        return config if isinstance(config, dict) else None
    except (OSError, ValueError, KeyError, IndexError, TypeError, subprocess.SubprocessError):
        return None


def public_check(origin, previously_live, config):
    label = "独自ドメイン"
    initial_status = "fail" if previously_live else "pending"
    try:
        catalog = json.loads(INTEREST_CATALOG.read_text(encoding="utf-8"))
        brand = config.get("brand", "senpai-lab").casefold()
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return Check("public", label, "fail", "公開検査のサイト設定を確認できません"), previously_live
    try:
        home = public_page(origin, "/", catalog)
    except (OSError, ValueError, TypeError, KeyError, TimeoutError) as error:
        return Check("public", label, initial_status, f"公開未確認。本番接続・検索設定を確認（{str(error)[:180]}）"), previously_live
    if not brand or brand not in home.titles[0].casefold():
        return Check("public", label, initial_status, "公開先のサイト名が設定と一致しません"), previously_live
    try:
        robots, mime, _ = fetch(origin + "/robots.txt")
        issues = robots_issues(robots.decode("utf-8"), origin)
        if mime != "text/plain" or issues:
            raise ValueError(issues[0] if issues else "robots.txtの形式")
        routes = published_paths(origin, fetch)
        if not required_routes() <= routes:
            raise ValueError("サイトマップのURLまたは必須ページ（記事を含む）")
        remaining = sorted(routes - {"/"})
        with ThreadPoolExecutor(max_workers=5) as pool:
            pages = dict(zip(remaining, pool.map(lambda route: public_page(origin, route, catalog), remaining)))
            pages["/"] = home
            expected = home.measurement_ids
            if len(expected) != 1 or not re.fullmatch(r'G-[A-Z0-9]+', expected[0]) or expected[0] == 'G-LOCALTEST':
                raise ValueError('トップのGA4測定IDを確認してください。')
            for path, page in pages.items():
                if page.measurement_ids != expected:
                    raise ValueError(f"{path} GA4測定IDの欠落・重複・トップとの差異を確認してください。")
            titles = Counter(title for page in pages.values() for title in page.titles)
            if any(count > 1 for count in titles.values()):
                raise ValueError("ページのタイトルが重複しています。")
            contact = config["contact"]
            if config.get("services"):
                service_issues = service_content_issues(pages, config["services"], config.get("toolPolicy", {}).get("usageFeeNote"),
                                                        contact.get("initialConsultation"),
                                                        operation_support=config.get("operationSupport"))
                if service_issues:
                    raise ValueError(service_issues[0])
            if not all(url in pages["/contact/"].links for url in (contact.get("lineUrl"), contact.get("formUrl")) if url):
                raise ValueError("相談窓口のリンク")
            assets = set()
            for route, page in pages.items():
                for reference in page.assets:
                    target = same_origin_reference(origin, route, reference)
                    if target is not None and target.path not in pages:
                        assets.add(target._replace(fragment="").geturl())

            def linked_file(target):
                if not asset_content_types(target.path):
                    return False
                assets.add(target._replace(fragment="").geturl())
                return True

            issues = link_issues(pages, origin, linked_file)
            if issues:
                raise ValueError(issues[0])
            count = verify_assets(assets, pool)
        return Check("public", label, "ok", f"{len(pages)}ページ・robots.txt・サイトマップ・資産{count}件・相談リンク正常"), True
    except (OSError, ValueError, TimeoutError, TypeError, KeyError, AttributeError) as error:
        return Check("public", label, "fail", f"公開応答の検査失敗（{str(error)[:180]}）"), previously_live


def github_check(repo, previously_active=False):
    label = "GitHub Actions"
    waiting = "fail" if previously_active else "pending"
    if not repo:
        return Check("ci", label, "pending", "配信リポジトリが未設定")
    try:
        def gh(*args):
            return subprocess.run(["gh", *args], text=True, capture_output=True, timeout=20)

        response = gh("api", f"repos/{repo}/actions/workflows?per_page=100")
        if response.returncode:
            return Check("ci", label, waiting, "リモートのワークフローを読み取れません")
        workflows = {Path(row["path"]).name: row["state"] for row in json.loads(response.stdout)["workflows"]}
        name = "publishing-refresh.yml"
        if name not in workflows:
            return Check("ci", label, waiting, "配信ワークフローが未登録")
        response = gh("api", f"repos/{repo}/actions/variables/SENPAI_DEPLOY_ENABLED")
        if response.returncode:
            return Check("ci", label, waiting, "配信有効化の設定を確認できません")
        deploy_enabled = json.loads(response.stdout).get("value") == "true"
        if workflows[name] != "active":
            return Check("ci", label, "fail", "配信ワークフローが無効です")
        now = datetime.now(timezone.utc)
        details = []
        statuses = []
        latest_runs = []
        scheduled = None
        if not deploy_enabled:
            statuses.append("pending")
            details.append("本番配信の有効化待ち")
        # PRの検査と区別し、mainのマージ・手動実行・日次配信のいずれも確認する。
        events = ("schedule", "push", "workflow_dispatch") if deploy_enabled else ("push", "workflow_dispatch")
        for event in events:
            # gh 2.20などの旧版でもイベント指定が可能なGitHub Actions REST APIを使う。
            response = gh("api", f"repos/{repo}/actions/workflows/{name}/runs?branch=main&event={event}&per_page=1")
            if response.returncode:
                statuses.append("fail")
                details.append(f"配信（{event}）の実行履歴を取得できません")
                continue
            runs = json.loads(response.stdout)["workflow_runs"]

            if runs:
                run = runs[0]
                created = datetime.fromisoformat(run["created_at"].replace("Z", "+00:00"))
                latest_runs.append((created, event, run))
                if event == "schedule":
                    scheduled = (created, event, run)

        def assess(entry, description, freshness=None):
            if entry is None:
                statuses.append(waiting)
                details.append(f"{description}の初回実行待ち")
                return
            created, _, run = entry
            age = now - created
            if run["status"] != "completed":
                status = "fail" if age > timedelta(minutes=45) else "pending"
                detail = "実行の時間超過" if status == "fail" else "実行中"
            elif run["conclusion"] != "success":
                status, detail = "fail", f"終了結果 {run['conclusion']}"
            elif freshness is not None and age > freshness:
                status, detail = "fail", "定期成功記録が古い"
            else:
                status, detail = "ok", "成功確認"
            statuses.append(status)
            details.append(f"{description} {detail}（{run['created_at']}）")

        if deploy_enabled:
            assess(scheduled, "日次配信", timedelta(hours=36))
        latest = max(latest_runs, key=lambda entry: entry[0], default=None)
        description = f"最新main（{latest[1]}）" if latest else "最新main"
        assess(latest, description)
        status = "fail" if "fail" in statuses else "pending" if "pending" in statuses else "ok"
        return Check("ci", label, status, "、".join(details))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return Check("ci", label, waiting, "ワークフローの状態を確認できません")
