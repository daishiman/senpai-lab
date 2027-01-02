#!/usr/bin/env python3
"""静的ビルドの検索向け公開設定と、サイト内の参照先を検査する。"""

import argparse
import json
import os
import re
import sys
import unicodedata
from decimal import Decimal
from collections import Counter
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit, parse_qsl
from xml.etree import ElementTree


SITE_CONFIG = Path(__file__).resolve().parents[2] / "site" / "src" / "data" / "site.json"
PAGES_SOURCE = SITE_CONFIG.parent.parent / "pages"
INTEREST_CATALOG = SITE_CONFIG.with_name("interest.json")
ARTICLE_SOURCE = SITE_CONFIG.with_name("articles.ts")
WEEKLY_SOURCE = SITE_CONFIG.with_name("weekly-readings.json")
POLICY_CATALOG = SITE_CONFIG.with_name("policies.json")
SEARCH_INTENTS = SITE_CONFIG.with_name("search-intents.json")
SEO_OVERRIDES = SITE_CONFIG.with_name("seo-overrides.json")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "publishing"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plugins/senpai-lab-growth/scripts"))
from editorial_feedback import load_rules
from verify_deployed import BLOCKED_ROBOTS
from public_language import github_profile_or_repository, prohibited_terms, has_personal_revenue_goal

# 公開してよい所在地は市まで。
PUBLIC_ADDRESS = {"@type", "addressCountry", "addressRegion", "addressLocality"}
SITE_FAVICON = ("/apple-touch-icon.png", "image/png", "180x180")
# robots.txtで示す利用範囲。検索と回答時の参照だけを許可し、学習の許可は示さない。
ROBOTS_CONTENT_SIGNALS = ["ai-input=yes", "search=yes"]
# 検索・回答時の取得に使うクローラ。GPTBotなど学習専用のものは検索掲載に関わらないため含めない。
# googlebot宛ての指定は、全体向けのrobotsと同じ欄（Page.robots）で検査する。
SEARCH_CRAWLERS = {name.lower(): name for name in (
    "OAI-SearchBot", "ChatGPT-User", "Claude-SearchBot", "Claude-User", "Claude-Agent", "meta-webindexer", "meta-externalfetcher",
    "PerplexityBot", "Perplexity-User", "Bingbot", "Applebot",
)}

REQUIRED_PAGES = {
    "/", "/about/", "/about/approach/", "/about/profile/", "/articles/", "/contact/",
    "/faq/", "/news/", "/services/", "/works/",
    "/works/hyogo-ai/", "/works/akashi-ai-lab/", "/works/practice/", "/works/publishing/",
}


def policy_routes():
    return {policy["path"] for policy in json.loads(POLICY_CATALOG.read_text(encoding="utf-8"))}


def required_routes():
    # 新しい固定ページは公開ソースから検出し、既存ページの削除漏れも検査する。
    static_routes = set()
    for file in PAGES_SOURCE.rglob("*.astro"):
        parts = file.relative_to(PAGES_SOURCE).with_suffix("").parts
        if parts == ("404",) or any("[" in part for part in parts):
            continue
        if parts[-1] == "index":
            parts = parts[:-1]
        static_routes.add("/" + "/".join(parts) + "/" if parts else "/")
    config = json.loads(SITE_CONFIG.read_text(encoding="utf-8"))
    services = config.get("services") if isinstance(config, dict) else None
    if not isinstance(services, list) or not services or any(
        not isinstance(service, dict) or not isinstance(service.get("slug"), str) or not service["slug"]
        for service in services
    ):
        raise ValueError("サイト設定からサービスのスラッグを取得できません。")
    # articles.ts は getStaticPaths が利用する公開記事の正本。
    articles = [match[1] for match in re.findall(r"^\s*slug:\s*(['\"])([^'\"\r\n]+)\1\s*,", ARTICLE_SOURCE.read_text(encoding="utf-8"), re.MULTILINE)]
    weekly = json.loads(WEEKLY_SOURCE.read_text(encoding="utf-8"))
    articles.extend(item["slug"] for item in weekly if not item.get("target"))
    if not articles or len(set(articles)) != len(articles):
        raise ValueError("記事データから公開記事のスラッグを取得できません。")
    return REQUIRED_PAGES | static_routes | policy_routes() | {f"/services/{service['slug']}/" for service in services} | {f"/articles/{slug}/" for slug in articles}


def compact(text):
    return re.sub(r"\s+", "", text)


def recognition_privacy_issues(page):
    """認知経路を必須で尋ねるフォームの説明と、公開中の取り扱い方針を照合する。"""
    visible = compact("".join(page.main_text))
    required = ("当サイトを知った経路", "認知経路を個人を識別しない形で集計",
                "サイト・情報発信の改善", "回答原本や個人を識別できる情報を公開しません")
    issues = [f"/privacy/ 認知経路の取り扱い説明がありません。{text}" for text in required if text not in visible]
    if "当サイトを知った経路（任意）" in visible:
        issues.append("/privacy/ 認知経路が任意と書かれています。フォームでは必須です。")
    return issues


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.headings = 0
        self.heading_texts = []
        self._heading = None
        self.ids = []
        self.links = []
        self.canonicals = []
        self.rss_links = []
        self.article_dates = []
        self.robots = []
        # 個別クローラ宛ての指定。プレビュー全体の検索除外と取り違えないよう、robotsとは分ける。
        self.crawler_robots = []
        self.main_nosnippet = False
        self.descriptions = []
        self.titles = []
        self.measurement_ids = []
        self._svg_depth = 0
        self.social = {}
        self.entities = []
        self.assets = set()
        self.favicons = []
        self.interest_links = []
        self.interest_sections = []
        self.price_cards = []
        self.agreement_sections = {}
        self._agreement_section = None
        self._pricing_depth = 0
        self._price_card = None
        self._common_price_term = []
        self._reading_common_price_term = False
        self._structured_data = None
        self._title = None
        self.public_text = []
        self.main_text = []
        self.footer_links = []
        self.footer_text = []
        self.footer_interest_links = []
        self._main = False
        self._footer = False
        self.public_attributes = []
        self._non_text = None
        self._source_title = False
        self.source_titles = []
        self._source_title_parts = []
        self.fixed_footer = False
        # 常に見えるSNS欄（.social-dock）。通常フッターの外にあるか、どのリンクを載せているかを記録する。
        self.docks = []
        self._dock = None
        self._dock_depth = 0
        self.workflow_examples = []
        self.workflow_markup_invalid = False
        self._workflow_steps = None
        self._workflow_step = None
        self._workflow_description = False
        self._workflow_description_seen = False
        self.feed(html)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "svg":
            self._svg_depth += 1
        self.measurement_ids.extend(value for key, value in attributes if key == "data-analytics")
        if "fixed-footer" in attrs.get("class", "").split():
            self.fixed_footer = True
        if tag == "main":
            self._main = True
        if self._main and tag in ("span", "section", "div") and "data-nosnippet" in attrs:
            self.main_nosnippet = True
        if tag == "footer":
            self._footer = True
        if self._dock is not None and tag == self._dock["tag"]:
            self._dock_depth += 1
        elif self._dock is None and "social-dock" in attrs.get("class", "").split():
            self._dock = {"tag": tag, "in_footer": self._footer, "links": []}
            self._dock_depth = 0
        if "data-workflow-example" in attrs:
            if tag != "ol" or not self._main or self._workflow_steps is not None or "hidden" in attrs or attrs.get("aria-hidden") == "true":
                self.workflow_markup_invalid = True
            else:
                self._workflow_steps = []
        if "data-workflow-step" in attrs and (tag != "li" or self._workflow_steps is None):
            self.workflow_markup_invalid = True
        if tag == "li" and self._workflow_steps is not None:
            if self._workflow_step is not None or not attrs.get("data-workflow-step") or "hidden" in attrs or attrs.get("aria-hidden") == "true":
                self.workflow_markup_invalid = True
            else:
                self._workflow_step = (attrs["data-workflow-step"], [])
                self._workflow_description_seen = False
        if "data-workflow-description" in attrs:
            if tag != "p" or self._workflow_step is None or self._workflow_description_seen or "hidden" in attrs or attrs.get("aria-hidden") == "true":
                self.workflow_markup_invalid = True
            else:
                self._workflow_description_seen = True
                self._workflow_description = True
        if tag in ("style", "script"):
            self._non_text = tag
        self.public_attributes.extend(value for key, value in attrs.items()
                                      if key in {"alt", "aria-label", "aria-description", "placeholder", "title"} and value)
        if tag == "p" and "common-plan-term" in attrs.get("class", "").split():
            self._common_price_term = []
            self._reading_common_price_term = True
        if tag == "details" and self._main:
            if slug := attrs.get("data-contract-service"):
                self._agreement_section = (f"price:{slug}", [])
            elif attrs.get("data-faq-id") in {"adoption-price-and-duration", "included-workflow-support"}:
                self._agreement_section = (attrs["data-faq-id"], [])
        if tag == "ul" and (self._pricing_depth or "service-pricing" in attrs.get("class", "").split()):
            self._pricing_depth += 1
        if self._pricing_depth == 1 and tag == "li":
            self._price_card = []
        if attrs.get("id"):
            self.ids.append(attrs["id"])
        if tag == "h1":
            self.headings += 1
            self._heading = []
        if tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])
            # 外部一次資料の正式タイトルは引用原文として保持する。本文、見出し、属性は従来の検査対象。
            self._source_title = bool(attrs.get("data-source-id") and "data-source-title" in attrs
                                      and attrs["href"].startswith("https://"))
            if self._source_title:
                self._source_title_parts = []
            if self._footer:
                self.footer_links.append(attrs["href"])
                if attrs.get("data-interest-link"):
                    self.footer_interest_links.append((attrs["href"], attrs["data-interest-link"]))
            if self._dock is not None:
                self._dock["links"].append((attrs["href"], attrs.get("data-interest-link"), attrs.get("data-publication-channel")))
        if tag in {"script", "img", "source", "video", "audio", "track", "iframe", "embed"}:
            self.assets.update(attrs[key] for key in ("src", "data-src", "poster") if attrs.get(key))
        if tag == "object" and attrs.get("data"):
            self.assets.add(attrs["data"])
        if tag == "link" and set(attrs.get("rel", "").lower().split()) & {"stylesheet", "modulepreload", "preload", "icon", "manifest", "apple-touch-icon"} and attrs.get("href"):
            self.assets.add(attrs["href"])
        if tag == "link" and "icon" in attrs.get("rel", "").lower().split():
            self.favicons.append((attrs.get("href"), attrs.get("type"), attrs.get("sizes")))
        if tag in {"img", "source"}:
            for key in ("srcset", "data-srcset"):
                self.assets.update(part.strip().split()[0] for part in attrs.get(key, "").split(",") if part.strip())
        if "data-interest-link" in attrs:
            self.interest_links.append((tag, attrs.get("href"), attrs["data-interest-link"]))
        if "data-interest-section" in attrs:
            self.interest_sections.append(attrs["data-interest-section"])
        if tag == "link" and "canonical" in attrs.get("rel", "").lower().split():
            self.canonicals.append(attrs.get("href"))
        if tag == "link" and attrs.get("type") == "application/rss+xml" and "alternate" in attrs.get("rel", "").lower().split():
            self.rss_links.append(attrs.get("href"))
        if tag == "time" and self._main and "data-article-date" in attrs:
            self.article_dates.append((attrs["data-article-date"], attrs.get("datetime")))
        if tag == "meta":
            name = attrs.get("name", "").lower()
            prop = attrs.get("property", "").lower()
            if name in {"robots", "googlebot"}:
                self.robots.extend(attrs.get("content", "").lower().replace(",", " ").split())
            if name in SEARCH_CRAWLERS:
                self.crawler_robots.append((SEARCH_CRAWLERS[name], attrs.get("content") or ""))
            if name in {"description", "keywords", "author", "twitter:title", "twitter:description", "twitter:image:alt"} or prop in {"og:title", "og:description", "og:image:alt"}:
                self.public_attributes.append(attrs.get("content", ""))
            if name == "description":
                self.descriptions.append((attrs.get("content") or "").strip())
            if prop.startswith("og:") or name == "twitter:card":
                self.social.setdefault(prop or name, []).append(attrs.get("content", "").strip())
            if prop == "og:image" and attrs.get("content"):
                self.assets.add(attrs["content"].strip())
        if tag == "title" and not self._svg_depth:
            self._title = []
        if tag == "script" and attrs.get("type") == "application/ld+json":
            self._structured_data = []

    def handle_data(self, data):
        if self._non_text is None:
            if self._source_title:
                self._source_title_parts.append(data)
            else:
                self.public_text.append(data)
            if self._main:
                self.main_text.append(data)
            if self._footer:
                self.footer_text.append(data)
            if self._workflow_step is not None and self._workflow_description:
                self._workflow_step[1].append(data)
        if self._heading is not None:
            self._heading.append(data)
        if self._agreement_section is not None and self._non_text is None:
            self._agreement_section[1].append(data)
        if self._price_card is not None:
            self._price_card.append(data)
        if self._reading_common_price_term:
            self._common_price_term.append(data)
        if self._structured_data is not None:
            self._structured_data.append(data)
        if self._title is not None:
            self._title.append(data)

    def handle_endtag(self, tag):
        if tag == "svg" and self._svg_depth:
            self._svg_depth -= 1
        if tag == "a":
            if self._source_title:
                self.source_titles.append("".join(self._source_title_parts))
            self._source_title = False
        if tag == "p" and self._workflow_description:
            self._workflow_description = False
        if tag == "li" and self._workflow_step is not None:
            if not self._workflow_description_seen or self._workflow_description:
                self.workflow_markup_invalid = True
            kind, text = self._workflow_step
            self._workflow_steps.append((kind, "".join(text)))
            self._workflow_step = None
            self._workflow_description = False
        if tag == "ol" and self._workflow_steps is not None:
            if self._workflow_step is not None:
                self.workflow_markup_invalid = True
                self._workflow_step = None
            self.workflow_examples.append(self._workflow_steps)
            self._workflow_steps = None
        if tag == self._non_text:
            self._non_text = None
        if tag == "main":
            self._main = False
        if tag == "footer":
            self._footer = False
        if self._dock is not None and tag == self._dock["tag"]:
            if self._dock_depth:
                self._dock_depth -= 1
            else:
                self.docks.append(self._dock)
                self._dock = None
        if tag == "h1" and self._heading is not None:
            self.heading_texts.append(compact("".join(self._heading)))
            self._heading = None
        if tag == "details" and self._agreement_section is not None:
            key, text = self._agreement_section
            self.agreement_sections.setdefault(key, []).append(compact("".join(text)))
            self._agreement_section = None
        if tag == "p" and self._reading_common_price_term:
            self._reading_common_price_term = False
        if tag == "li" and self._pricing_depth == 1 and self._price_card is not None:
            self.price_cards.append(compact("".join(self._price_card + self._common_price_term)))
            self._price_card = None
        if tag == "ul" and self._pricing_depth:
            self._pricing_depth -= 1
            if self._pricing_depth == 0:
                self._common_price_term = []
        if tag == "title" and self._title is not None:
            self.titles.append("".join(self._title).strip())
            self._title = None
        if tag == "script" and self._structured_data is not None:
            self.entities.append(json.loads("".join(self._structured_data)))
            self._structured_data = None


def verify_public_page(page, route, origin):
    issues = []
    canonical = origin + route
    expected = {
        "og:url": [canonical],
        "og:title": page.titles,
        "og:description": page.descriptions,
        "og:locale": ["ja_JP"],
    }
    for key, values in expected.items():
        if page.social.get(key) != values:
            issues.append(f"{route} {key} がHTMLの内容と一致していません。")
    for key in ("og:image", "og:image:alt", "og:image:width", "og:image:height"):
        values = page.social.get(key, [])
        if len(values) != 1 or not values[0]:
            issues.append(f"{route} {key} を1件設定してください。")
    for image in page.social.get("og:image", []):
        if not image.startswith(origin + "/"):
            issues.append(f"{route} 共有画像が同一オリジンにありません。")

    types = {entity.get("@type") for entity in page.entities if isinstance(entity, dict)}
    nested = route.strip("/").count("/") == 1
    if route.startswith("/articles/") and nested:
        expected_type = "Article"
    elif route.startswith("/services/") and nested:
        expected_type = "Service"
    else:
        expected_type = {"/": "WebSite", "/about/": "AboutPage", "/about/profile/": "ProfilePage", "/services/": "CollectionPage",
                         "/contact/": "ContactPage"}.get(route, "WebPage")
    if expected_type in ("WebPage", "ContactPage"):
        bodies = [item for item in page.entities if isinstance(item, dict)
                  and item.get("@type") not in (None, "BreadcrumbList", "FAQPage") and item.get("url") == canonical]
        if not bodies:
            issues.append(f"{route} 正規URLに対応するページ本体の構造化データがありません。")
        if any(item.get("@type") in ("WebPage", "ContactPage") and [item.get("description")] != page.descriptions
               for item in bodies):
            issues.append(f"{route} ページ本体の説明がHTMLと一致しません。")
    elif expected_type not in types:
        issues.append(f"{route} {expected_type} の構造化データがありません。")
    if route == "/":
        issues.extend(site_name_issues(page, origin))
    if any(set(address) - PUBLIC_ADDRESS for address in entities_of(page.entities, "PostalAddress")):
        issues.append(f"{route} 所在地の構造化データは市までにしてください。番地・郵便番号・建物名は公開しません。")
    if expected_type == "Article":
        issues.extend(article_citation_issues(page, route))
        issues.extend(article_identity_issues(page, route, origin))
    if nested:
        breadcrumbs = next((item.get("itemListElement", []) for item in page.entities
                            if isinstance(item, dict) and item.get("@type") == "BreadcrumbList"), [])
        if not isinstance(breadcrumbs, list) or any(not isinstance(item, dict) for item in breadcrumbs):
            breadcrumbs = []
        parent = route.rsplit("/", 2)[0] + "/"
        if [item.get("item") for item in breadcrumbs] != [origin + "/", origin + parent, canonical]:
            issues.append(f"{route} パンくずリストの階層を確認してください。")
        if [item.get("position") for item in breadcrumbs] != [1, 2, 3] or parent not in page.links:
            issues.append(f"{route} パンくずリストの順番とページ内のリンクを確認してください。")
    return issues


def site_name_issues(page, origin):
    """検索結果に出すサイト名を、トップページの構造化データと共有情報でそろえる。"""
    config = json.loads(SITE_CONFIG.read_text(encoding="utf-8"))
    website = next((item for item in page.entities if isinstance(item, dict) and item.get("@type") == "WebSite"), {})
    actual = (website.get("name"), website.get("alternateName"), website.get("url"), page.social.get("og:site_name"))
    expected = (config["searchName"], [config["brand"], urlsplit(origin).hostname], origin + "/", [config["searchName"]])
    return [] if actual == expected else ["/ 検索結果に出すサイト名が、構造化データと共有情報でそろっていません。"]


def entities_of(value, kind):
    """構造化データの入れ子をたどり、指定した種類をすべて返す。"""
    if isinstance(value, list):
        return [found for item in value for found in entities_of(item, kind)]
    if not isinstance(value, dict):
        return []
    return ([value] if value.get("@type") == kind else []) + entities_of(list(value.values()), kind)


def article_citation_issues(page, route):
    """記事の構造化データの出典を、実際に読める公開リンクと照合する。"""
    article = next((item for item in page.entities if isinstance(item, dict) and item.get("@type") == "Article"), {})
    citations = article.get("citation")
    if not isinstance(citations, list) or not citations or any(
        not isinstance(url, str) or not url.startswith("https://") for url in citations
    ):
        return [f"{route} 記事の公開出典を構造化データに指定してください。"]
    if len(set(citations)) != len(citations) or any(url not in page.links for url in citations):
        return [f"{route} 記事の出典に重複、または本文のリンクとの不一致があります。"]
    return []


def article_identity_issues(page, route, origin):
    """記事の構造化データが、自分の正規URLと代表紹介ページの本人だけを指しているか確認する。"""
    articles = [item for item in page.entities if isinstance(item, dict) and item.get("@type") == "Article"]
    if not articles:
        return []  # Articleの欠落はverify_public_pageが報告する。
    if len(articles) != 1:
        return [f"{route} Articleの構造化データを1件にしてください。"]
    issues = []
    if articles[0].get("mainEntityOfPage") != origin + route:
        issues.append(f"{route} 記事の構造化データのURLが正規URLと一致していません。")
    profile = origin + "/about/profile/"
    expected = {"@type": "Person", "@id": profile + "#person", "url": profile,
                "name": json.loads(SITE_CONFIG.read_text(encoding="utf-8"))["profile"]["name"]}
    for key, label in (("author", "著者"), ("publisher", "発行者")):
        actual = articles[0].get(key)
        if not isinstance(actual, dict) or any(actual.get(field) != value for field, value in expected.items()):
            issues.append(f"{route} 記事の{label}が代表紹介の人物情報と一致していません。")
    return issues


def article_entity(page):
    return next((item for item in page.entities if isinstance(item, dict) and item.get("@type") == "Article"), None)


def valid_article_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def article_lastmod(page):
    article = article_entity(page)
    if article is None:
        return None
    published = article.get("datePublished")
    modified = article.get("dateModified")
    if ("datePublished" in article and not valid_article_date(published)
            or "dateModified" in article and (not valid_article_date(modified) or not published or modified < published)):
        raise ValueError("公開日・更新日が正しい暦日または順序になっていません。")
    expected = []
    if published:
        expected.append(("published", published))
    if modified and modified != published:
        expected.append(("modified", modified))
    if page.article_dates != expected:
        raise ValueError("記事本文と構造化データの公開日・更新日が一致していません。")
    return modified or published


def structured_text(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key not in {"@id", "@type", "@context", "url", "sameAs", "item", "image", "logo", "identifier"}:
                yield from structured_text(item)
            elif isinstance(item, (dict, list)):
                yield from structured_text(item)
    elif isinstance(value, list):
        for item in value:
            yield from structured_text(item)
    elif isinstance(value, str) and not value.startswith(("https://", "http://", "/")):
        yield value


def structured_links(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from structured_links(item)
    elif isinstance(value, list):
        for item in value:
            yield from structured_links(item)
    elif isinstance(value, str) and github_profile_or_repository(value):
        yield value


def public_language_issues(page, route):
    values = ["".join(page.public_text), *page.public_attributes]
    for entity in page.entities:
        values.extend(structured_text(entity))
    found = sorted({term for value in values for term in prohibited_terms(value)})
    issues = [f"{route} 公開文章に掲載しない語句があります。{', '.join(found)}"] if found else []
    if any(has_personal_revenue_goal(title) for title in page.source_titles):
        issues.append(f"{route} 公開出典の題名に個人的な売上・収入の金額目標があります。")
    if any(github_profile_or_repository(link) for link in page.links) or any(link for entity in page.entities for link in structured_links(entity)):
        issues.append(f"{route} 公開しないGitHubプロフィール・リポジトリへのリンクがあります。")
    if page.fixed_footer:
        issues.append(f"{route} 固定フッターの帯が残っています。")
    return issues


def identified_entities(value):
    """構造化データの入れ子をたどり、@idを持つ項目をすべて返す。"""
    if isinstance(value, list):
        return [found for item in value for found in identified_entities(item)]
    if not isinstance(value, dict):
        return []
    return ([value] if "@id" in value else []) + identified_entities(list(value.values()))


def structured_identity_issues(pages, brand):
    """同じ@idが全ページで同じ名前・URLを指し、屋号が設定と一致することを確かめる。"""
    known, described, referenced = {}, set(), {}
    for route, page in pages.items():
        for entity in identified_entities(page.entities):
            referenced.setdefault(entity["@id"], route)
            if set(entity) - {"@id", "@type", "@context"}:
                described.add(entity["@id"])
            for key in ("name", "url"):
                if key in entity:
                    known.setdefault((entity["@id"], key), set()).add(entity[key])
    issues = [f"構造化データの{identity}の{key}がページによって違います。" for (identity, key), values in known.items() if len(values) > 1]
    issues.extend(f"{route} 構造化データの{identity}を説明する項目がどのページにもありません。"
                  for identity, route in referenced.items() if identity not in described)
    issues.extend(f"{route} 構造化データの屋号を、サイトの設定と一致させてください。" for route, page in pages.items()
                  if any(item.get("name") != brand for item in entities_of(page.entities, "Brand")))
    return issues


def workflow_description_issues(page, route):
    """議事録作成から関係者への通知、次の作業までつながる説明を確認する。"""
    visible = compact("".join(page.main_text))
    if route == "/":
        requirements = (("人材不足", "人手不足"), ("時間不足",), ("業務改善",), ("仕組み",),
                        ("確認",), ("判断",), ("共有",), ("次の仕事", "次の作業"))
        if not all(any(word in visible for word in group) for group in requirements):
            return [f"{route} 人材不足・時間不足と、次の仕事までつながる業務改善を説明してください。"]
        return []
    requirements = (("議事録",), ("メール", "メッセージ"), ("関係者", "参加者", "メンバー", "担当者"),
                    ("次の作業", "次のアクション", "次の対応", "次にやること", "タスク"))
    if not all(any(word in visible for word in group) for group in requirements):
        return [f"{route} 議事録作成・関係者への通知・次の作業までの業務自動化を説明してください。"]
    return []


WORKFLOW_PHASES = ("trigger", "process", "handoff", "followup")
WORKFLOW_PHASES_WITH_CONFIRMATION = ("trigger", "process", "confirm", "handoff", "followup")


def workflow_example_issues(page, route, service):
    """業務例ごとに、起点から次工程・追跡までの正本と順序リストの表示を照合する。"""
    examples = service.get("examples", [])
    if not isinstance(examples, list) or len(examples) < 3:
        return [f"{route} 主力サービスには3件以上の業務自動化の想定例が必要です。"]

    expected = []
    for example in examples:
        if not isinstance(example, dict):
            return [f"{route} 業務自動化の想定例の定義を確認してください。"]
        steps = example.get("steps", [])
        if not isinstance(steps, list) or any(not isinstance(step, dict) or not isinstance(step.get("text"), str) or not step["text"].strip() for step in steps):
            return [f"{route} 業務自動化の想定例に工程がありません。"]
        kinds = tuple(step.get("kind") for step in steps)
        if kinds not in (WORKFLOW_PHASES, WORKFLOW_PHASES_WITH_CONFIRMATION):
            return [f"{route} 業務自動化の工程は起点・処理・（確認）・連携・追跡の順にしてください。"]
        expected.append([(step["kind"], compact(step["text"])) for step in steps])
        if not isinstance(example.get("description"), str) or "想定例" not in example["description"]:
            return [f"{route} 業務自動化の説明が想定例であることを明記してください。"]

    actual = [[(kind, compact(text)) for kind, text in steps] for steps in page.workflow_examples]
    issues = []
    if page.workflow_markup_invalid or page._workflow_steps is not None or actual != expected:
        issues.append(f"{route} 業務自動化の想定例・工程の順序・表示内容が正本と一致していません。")

    visible = compact("".join(page.main_text))
    position = 0
    for example in examples:
        for text in (example.get("title", ""), example.get("description", "")):
            if not isinstance(text, str) or not text.strip() or (start := visible.find(compact(text), position)) == -1:
                issues.append(f"{route} 業務自動化の想定例の見出し・説明・順序を確認してください。")
                break
            position = start + len(compact(text))
    scope = service.get("agreement", {}).get("scopeNote", "")
    if not isinstance(scope, str) or not scope.strip() or compact(scope) not in visible:
        issues.append(f"{route} 顧客ごとの連携条件・権限・業務内容に合わせる説明を確認してください。")
    return issues


def footer_content_issues(page, route, workflow_principle=None, policies=()):
    if not {"/faq/", "/privacy/", "/contact/", *policies}.issubset(page.footer_links) or ("/contact/", "footer_contact") not in page.footer_interest_links:
        return [f"{route} 通常フッターのFAQ・運営方針・相談リンクと計測を確認してください。"]
    if workflow_principle and compact(workflow_principle) not in compact("".join(page.footer_text)):
        return [f"{route} 次の業務につなげる共通の支援方針が表示されていません。"]
    return []


def peatix_group_url(href):
    """Peatixのグループページ（https://<グループ>.peatix.com/）だけを受け付ける。"""
    target = urlsplit(href)
    host = target.hostname or ""
    return (target.scheme == "https" and host.endswith(".peatix.com") and host.count(".") == 2
            and not target.username and target.port is None and target.path in ("", "/") and not target.query)


def profile_link_matches(href, configured, channel):
    """表示用YouTubeパラメータを含めて、設定されたアカウントと照合する。"""
    if channel != 'youtube':
        return href == configured
    if not href or not configured:
        return False
    target, source = urlsplit(href), urlsplit(configured)
    actual = parse_qsl(target.query, keep_blank_values=True)
    expected = parse_qsl(source.query, keep_blank_values=True)
    return (target._replace(query='') == source._replace(query='')
            and [value for key, value in actual if key == 'openExternalBrowser'] == ['1']
            and [pair for pair in actual if pair[0] != 'openExternalBrowser']
            == [pair for pair in expected if pair[0] != 'openExternalBrowser'])


def dock_content_issues(page, route, profiles):
    """常に見えるSNS欄が通常フッターの外に1つだけあり、正本のSNSと相談だけを載せているか確認する。"""
    if len(page.docks) != 1 or page.docks[0]["in_footer"] or page._dock is not None:
        return [f"{route} 常に見えるSNS欄を通常フッターの外に1つ置いてください。"]
    expected = {profile["id"]: profile["url"] for profile in profiles}
    links = page.docks[0]["links"]
    contact = [link for link in links if link[1] is not None]
    social = [(href, channel) for href, key, channel in links if key is None]
    channels = [channel for _, channel in social]
    valid = all(profile_link_matches(href, expected.get(channel), channel) or channel == "peatix" and peatix_group_url(href) for href, channel in social)
    if (contact != [("/contact/", "dock_contact", None)] or not valid
            or sorted(channels) != sorted([*expected, "peatix"])):
        return [f"{route} SNS欄のリンクがサイト設定のSNS・Peatix・相談と一致していません。"]
    return []


def page_issues(page, route, origin, catalog):
    issues = public_language_issues(page, route)
    duplicate_ids = [key for key, count in Counter(page.ids).items() if count > 1]
    if page.headings != 1 or len(page.titles) != 1 or not all(page.titles) or len(page.descriptions) != 1 or not all(page.descriptions):
        issues.append(f"{route} タイトル・主見出し・ページ説明を各1件設定してください。")
    if duplicate_ids:
        issues.append(f"{route} IDが重複しています。{', '.join(duplicate_ids)}")
    article_section = re.compile(re.escape(catalog["articleSectionPrefix"]) + r"[1-9][0-9]*")
    for tag, href, key in page.interest_links:
        if tag != "a" or not href or key not in catalog["links"]:
            issues.append(f"{route} 計測リンクの識別子またはリンク先が未定義です。{key}")
    for key in page.interest_sections:
        if key not in catalog["sections"] and not (key and article_section.fullmatch(key)):
            issues.append(f"{route} 計測セクションの識別子が未定義です。{key}")
    if origin:
        if page.main_nosnippet or BLOCKED_ROBOTS.search(" ".join(page.robots)):
            issues.append(f"{route} 検索掲載・スニペットを抑止する指定があります。")
        if blocked := sorted({name for name, content in page.crawler_robots if BLOCKED_ROBOTS.search(content)}):
            issues.append(f"{route} {', '.join(blocked)}宛てに検索掲載・スニペットを抑止する指定があります。")
        if page.canonicals != [origin + route]:
            issues.append(f"{route} 本番の正規URLが一致していません。")
        issues.extend(verify_public_page(page, route, origin))
    elif "noindex" not in page.robots or page.canonicals or page.entities or page.social:
        issues.append(f"{route} プレビューの検索除外と公開用データを確認してください。")
    return issues


def same_origin_reference(origin, route, reference):
    """同一オリジンの相対・絶対参照を共通形式にそろえる。"""
    base = origin or "https://preview.invalid"
    target = urlsplit(urljoin(base + route, reference))
    source = urlsplit(base)
    if (target.scheme == source.scheme and target.hostname == source.hostname and not target.username
            and (target.port or 443) == (source.port or 443)):
        return target._replace(netloc=source.netloc)
    return None


def link_issues(pages, origin, file_exists):
    issues = []
    for route, page in pages.items():
        for link in page.links:
            target = same_origin_reference(origin, route, link)
            if target is None:
                continue
            path = unquote(target.path)
            if path in pages:
                if target.fragment and unquote(target.fragment) not in pages[path].ids:
                    issues.append(f"{route} リンク先のIDが見つかりません。{link}")
            elif not file_exists(target):
                issues.append(f"{route} リンク先が見つかりません。{link}")
    return issues


def yen_amounts(text):
    """半角・全角、カンマ、万円表記を同じ金額にする。"""
    values = set()
    normalized = unicodedata.normalize('NFKC', text)
    number = r'[0-9][0-9,]*(?:\.[0-9]+)?'
    units = {'万': 10000, '千': 1000, '百': 100, '十': 10, '': 1}
    # 単位付きの数は最大4個まで通し、最後の数には単位なしを許容する。
    pattern = rf'(?<![\d.,])(?:{number}\s*[万千百十]\s*){{0,4}}(?:{number}\s*)?円'
    for match in re.finditer(pattern, normalized):
        tokens = re.findall(rf'({number})\s*([万千百十]?)', match[0])
        if tokens:
            values.add(sum(Decimal(num.replace(',', '')) * units[unit] for num, unit in tokens))
    for match in re.finditer(rf'[¥]\s*({number})', normalized):
        values.add(Decimal(match[1].replace(',', '')))
    return values


def required_price_text(price):
    """正本の金額・単位・税区分・最低期間を実際の表示文と照合する。"""
    amount = price["amount"]
    unit = {"month": "／月", "two-hours": "／2時間", "project": "／案件"}[price["unit"]]
    tax = price["tax"]
    text = [price["name"], f"{amount:,}円〜{unit}"]
    if tax == "exclusive":
        text.append("（税抜）")
    elif tax == "included":
        text.append("（税込）")
    else:
        text.append("税の扱いは見積もり時にご案内")
    if price.get("unit") == "month" and (standard := price.get("standardMonths")):
        text.extend([f"標準支援期間{standard}か月", f"標準{standard}か月分の支援料は{amount * standard:,}円"])
    if months := price.get("minimumMonths"):
        text.append(f"最低契約期間{months}か月")
    return [compact(item) for item in text]


def service_offer_issues(page, route, prices):
    """公開本文と同じ現行プランだけを構造化データに掲載する。"""
    entities = [entity for entity in page.entities if isinstance(entity, dict) and entity.get("@type") == "Service"]
    if len(entities) != 1:
        return [f"{route} Serviceの構造化データが一意に確認できません。"]
    offers = entities[0].get("offers", [])
    if not isinstance(offers, list) or len(offers) != len(prices):
        return [f"{route} Offerの件数が現行料金の正本と一致していません。"]
    units = {"month": "月", "two-hours": "2時間", "project": "案件"}
    for offer, price in zip(offers, prices):
        expected = {"@type": "UnitPriceSpecification", "minPrice": price["amount"],
                    "priceCurrency": "JPY", "valueAddedTaxIncluded": price["tax"] == "included",
                    "unitText": units[price["unit"]]}
        if (not isinstance(offer, dict) or offer.get("@type") != "Offer" or offer.get("name") != price["name"]
                or offer.get("priceSpecification") != expected):
            return [f"{route} Offerの名称・価格・単位・税区分が正本と一致していません。"]
        if price.get("minimumMonths") and f"最低契約期間{price['minimumMonths']}か月" not in compact(str(offer.get("description", ""))):
            return [f"{route} Offerの最低契約期間が正本と一致していません。"]
    return []


def monthly_agreement_issues(pages, services, *, require_offers=True):
    """月額の両支援で共通の契約条件を公開本文・FAQ・Offerに反映する。"""
    agreements = {service["slug"]: service.get("agreement", {}) for service in services
                  if service["slug"] in {"ai-adoption", "workflows"}}
    if len(agreements) != 2:
        return []  # サービスの必須URL・正本の検査は別途行う。
    adoption = agreements["ai-adoption"]
    workflow = agreements["workflows"]
    conditions = adoption.get("conditions", [])
    scope = adoption.get("scopeNote", "")
    if (not conditions or not scope or conditions != workflow.get("conditions")
            or scope != workflow.get("scopeNote")):
        return ["月額の両支援で契約条件・契約前後の進め方・別途費用の正本が一致していません。"]
    if not all(any(term in item for item in conditions) for term in
               ("月2回の打ち合わせ", "打ち合わせ以外の日もメッセージで対応", "操作手順書", "共有")):
        return ["本人が確認した月額の契約条件（打ち合わせ・メッセージ対応・資料共有）が不足しています。"]
    if not all(term in scope for term in ("契約前", "契約後", "共有できる範囲", "AI", "外部サービス", "追加費用", "権限", "別途")):
        return ["契約前後の情報確認と利用条件・別途費用の説明が不足しています。"]
    expected = [compact(text) for text in (*conditions, scope)]
    issues = []
    price_keys = ("price:ai-adoption", "price:workflows")
    faq_keys = ("adoption-price-and-duration", "included-workflow-support")
    required_sections = {
        "/services/ai-adoption/": (price_keys[0], faq_keys[0]),
        "/services/workflows/": (price_keys[1], faq_keys[1]),
        "/services/": price_keys, "/contact/": price_keys, "/faq/": faq_keys,
    }
    for route, sections in required_sections.items():
        if route not in pages:
            continue
        page = pages[route]
        for section in sections:
            actual = page.agreement_sections.get(section, [])
            if len(actual) != 1 or any(text not in actual[0] for text in expected):
                issues.append(f"{route} 契約条件が該当する料金欄・FAQと一致していません。{section}")
        if require_offers and route in {"/services/ai-adoption/", "/services/workflows/"}:
            offers = [offer for entity in page.entities if isinstance(entity, dict) and entity.get("@type") == "Service"
                      for offer in entity.get("offers", []) if isinstance(offer, dict)]
            if not offers or any(any(text not in compact(offer.get("description", "")) for text in expected) for offer in offers):
                issues.append(f"{route} Offerに共通の契約条件が反映されていません。")
            faq = [text for entity in page.entities if isinstance(entity, dict) and entity.get("@type") == "FAQPage"
                   for text in structured_text(entity)]
            if not any(all(text in compact(answer) for text in expected) for answer in faq):
                issues.append(f"{route} FAQの構造化データに共通の契約条件が反映されていません。")
    return issues


def service_content_issues(pages, services, usage_fee_note=None, initial_consultation=None, *, require_offers=True, operation_support=None):
    issues = monthly_agreement_issues(pages, services, require_offers=require_offers)
    all_prices = [price for service in services for price in service.get("prices", [])]
    expected_prices = {"/services/": all_prices, "/contact/": all_prices}
    for service in services:
        route = f"/services/{service['slug']}/"
        expected_prices[route] = service.get("prices", [])
        delivery_note = service.get("agreement", {}).get("deliveryNote")
        if delivery_note:
            for target in (route, "/services/", "/contact/", "/faq/"):
                if target in pages and compact(delivery_note) not in compact("".join(pages[target].main_text)):
                    issues.append(f"{target} 研修の開催条件・別途出張費が事業情報の正本と一致していません。")
        # 2サービスの提供範囲は比較表・サービス説明・FAQで同じ正本を用いる。
        if service.get("comparison"):
            guide = compact(service["guideDescription"])
            for target in (route, "/", "/about/", "/services/", "/faq/"):
                if target in pages and guide not in compact("".join(pages[target].main_text)):
                    issues.append(f"{target} {service['slug']} の支援範囲が事業情報の正本と一致していません。")
            if route in pages and compact(service["description"]) not in compact("".join(pages[route].main_text)):
                issues.append(f"{route} サービスの提供範囲の説明が正本と一致していません。")
            if route in pages and require_offers and not any(
                entity.get("@type") == "Service" and compact(service["description"]) in compact(entity.get("description", ""))
                for entity in pages[route].entities if isinstance(entity, dict)
            ):
                issues.append(f"{route} 構造化データのサービス提供範囲が正本と一致していません。")
        if route in pages:
            if require_offers:
                issues.extend(service_offer_issues(pages[route], route, service.get("prices", [])))
            required = {"scenarios", "support", "approach", "deliverables", "cases", "agreement", "related"}
            if missing := sorted(required.difference(pages[route].ids)):
                issues.append(f"{route} サービス詳細の必須項目がありません。{', '.join(missing)}")
            if "/contact/" not in pages[route].links:
                issues.append(f"{route} 相談窓口へのリンクがありません。")
            expected_heading = compact(service["headline"])
            if pages[route].heading_texts != [expected_heading]:
                issues.append(f"{route} サービスの主見出しが正本と一致していません。")
            if "#cases" not in pages[route].links:
                issues.append(f"{route} 実践例・公開資料への案内がありません。")
    for route, prices in expected_prices.items():
        if route not in pages:
            continue  # 必須URL検査が報告する。
        cards = pages[route].price_cards.copy()
        for price in prices:
            expected = required_price_text(price)
            match = next((card for card in cards if all(part in card for part in expected)
                          and len(re.findall(r"\d[\d,]*円〜", card)) == 1), None)
            if match is None:
                issues.append(f"{route} 料金・契約期間の表示が正本と一致していません。{price['name']}")
            else:
                cards.remove(match)
        if cards:
            issues.append(f"{route} 正本に対応しない料金表示があります。")
    # このサービス・相談・FAQの案内に掲載する価格は現行公開価格と照合する。
    approved_amounts = {price["amount"] for price in all_prices}
    approved_amounts.update(price["amount"] * price["standardMonths"] for price in all_prices
                            if price.get("unit") == "month" and price.get("standardMonths"))
    if operation_support:
        approved_amounts.add(operation_support["amount"])
        required = [f'{operation_support["amount"]:,}円', operation_support["extra"]]
        for route in ("/services/", "/contact/", "/services/ai-adoption/", "/services/workflows/", "/faq/"):
            if route in pages:
                content = compact("".join(pages[route].main_text))
                if any(compact(term) not in content for term in required):
                    issues.append(f"{route} 運用支援の目安額または追加開発の見積もり条件が正本と一致していません。")
    for route in {*expected_prices, "/faq/"}:
        if route not in pages or not approved_amounts:
            continue
        page = pages[route]
        prose = "".join(page.main_text)
        metadata = " ".join(value for entity in page.entities for value in structured_text(entity))
        if yen_amounts(prose + "\n" + metadata) - approved_amounts:
            issues.append(f"{route} 現行プランに対応しない料金の記述があります。")
    if usage_fee_note:
        required_routes = {route for route, prices in expected_prices.items() if prices} | {"/faq/"}
        for route, page in pages.items():
            text = compact("".join(page.main_text))
            if route in required_routes and compact(usage_fee_note) not in text:
                issues.append(f"{route} お客様が契約するAIの別途利用料の案内がありません。")
            if "AI導入にかかるAI利用料" in text:
                issues.append(f"{route} 訂正前のAI利用料の案内が残っています。")
    if initial_consultation:
        for target in ("/contact/", "/faq/"):
            if target in pages and compact(initial_consultation) not in compact("".join(pages[target].main_text)):
                issues.append(f"{target} 初回無料相談の案内を確認してください。")
        for route, page in pages.items():
            metadata = " ".join(value for entity in page.entities for value in structured_text(entity))
            public = compact("".join(page.main_text) + " ".join(page.descriptions) + metadata)
            if "交通費もいただきません" in public or re.search(r"初回[^。！？]{0,40}(?:交通費|出張費)[^。！？]{0,20}(?:無料|不要|いただきません|かかりません)", public):
                issues.append(f"{route} 初回相談の交通費を個別に強調する旧案内が残っています。")
    return issues


def robots_issues(content, origin):
    directives = []
    for line in content.splitlines():
        key, separator, value = line.split("#", 1)[0].partition(":")
        if separator:
            directives.append((key.strip().lower(), value.strip()))
    access = [(key, value) for key, value in directives if key in {"user-agent", "allow", "disallow"}]
    public_rules = {("allow", "/"), ("disallow", "/admin"), ("disallow", "/api")}
    if (not access or access[0] != ("user-agent", "*")
            or len(access) != 4 or set(access[1:]) != public_rules):
        return ["robots.txtのアクセス指定を確認してください。"]
    issues = []
    sitemaps = [value for key, value in directives if key == "sitemap"]
    if sitemaps != ([f"{origin}/sitemap.xml"] if origin else []):
        issues.append("robots.txtのサイトマップ指定が公開モードと一致していません。")
    # 同じ内容でも行や値が重なれば、読み手によって解釈が変わるため不合格とする。
    signals = [sorted(part.strip().lower() for part in value.split(",")) for key, value in directives if key == "content-signal"]
    if signals != ([ROBOTS_CONTENT_SIGNALS] if origin else []):
        issues.append("robots.txtのContent-signalは、本番ではsearch=yes, ai-input=yesの1行だけ、プレビューでは指定なしにしてください。")
    return issues


def manual_sitemap_dates(updates):
    dates = {}
    for update in updates:
        path, day, reason = (update.get(key) for key in ("path", "date", "reason"))
        if (not isinstance(path, str) or not path.startswith("/") or not path.endswith("/")
                or not valid_article_date(day) or not isinstance(reason, str) or not reason.strip()):
            raise ValueError(f"公開ページの変更記録を確認してください。{path}")
        dates[path] = max(day, dates.get(path, day))
    return dates


def sitemap_entries(content):
    root = ElementTree.fromstring(content)
    if root.tag.split("}")[-1] != "urlset":
        raise ValueError("サイトマップのルート要素がurlsetではありません。")
    entries = {}
    for entry in root:
        locations = entry.findall("{*}loc")
        if entry.tag.split("}")[-1] != "url" or len(locations) != 1 or not (locations[0].text or "").strip():
            raise ValueError("サイトマップのURL要素に不備があります。")
        url = locations[0].text.strip()
        if url in entries:
            raise ValueError("サイトマップのURLが重複しています。")
        dates = entry.findall("{*}lastmod")
        if len(dates) > 1 or dates and not valid_article_date(dates[0].text):
            raise ValueError("サイトマップのlastmodが正しい暦日になっていません。")
        entries[url] = dates[0].text if dates else None
    return entries


def sitemap_urls(content):
    return list(sitemap_entries(content))


def public_sitemap_routes(urls, origin):
    """公開サイトマップから同一オリジンの正規ページだけを抽出する。"""
    routes = set()
    for url in urls:
        if not url.startswith(origin + "/"):
            raise ValueError("サイトマップのURLが公開オリジンと一致しません。")
        route = url.removeprefix(origin)
        parsed = urlsplit(route)
        path = unquote(parsed.path)
        if (route != parsed.path or not route.endswith("/") or parsed.netloc
                or "//" in path or "\\" in path or any(part in {".", ".."} for part in path.split("/"))
                or path.startswith(("/admin", "/api")) or path == "/404/"):
            raise ValueError("サイトマップに公開対象外または正規形式でないURLがあります。")
        routes.add(route)
    return routes


def llms_issues(content, origin, routes):
    """AI向けの参照先とビルドした全公開ページの正規URLを照合する。"""
    if not origin:
        return [] if content.strip() == "確認用プレビュー" else ["プレビューのllms.txtに公開情報があります。"]
    links = re.findall(r"(?m)^- \[[^\]]+\]\(([^)\s]+)\)", content)
    available = {origin + route for route in routes}
    if len(links) != len(set(links)) or set(links) != available:
        return ["llms.txtの正規URLに欠落・重複・公開ページとの不一致があります。"]
    return []


def feed_issues(dist, origin, pages):
    """公開記事の本文・構造化データ・RSS入口・RSS項目を照合する。"""
    feed = dist / "rss.xml"
    expected_links = [f"{origin}/rss.xml"] if origin else []
    issues = [f"{route} RSSの案内先が公開モードと一致していません。"
              for route, page in pages.items() if page.rss_links != expected_links]
    if not origin:
        return issues + (["プレビューに公開RSSがあります。"] if feed.exists() else [])
    try:
        root = ElementTree.fromstring(feed.read_bytes())
    except (OSError, ElementTree.ParseError) as error:
        return issues + [f"公開RSSを読み込めません。{error}"]
    channels = root.findall("channel")
    if root.tag != "rss" or root.get("version") != "2.0" or len(channels) != 1:
        return issues + ["RSS 2.0のチャンネルを1件設定してください。"]
    channel = channels[0]
    self_links = channel.findall("{http://www.w3.org/2005/Atom}link")
    if (channel.findtext("link") != origin + "/articles/" or not channel.findtext("title")
            or not channel.findtext("description") or len(self_links) != 1
            or self_links[0].attrib != {"href": expected_links[0], "rel": "self", "type": "application/rss+xml"}):
        issues.append("RSSチャンネルの参照先または説明が不正です。")
    expected = {origin + route: article_entity(page) for route, page in pages.items()
                if re.fullmatch(r"/articles/[^/]+/", route)}
    urls = []
    for item in channel.findall("item"):
        url = item.findtext("link")
        urls.append(url)
        article = expected.get(url)
        guid = item.findall("guid")
        title = item.findtext("title")
        description = item.findtext("description")
        if (article is None or not title or title != article.get("headline")
                or not description or description != article.get("description") or len(guid) != 1
                or guid[0].text != url or guid[0].get("isPermaLink") != "true"
                or item.findall("pubDate")):
            issues.append(f"RSS項目が公開記事の記載と一致していません。{url}")
        elif pages[url.removeprefix(origin)].heading_texts != [compact(title)]:
            issues.append(f"RSS項目と読みものの主見出しが一致していません。{url}")
    if len(urls) != len(set(urls)) or set(urls) != set(expected):
        issues.append("RSSのURLに公開記事との不一致・欠落・重複があります。")
    return issues


def verify(dist, origin, expected_routes=("/",), *, measurement_id=None):
    pages = {}
    emitted_routes = set()
    failures = []
    catalog = json.loads(INTEREST_CATALOG.read_text(encoding="utf-8"))
    for file in sorted(dist.rglob("index.html")):
        route = "/" + file.relative_to(dist).as_posix().removesuffix("index.html")
        emitted_routes.add(route)
        try:
            page = Page(file.read_text(encoding="utf-8"))
        except ValueError as error:
            failures.append(f"{route} 構造化データのJSONを読めません。{error}")
            continue

        pages[route] = page
        failures.extend(page_issues(page, route, origin, catalog))
        if origin and measurement_id and page.measurement_ids != [measurement_id]:
            failures.append(f"{route} GA4の指定測定IDをdata-analyticsに1件だけ設定してください。")

    if "/" not in emitted_routes:
        failures.append("トップの静的HTMLが見つかりません。先にサイトをビルドしてください。")
    for route in sorted(set(expected_routes).difference(emitted_routes, {"/"})):
        failures.append(f"{route} 必須ページの静的HTMLが見つかりません。")
    for field, label in (("titles", "タイトル"), ("descriptions", "説明（meta description）")):
        values = Counter(value for page in pages.values() for value in getattr(page, field) if value)
        for value, count in values.items():
            if count > 1:
                failures.append(f"ページの{label}が重複しています。{value}")
    try:
        overrides = json.loads(SEO_OVERRIDES.read_text(encoding="utf-8"))
        if not isinstance(overrides, dict):
            raise ValueError
    except (OSError, ValueError):
        failures.append("seo-overrides.jsonのパス一覧を読み込めません。")
    else:
        for route in sorted(overrides.keys() - emitted_routes):
            failures.append(f"seo-overrides.jsonに未知のパスがあります。{route}")

    def file_exists(target):
        file = (dist / unquote(target.path).lstrip("/")).resolve()
        return file.is_relative_to(dist.resolve()) and file.is_file()
    failures.extend(link_issues(pages, origin, file_exists))
    policies = set(expected_routes) & policy_routes()
    if "/privacy/" in policies and "/privacy/" in pages:
        failures.extend(recognition_privacy_issues(pages["/privacy/"]))
    if {"/services/", "/contact/"}.issubset(expected_routes):
        config = json.loads(SITE_CONFIG.read_text(encoding="utf-8"))
        load_rules(Path(__file__).resolve().parents[2], "site")
        failures.extend(service_content_issues(pages, config["services"], config["toolPolicy"]["usageFeeNote"], config["contact"]["initialConsultation"], require_offers=bool(origin), operation_support=config["operationSupport"]))
        failures.extend(structured_identity_issues(pages, config["brand"]))
        for route, page in pages.items():
            if page.favicons != [SITE_FAVICON]:
                failures.append(f"{route} 180×180の共通ファビコンを1件指定してください。")
            failures.extend(footer_content_issues(page, route, config["workflowPrinciple"], policies))
            failures.extend(dock_content_issues(page, route, config["profile"]["profiles"]))
        for route in ("/", "/services/workflows/"):
            if route in pages:
                failures.extend(workflow_description_issues(pages[route], route))
        workflow_route = "/services/workflows/"
        if workflow_route in pages:
            workflow = next(service for service in config["services"] if service["slug"] == "workflows")
            failures.extend(workflow_example_issues(pages[workflow_route], workflow_route, workflow))
    for route, page in pages.items():
        for reference in page.assets:
            target = same_origin_reference(origin, route, reference)
            if target is not None and not file_exists(target):
                failures.append(f"{route} 資産が静的出力にありません。{reference}")

    robots = dist / "robots.txt"
    sitemap = dist / "sitemap.xml"
    if not robots.is_file() or not sitemap.is_file():
        return failures + ["robots.txtとサイトマップをビルドに含めてください。"], len(pages)
    failures.extend(robots_issues(robots.read_text(encoding="utf-8"), origin))
    if "/articles/" in expected_routes:
        llms = dist / "llms.txt"
        if llms.is_file():
            failures.extend(llms_issues(llms.read_text(encoding="utf-8"), origin, pages))
        else:
            failures.append("llms.txtをビルドに含めてください。")
        failures.extend(feed_issues(dist, origin, pages))

    try:
        entries = sitemap_entries(sitemap.read_bytes())
    except (ElementTree.ParseError, ValueError) as error:
        failures.append(f"サイトマップを読み込めません。{error}")
    else:
        expected = [origin + route for route in pages] if origin else []
        if sorted(entries) != sorted(expected):
            failures.append("サイトマップのURLと静的HTMLの出力が一致していません。")
        if origin:
            manual_dates = manual_sitemap_dates(json.loads(SEARCH_INTENTS.read_text(encoding="utf-8")).get("manualPageUpdates", []))
            for route, page in pages.items():
                try:
                    actual_date = article_lastmod(page)
                    manual_date = manual_dates.get(route)
                    if actual_date and manual_date and manual_date > actual_date:
                        raise ValueError("記事の更新日と公開変更記録が一致していません。")
                    actual_date = actual_date or manual_date
                except ValueError as error:
                    failures.append(f"{route} {error}")
                else:
                    if entries.get(origin + route) != actual_date:
                        failures.append(f"{route} サイトマップのlastmodが確認済みの公開日・更新日と一致していません。")

    return failures, len(pages)


def not_found_issues(dist, origin):
    """存在しないURLの案内ページと、配信元のpages.devだけを検索対象から外す設定を確かめる。"""
    issues = []
    try:
        page = Page((dist / "404.html").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # 404.htmlが無いと、Cloudflare Pagesは存在しないURLにもトップページをHTTP 200で返す。
        return ["404.htmlがありません。存在しないURLがトップページとして扱われます。"]
    if page.robots != ["noindex"] or page.canonicals:
        issues.append("404.htmlは検索対象から外し、正規URLを持たせないでください。")
    if page.measurement_ids:
        issues.append("404.htmlにアクセス計測を入れないでください。入力されたURLがそのまま計測先へ送られます。")
    if not origin:
        return issues
    rules, target = {}, None
    headers = dist / "_headers"
    for line in headers.read_text(encoding="utf-8").splitlines() if headers.is_file() else []:
        if line.strip() and not line[0].isspace():
            target = line.strip()
        elif line.strip().lower().startswith("x-robots-tag:"):
            rules[target] = line.split(":", 1)[1].strip()
    aliases = ("https://:project.pages.dev/*", "https://:version.:project.pages.dev/*")
    if any(rules.get(alias) != "noindex" for alias in aliases):
        issues.append("_headersにpages.devのnoindexがありません。公開ページが別ドメインでも検索対象になります。")
    if set(rules) - {*aliases, "/content-journey.json", "/build-info.json"}:
        issues.append("_headersが公開ページを検索対象から外しています。")
    return issues


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dist", type=Path, default=Path("site/dist"))
    cli.add_argument("--ga4-measurement-id", "--measurement-id", dest="measurement_id",
                      help="本番HTMLのGA4測定ID。省略時はGA4_MEASUREMENT_IDを使用します。")
    cli.add_argument("--origin", help="本番ビルドのHTTPSオリジン。省略時はプレビューを検査します。")
    args = cli.parse_args()
    if args.origin:
        parsed = urlsplit(args.origin)
        if parsed.scheme != "https" or not parsed.hostname or args.origin != f"https://{parsed.netloc}":
            cli.error("本番オリジンは末尾スラッシュなしのHTTPS URLを指定してください。")
    try:
        expected_routes = required_routes()
    except (OSError, ValueError) as error:
        cli.exit(1, f"必須ページを検査するためのサイト設定を確認してください。{error}\n")
    measurement_id = None
    if args.origin:
        measurement_id = args.measurement_id or os.getenv("GA4_MEASUREMENT_ID")
        if measurement_id and not re.fullmatch(r"G-[A-Z0-9]+", measurement_id):
            cli.error("GA4測定IDはG-に続く英大文字と数字で指定してください。")
    issues, count = verify(args.dist, args.origin, expected_routes, measurement_id=measurement_id)
    issues += not_found_issues(args.dist, args.origin)
    if issues:
        print("\n".join(issues), file=sys.stderr)
        return 1
    mode = "本番設定" if args.origin else "プレビュー設定"
    measurement = "GA4測定ID照合済み" if measurement_id else "GA4測定ID未照合"
    print(f"{mode}の{count}ページを検査しました。検索・共有メタ・構造化データ・公開文章・サイトマップ・RSS・内部リンク・サービス構成と料金表示は正常です。{measurement}。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
