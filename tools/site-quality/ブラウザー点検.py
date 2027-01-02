#!/usr/bin/env python3
"""静的ビルドの各ページを端末幅別に点検し、画像と計測値を保存する。"""

import argparse
import asyncio
import json
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeout
from 寸法判定 import DIMENSIONS

OUTLINE_POLICY = json.loads((Path(__file__).resolve().parents[2] / "site/src/data/outline-policy.json").read_text(encoding="utf-8"))


FIXED_BARS = """() => {
  // ヘッダーは上に固定、通常フッターは固定しない。常に見えるSNS欄は通常フッターの外に置き、
  // 横長（スマホの下端の帯）なら本文とページ内移動の下端を帯の高さだけ空け、
  // 縦長（PCの右端の列）なら本文の枠の外・ヘッダーの下に収める。
  // 右端はclientWidthでなくヘッダーと比べる（scrollbar-gutterの分だけ固定要素の幅とclientWidthがずれるため）。
  const headerElement = document.querySelector('.site-header');
  const footerElement = document.querySelector('.site-footer');
  const dockElement = document.querySelector('.social-dock');
  const header = headerElement?.getBoundingClientRect();
  const footer = footerElement?.getBoundingClientRect();
  const dock = dockElement?.getBoundingClientRect();
  const style = getComputedStyle(document.documentElement);
  const headerHeight = style.getPropertyValue('--site-header-height');
  const scrollPaddingTop = style.scrollPaddingTop;
  // ページ内移動の上端は、ヘッダーに加えて、スクロール中に残る題名（無い画面では0）か面が上がる距離の大きいほうを空ける。
  const rem = name => (parseFloat(style.getPropertyValue(name)) || 0) * parseFloat(style.fontSize);
  const keptAbove = Math.max(rem('--pin-height'), rem('--card-rise'));
  const scrollPaddingBottom = style.scrollPaddingBottom;
  const bodyPaddingBottom = getComputedStyle(document.body).paddingBottom;
  const headerPosition = headerElement && getComputedStyle(headerElement).position;
  const footerPosition = footerElement && getComputedStyle(footerElement).position;
  const dockPosition = dockElement && getComputedStyle(dockElement).position;
  const footerLinks = footerElement && [...footerElement.querySelectorAll('a')].map(link => link.getAttribute('href'));
  const footerOverlay = footerElement && [footerElement, ...footerElement.querySelectorAll('*')].some(element => ['fixed', 'sticky'].includes(getComputedStyle(element).position));
  const dockForm = !dock ? null : dock.width > dock.height ? 'bar' : 'rail';
  const frameRight = Math.max(0, ...[...document.querySelectorAll('.frame')]
    .filter(element => !element.closest('.social-dock') && element.checkVisibility())
    .map(element => element.getBoundingClientRect().right));
  const dockOK = !!dock && dockPosition === 'fixed' && !footerElement?.contains(dockElement)
    && document.querySelectorAll('.social-dock').length === 1 && dockElement.checkVisibility()
    && (dockForm === 'bar'
      ? Math.abs(dock.bottom - innerHeight) <= 1 && dock.left <= 1 && Math.abs(dock.right - header.right) <= 1
        && Math.abs(parseFloat(scrollPaddingBottom) - dock.height) <= 1 && parseFloat(bodyPaddingBottom) >= dock.height - 1
      : ['auto', '0px'].includes(scrollPaddingBottom) && dock.top >= header.bottom && dock.bottom <= innerHeight
        && dock.left >= frameRight && dock.right <= header.right + 1);
  const ok = !!header && !!footer && ['sticky', 'fixed'].includes(headerPosition) && header.top >= -1
    && header.bottom < innerHeight && Math.abs(parseFloat(scrollPaddingTop) - header.height - keptAbove) <= 1
    && !footerOverlay && !document.querySelector('.fixed-footer') && dockOK
    && ['/faq/', '/privacy/', '/contact/'].every(path => footerLinks.includes(path))
    && !!footerElement.querySelector('a[href="/contact/"][data-interest-link="footer_contact"]');
  return {ok, header: header?.toJSON(), footer: footer?.toJSON(), dock: dock?.toJSON(), dockForm, dockOK, frameRight,
          headerHeight, headerPosition, footerPosition, dockPosition, scrollPaddingTop, keptAbove, scrollPaddingBottom,
          bodyPaddingBottom, footerOverlay, viewportHeight: innerHeight};
}"""


async def inspect(browser, options, route, width, limiter):
    async with limiter:
        context = await browser.new_context(
            viewport={"width": width, "height": 900},
            device_scale_factor=1,
            reduced_motion="reduce",
            service_workers="block",
        )
        try:
            await context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(options.url + "/") else route.abort())
            page = await context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("response", lambda response: errors.append(f"HTTP {response.status}: {urlsplit(response.url).path}")
                    if response.url.startswith(options.url + "/") and response.status >= 400 else None)
            page.on("requestfailed", lambda request: errors.append(f"通信失敗 {request.failure}: {urlsplit(request.url).path}")
                    if request.url.startswith(options.url + "/") and request.resource_type in ("stylesheet", "script") else None)
            await page.add_init_script("""(() => {
              window.siteAudit = { lcp: null, layoutShift: 0 };
              new PerformanceObserver(list => {
                for (const entry of list.getEntries()) window.siteAudit.lcp = entry.startTime;
              }).observe({ type: 'largest-contentful-paint', buffered: true });
              let previousTime = null, firstTime = 0, session = 0;
              new PerformanceObserver(list => {
                for (const entry of list.getEntries()) {
                  if (entry.hadRecentInput) continue;
                  if (previousTime === null || entry.startTime - previousTime > 1000 || entry.startTime - firstTime > 5000) {
                    firstTime = entry.startTime;
                    session = 0;
                  }
                  previousTime = entry.startTime;
                  session += entry.value;
                  window.siteAudit.layoutShift = Math.max(session, window.siteAudit.layoutShift);
                }
              }).observe({ type: 'layout-shift', buffered: true });
            })()""")
            response = await page.goto(options.url + route, wait_until="load")
            await page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
            result = await page.evaluate("""({outlineCount, consultationExpected}) => {
              """ + DIMENSIONS + """
              const resources = performance.getEntriesByType('resource');
              const navigation = performance.getEntriesByType('navigation')[0];
              const heading = document.querySelector('main h1');
              const brand = document.querySelector('.brand');
              const headingOffset = heading && brand ? Math.abs(heading.getBoundingClientRect().left - brand.getBoundingClientRect().left) : null;
              const outlines = [...document.querySelectorAll('[data-page-outline]')];
              const outlineLayoutOK = outlines.length === outlineCount && outlines.every(outline => {
                const layout = outline.closest('[data-outline-layout]');
                const intro = layout?.querySelector(':scope > [data-outline-intro]');
                const body = layout?.querySelector(':scope > .content-column');
                const navigation = outline.querySelector(':scope > details > nav');
                if (!intro?.querySelector('h1') || !body || !navigation) return false;
                const anchors = [...navigation.querySelectorAll('a')].map(link => link.getAttribute('href'));
                if (!anchors.length || new Set(anchors).size !== anchors.length || anchors.some(anchor => !anchor?.startsWith('#') || !body.contains(document.getElementById(decodeURIComponent(anchor.slice(1)))))) return false;
                // 携帯の検索ページでは、固定バーの選択欄が目次の役目をするため、目次は出さない。
                const picker = document.querySelector('html[data-find-ready] .find-bar select');
                if (getComputedStyle(outline).display === 'none') return innerWidth < 1024 && !!picker?.checkVisibility({ checkVisibilityCSS: true });
                const top = outline.getBoundingClientRect();
                const start = intro.getBoundingClientRect();
                const consultations = [...outline.querySelectorAll('[data-interest-link="outline_contact"]')];
                if (consultations.length !== (consultationExpected ? 1 : 0)) return false;
                const consultation = consultations[0];
                if (consultation && (consultation.getAttribute('href') !== '/contact/' || navigation.parentElement.nextElementSibling !== consultation.parentElement || getComputedStyle(consultation).backgroundColor === 'rgba(0, 0, 0, 0)')) return false;
                if (layout.classList.contains('home-layout')) {
                  const bodyBox = body.getBoundingClientRect();
                  return innerWidth >= 1024
                    ? top.left >= bodyBox.right && top.top >= start.bottom && Math.abs(top.top - bodyBox.top) <= 64
                    : top.top >= start.bottom - 1 && bodyBox.top >= top.bottom - 1;
                }
                return innerWidth >= 1024
                  ? top.top >= start.top - 1 && top.top <= start.top + 24
                  : top.top >= start.bottom - 1 && body.getBoundingClientRect().top >= top.bottom - 1;
              });
              const proseWidths = [...document.querySelectorAll('main p, main dd, main li:not(:has(*)), main li:has(> .phrase-text):not(:has(> ul, > ol))')]
                .filter(element => element.checkVisibility({ checkVisibilityCSS: true }))
                .map(element => {
                  const style = getComputedStyle(element);
                  const contentWidth = element.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
                  return { text: element.textContent.trim().slice(0, 35), characters: contentWidth / parseFloat(style.fontSize) };
                });
              return {
                headingCount: document.querySelectorAll('main h1').length,
                headingOffset,
                outlineLayoutOK,
                // 初回の計測設定は開いて選択肢を示す。本文・メニューは初期展開しない。
                initialOpen: document.querySelectorAll('details[open]:not(footer > #analytics-settings[data-analytics], .page-outline > details)').length,
                // 目次は本文の横に並ぶ幅だけ最初から開く。
                outlineOpenOK: outlines.every(outline => outline.querySelector(':scope > details').open === (innerWidth >= 1024)),
                // 右の列の新着は、本文で紹介済みの記事・動画を繰り返さない。
                repeatedNews: (() => {
                  // 再生位置だけが違う動画も同じものとして数える。
                  const key = ({ href }) => new URL(href).host + new URL(href).pathname;
                  const shown = new Set([...document.querySelectorAll('main .content-column a[href]')].map(key)).add(location.host + location.pathname);
                  return [...document.querySelectorAll('[data-side-news] a[href]')].map(key).filter(href => shown.has(href));
                })(),
                horizontalOverflow: overflow > 0,
                cardOverflow: [...document.querySelectorAll('.price-card, .price-amount, .service-section-content, .question-heading')]
                  .filter(element => element.checkVisibility({checkVisibilityCSS: true}) && element.scrollWidth > element.clientWidth + 1)
                  .map(element => element.className),
                maxProseCharacters: Math.max(0, ...proseWidths.map(item => item.characters)),
                longProse: proseWidths.filter(item => item.characters > 40.5),
                smallControls: [...document.querySelectorAll('nav a, nav summary, main .action, main button, main summary')]
                  .filter(element => {
                    if (!element.checkVisibility({ checkVisibilityCSS: true })) return false;
                    return tooSmall(element.getBoundingClientRect());
                  })
                  .map(element => element.textContent.trim()),
                initialImageBytes: resources.filter(resource => resource.initiatorType === 'img')
                  .reduce((total, resource) => total + resource.decodedBodySize, 0),
                initialImages: resources.filter(resource => resource.initiatorType === 'img')
                  .map(resource => new URL(resource.name).pathname),
                documentBytes: navigation.decodedBodySize,
                fcpMs: performance.getEntriesByName('first-contentful-paint')[0]?.startTime ?? null,
                lcpMs: window.siteAudit?.lcp ?? null,
                cls: window.siteAudit?.layoutShift ?? null
              };
            }""", {"outlineCount": 0 if route in OUTLINE_POLICY["exemptPaths"] else 1,
                   "consultationExpected": route != "/contact/"})
            # フォントとResizeObserverによる寸法確定を待ち、その時点の判定と寸法を記録する。
            await page.evaluate("() => document.fonts.ready")
            try:
                measurement = await page.wait_for_function(
                    f"() => {{ const measurement = ({FIXED_BARS})(); return measurement.ok ? measurement : false; }}",
                    timeout=10000,
                )
                bars = await measurement.json_value()
                await measurement.dispose()
            except PlaywrightTimeout:
                bars = await page.evaluate(FIXED_BARS)
            result["fixedBarsOK"] = bars["ok"]
            result["fixedBars"] = bars
            if options.images:
                slug = route.strip("/").replace("/", "--") or "home"
                name = f"{slug}-{width}.jpg"
                await page.evaluate("""async () => {
                  const images = [...document.images].filter(img => img.getAttribute('src') && img.checkVisibility());
                  images.forEach(img => img.loading = 'eager');
                  await Promise.allSettled(images.map(img => img.decode()));
                }""")
                viewport_name = f"{slug}-{width}-viewport.jpg"
                await page.screenshot(path=options.output / viewport_name, type="jpeg", quality=76, timeout=90000)
                await page.screenshot(path=options.output / name, type="jpeg", quality=76, full_page=True, timeout=90000)
                result["screenshot"] = name
                result["viewportScreenshot"] = viewport_name
            # 展開したFAQ・想定例・契約条件も含め、本文の複数文が同じ行に連続していないことを確認する。
            sentence_layout = await page.evaluate(r"""() => {
              // 本文の開閉範囲を新規ページも含めて点検する。目次は固定配置の検査で扱う。
              const panels = [...document.querySelectorAll('main details:not(.page-outline details)')];
              const closedPanels = panels.filter(panel => !panel.open);
              closedPanels.forEach(details => details.open = true);
              // 正式な出典タイトルには原文の句点を保持する。本文自体の文区切りだけを確認する。
              const proseText = element => {
                let text = element.innerText;
                for (const source of element.querySelectorAll('a[data-source-title][data-source-id]')) {
                  const title = source.innerText;
                  if (title) text = text.replace(title, title.replaceAll('。', ''));
                }
                return text;
              };
              const violations = [...document.querySelectorAll('main p, main dd, main li')]
                .filter(element => !element.querySelector('p, dd, li, ul, ol') && element.checkVisibility())
                .filter(element => /。(?![」』）】。])[^\r\n]+。/u.test(proseText(element)))
                .map(element => element.textContent.trim().slice(0, 80));
              const excessGaps = [...document.querySelectorAll('main .phrase-text')]
                .filter(element => element.checkVisibility())
                .flatMap(element => {
                  const blocks = [...element.querySelectorAll(':scope > .sentence')]
                    .filter(sentence => getComputedStyle(sentence).display === 'block');
                  return blocks.slice(1).flatMap((sentence, i) => {
                    const previous = blocks[i].getBoundingClientRect();
                    const current = sentence.getBoundingClientRect();
                    const margin = parseFloat(getComputedStyle(sentence).marginBlockStart);
                    const excess = current.top - previous.bottom - margin;
                    return excess > 1 ? [{text: sentence.textContent.trim().slice(0, 50), excess}] : [];
                  });
                });
              const groupIssues = [];
              // 本文では枠の有無を問わず、章の見出しと説明の距離、隣り合う操作の重なりを測る。
              let headingCountInFlow = 0;
              for (const title of document.querySelectorAll('main section > :is(h2, h3)')) {
                if (title.closest('details') || !title.getClientRects().length) continue;
                const body = title.nextElementSibling;
                if (!body?.getClientRects().length || !body.matches('p, ul, ol, dl, .service-section-content')) continue;
                const heading = title.getBoundingClientRect();
                const content = body.getBoundingClientRect();
                if (heading.right <= content.left || content.right <= heading.left) continue;
                headingCountInFlow++;
                const after = content.top - heading.bottom;
                const previous = title.previousElementSibling;
                const label = title.textContent.trim().slice(0, 26);
                if (after < -1) groupIssues.push(label + ' 見出しが本文と重なる');
                if (previous?.matches('p, ul, ol, dl, a') && previous.getClientRects().length) {
                  const before = heading.top - previous.getBoundingClientRect().bottom;
                  if (before >= 0 && before + 1 < after && !parseFloat(getComputedStyle(title).borderTopWidth)) {
                    groupIssues.push(label + ' 前の話題に近い');
                  }
                }
              }
              for (const link of document.querySelectorAll('main a:is(.text-link, .action) + a:is(.text-link, .action)')) {
                if (link.closest('details') || !link.getClientRects().length || !link.previousElementSibling.getClientRects().length) continue;
                // 文章の途中にあるリンクは、改行されたテキストの外接矩形が重なるため対象から外す。
                if (link.previousSibling?.nodeType === Node.TEXT_NODE && link.previousSibling.textContent.trim()) continue;
                const a = link.previousElementSibling.getBoundingClientRect();
                const b = link.getBoundingClientRect();
                if (Math.max(b.left-a.right, a.left-b.right, b.top-a.bottom, a.top-b.bottom) < 1) {
                  groupIssues.push(link.textContent.trim().slice(0, 26) + ' 隣の操作と接触');
                }
              }
              let groupCount = 0;
              for (const panel of panels) {
                if (!panel.getClientRects().length) continue;
                const style = getComputedStyle(panel);
                const header = panel.querySelector(':scope > summary');
                const children = [...panel.children].filter(el => el.getClientRects().length);
                const frame = panel.getBoundingClientRect();
                const label = panel.id || panel.className || 'details';
                const framed = element => ['Top','Right','Bottom','Left'].every(side => parseFloat(getComputedStyle(element)['border'+side+'Width']) >= 1);
                // 面がまるごと開閉するときは、四辺がそろう親の面の枠を外枠とみなし、枠を二重に求めない。
                const card = panel.parentElement;
                const outer = card.getBoundingClientRect();
                // スクロール中だけ重ねて出す題名（.pin-track）は、面の中身として数えない。
                const fillsCard = card.querySelectorAll(':scope > :not(.pin-track)').length === 1 && framed(card) &&
                  ['top','right','bottom','left'].every(side => Math.abs(outer[side] - frame[side]) <= 2);
                // 「続きを見る」は中のカードが枠を持つので外枠を重ねず、代わりにボタン自身の四辺の枠と文字を必須にする。
                const moreButton = panel.matches('.more-fold') && header && framed(header) && Boolean(header.innerText.trim());
                groupCount++;
                if (!header || header.getBoundingClientRect().height < 43.9 || !(framed(panel) || fillsCard || moreButton)) {
                  groupIssues.push(label + ' 開閉見出しまたは外枠');
                }
                if (style.display === 'contents' ||
                    frame.right > document.documentElement.clientWidth + 1 || frame.left < -1 ||
                    children.some(el => {
                      const r = el.getBoundingClientRect();
                      return r.right > frame.right + 1 || r.left < frame.left - 1 || r.bottom > frame.bottom + 1;
                    })) groupIssues.push(label + ' 展開時のはみ出し');
              }
              closedPanels.forEach(details => details.open = false);
              return {unbrokenSentences: violations, sentenceGaps: excessGaps, groupIssues, groupCount, headingCountInFlow};
            }""")
            result.update(sentence_layout)
            return {
                "page": route, "width": width, "status": response.status if response else None, "errors": errors, **result,
            }
        finally:
            await context.close()


async def run(options, routes):
    limiter = asyncio.Semaphore(options.jobs)
    async with async_playwright() as engine:
        browser = await engine.chromium.launch(executable_path=options.chrome)
        try:
            return await asyncio.gather(*(
                inspect(browser, options, route, width, limiter)
                for route in routes
                for width in options.widths
            ))
        finally:
            await browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:4378")
    parser.add_argument("--dist", type=Path, default=Path("site/dist"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--widths", type=int, nargs="+", default=[375, 1280])
    parser.add_argument("--images", action="store_true")
    parser.add_argument("--jobs", type=int, default=3, help="ブラウザー点検の同時実行数")
    parser.add_argument("--chrome", help="Chromeを標準以外の場所に入れている場合の実行ファイル")
    options = parser.parse_args()
    if options.jobs < 1:
        parser.error("--jobs は1以上を指定してください。")
    if urlsplit(options.url).scheme not in {"https", "http"}:
        parser.error("--url に HTTP または HTTPS のオリジンを指定してください。")
    options.url = options.url.rstrip("/")
    routes = [
        "/" + file.relative_to(options.dist).as_posix().removesuffix("index.html")
        for file in sorted(options.dist.rglob("index.html"))
    ]
    if not routes:
        parser.error("静的HTMLがありません。先にビルドしてください。")
    options.output.mkdir(parents=True, exist_ok=True)
    results = asyncio.run(run(options, routes))
    report = {
        "conditions": "各ページを新規Chromeコンテキストで開いたローカル検査。実利用者の集計とは別。",
        "pages": results,
    }
    (options.output / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    failures = [
        row for row in results
        if (row["status"] != 200 or row["headingCount"] != 1 or row["headingOffset"] is None or row["headingOffset"] > 2 or row["horizontalOverflow"]
            or row["groupIssues"] or row["cardOverflow"] or row["longProse"] or row["unbrokenSentences"] or row["sentenceGaps"] or row["smallControls"] or not row["fixedBarsOK"] or row["initialOpen"] or not row["outlineOpenOK"] or row["repeatedNews"] or not row["outlineLayoutOK"] or row["errors"])
    ]
    for row in failures:
        print(f'{row["page"]} {row["width"]}px HTTP={row["status"]} 見出し={row["headingCount"]} 左端差={row["headingOffset"]} '
              f'横はみ出し={row["horizontalOverflow"]} まとまり={row["groupIssues"]} カード超過={row["cardOverflow"]} 本文幅超過={row["longProse"]} 文の連続={row["unbrokenSentences"]} 余分な空行={row["sentenceGaps"]} 操作領域が小さい項目={row["smallControls"]} '
              f'固定ヘッダー・SNS欄・通常フッター={row["fixedBarsOK"]} 初期展開={row["initialOpen"]} 目次の開閉={row["outlineOpenOK"]} 新着の重複={row["repeatedNews"]} 目次配置={row["outlineLayoutOK"]} エラー={row["errors"]}')
        if not row["fixedBarsOK"]:
            print(f'ヘッダー・SNS欄・フッター実測 {row["fixedBars"]}')
    print(f"{len(routes)}ページ・{len(options.widths)}幅を確認。要確認 {len(failures)}件。")
    return bool(failures)


if __name__ == "__main__":
    raise SystemExit(main())
