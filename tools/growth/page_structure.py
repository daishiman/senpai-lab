"""公開ページのタイトル・見出し・構造化データなどを、AIを使わず同じ基準で取り出す。"""

import json
import re
from urllib.parse import urljoin, urlsplit

from public_source import (HTML_TYPES, MIN_TEXT, PageStyles, PageText, SourceUnavailable, body_text, decoded_text, fetch_body,
                           page_rules, request, tidy)


HEADINGS = ('h1', 'h2', 'h3')
TEXT_LIMIT = 200
DATE = re.compile(r'(?:19|20)\d\d-\d\d-\d\d')
UPDATED = re.compile(r'(?:最終)?更新日?\s*[:：]?\s*((?:20)\d\d)\s*[年./-]\s*(\d{1,2})\s*[月./-]\s*(\d{1,2})')


class PageOutline(PageText):
    """表示される本文に加え、検索エンジンへ渡しているタグと、見出し・表・画像・リンクの構成を数える。"""

    def __init__(self, base, rules=None):
        super().__init__(rules)
        self.base, self.host = base, urlsplit(base).hostname
        self.meta, self.canonical, self.lang, self.title = {}, '', '', []
        self.headings, self.heading, self.schemas, self.schema = [], None, [], None
        self.counts = dict.fromkeys(('tables', 'images', 'images_without_alt', 'internal_links', 'external_links', 'forms', 'videos'), 0)
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        values = {key: value or '' for key, value in attrs}
        if tag == 'html':
            self.lang = values.get('lang', '')
        elif tag == 'title' and not self.hidden:
            self.in_title = not self.title
        elif tag == 'meta':
            name = (values.get('name') or values.get('property') or '').lower()
            if name in ('description', 'robots', 'og:title', 'og:description'):
                self.meta.setdefault(name, values.get('content', '').strip())
        elif tag == 'link' and 'canonical' in values.get('rel', '').lower().split():
            self.canonical = self.canonical or urljoin(self.base, values.get('href', ''))
        elif tag == 'script' and values.get('type', '').strip().lower() == 'application/ld+json':
            self.schema = []
        super().handle_starttag(tag, attrs)
        if self.hidden:
            return
        if tag in HEADINGS:
            self.heading = (tag, [])
        elif tag == 'img':
            self.counts['images'] += 1
            # 飾りの画像は alt="" が正しい書き方なので、指定そのものがない画像だけを数える。
            self.counts['images_without_alt'] += 'alt' not in values
            if self.heading:
                self.heading[1].append(values.get('alt', ''))
        elif tag == 'table':
            self.counts['tables'] += 1
        elif tag == 'form':
            self.counts['forms'] += 1
        elif tag == 'video' or tag == 'iframe' and re.search(r'youtube|vimeo', values.get('src', '')):
            self.counts['videos'] += 1
        elif tag == 'a' and values.get('href', '').strip():
            target = urlsplit(urljoin(self.base, values['href'].strip()))
            if target.scheme in ('http', 'https'):
                self.counts['internal_links' if target.hostname == self.host else 'external_links'] += 1

    def handle_endtag(self, tag):
        if tag == 'script' and self.schema is not None:
            self.schemas.append(''.join(self.schema))
            self.schema = None
        if tag == 'title':
            self.in_title = False
        if self.heading and tag == self.heading[0]:
            text = ' '.join(''.join(self.heading[1]).split())
            if text and not self.hidden:
                self.headings.append({'level': int(tag[1]), 'text': text[:TEXT_LIMIT]})
            self.heading = None
        super().handle_endtag(tag)

    def handle_data(self, data):
        if self.schema is not None:
            self.schema.append(data)
        if self.in_title:
            self.title.append(data)
        elif self.heading and not self.hidden:
            self.heading[1].append(data)
        super().handle_data(data)


def schema_facts(blocks):
    """構造化データの種類と日付だけを取り出す。書式が壊れたものは、検索エンジンにも読めないため数だけ残す。"""
    types, dates, broken = set(), {}, 0
    waiting = []
    for block in blocks:
        try:
            waiting.append(json.loads(block, strict=False))
        except (ValueError, RecursionError):
            broken += 1
    while waiting:
        value = waiting.pop()
        if isinstance(value, list):
            waiting.extend(value)
        elif isinstance(value, dict):
            found = value.get('@type')
            types.update(str(name).rsplit('/', 1)[-1] for name in (found if isinstance(found, list) else [found]) if name)
            for key in ('datePublished', 'dateModified'):
                if match := DATE.match(str(value.get(key, ''))):
                    dates[key] = max(dates.get(key, ''), match[0])
            waiting.extend(value.values())
    return sorted(types), dates, broken


def outline(url, body, charset=None):
    """1ページの構造。読み取れない項目は空のまま残し、「ない」と断定しない理由は本文の量で判断できるようにする。"""
    markup = decoded_text(body, charset)
    try:
        styles = PageStyles()
        styles.feed(markup)
        page = PageOutline(url, page_rules('\n'.join(styles.parts)))
        page.feed(markup)
        page.close()
    except AssertionError as error:
        raise SourceUnavailable('ページの構造を読み取れません') from error
    text = tidy(''.join(page.parts))
    types, dates, broken = schema_facts(page.schemas)
    updated = max(('-'.join((year, month.zfill(2), day.zfill(2))) for year, month, day in UPDATED.findall(text)), default='')
    return {'title': ' '.join(''.join(page.title).split())[:TEXT_LIMIT], 'description': page.meta.get('description', '')[:400],
            'robots': page.meta.get('robots', ''), 'canonical': page.canonical, 'lang': page.lang,
            'headings': page.headings, 'heading_counts': {tag: sum(row['level'] == int(tag[1]) for row in page.headings) for tag in HEADINGS},
            'schema_types': types, 'schema_broken': broken, 'published': dates.get('datePublished', ''),
            'updated': max(dates.get('dateModified', ''), updated), 'text_length': len(re.sub(r'\s', '', text)), **page.counts}


def fetch_page(url, permitted=None, *, send=request, devtools=None):
    """本文と構造を1回の取得で返す。PDFなどタグのない形式では、構造を None とする。"""
    final, kind, charset, body = fetch_body(url, permitted, send=send)
    text = body_text(kind, charset, body)
    if len(text) < MIN_TEXT:
        raise SourceUnavailable('ページから本文を取り出せません')
    structure = outline(final, body, charset) if kind in HTML_TYPES else None
    if devtools and structure:
        structure['devtools'] = devtools(decoded_text(body, charset))
    return {'url': final, 'text': text, 'outline': structure}
