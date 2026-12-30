#!/usr/bin/env python3
"""静的サイトでスクロール、写真、展開操作の実アニメーションと軽減設定を確認する。"""

import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


PROBE = """() => {
  const probe = window.motionProbe = { css: [], headings: [], headingProperties: {}, counts: {} };
  for (const type of ['animationstart', 'transitionrun']) {
    document.addEventListener(type, event => {
      probe.css.push({
        name: event.animationName ?? event.propertyName,
        target: event.target.tagName,
        pseudo: event.pseudoElement,
        consultation: event.target.matches('[data-motion-cta]'),
        textMotion: event.target.closest('[data-text-motion]')?.dataset.textMotion ?? null,
        phrase: event.target.matches('.motion-phrase')
      });
    }, true);
  }
  const animate = Element.prototype.animate;
  Element.prototype.animate = function (frames, options) {
    if (this.tagName === 'H2') {
      const heading = this.id || this.textContent.trim();
      probe.headings.push(heading);
      const properties = Object.keys(Array.isArray(frames) ? frames[0] : frames)
        .filter(key => !['offset', 'easing', 'composite'].includes(key));
      (probe.headingProperties[heading] ??= []).push(...properties);
    }
    return animate.call(this, frames, options);
  };
  function sample() {
    for (const number of document.querySelectorAll('[data-count-up]')) {
      const key = number.dataset.countUp;
      // HTMLの解析途中では、親の属性が先に作られ、数値を表示する子要素はまだ存在しないことがある。
      const animation = number.querySelector('[data-count-animation]');
      const valueElement = number.querySelector('[data-count-value]');
      if (!animation || !valueElement) continue;
      const values = probe.counts[key] ??= [];
      const value = animation.textContent || valueElement.textContent;
      if (!values.includes(value)) values.push(value);
    }
    requestAnimationFrame(sample);
  }
  requestAnimationFrame(sample);
}"""


TEXT_MOTION = {
    "/": ("stagger", ("services-title", "efficiency-practice-title", "reading", "next-step")),
    "/services/": ("arrive", ()),
    "/services/ai-adoption/": ("stagger", ("support", "approach")),
    "/services/training/": ("stagger", ("support", "approach")),
    "/services/workflows/": ("stagger", ("support", "approach")),
    "/about/": ("arrive", ("how-we-support",)),
    "/about/approach/": ("arrive", ("trial-title", "continue-title")),
    "/works/": ("arrive", ()),
    "/works/akashi-ai-lab/": ("stagger", ("lab-format-title",)),
    "/works/hyogo-ai/": ("stagger", ("join-hyogo",)),
    "/works/practice/": ("arrive", ()),
}
TEXT_ENTRY_ANIMATIONS = {"title-arrive", "phrase-arrive", "text-arrive", "item-arrive"}


def motion_resource(page):
    return page.evaluate("performance.getEntriesByType('resource').some(r => /mini[._-]/.test(r.name))")


def probe(page):
    return page.evaluate("window.motionProbe")


def wait_css(page, name):
    page.wait_for_function("(name) => window.motionProbe.css.some(e => e.name === name)", arg=name)


def render_frames(page):
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(resolve))))")


def text_entry_events(page):
    return [event for event in probe(page)["css"] if event["name"] in TEXT_ENTRY_ANIMATIONS]


def published_routes(page, origin):
    response = page.request.get(origin + "/content-journey.json")
    assert response.ok
    paths = sorted(node["path"] for node in response.json()["nodes"] if node["path"].startswith("/"))
    assert set(TEXT_MOTION).issubset(paths), paths
    return paths


def check_text_markers(page, route):
    entry, reveals = TEXT_MOTION.get(route, (None, ()))
    main = page.locator('main')
    heading = main.locator('h1')
    expect(heading).to_have_count(1)
    expect(heading).to_be_visible()
    assert heading.get_attribute('data-text-motion') == entry, route
    markers = main.locator('[data-text-motion]').evaluate_all('''elements => elements.map(element => ({
      tag: element.tagName, motion: element.dataset.textMotion, id: element.id
    }))''')
    if entry:
        assert markers.pop(0) == {"tag": "H1", "motion": entry, "id": heading.get_attribute('id') or ""}, (route, markers)
    assert markers == [{"tag": "H2", "motion": "reveal", "id": id_} for id_ in reveals], (route, markers)
    phrases = heading.locator(':scope > .motion-phrase')
    assert phrases.count() == (2 if entry == "stagger" else 0), route
    assert heading.evaluate('''element => [element, ...element.querySelectorAll('.motion-phrase')].every(part => {
      const style = getComputedStyle(part);
      return part.textContent.trim() && style.visibility === 'visible' && Number(style.opacity) === 1;
    })'''), route
    assert main.evaluate('''element => element.innerText.trim().length > element.querySelector('h1').innerText.trim().length'''), route


def check_link_contract(page, route):
    # JSが無効でも自社リンクは現在のタブ、外部Webリンクは新しいタブで開く。
    errors = page.locator('a[href]').evaluate_all(r"""links => links.flatMap(link => {
      const href = link.getAttribute('href');
      const url = new URL(href, document.baseURI);
      const expectedNewTab = href.trim() && ['http:', 'https:'].includes(url.protocol)
        && url.origin !== location.origin && !link.hasAttribute('download');
      const description = link.getAttribute('aria-describedby')?.split(/\s+/) ?? [];
      const correct = expectedNewTab
        ? link.target === '_blank' && link.relList.contains('noopener') && description.includes('new-tab-description')
          && !!document.getElementById('new-tab-description')
        : (!link.target || link.target === '_self') && !description.includes('new-tab-description');
      return correct ? [] : [{href, target: link.target, rel: link.rel}];
    })""")
    assert not errors, (route, errors)


def check_text_contract(page, origin, report, original_text, routes=None):
    # 実際の公開ページ一覧から毎回対象を取り直し、新しく追加された記事・規約にも静的表示の契約を適用する。
    for route in routes if routes is not None else published_routes(page, origin):
        entry, reveals = TEXT_MOTION.get(route, (None, ()))
        page.goto(origin + route, wait_until="domcontentloaded")
        check_text_markers(page, route)
        check_link_contract(page, route)
        original_text[route] = page.locator('main h1, main h2').all_text_contents()
        if entry == "stagger":
            page.wait_for_function("window.motionProbe.css.filter(event => event.name === 'phrase-arrive').length >= 2")
            assert page.locator('main h1 > .motion-phrase').evaluate_all('''parts => parts.map(part => {
              const style = getComputedStyle(part);
              return [style.animationDuration, style.animationDelay];
            })''') == [["0.24s", "0s"], ["0.24s", "0.06s"]], route
            assert len(text_entry_events(page)) == 2 and all(
                event["name"] == "phrase-arrive" and event["textMotion"] == "stagger" and event["phrase"]
                for event in text_entry_events(page)), (route, text_entry_events(page))
        elif entry == "arrive":
            wait_css(page, "title-arrive")
            assert [(event["name"], event["target"], event["textMotion"]) for event in text_entry_events(page)] == [
                ("title-arrive", "H1", "arrive")], (route, text_entry_events(page))
        else:
            render_frames(page)
            assert not text_entry_events(page), (route, text_entry_events(page))
        assert not motion_resource(page), f"初期表示でMotionを取得している: {route}"

        # 初期画面に含まれない見出しは、見出しそのものへ到達して初めて動く。
        pending = page.locator('main h2[data-text-motion="reveal"]').evaluate_all('''headings => {
          const header = document.querySelector('.site-header').offsetHeight;
          const edge = Math.min(112, Math.floor(Math.max(0, innerHeight - header) / 5));
          return headings.filter(heading => heading.getBoundingClientRect().top >= innerHeight - edge)
            .map(heading => heading.id);
        }''')
        for id_ in pending:
            page.locator(f'#{id_}').evaluate("element => element.scrollIntoView({block:'center',behavior:'instant'})")
            page.wait_for_function("id => window.motionProbe.headings.includes(id)", arg=id_)

        # 静止すべき見出しも本文の途中まで移動して確認する。
        static_heading = page.locator('main h2:not([data-text-motion])').evaluate_all('''headings => {
          return headings.findIndex(heading => heading.getClientRects().length && !heading.closest('dialog')
            && heading.getBoundingClientRect().top >= innerHeight);
        }''')
        if static_heading >= 0:
            page.locator('main h2:not([data-text-motion])').nth(static_heading).evaluate(
                "element => element.scrollIntoView({block:'center',behavior:'instant'})")
        page.evaluate("scrollTo({top:document.body.scrollHeight,behavior:'instant'})")
        render_frames(page)
        if pending:
            page.evaluate("scrollTo({top:0,behavior:'instant'})")
            render_frames(page)
            page.locator(f'#{pending[-1]}').evaluate("element => element.scrollIntoView({block:'center',behavior:'instant'})")
            render_frames(page)
        actual = list(dict.fromkeys(probe(page)["headings"]))
        assert set(pending).issubset(actual) and set(actual).issubset(reveals), (route, pending, actual)
        # 文字のコントラストを保つため、移動だけが一度始まることを確認する。
        for properties in probe(page)["headingProperties"].values():
            assert properties == ["transform"], (route, properties)
        assert bool(actual) == motion_resource(page), (route, actual)
        assert len(text_entry_events(page)) == (2 if entry == "stagger" else 1 if entry else 0), (route, text_entry_events(page))
        report.append({"route": route, "entry": entry, "revealed": actual, "viewport": page.viewport_size})


def check_text_without_javascript(page, origin, original_text):
    # JSなしの通常表示・軽減設定でも、本文と見出しがHTMLに残り、見えなくなったり二重化したりしない。
    for route, headings in original_text.items():
        page.emulate_media(reduced_motion="no-preference")
        page.goto(origin + route, wait_until="load")
        check_text_markers(page, route)
        check_link_contract(page, route)
        assert page.locator('main h1, main h2').all_text_contents() == headings, route
        assert page.locator('[data-motion-cta]').evaluate_all('''buttons => buttons.every(button =>
          button.href && button.getClientRects().length && getComputedStyle(button, '::after').animationName === 'none'
        )'''), route
        page.emulate_media(reduced_motion="reduce")
        assert page.locator('main').evaluate('''element => {
          const heading = element.querySelector('h1');
          return element.innerText.trim().length > heading.innerText.trim().length
            && Array.from(element.querySelectorAll('h1, h2, .motion-phrase')).every(part =>
              getComputedStyle(part).animationName === 'none');
        }'''), route
        assert not motion_resource(page), route


def wait_active_element(page, locator):
    # Playwrightのto_be_focusedは文書全体がOS上でアクティブかも判定する。
    # バックグラウンド検査ではDOMのフォーカス先を確認し、実際のキー操作で移動を検証する。
    element = locator.element_handle(timeout=10000)
    try:
        page.wait_for_function("element => element.ownerDocument.activeElement === element", arg=element, timeout=10000)
    except Exception:
        print(page.evaluate("""() => ({
          documentFocused: document.hasFocus(), visibility: document.visibilityState,
          activeElement: document.activeElement?.outerHTML.slice(0, 250)
        })"""), flush=True)
        raise
    finally:
        element.dispose()
    if not page.evaluate("document.hasFocus()"):
        print("バックグラウンドの文書内でフォーカス先を確認しました。", flush=True)


def visible_count(page, value, reduce):
    number = page.locator(f'[data-count-up="{value}"]').first
    number.evaluate("(element) => element.scrollIntoView({block:'center',behavior:'instant'})")
    if reduce:
        render_frames(page)
    else:
        page.wait_for_function("value => window.motionProbe.counts[value]?.length > 1", arg=str(value))
    page.wait_for_function("""value => {
      const number = document.querySelector(`[data-count-up="${value}"]`);
      return !number.hasAttribute('data-counting') && !number.querySelector('[data-count-animation]').textContent;
    }""", arg=str(value))
    assert number.inner_text() == str(value)
    assert not number.evaluate("element => element.hasAttribute('data-counting')")


def check_home(page, origin, reduce):
    page.goto(origin + "/", wait_until="load")
    render_frames(page)
    if reduce:
        assert page.locator('.hero h1 span').first.evaluate("element => getComputedStyle(element).animationName === 'none'")
    else:
        wait_css(page, "phrase-arrive")
    assert not motion_resource(page), "初期表示でMotionを取得している"
    assert page.locator('[data-display-photo]').nth(1).get_attribute("src") is None
    services = page.locator('#services')
    services.evaluate("(element) => element.scrollIntoView({block:'start',behavior:'instant'})")
    visible_count(page, 3, reduce)
    if reduce:
        assert not motion_resource(page)
        assert probe(page)["counts"].get("3") == ["3"]
        assert not probe(page)["headings"]
    else:
        wait_css(page, "reveal-band")
        wait_css(page, "draw-line")
        page.wait_for_function("window.motionProbe.headings.length > 0")
        assert motion_resource(page)
        assert len(probe(page)["counts"]["3"]) > 1, probe(page)

    page.locator('[data-open-guide]').click()
    dialog = page.locator('#service-guide-dialog')
    assert dialog.evaluate("(element) => element.open")
    if not reduce:
        wait_css(page, "transform")
    else:
        assert dialog.evaluate("(element) => getComputedStyle(element).transitionDuration.split(',').every(v => parseFloat(v) === 0)")
    page.keyboard.press("Escape")
    page.wait_for_function("!document.querySelector('#service-guide-dialog').open")
    dialog.wait_for(state="hidden")
    page.wait_for_function("document.activeElement.matches('[data-open-guide]')")

    photo = page.locator('[data-display-photo]').nth(1)
    page.get_by_role("button", name="勉強会", exact=True).click()
    page.wait_for_function("document.querySelectorAll('[data-display-photo]')[1].hasAttribute('data-active')")
    assert photo.evaluate("(element) => element.complete && element.naturalWidth > 0")
    if not reduce:
        page.wait_for_function("window.motionProbe.css.some(e => e.target === 'IMG' && e.name === 'opacity')")
    page.wait_for_function("getComputedStyle(document.querySelectorAll('[data-display-photo]')[1]).opacity === '1'")

    page.locator('.photo-enlarge').click()
    assert page.locator('#activity-photo-dialog').evaluate("(element) => element.open")
    page.keyboard.press("Escape")
    page.wait_for_function("!document.querySelector('#activity-photo-dialog').open")
    page.locator('#activity-photo-dialog').wait_for(state="hidden")
    page.wait_for_function("document.activeElement.matches('.photo-enlarge')")
    study_button = page.get_by_role("button", name="勉強会", exact=True)
    event_button = page.get_by_role("button", name="主催イベント", exact=True)
    page.bring_to_front()
    study_button.focus()
    wait_active_element(page, study_button)
    page.keyboard.press("ArrowLeft")
    expect(event_button).to_have_attribute("aria-pressed", "true", timeout=10000)
    wait_active_element(page, event_button)
    expect(page.locator('[data-display-photo]').first).to_have_attribute("data-active", "", timeout=10000)
    page.keyboard.press("ArrowRight")
    expect(study_button).to_have_attribute("aria-pressed", "true", timeout=10000)
    wait_active_element(page, study_button)
    expect(photo).to_have_attribute("data-active", "", timeout=10000)


def check_sections(page, origin, reduce):
    page.goto(origin + "/services/workflows/", wait_until="load")
    page.locator('#agreement').evaluate("(element) => element.scrollIntoView({block:'center',behavior:'instant'})")
    render_frames(page)
    assert not any(event["name"] == "reveal-rule" for event in probe(page)["css"])
    examples = page.locator('details.workflow-example')
    assert examples.count() >= 3
    for example in examples.all():
        expect(example.locator('summary')).to_contain_text('想定例')
        if not example.evaluate("element => element.open"):
            example.locator('summary').click()
        steps = example.locator('[data-workflow-step]')
        assert steps.count() in (4, 5)
        for step in steps.all():
            expect(step.locator('h3')).to_be_visible()
            expect(step.locator('[data-workflow-description]')).to_be_visible()
    check_flow_motion(page, reduce)
    for route in ("/services/ai-adoption/", "/services/training/", "/contact/"):
        page.goto(origin + route, wait_until="load")
        check_flow_motion(page, reduce)
    page.goto(origin + "/articles/", wait_until="load")
    page.locator('.article-list li').last.evaluate("(element) => element.scrollIntoView({block:'center',behavior:'instant'})")
    render_frames(page)
    assert not any(event["name"] in {"reveal-rule", "flow-connector"} for event in probe(page)["css"])
    page.goto(origin + "/articles/find-the-first-task/", wait_until="load")
    # 関連する発信は各段落・節に移動した。動画IDと該当時刻を保ち、指定の外部ブラウザー用URLに統一する。
    for source_id, url in (
        ('youtube-hearing', 'https://youtu.be/xNku461riB8?openExternalBrowser=1&t=692s'),
        ('youtube-method', 'https://youtu.be/xNku461riB8?openExternalBrowser=1&t=857s'),
        ('youtube-prototype', 'https://youtu.be/nBNrpuMliV0?openExternalBrowser=1&t=501s'),
    ):
        links = page.locator(f'main a[data-source-id="{source_id}"]:visible')
        assert links.count() >= 1
        for link in links.all():
            expect(link).to_have_attribute('href', url)
            expect(link).to_have_attribute('target', '_blank')
            expect(link).to_be_visible()
    page.goto(origin + "/articles/ai-harness-design/", wait_until="load")
    cite = page.locator('main p a[data-source-id="note-harness-overevaluation"]')
    expect(cite).to_have_count(1)
    expect(cite).to_have_attribute('href', 'https://note.com/ishida_man/n/n7fa18bdf7158')
    expect(cite).to_have_attribute('target', '_blank')
    expect(cite).to_be_visible()
    assert len(cite.inner_text()) > 12
    destination = cite.get_attribute('href')
    page.context.route(destination, lambda route: route.fulfill(status=200, content_type="text/html", body="<title>外部記事</title>"))
    try:
        with page.expect_popup() as new_tab:
            cite.click()
        article = new_tab.value
        expect(article).to_have_url(destination)
        expect(page).to_have_url(origin + "/articles/ai-harness-design/")
        article.close()
    finally:
        page.context.unroute(destination)
    page.goto(origin + "/faq/", wait_until="load")
    page.locator('.faq-category .faq-fold > summary').first.click()
    question = page.locator('details.question').first
    references = question.locator('.reference-body a[data-source-id]')
    assert references.count() > 0
    expect(question.locator('summary .video-mark')).to_be_visible()
    expect(question.locator('.reference-body .video-link-card')).to_be_hidden()
    expect(references.first).to_be_hidden()
    question.locator(':scope > summary').click()
    assert question.evaluate("(element) => element.open")
    assert question.locator('details').count() == 0
    expect(question.locator('.reference-body .video-link-card')).to_be_visible()
    for reference in references.all():
        expect(reference).to_be_visible()
    if not reduce:
        wait_css(page, "disclose-content")
    for route in ("/works/", "/about/profile/"):
        page.goto(origin + route, wait_until="load")
        visible_count(page, 120, reduce)
        if reduce:
            assert probe(page)["counts"].get("120") == ["120"]
        else:
            assert len(probe(page)["counts"]["120"]) > 1, probe(page)
        if reduce:
            assert not motion_resource(page)
            assert not probe(page)["headings"]
            assert not probe(page)["css"]


def check_flow_motion(page, reduce):
    # 線だけを一度動かし、説明の全文、番号、既存の接続関係はそのまま保つ。
    flow = page.locator('.service-flow:has([data-motion-flow-step])')
    expect(flow).to_have_count(1)
    text = flow.inner_text()
    steps = flow.locator('.flow-steps > li')
    connectors = flow.locator('[data-motion-flow-step]')
    assert connectors.count() == steps.count() - 1
    for connector in connectors.all():
        connector.evaluate("element => element.scrollIntoView({block:'center',behavior:'instant'})")
        if not reduce:
            expect(connector).to_have_attribute("data-revealed", "")
        render_frames(page)
        assert connector.locator('.flow-copy').is_visible()
        assert connector.evaluate("element => getComputedStyle(element, '::before').content !== 'none'")
    count = lambda: sum(event["name"] == "flow-connector" and event["pseudo"] == "::before" for event in probe(page)["css"])
    if not reduce:
        page.wait_for_function("count => window.motionProbe.css.filter(e => e.name === 'flow-connector').length === count", arg=connectors.count())
    assert count() == (0 if reduce else connectors.count()), probe(page)
    page.evaluate("scrollTo({top:0,behavior:'instant'})")
    render_frames(page)
    connectors.first.evaluate("element => element.scrollIntoView({block:'center',behavior:'instant'})")
    render_frames(page)
    assert count() == (0 if reduce else connectors.count()), probe(page)
    assert flow.inner_text() == text


def check_motion_changes(page, origin):
    # 最初から軽減する場合も、解除後にまだ読んでいない箇所で演出が動く。
    page.emulate_media(reduced_motion="reduce")
    page.goto(origin + "/", wait_until="load")
    visible_count(page, 3, True)
    assert not motion_resource(page) and not probe(page)["headings"]
    page.emulate_media(reduced_motion="no-preference")
    render_frames(page)
    assert not motion_resource(page), "軽減中に通過したセクションが再演出された"
    assert not text_entry_events(page), "軽減設定解除後に冒頭見出しが再演出された"

    page.locator('#next-step').evaluate("element => element.scrollIntoView({block:'center',behavior:'instant'})")
    page.wait_for_function("window.motionProbe.headings.includes('next-step')")
    page.emulate_media(reduced_motion="reduce")
    page.wait_for_function("!document.querySelector('[data-revealed]') && !document.querySelector('#next-step').getAnimations().length")
    before = probe(page)
    page.emulate_media(reduced_motion="no-preference")
    render_frames(page)
    assert probe(page)["headings"] == before["headings"]
    assert not text_entry_events(page), "軽減設定の再解除後に冒頭見出しが再演出された"
    assert sum(e["name"] == "reveal-band" for e in probe(page)["css"]) == sum(e["name"] == "reveal-band" for e in before["css"])

    # カウントアップの途中で軽減した場合は確定値へ直ちに戻り、解除しても再開しない。
    page.goto(origin + "/", wait_until="load")
    # 混雑したテスト環境でも途中変更を再現できるよう、この検査中だけ長めに動かす。
    page.evaluate("document.documentElement.style.setProperty('--motion-count', '2000ms')")
    number = page.locator('[data-count-up="3"]').first
    number.evaluate("element => element.scrollIntoView({block:'center',behavior:'instant'})")
    page.wait_for_function("document.querySelector('[data-count-up=\"3\"]').hasAttribute('data-counting')")
    page.emulate_media(reduced_motion="reduce")
    page.wait_for_function("!document.querySelector('[data-count-up=\"3\"]').hasAttribute('data-counting')")
    assert number.inner_text() == "3"
    page.emulate_media(reduced_motion="no-preference")
    render_frames(page)
    assert number.inner_text() == "3"
    assert not number.evaluate("element => element.hasAttribute('data-counting')")

    # 開いたままのFAQも設定解除だけで動かない。次に開く操作では通常の演出を行う。
    page.emulate_media(reduced_motion="reduce")
    page.goto(origin + "/faq/", wait_until="load")
    page.locator('.faq-category .faq-fold > summary').first.click()
    question = page.locator('details.question > summary').first
    question.click()
    page.wait_for_function("document.querySelector('details.question').open")
    render_frames(page)
    page.emulate_media(reduced_motion="no-preference")
    render_frames(page)
    assert not any(event["name"] == "disclose-content" for event in probe(page)["css"])
    question.click()
    page.wait_for_function("!document.querySelector('details.question').open")
    question.click()
    wait_css(page, "disclose-content")

    # 相談の流れも独立した部品として使え、軽減解除だけで読んだ線が再生されない。
    page.emulate_media(reduced_motion="reduce")
    page.goto(origin + "/contact/", wait_until="load")
    check_flow_motion(page, True)
    page.emulate_media(reduced_motion="no-preference")
    render_frames(page)
    assert not any(event["name"] == "flow-connector" for event in probe(page)["css"])

    page.goto(origin + "/contact/", wait_until="load")
    check_flow_motion(page, False)

    # 表示された無料相談ボタンの光も、軽減設定で止まり、解除だけでは再生されない。
    page.goto(origin + '/', wait_until='load')
    wait_css(page, 'cta-sheen')
    page.emulate_media(reduced_motion='reduce')
    page.wait_for_function("!document.querySelector('[data-motion-cta][data-revealed]')")
    assert page.locator('[data-motion-cta]').first.evaluate("element => getComputedStyle(element, '::after').animationName === 'none'")
    page.emulate_media(reduced_motion='no-preference')
    render_frames(page)
    assert sum(event['name'] == 'cta-sheen' and event['consultation'] for event in probe(page)['css']) == 1


def check_consultation_sheen(page, origin, reduce):
    page.mouse.move(0, 0)
    page.goto(origin + '/', wait_until='load')
    buttons = page.locator('[data-motion-cta]')
    assert buttons.count() == 2
    first, last = buttons.first, buttons.last
    assert first.get_attribute('data-contact-channel') == 'google-form'
    assert first.is_visible()
    assert first.get_attribute('href').startswith('https://docs.google.com/forms/')

    def count_sheen():
        return sum(event['name'] == 'cta-sheen' and event['consultation'] for event in probe(page)['css'])

    if not reduce:
        wait_css(page, 'cta-sheen')
        assert count_sheen() == 1
        page.wait_for_function("!document.querySelector('[data-motion-cta]').hasAttribute('data-revealed')")
    else:
        render_frames(page)
        assert count_sheen() == 0

    last.evaluate("element => element.scrollIntoView({block:'center',behavior:'instant'})")
    if not reduce:
        page.wait_for_function("window.motionProbe.css.filter(e => e.name === 'cta-sheen' && e.consultation).length === 2")
        page.wait_for_function("!document.querySelector('[data-motion-cta][data-revealed]')")
    else:
        render_frames(page)
        assert count_sheen() == 0
        page.emulate_media(reduced_motion='no-preference')
        render_frames(page)

    first.evaluate("element => element.scrollIntoView({block:'center',behavior:'instant'})")
    render_frames(page)
    assert count_sheen() == (0 if reduce else 2), '再訪または軽減設定の解除で自動演出が再生された'
    if not reduce and page.viewport_size['width'] >= 1024:
        first.hover()
        page.wait_for_function("window.motionProbe.css.filter(e => e.name === 'cta-sheen' && e.consultation).length === 3")
        page.mouse.move(0, 0)
        assert count_sheen() == 3


def in_reading_area(element):
    return element.evaluate("""element => {
      const rect = element.getBoundingClientRect();
      const header = document.querySelector('.site-header').getBoundingClientRect();
      const center = Math.min(rect.bottom - 2, Math.max(rect.top + 2, (rect.top + rect.bottom) / 2));
      return center >= header.bottom && center <= innerHeight;
    }""")


def check_navigation(page, origin, touch=False):
    page.goto(origin + "/services/", wait_until="load")
    services, activities, about = page.locator('.primary-nav .nav-group').all()
    trigger = services.locator('summary')
    panel = services.locator('.nav-panel')
    header_height = page.locator('.site-header').bounding_box()['height']
    expect(panel).to_be_hidden()

    if touch:
        trigger.tap()
    else:
        trigger.hover()
        expect(panel).to_be_visible()
        page.locator('main h1').hover()
        expect(panel).to_be_hidden()
        trigger.focus()
        page.keyboard.press('Enter')
    expect(panel).to_be_visible()
    assert sorted(panel.locator('a').evaluate_all("links => links.map(link => link.getAttribute('href'))")) == [
        '/ai-cost/', '/services/ai-adoption/', '/services/training/', '/services/workflows/',
    ]
    expect(panel.locator('a[href="/ai-cost/"]')).to_be_visible()
    assert page.locator('.site-header').bounding_box()['height'] == header_height
    bounds = panel.bounding_box()
    assert bounds['x'] >= 0 and bounds['x'] + bounds['width'] <= page.viewport_size['width']
    assert bounds['y'] >= trigger.bounding_box()['y'] + trigger.bounding_box()['height'] - 1
    assert bounds['y'] + bounds['height'] <= page.viewport_size['height'] + 1
    if touch:
        page.touchscreen.tap(5, int(bounds['y'] + 20))
        expect(panel).to_be_hidden()
        trigger.tap()
        about.locator('summary').tap()
    else:
        page.keyboard.press('Tab')
        wait_active_element(page, panel.locator('a').first)
        page.keyboard.press('Escape')
        expect(panel).to_be_hidden()
        wait_active_element(page, trigger)
        about.locator('summary').hover()
    expect(panel).to_be_hidden()
    expect(about.locator('.nav-panel')).to_be_visible()
    expect(about.locator('.nav-panel a[href="/about/profile/"]')).to_be_visible()
    tabs = len(page.context.pages)
    if touch:
        about.locator('.nav-panel a[href="/about/profile/"]').tap()
    else:
        about.locator('.nav-panel a[href="/about/profile/"]').click()
    expect(page).to_have_url(origin + '/about/profile/')
    assert len(page.context.pages) == tabs
    # ブラウザーで戻った後も同じタブで次のページを開ける。
    page.go_back(wait_until="load")
    expect(page).to_have_url(origin + '/services/')
    activities = page.locator('.primary-nav .nav-group').nth(1)
    if touch:
        activities.locator('summary').tap()
    else:
        activities.locator('summary').hover()
    expect(activities.locator('.nav-panel')).to_be_visible()
    expect(activities.locator('a[href="/works/hyogo-ai/"]')).to_be_visible()
    expect(activities.locator('a[href="/works/akashi-ai-lab/"]')).to_be_visible()
    if touch:
        activities.locator('a[href="/works/hyogo-ai/"]').tap()
    else:
        activities.locator('a[href="/works/hyogo-ai/"]').click()
    expect(page).to_have_url(origin + '/works/hyogo-ai/')
    assert len(page.context.pages) == tabs


def check_short_viewport(page, origin):
    page.goto(origin + "/", wait_until="load")
    page.keyboard.press("Tab")
    assert page.evaluate("document.activeElement.matches('.skip')")
    page.keyboard.press("Enter")
    assert page.evaluate("document.activeElement.id === 'main'")
    page.goto(origin + "/services/workflows/", wait_until="load")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator('.intro-actions a[href="#agreement"]').focus()
    page.keyboard.press("Enter")
    page.wait_for_function("location.hash === '#agreement'")
    assert in_reading_area(page.locator('#agreement')), "固定ヘッダーが料金見出しを遮っている"

    page.goto(origin + "/services/workflows/#faq-skills-harness-plugins", wait_until="load")
    question = page.locator('#faq-skills-harness-plugins')
    assert question.evaluate("element => element.open")
    assert in_reading_area(question.locator(':scope > summary')), "固定ヘッダーがFAQを遮っている"
    page.locator('.site-footer a[href="/faq/"]').focus()
    tabs = len(page.context.pages)
    page.keyboard.press("Enter")
    expect(page).to_have_url(origin + "/faq/")
    assert len(page.context.pages) == tabs
    # スマホの上部から1操作で質問へ。入力中は該当分野を開き、回答は選んだときに開く。
    page.goto(origin + "/")
    faq_link = page.locator('.site-header a[href="/faq/"]')
    expect(faq_link).to_be_in_viewport()
    faq_link.click()
    expect(page).to_have_url(origin + "/faq/")
    expect(faq_link).to_have_attribute("aria-current", "page")
    expect(page.locator('.faq-fold[open]')).to_have_count(0)
    query = page.locator('#faq-query')
    expect(page.locator('#faq-hint')).to_have_count(0)
    expect(page.locator('.question[open]')).to_have_count(0)
    first = page.locator('[data-top] details.question').first
    query.fill('研修')
    expect(first.locator('.question-text')).to_contain_text('研修')
    query.fill('いくら？')
    expect(first.locator('.question-text')).to_contain_text('研修')
    query.fill('オンラインで受講できますか')
    expect(first.locator('.question-text')).to_contain_text('研修')
    query.fill('初回相談 料金')
    expect(first.locator('.question-text')).to_contain_text('初回相談')
    query.fill('研修の費用を教えてください')
    expect(first.locator('.question-text')).to_contain_text('研修')
    first.locator('summary').focus()
    page.keyboard.press('Enter')
    suggestions = first.locator('[data-next] a')
    expect(suggestions.first).to_be_visible()
    assert 1 <= suggestions.count() <= 3
    source = first.get_attribute('id')
    target = suggestions.first.get_attribute('href')
    assert target.startswith('#faq-') and target != '#' + source
    value = query.input_value()
    order = page.locator('[data-top] details').evaluate_all('items => items.map(item => item.id)')
    previous_url = page.url
    suggestions.first.focus()
    page.keyboard.press('Enter')
    destination = page.locator(target)
    title = destination.locator(':scope > summary')
    expect(page).to_have_url(previous_url + target)
    expect(title).to_be_focused()
    expect(destination.locator('.faq-body')).to_be_visible()
    expect(page.locator('.question[open]')).to_have_count(1)
    expect(destination.locator('.faq-body')).to_have_count(1)
    assert not destination.locator('.answer details.question').count()
    page.wait_for_function('''selector => {
      const heading = document.querySelector(selector + ' > summary').getBoundingClientRect()
      const header = document.querySelector('.site-header').getBoundingClientRect()
      const outline = innerWidth < 1024 ? document.querySelector('[data-follow-mobile]').getBoundingClientRect() : header
      return heading.top >= Math.max(header.bottom, outline.bottom) && heading.bottom <= innerHeight
    }''', arg=target)
    expect(destination.locator(f'[data-next] a[href="#{source}"]')).to_have_count(0)
    expect(destination.locator(f'[data-next] a[href="{target}"]')).to_have_count(0)
    destination.locator('[data-back]').click()
    expect(page).to_have_url(previous_url)
    expect(first.locator('summary')).to_be_focused()
    expect(query).to_have_value(value)
    assert page.locator('[data-top] details').evaluate_all('items => items.map(item => item.id)') == order
    page.go_forward()
    expect(title).to_be_focused()
    page.go_back()
    expect(first.locator('summary')).to_be_focused()
    # 絞り込み中の目次。別タブで開く操作は元のページに影響せず、通常移動は戻ると元の順で開く。
    outline = page.locator('[data-follow-mobile] > details')
    outline.evaluate("el => el.open = true")
    link = outline.locator('a[href^="#faq-category-"]').first
    link.evaluate('''el => {
      const event = new MouseEvent('click', { ctrlKey: true, bubbles: true, cancelable: true })
      document.addEventListener('click', e => e.preventDefault(), { once: true })
      el.dispatchEvent(event)
    }''')
    expect(query).to_have_value(value)
    assert outline.evaluate('el => el.open')
    link.focus()
    page.keyboard.press('Enter')
    expect(query).to_have_value('')
    page.go_back()
    expect(query).to_have_value(value)
    expect(first.locator('summary')).to_be_visible()
    assert page.locator('[data-top] details').evaluate_all('items => items.map(item => item.id)') == order
    assert first.evaluate('q => q.open')
    # 起点を手で選び直したあともURL、戻る操作、リロードが同じ質問を指す。
    page.goto(origin + '/faq/#faq-readings-video')
    origin_question = page.locator('#faq-readings-video')
    expect(origin_question.locator('summary')).to_be_focused()
    for _ in range(2):
        origin_question.locator('[data-suggest]').first.click()
        expect(page.locator('.question[data-current]')).to_be_visible()
        if not origin_question.evaluate('el => el.open'):
            origin_question.locator('summary').click()
    page.locator('.question[data-current] [data-back]').click()
    expect(page).to_have_url(origin + '/faq/#faq-readings-video')
    expect(origin_question.locator('summary')).to_be_focused()
    page.reload()
    expect(origin_question.locator('summary')).to_be_focused()
    page.locator('[data-faq-clear]').click()
    query.fill("研修の費用はいくらですか？")
    hits = page.locator('details.question:not([hidden])')
    expect(hits.first.locator('summary')).to_be_visible()
    expect(hits.first.locator('.question-text')).to_contain_text("料金")
    expect(hits.first.locator('.question-text')).to_contain_text("研修")
    assert not page.locator('.question[open]').count()
    current_ids = page.locator('details.question').evaluate_all('items => items.map(item => item.id)')
    assert len(current_ids) == len(set(current_ids)), '検索中に質問のDOMが重複しました'
    expected = hits.count()
    expect(page.locator('[data-faq-result]')).to_contain_text(f"{expected}件／")
    query.fill("講習　値段")
    expect(hits).to_have_count(expected)
    query.fill("該当しない語句12345")
    expect(page.locator('[data-faq-empty]')).to_be_visible()
    expect(hits).to_have_count(0)
    page.locator('[data-faq-clear]').click()
    expect(page.locator('.faq-fold[open]')).to_have_count(0)
    expect(hits).to_have_count(page.locator('details.question').count())
    expect(query).to_be_focused()



def check_social_switch(page, origin):
    page.goto(origin + "/about/", wait_until="load")
    footer = page.locator('.footer-brand > .social-links')
    dock = page.locator('.social-dock')
    dock_links = dock.locator('[data-publication-channel]')
    footer_links = footer.locator('[data-publication-channel]')
    contact = dock.locator('[data-interest-link="dock_contact"]')
    guide = dock.locator('[data-sns-follow-prompt]')
    assert ''.join(guide.text_content().split()) == 'AI情報を発信中フォローお願いします'
    assert dock.get_attribute('aria-describedby') == guide.get_attribute('id')
    expect(dock_links.first).to_have_accessible_name('YouTubeのチャンネルを見る')
    destinations = lambda links: links.evaluate_all("items => items.map(link => link.href)")
    assert destinations(dock_links) == destinations(footer_links)
    audio = dock_links.nth(1)
    expect(audio).to_be_visible()
    expect(audio).to_have_attribute('href', 'https://stand.fm/channels/6749722769bc2015d047a194')
    expect(audio).to_have_accessible_name('stand.fmのチャンネルを聴く')
    expect(audio.locator('svg path')).to_have_count(1)
    expect(dock_links.first).to_be_visible()
    width, height = page.viewport_size['width'], page.viewport_size['height']
    if width >= 1200 and height >= 600:
        expect(guide).to_be_visible()
        expect(footer).to_be_hidden()
        expect(contact).to_be_hidden()
        assert dock_links.count() == dock.locator('[data-publication-channel]:visible').count()
        assert dock.evaluate("""element => {
          const box = element.getBoundingClientRect();
          const header = document.querySelector('.site-header').getBoundingClientRect();
          const guide = element.querySelector('[data-sns-follow-prompt]');
          const first = element.querySelector('[data-publication-channel]').getBoundingClientRect();
          const frame = document.querySelector('main.frame').getBoundingClientRect();
          return box.top >= header.bottom && box.bottom <= innerHeight && box.left >= frame.right
            && guide.scrollWidth <= guide.clientWidth + 1 && guide.getBoundingClientRect().bottom <= first.top
            && first.width >= 44 && first.height >= 44;
        }"""), 'SNS案内が本文またはアイコンと重なっています'
    else:
        expect(guide).to_be_hidden()
        expect(page.locator('.footer-social-guide')).to_contain_text('フォローやチャンネル登録をお願いします')
        # フッターの先頭が固定帯の背後にあっても、固定SNSを使い続けられる。
        footer.evaluate("""element => {
          const dockTop = document.querySelector('.social-dock').getBoundingClientRect().top;
          scrollTo({top: scrollY + element.getBoundingClientRect().top - dockTop - 10, behavior:'instant'});
        }""")
        page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
        expect(dock_links.first).to_be_visible()
        dock_links.first.focus()
        footer.evaluate("element => element.scrollIntoView({block:'center', behavior:'instant'})")
        expect(dock_links.first).to_be_hidden()
        expect(footer_links.first).to_be_focused()
        expect(footer_links.first).to_have_accessible_name('YouTubeのチャンネルを見る')
        expect(footer_links.first).to_be_in_viewport()
        expect(contact).to_be_visible()
        assert footer_links.count() == footer.locator('[data-publication-channel]:visible').count()
        if width == 375:
            page.set_viewport_size({"width": 1200, "height": 600})
            expect(footer).to_be_hidden()
            expect(contact).to_be_hidden()
            expect(dock_links.last).to_be_visible()
            expect(dock_links.first).to_be_focused()
            page.set_viewport_size({"width": width, "height": height})
            expect(contact).to_be_visible()
        page.evaluate("scrollTo({top: 0, behavior:'instant'})")
        expect(dock_links.first).to_be_visible()


def check_social_directory(page, origin):
    page.goto(origin + "/", wait_until="load")
    expect(page.locator('main .social-links .social-icon')).to_have_count(0)
    page.goto(origin + "/about/profile/", wait_until="load")
    directory = page.locator('section[aria-labelledby="public-profiles"] details')
    expect(directory).to_have_count(1)
    expect(directory.locator('.social-links')).to_be_hidden()
    directory.locator('summary').click()
    expect(directory.locator('.social-links')).to_be_visible()
    expect(page.locator('main .social-links .social-icon')).to_have_count(0)
    urls = directory.locator('[data-publication-channel]').evaluate_all("links => links.map(link => link.href)")
    primary_urls = page.locator('.social-dock [data-publication-channel]').evaluate_all("links => links.map(link => link.href)")
    assert len(set(urls)) == len(urls) and set(primary_urls) < set(urls), (urls, primary_urls)


def check_service_reading(page, origin):
    page.goto(origin + "/services/training/", wait_until="load")
    outline = page.locator('.page-outline > details')
    if not outline.evaluate("element => element.open"):
        outline.locator('summary').click()
    link = outline.locator('a[href="#cases"]')
    link.focus()
    page.keyboard.press('Enter')
    page.wait_for_function("location.hash === '#cases'")
    expect(link).to_have_attribute('aria-current', 'location')
    # 目次の現在位置を開閉時で共有。見出しの下、相談ボタンの上に表示する。
    if page.viewport_size['width'] >= 1024:
        current = page.locator('[data-outline-current]')
        expect(current).to_be_hidden()
        outline.locator(':scope > summary').click()
        for target in ('#deliverables', '#cases'):
            page.locator(target).evaluate("el => el.scrollIntoView({block:'start', behavior:'instant'})")
            expect(current).to_have_text(page.locator(target).text_content().strip())
            expect(current).to_be_in_viewport()
            assert current.evaluate('''el => {
              const hint = el.getBoundingClientRect()
              const box = el.closest('[data-page-outline]')
              const count = box.querySelector('.outline-count').getBoundingClientRect()
              const button = box.querySelector('.outline-consultation').getBoundingClientRect()
              return hint.top > count.bottom && hint.bottom < button.top && el.scrollWidth <= el.clientWidth
            }''')
        outline.locator(':scope > summary').click()
        expect(current).to_be_hidden()
        expect(link).to_have_attribute('aria-current', 'location')
        outline.locator(':scope > summary').click()
        expect(current).to_be_visible()
    # 本文と同じ列に固定した見出しが、スクロール中に文章を切り取らないこと。
    heading = page.locator('#cases')
    assert in_reading_area(heading)
    assert heading.evaluate("h => getComputedStyle(h).position === 'static' || getComputedStyle(h).position === 'relative'")
    page.evaluate("window.scrollBy({top: 180, behavior:'instant'})")
    assert heading.evaluate("h => h.getBoundingClientRect().bottom <= document.querySelector('.site-header').getBoundingClientRect().bottom")

    assert page.locator('.service-case').filter(has_text='方法').first.evaluate("""element => {
      const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
      let node;
      while ((node = walker.nextNode())) {
        const start = node.data.indexOf('方法');
        if (start < 0) continue;
        const range = document.createRange();
        range.setStart(node, start);
        range.setEnd(node, start + 2);
        return range.getClientRects().length === 1;
      }
      return false;
    }"""), '実践例で「方法」が語の途中で改行されています'


def check_bounded_heading(page, selector):
    heading = page.locator(selector).first
    heading.evaluate("element => element.closest('section').scrollIntoView({block:'start',behavior:'instant'})")
    scroll = heading.evaluate("""element => {
      const section = element.closest('section');
      const sectionRect = section.getBoundingClientRect();
      const rect = element.getBoundingClientRect();
      const top = parseFloat(getComputedStyle(element).top);
      const end = sectionRect.bottom + scrollY - parseFloat(getComputedStyle(section).paddingBottom) - rect.height - top;
      return {start: Math.max(scrollY + 1, rect.top + scrollY - top), end, top,
        sectionEnd: sectionRect.bottom + scrollY, sticky: getComputedStyle(element).position === 'sticky'};
    }""")
    assert scroll['sticky'] and scroll['end'] > scroll['start'], scroll
    page.evaluate("y => window.scrollTo({top:y,behavior:'instant'})", (scroll['start'] + scroll['end']) / 2)
    page.wait_for_function("""({selector, top}) => Math.abs(document.querySelector(selector).getBoundingClientRect().top - top) < 3""", arg={'selector': selector, 'top': scroll['top']})
    page.evaluate("y => window.scrollTo({top:y,behavior:'instant'})", scroll['sectionEnd'] + 20)
    page.wait_for_function("""selector => document.querySelector(selector).getBoundingClientRect().bottom <= document.querySelector('.site-header').getBoundingClientRect().bottom""", arg=selector)


def check_service_list_reading(page, origin):
    page.goto(origin + '/services/', wait_until='load')
    selector = '.service-entry .service-description' if page.viewport_size['width'] >= 1024 else '.service-entry .service-description h2'
    check_bounded_heading(page, selector)
    assert page.locator('#service-difference').evaluate("element => getComputedStyle(element).position !== 'sticky'"), '比較見出しが本文を覆っています'
    assert page.locator('.service-comparison tbody tr').count() == 3


def check_short_outline(page, origin):
    for route in ('/about/profile/', '/services/workflows/', '/works/practice/', '/articles/', '/contact/'):
        page.goto(origin + route, wait_until='load')
        page.wait_for_function("document.fonts.status === 'loaded'")
        outline = page.locator('[data-page-outline]')
        expect(outline).to_have_count(1)
        expect(outline.locator('details[open]')).to_have_count(0)
        if route != '/contact/':
            expect(outline.locator('[data-interest-link="outline_contact"]')).to_be_visible()
        outline.locator(':scope > details > summary').click()
        expect(outline.locator('nav')).to_be_visible()
        assert outline.evaluate('''element => {
          const box = element.getBoundingClientRect();
          const contact = element.querySelector('[data-interest-link="outline_contact"]');
          return box.bottom <= innerHeight + 1 && (!contact || contact.getBoundingClientRect().bottom <= box.bottom);
        }'''), f'高さ400pxの目次または相談案内が表示範囲から外れています: {route}'
        nav_last = outline.locator('nav a').last
        nav_last.focus()
        expect(nav_last).to_be_in_viewport()
        if route != '/contact/':
            expect(outline.locator('[data-interest-link="outline_contact"]')).to_be_in_viewport()


def check_numbered_flows(page, origin):
    routes = [(f'/services/{slug}/', 'section[aria-labelledby="approach"]') for slug in ('workflows', 'ai-adoption', 'training')]
    routes.extend([
        ('/contact/', 'section[aria-labelledby="consultation-flow"]'),
        ('/articles/parent-child-ai-game-workshop/', '.reading-body'),
    ])
    for route, parent in routes:
        page.goto(origin + route, wait_until='load')
        flow = page.locator(f'{parent} .service-flow.numbered')
        expect(flow).to_have_count(1)
        page.wait_for_function("document.fonts.status === 'loaded'")
        result = flow.evaluate("""element => {
          const steps = Array.from(element.querySelectorAll('.flow-steps > li'));
          return steps.map((step, index) => {
            const marker = step.querySelector('.flow-order');
            const card = step.querySelector('.flow-card').getBoundingClientRect();
            const circle = marker.getBoundingClientRect();
            const row = step.getBoundingClientRect();
            const connector = getComputedStyle(step, '::before');
            const arrow = getComputedStyle(step, '::after');
            const next = steps[index + 1]?.querySelector('.flow-order').getBoundingClientRect();
            const center = circle.left + circle.width / 2;
            const lineEnd = row.bottom - parseFloat(connector.bottom);
            return {
              number: Number(marker.textContent),
              cardFits: card.left >= circle.right && card.right <= row.right + 1,
              connected: next
                ? Math.abs(row.left + parseFloat(connector.left) - center) < 1
                  && Math.abs(row.left + parseFloat(arrow.left) - center) < 1
                  && Math.abs(next.left + next.width / 2 - center) < 1
                  && row.top + parseFloat(connector.top) >= circle.bottom
                  && lineEnd > circle.bottom && next.top - lineEnd > 0
                : connector.content === 'none' && arrow.content === 'none',
            };
          });
        }""")
        assert len(result) >= 2 and all(step['number'] == index and step['cardFits'] and step['connected']
                                        for index, step in enumerate(result, 1)), (route, result)
        if route == '/contact/':
            channels = page.locator('[data-contact-channel]').evaluate_all("""links => links.map(link => ({
              channel: link.dataset.contactChannel, href: link.getAttribute('href'),
              interest: link.dataset.interestLink, secondary: link.classList.contains('action-secondary')
            }))""")
            contact = json.loads((Path(__file__).resolve().parents[2] / 'site/src/data/site.json').read_text())['contact']
            expected = []
            if contact.get('formUrl'):
                expected = [{'channel': 'google-form', 'href': contact['formUrl'], 'interest': interest, 'secondary': False}
                            for interest in ('contact_form_intro', 'contact_form', 'contact_form_final')]
            assert channels == expected, channels


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:4378")
    parser.add_argument("--chrome", help="Chromeの実行ファイル")
    parser.add_argument("--output", type=Path, help="点検条件の記録先")
    args = parser.parse_args()
    origin = args.url.rstrip("/")
    if urlsplit(origin).scheme not in {"http", "https"}:
        parser.error("HTTPまたはHTTPSのURLを指定してください。")
    report = {"conditions": [], "auxiliary_checks": [], "routes": ["/", "/services/workflows/", "/articles/", "/faq/", "/works/", "/about/profile/"],
              "text_motion": []}
    with sync_playwright() as engine:
        browser = engine.chromium.launch(executable_path=args.chrome)

        def with_page(width, height, motion, check, touch=False, javascript=True):
            context = browser.new_context(viewport={"width": width, "height": height}, reduced_motion=motion, service_workers="block",
                                          has_touch=touch, java_script_enabled=javascript)
            try:
                context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin + "/") else route.abort())
                if javascript:
                    context.add_init_script(f"({PROBE})()")
                page = context.new_page()
                page.set_default_timeout(10000)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                check(page, origin)
                assert not errors, errors
            finally:
                context.close()

        try:
            for motion in ("no-preference", "reduce"):
                # 冒頭を短くしても最初の帯・件数がスクロールで入る高さで検査する。
                for width, height in ((1280, 600), (375, 812)):
                    def check(page, origin):
                        check_home(page, origin, motion == "reduce")
                        check_sections(page, origin, motion == "reduce")
                        check_consultation_sheen(page, origin, motion == "reduce")

                    with_page(width, height, motion, check)
                    report["conditions"].append({"width": width, "height": height, "motion": motion})
                    print(f"{width}px/{motion} 背景色、線、見出し、数値、写真の切り替え、ダイアログ、FAQを確認しました。", flush=True)
            with_page(1280, 600, "reduce", check_motion_changes)
            report["auxiliary_checks"].append("軽減設定の双方向変更・再演出の抑制")
            print("軽減設定の双方向変更・再演出の抑制を確認しました。", flush=True)
            original_text = {}
            with_page(1280, 760, "no-preference", lambda page, origin: check_text_contract(page, origin, report["text_motion"], original_text))
            # 大画面では初期表示に含まれるトップや活動ページの見出しも、小画面でスクロール演出を確認する。
            with_page(375, 568, "no-preference", lambda page, origin: check_text_contract(
                page, origin, report["text_motion"], original_text, ["/", "/works/akashi-ai-lab/", "/works/hyogo-ai/"]))
            observed = {(row["route"], heading) for row in report["text_motion"] for heading in row["revealed"]}
            assert observed == {(route, heading) for route, (_, reveals) in TEXT_MOTION.items() for heading in reveals}, observed
            with_page(375, 812, "reduce", lambda page, origin: check_text_without_javascript(page, origin, original_text), javascript=False)
            report["routes"] = sorted(original_text)
            report["auxiliary_checks"].append("全公開ページのテキスト演出指定・遅延読込・静的表示・JavaScript無効時の見出し")
            print(f"{len(original_text)}ページのテキスト演出指定と静的表示を確認しました。", flush=True)
            with_page(320, 568, "reduce", check_short_viewport)
            report["auxiliary_checks"].append("320×568pxの固定ナビ・キーボード操作・FAQ遷移")
            print("320×568pxの固定ナビ・キーボード操作・FAQ遷移を確認しました。", flush=True)
            for width, height in ((320, 568), (375, 812), (1199, 600), (1200, 599), (1200, 600), (1600, 900)):
                with_page(width, height, "reduce", check_social_switch)
            with_page(1600, 900, "reduce", check_social_directory)
            report["auxiliary_checks"].append("SNSの表示境界・フッターへのフォーカス移管・全アカウントの到達性")
            print("SNSの表示切替・フォーカス・全アカウントの到達性を確認しました。", flush=True)
            with_page(1280, 760, "reduce", check_navigation)
            with_page(320, 568, "reduce", lambda page, origin: check_navigation(page, origin, touch=True), touch=True)
            report["auxiliary_checks"].append("ヘッダーメニューのホバー・キーボード・タッチ操作")
            print("ヘッダーメニューのホバー・キーボード・タッチ操作を確認しました。", flush=True)
            with_page(1600, 900, "reduce", check_service_reading)
            with_page(375, 812, "reduce", check_service_reading)
            with_page(1280, 760, "reduce", check_service_list_reading)
            with_page(375, 812, "reduce", check_service_list_reading)
            report["auxiliary_checks"].append("サービス詳細の本文との重なり、一覧の見出し固定と解除、目次と改行")
            print("サービス詳細での本文の見え方、一覧での見出し固定と解除、目次の現在位置、改行を確認しました。", flush=True)
            with_page(1280, 400, "reduce", check_short_outline)
            report["auxiliary_checks"].append("高さ400pxの目次・無料相談・キーボードによる項目移動")
            print("高さ400pxのデスクトップで目次と無料相談の見え方を確認しました。", flush=True)
            for width, height in ((320, 568), (375, 812), (1280, 760), (1600, 900)):
                with_page(width, height, "reduce", check_numbered_flows)
            report["auxiliary_checks"].append("サービス・相談・読みものの番号付き工程図・矢印の整列・相談窓口の設定と優先順")
            print("サービス・相談・読みものの工程図の整列、Googleフォームを優先する相談窓口を確認しました。", flush=True)
        finally:
            browser.close()
            if args.output:
                args.output.mkdir(parents=True, exist_ok=True)
                (args.output / "animation-result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
