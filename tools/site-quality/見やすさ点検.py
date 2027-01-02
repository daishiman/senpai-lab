#!/usr/bin/env python3
"""全公開ページの見やすさを幅別に測り、目視用の確認表を作る。"""

import argparse
import asyncio
import json
from pathlib import Path
from urllib.parse import quote, urlsplit

from 寸法判定 import DIMENSIONS


RULES = Path(__file__).with_name("ページ別の確認項目.json")
SIZES = [(280, 653), (320, 568), (390, 844), (768, 1024), (1280, 800)]
TABLE = "ページ別の確認表.md"
# 低い画面ほど固定欄の割合が上がるため、携帯では本文に残る高さでも判定する（320×568の実測は364px）。
MIN_READING = 360


def validate_rules(rules):
    for path, rule in rules.items():
        if not path.startswith("/") or not path.removesuffix("*").endswith("/") or "*" in path[:-1]:
            raise ValueError(f"経路の形式が不正です。{path}")
        for key in ("目的", "最初の画面", "次に押す所"):
            if not isinstance(rule.get(key), str) or not rule[key].strip():
                raise ValueError(f"{path} の「{key}」を記入してください。")
        checks = rule.get("人が見る点")
        if (not isinstance(checks, list) or not 2 <= len(checks) <= 4
                or not all(isinstance(item, str) and item.strip() for item in checks)):
            raise ValueError(f"{path} の「人が見る点」は2〜4件にしてください。")
        if "許容数" in rule:
            raise ValueError(f"{path} の許容数は廃止しました。長い文・段落は全ページで0件にしてください。")


def match_routes(routes, rules):
    patterns = sorted((key for key in rules if key.endswith("/*")), key=len, reverse=True)
    matched = {}
    errors = []
    for route in routes:
        if route in rules:
            matched[route] = route
            continue
        for pattern in patterns:
            prefix = pattern[:-1]
            if route != prefix and route.startswith(prefix):
                matched[route] = pattern
                break
        else:
            errors.append(f"確認項目なし {route}")
    for key in sorted(set(rules) - set(matched.values())):
        errors.append(f"対応ページなし {key}")
    return matched, errors


def judge(row):
    issues = []
    if row["overflow"]:
        issues.append(f'横にはみ出し {row["overflow"]}px')
    for key, label in (("over", "画面外"), ("small", "44px未満"), ("tiny", "13px未満"),
                       ("groups", "まとまり")):
        if row.get(key):
            issues.append(f"{label} {len(row[key])}件（{row[key][0]}）")
    if row["long"]:
        first = row["long"][0]
        issues.append(f'長い文・段落 {len(row["long"])}件（{first["kind"]}{first["chars"]}字「{first["text"]}」）')
    if row["width"] == 390 and row["fixedRatio"] > 0.30:
        issues.append(f'固定欄 {row["fixedRatio"]:.2%}')
    for item in row.get("unfolded", []):
        issues.append(f"欄を開いた状態 {item}")
    if row["width"] < 600:
        reading = row["viewportHeight"] * (1 - row["fixedRatio"])
        if reading < MIN_READING:
            issues.append(f"固定欄を除いた本文の高さ {reading:.0f}px（{MIN_READING}px以上）")
        for item in row.get("zoomed", []):
            issues.append(f"文字2倍で{item}")
        opened = row.get("opened", {})
        expected = opened.get("footer", 0)
        if not expected or opened.get("total") != expected or opened.get("inside") != expected:
            issues.append(f'SNS 画面内{opened.get("inside", 0)}件、全{opened.get("total", 0)}件（フッターは{expected}件）')
        if row.get("closed", {}).get("visible") != 0:
            issues.append("SNSを閉じた後に全件非表示を確認できません")
    return issues


MEASURE = r"""async (panelOnly) => {
  await document.fonts.ready;
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  """ + DIMENSIONS + r"""
  const root = document.documentElement;
  const scope = panelOnly ? document.querySelector('.social-dock .dock-links') : document.body;
  const rect = e => e.getBoundingClientRect();
  const style = e => getComputedStyle(e);
  const visible = e => e.checkVisibility({visibilityProperty: true, opacityProperty: true})
    && !e.closest('.visually-hidden,.skip') && style(e).clipPath !== 'inset(50%)'
    && rect(e).width > 0 && rect(e).height > 0;
  const name = e => (e.id ? '#' + e.id : e.localName + (e.classList.length ? '.' + e.classList[0] : ''))
    + ' ' + (e.getAttribute('aria-label') || e.innerText || '').trim().replace(/\s+/g,' ').slice(0,24);
  const result = {over: [], small: [], tiny: []};
  for (const e of scope.querySelectorAll('*')) {
    if (!visible(e)) continue;
    const box = rect(e);
    if (box.right > innerWidth + 1 || box.left < -1) {
      result.over.push(name(e) + ' 左' + box.left.toFixed(1) + ' 右' + box.right.toFixed(1));
    }
    if (!e.closest('rt') && parseFloat(style(e).fontSize) < 13
        && [...e.childNodes].some(n => n.nodeType === Node.TEXT_NODE && n.textContent.trim())) {
      result.tiny.push(name(e) + ' ' + style(e).fontSize);
    }
    if (!e.matches('a[href],button,summary,input,select')) continue;
    const prose = e.matches('a') && e.closest('p,dd,td,li,blockquote,figcaption');
    if (prose && style(e).display === 'inline') {
      const copy = prose.cloneNode(true);
      copy.querySelectorAll('a,button,summary,select,script,style').forEach(n => n.remove());
      if (/[\p{L}\p{N}]/u.test(copy.textContent)) continue;
    }
    const label = e.matches('input[type=radio],input[type=checkbox]')
      && [...e.labels].find(visible);
    const target = label ? rect(label) : box;
    if (tooSmall(target, label)) {
      result.small.push(name(e) + ' ' + target.width.toFixed(1) + '×' + target.height.toFixed(1));
    }
  }
  if (panelOnly) return result;

  result.overflow = overflow;
  result.height = root.scrollHeight;
  result.screens = +(root.scrollHeight / innerHeight).toFixed(1);
  // 本文は1文ごとに改行して表示するため、読む人に見える切れ目ごとに数える。出典の題名は縮められないので除く。
  result.long = [...document.querySelectorAll('main p,main li,main dd')]
    .filter(e => visible(e) && !e.querySelector('p,li,ul,ol'))
    .flatMap(e => {
      let text = e.innerText;
      for (const link of e.querySelectorAll('.inline-source')) text = text.replace(link.innerText.trim(), '');
      const size = part => [...part].length;
      const parts = text.split(/[\r\n]+/).map(part => part.trim()).filter(Boolean);
      const items = parts.filter(part => size(part) > 90).map(part => ({kind: '文', chars: size(part), text: part}));
      const total = size(parts.join(''));
      if (total > 200) items.push({kind: '段落', chars: total, text: parts[0]});
      return items;
    })
    .map(item => ({...item, text: [...item.text].slice(0,40).join('')}));

  // トップは色の帯、ほかは章や白い面が一番外側のまとまりになる。
  const selector = 'section,.group-card,.section-band';
  const all = [...document.querySelectorAll('main section,main .group-card,main .section-band')].filter(visible);
  const groups = all.filter(e => !e.parentElement.closest(selector));
  const ownHeading = e => [...e.querySelectorAll('h1,h2,h3,h4,h5,h6,[role=heading]')]
    .some(h => h.closest(selector) === e && visible(h) && h.innerText.trim());
  // 規約や記事のように1枚の面へ章を並べる型は、すべての章に見出しがあればよい。
  const headed = e => {
    const chapters = all.filter(child => child.parentElement.closest(selector) === e);
    return ownHeading(e) || (chapters.length > 0 && chapters.every(ownHeading));
  };
  result.groups = [];
  const clear = color => color === 'transparent' || color.endsWith(', 0)');
  const background = e => {
    while (e && clear(style(e).backgroundColor)) e = e.parentElement;
    return e ? style(e).backgroundColor : 'rgb(255, 255, 255)';
  };
  for (const [i, e] of groups.entries()) {
    const css = style(e);
    if (!headed(e)) result.groups.push(name(e) + ' 見出しなし');
    const border = ['Top','Right','Bottom','Left'].some(side => {
      const color = css['border' + side + 'Color'];
      return parseFloat(css['border' + side + 'Width']) > 0 && !clear(color)
        && color !== background(e.parentElement);
    });
    if (!border && background(e) === background(e.parentElement)) {
      result.groups.push(name(e) + ' 背景・枠線の区別なし');
    }
    const a = rect(e);
    // 目次が横に並ばない幅では、面の左右の余白をそろえる。スクロールバー用の余白はbodyの外側にある。
    const page = rect(document.body);
    const [left, right] = [a.left - page.left, page.right - a.right];
    if (innerWidth < 1024 && Math.abs(left - right) > 2) {
      result.groups.push(name(e) + ' 左右の余白 ' + left.toFixed(0) + 'pxと' + right.toFixed(0) + 'px');
    }
    for (const other of groups.slice(0, i)) {
      const b = rect(other);
      const gap = Math.max(a.top-b.bottom, b.top-a.bottom, a.left-b.right, b.left-a.right);
      if (gap < 8) result.groups.push(name(other) + ' と ' + name(e) + ' の間隔 ' + gap.toFixed(1) + 'px');
    }
  }
  const bars = [...document.querySelectorAll('.site-header,[data-page-outline],.social-dock')]
    .filter(e => visible(e) && ['fixed','sticky'].includes(style(e).position));
  result.fixed = bars.map(e => ({name: e.classList[0], height: rect(e).height}));
  result.fixedRatio = result.fixed.reduce((total, bar) => total + bar.height, 0) / innerHeight;
  return result;
}"""


DOCK = """() => {
  const links = [...document.querySelectorAll('.social-dock .dock-links a[href]')];
  const visible = links.filter(a => a.checkVisibility({visibilityProperty: true, opacityProperty: true})
    && a.getBoundingClientRect().width && a.getBoundingClientRect().height);
  const inside = visible.filter(a => {
    const r = a.getBoundingClientRect();
    if (r.top < 0 || r.bottom > innerHeight || r.left < 0 || r.right > innerWidth) return false;
    // 中心だけではスクロール枠で一部が隠れたリンクを見逃す。
    return [r.left + r.width / 2, r.left + 1, r.right - 1].every(x =>
      a.contains(document.elementFromPoint(x, r.top + r.height / 2)))
      && [r.top + 1, r.bottom - 1].every(y =>
        a.contains(document.elementFromPoint(r.left + r.width / 2, y)));
  });
  const footer = document.querySelectorAll('.footer-brand > .social-links a[href]').length;
  return {total: links.length, visible: visible.length, inside: inside.length, footer};
}"""


# 文字を2倍にしても、下の帯のボタンと本文が画面の幅に収まるかを見る。
# 携帯の再現でははみ出すと innerWidth も広がるため、幅は呼び出し側から受け取る。
ZOOM = """async width => {
  const root = document.documentElement;
  root.style.fontSize = '200%';
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  const problems = [...document.querySelectorAll('.social-dock .dock-toggle, .social-dock .dock-contact')]
    .map(e => [e, e.getBoundingClientRect()])
    .filter(([, r]) => !r.width || r.left < 0 || r.right > width + 1 || r.bottom > innerHeight)
    .map(([e, r]) => '下の帯が画面外 ' + e.innerText.trim() + ' 左' + r.left.toFixed(0) + ' 右' + r.right.toFixed(0));
  if (root.scrollWidth > width + 1) {
    const right = e => e.getBoundingClientRect().right + parseFloat(getComputedStyle(e).marginRight);
    const over = e => e.checkVisibility() && right(e) > width + 1;
    // 省略記号などで切り取られた部分は、ページの幅を広げない。
    const clipped = e => {
      for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) {
        if (getComputedStyle(p).overflowX !== 'visible') return true;
      }
      return false;
    };
    const cause = [...document.querySelectorAll('main *, header *, footer *')]
      .find(e => over(e) && !clipped(e) && ![...e.children].some(over));
    problems.push('横にはみ出し ' + (root.scrollWidth - width) + 'px'
      + (cause ? '（' + cause.localName + '「' + cause.textContent.trim().slice(0, 18) + '」）' : ''));
  }
  root.style.fontSize = '';
  return problems;
}"""


UNFOLD = """() => {
  for (const item of document.querySelectorAll('main details')) {
    item.removeAttribute('name');
    item.open = true;
  }
}"""


async def check_dock(page, row):
    toggle = page.locator(".social-dock button.dock-toggle")
    await toggle.tap()
    opened = await page.evaluate(DOCK)
    row["opened"] = opened
    if opened["visible"]:
        panel = await page.evaluate(MEASURE, True)
        for key, items in panel.items():
            row[key].extend(items)
    await toggle.tap()
    row["closed"] = await page.evaluate(DOCK)


async def check_unfolded(page, row):
    """閉じた欄へ移しただけで合格しないよう、全部開いて測り直す。"""
    await page.evaluate(UNFOLD)
    opened = await page.evaluate(MEASURE, False)
    row["unfolded"] = [f'横にはみ出し {opened["overflow"]}px'] if opened["overflow"] else []
    for key, label in (("over", "画面外"), ("small", "44px未満"), ("tiny", "13px未満")):
        row["unfolded"].extend(f"{label} {item}" for item in opened[key] if item not in row[key])
    # 質問の回答などは段落が長くなるため、件数の記録だけを残して人が読む。
    row["unfoldedLong"] = opened["long"]


async def measure(page, options, route, width, height):
    from playwright.async_api import Error

    row = {"page": route, "width": width, "viewportHeight": height}
    problems = []
    try:
        response = await page.goto(options.url + quote(route), wait_until="load", timeout=15000)
        if not response or not response.ok:
            raise ValueError(f"読込失敗 HTTP {response.status if response else '応答なし'}")
        row.update(await page.evaluate(MEASURE, False))
        if options.images:
            name = f"readability-{width}-{route.replace('/', '_')}.png"
            await page.screenshot(path=options.output / name)
            row["image"] = name
        if width < 600:
            await check_dock(page, row)
        await check_unfolded(page, row)
        if width < 600:
            row["zoomed"] = await page.evaluate(ZOOM, width)
    except (Error, ValueError, OSError) as error:
        problems.append(f"測定失敗 {str(error).splitlines()[0]}")
    if "long" in row:
        problems.extend(judge(row))
    row["issues"] = problems
    return row


async def run(options, routes):
    from playwright.async_api import async_playwright

    limiter = asyncio.Semaphore(options.jobs)

    async def local_only(route):
        if route.request.url.startswith(options.url + "/"):
            await route.continue_()
        else:
            await route.abort()

    async def by_width(browser, width, height):
        async with limiter:
            context = await browser.new_context(
                viewport={"width": width, "height": height}, device_scale_factor=1,
                is_mobile=width < 600, has_touch=width < 600,
                reduced_motion="reduce", service_workers="block",
            )
            try:
                await context.route("**/*", local_only)
                page = await context.new_page()
                page.set_default_timeout(3000)
                results = []
                for route in routes:
                    row = await measure(page, options, route, width, height)
                    results.append(row)
                return results
            finally:
                await context.close()

    async with async_playwright() as engine:
        browser = await engine.chromium.launch(executable_path=options.chrome)
        try:
            batches = await asyncio.gather(*(by_width(browser, w, h) for w, h in SIZES))
            return [row for batch in batches for row in batch]
        finally:
            await browser.close()


def cell(value):
    return value.replace("&", "&amp;").replace("<", "&lt;").replace("|", "\\|").replace("\n", " ")


def review_table(report):
    lines = ["# ページ別の確認表", "", "機械判定は自動測定の結果です。人が全幅で確認してから各欄に印を付けてください。", ""]
    for message in report["errors"]:
        lines.append("- " + cell(message))
    lines += ["", "| ページ | 目的 | 機械の判定 | 幅別の要確認 | 人が見る点 | 画像 |",
              "| --- | --- | --- | --- | --- | --- |"]
    for route, info in report["review"].items():
        checks = []
        if info["rule"]:
            rule = info["rule"]
            checks = ["最初の画面で分かること　" + rule["最初の画面"], "次に押す所　" + rule["次に押す所"],
                      *rule["人が見る点"]]
        notes, images = [], []
        for row in report["pages"]:
            if row["page"] != route:
                continue
            width = row["width"]
            screens = f'・{row["screens"]}画面' if "screens" in row else ""
            notes.append(f'{width}px{screens}　' + cell("、".join(row["issues"]) or "指摘なし"))
            if "image" in row:
                images.append(f'[{width}px]({row["image"]})')
        lines.append(" | ".join([
            "| " + cell(route), cell(info["rule"]["目的"]) if checks else "未登録",
            "合格" if info["status"] == "ok" else "不合格", "<br>".join(notes) or "ページなし",
            "<br>".join("☐ " + cell(item) for item in checks) or "項目なし",
            " ".join(images) or "—",
        ]) + " |")
    return "\n".join(lines) + "\n"


def save(output, routes, matched, rules, errors, rows):
    review = {}
    for route in routes:
        key = matched.get(route)
        page_rows = [row for row in rows if row["page"] == route]
        ok = key and len(page_rows) == len(SIZES) and not any(row["issues"] for row in page_rows)
        review[route] = {"pattern": key, "rule": rules.get(key), "status": "ok" if ok else "fail"}
        for row in page_rows:
            for issue in row["issues"]:
                print(f'{route} {row["width"]}px {issue}', flush=True)
    for key in sorted(set(rules) - set(matched.values())):
        review[key] = {"pattern": key, "rule": rules[key], "status": "fail"}
    for error in errors:
        print(error, flush=True)
    ok = not errors and all(info["status"] == "ok" for info in review.values())
    report = {"status": "ok" if ok else "fail", "errors": errors, "pages": rows, "review": review}
    (output / "readability-result.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output / TABLE).write_text(review_table(report), encoding="utf-8")
    print(f"見やすさ点検 {'合格' if ok else '不合格'}　{len(routes)}ページ、{len(rows)}条件　{output / TABLE}")
    return int(not ok)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--dist", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--chrome")
    parser.add_argument("--images", action="store_true")
    parser.add_argument("--jobs", type=int, default=3)
    options = parser.parse_args()
    options.url = options.url.rstrip("/")
    origin = urlsplit(options.url)
    if origin.scheme not in ("http", "https") or not origin.hostname or origin.path or origin.query or origin.fragment:
        parser.error("--url はHTTPまたはHTTPSのオリジンを指定してください。")
    if options.jobs < 1:
        parser.error("--jobs は1以上を指定してください。")
    routes = ["/" + path.relative_to(options.dist).as_posix().removesuffix("index.html")
              for path in sorted(options.dist.rglob("index.html")) if path.is_file()]
    if not routes:
        parser.error("静的HTMLがありません。先にビルドしてください。")
    rules = json.loads(RULES.read_text(encoding="utf-8"))
    validate_rules(rules)
    matched, errors = match_routes(routes, rules)
    options.output.mkdir(parents=True, exist_ok=True)
    rows = asyncio.run(run(options, routes))
    return save(options.output, routes, matched, rules, errors, rows)


if __name__ == "__main__":
    raise SystemExit(main())
