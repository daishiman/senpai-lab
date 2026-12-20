#!/usr/bin/env python3
"""公開HTMLと公開済み動画の文字起こし・note本文を独立レビュー用に棚卸しする。"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from reconcile import post_key, title_key
from refresh import collect_posts, publication_profiles
from weekly_readings import read_note_source
from source_identity import checked_video, studio_records, transcript_candidates
from monitor_common import write_json

VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}
BLOCK = {'article', 'div', 'dl', 'dt', 'dd', 'h1', 'h2', 'h3', 'h4', 'p', 'section', 'li', 'summary', 'time', 'br'}
IGNORE = {'script', 'style', 'noscript', 'template'}
CONTEXT_CLASSES = {'question', 'activity-record', 'topic-section', 'agreement'}
SOURCE_CLASSES = {'compact-evidence', 'video-link-card'}


def normalized(text):
    return ' '.join(text.split())


@dataclass
class Node:
    tag: str
    attrs: dict = field(default_factory=dict)
    parent: Node | None = field(default=None, repr=False)
    children: list = field(default_factory=list)

    @property
    def classes(self):
        return set(self.attrs.get('class', '').split())

    def nodes(self):
        yield self
        for child in self.children:
            if isinstance(child, Node):
                yield from child.nodes()

    def ancestors(self):
        current = self.parent
        while current:
            yield current
            current = current.parent

    def content(self, omit_sources=False):
        if self.tag in IGNORE or (omit_sources and (self.classes & SOURCE_CLASSES or self.attrs.get('aria-label') == '関連する発信・出典')):
            return ''
        text = ''.join(child.content(omit_sources) if isinstance(child, Node) else child for child in self.children)
        return f' {text} ' if self.tag in BLOCK else text


class Page(HTMLParser):
    def __init__(self, markup):
        super().__init__(convert_charrefs=True)
        self.root = Node('root')
        self.stack = [self.root]
        self.feed(markup)
        self.close()

    def handle_starttag(self, tag, attrs):
        parent = self.stack[-1]
        node = Node(tag, dict(attrs), parent)
        parent.children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for idx in range(len(self.stack) - 1, 0, -1):
            if self.stack[idx].tag == tag:
                del self.stack[idx:]
                break

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def identify(url):
    parsed = urlsplit(url)
    host = parsed.hostname
    if parsed.scheme != 'https' or host not in {'www.youtube.com', 'youtube.com', 'youtu.be', 'note.com'}:
        return None
    identifier = post_key(url)
    if identifier:
        medium, key = identifier.split(':', 1)
        canonical = f'https://www.youtube.com/watch?v={key}' if medium == 'youtube' else f'https://note.com{key}'
        return identifier, medium, canonical
    medium = 'note' if host == 'note.com' else 'youtube'
    canonical = parsed._replace(query='', fragment='').geturl().rstrip('/')
    return f'account:{canonical}', medium, canonical


def nearest_heading(context, ancestors):
    for node in (context, *ancestors):
        headings = [n for n in node.nodes() if n.tag in {'h1', 'h2', 'h3', 'h4', 'summary'}]
        if headings:
            return normalized(headings[0].content())
    return ''


def related_page_context(context):
    """記事末尾等にまとめた出典には、その直前までの主張も添える。"""
    main = next((node for node in context.ancestors() if node.tag == 'main'), None)
    if not main:
        return ''
    parts = []
    for node in main.nodes():
        if node is context:
            break
        if node.tag == 'h1' or (node.tag == 'section' and not any(parent.tag == 'section' for parent in node.ancestors())):
            parts.append(normalized(node.content(omit_sources=True)))
    return '\n'.join(part for part in parts if part)


def link_context(anchor, identifier):
    ancestors = list(anchor.ancestors())
    title = next((normalized(node.content()) for node in anchor.nodes() if node.classes & {'video-title', 'note-title'}), None)
    published = next((node.attrs.get('datetime') for node in anchor.nodes() if node.tag == 'time'), None)
    if identifier.startswith('account:'):
        kind, context = 'navigation', anchor
    elif title and published and not anchor.attrs.get('data-source-id'):
        kind, context = 'listing', anchor
    else:
        kind = 'evidence'
        # FAQ、活動記録、テーマ・合意内容を優先し、その次に出典を含む節全体を照合する。
        context = next((node for node in ancestors if node.classes & CONTEXT_CLASSES), None)
        if context is None:
            related = next((node for node in ancestors if 'related-sources' in node.classes), None)
            tags = {'section'} if anchor.attrs.get('data-source-id') else {'p', 'section'}
            context = related.parent if related else next((node for node in ancestors if node.tag in tags), anchor)
    displayed_label = normalized(anchor.content()) or anchor.attrs.get('aria-label', '')
    label = title or displayed_label
    if kind == 'evidence' and identifier.startswith('youtube:'):
        # 通常カード・目次リンク・簡易リンクで付く媒体名や時刻を共通化し、表示した文言は掲載箇所に残す。
        label = label.removeprefix('YouTube｜')
        chapter_time = next((normalized(node.content()) for node in anchor.nodes() if 'chapter-time' in node.classes), '')
        if chapter_time:
            label = label.removesuffix(chapter_time).rstrip()
    heading = nearest_heading(context, context.ancestors()) if kind == 'evidence' else ''
    nearby = normalized(context.content(omit_sources=True)) if kind == 'evidence' else ''
    page_context = related_page_context(context) if nearby in {'関連する動画・記事・資料', '活動に関する発信'} else ''
    return kind, label, nearby, heading, published, page_context, displayed_label


def inventory(dist):
    claims, sources = {}, {}
    pages = sorted(dist.rglob('*.html'))
    if not pages:
        raise ValueError('公開HTMLが見つかりません。先にサイトをビルドしてください')
    for path in pages:
        page = '/' + path.relative_to(dist).as_posix().removesuffix('index.html')
        document = Page(path.read_text(encoding='utf-8'))
        for anchor in document.root.nodes():
            url = anchor.attrs.get('href', '')
            if anchor.tag != 'a' or not (identified := identify(url)):
                continue
            source_id, medium, canonical = identified
            kind, label, context, heading, published, page_context, displayed_label = link_context(anchor, source_id)
            reference = anchor.attrs.get('data-source-id')
            occurrence = {'page': page, 'heading': heading, 'label': displayed_label}
            if page_context:
                occurrence['context'] = page_context
            row = {'sourceId': source_id, 'url': url, 'referenceId': reference, 'kind': kind, 'label': label, 'context': context}
            if published:
                row['publishedAt'] = published
            stable = hashlib.sha256(json.dumps(row, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:20]
            claim_id = f'claim-{stable}'
            claims.setdefault(claim_id, {'id': claim_id, **row, 'locations': []})['locations'].append(occurrence)
            sources.setdefault(source_id, {'id': source_id, 'url': canonical, 'medium': medium, 'kind': 'account' if kind == 'navigation' else 'post'})
    return pages, list(claims.values()), list(sources.values())


def collect_source(source, vault, urls, dates, studio, profiles, published):
    try:
        if source['kind'] == 'account':
            profile = profiles[source['medium']]
            if source['url'] not in {profile, profile + '/videos'}:
                raise ValueError('設定済みの公開アカウントと一致しない')
            with urlopen(Request(source['url'], headers={'User-Agent': 'Mozilla/5.0'}), timeout=12) as response:
                if response.status != 200 or response.geturl().rstrip('/') != source['url'].rstrip('/'):
                    raise ValueError('公開アカウントURLが変更された')
            source.update(status='confirmed', sourceKind='公開チャンネル／アカウントへの案内', text='')
        elif source['medium'] == 'youtube':
            checked_video(source, vault, urls, dates, studio, published)
        elif source['url'].startswith(profiles['note'] + '/n/'):
            source.update(read_note_source(source['url']))
            source.update(status='confirmed', sourceKind='公開noteの正規URL・記事本文')
        else:
            raise ValueError('発信者本人の記事として確認できないURL')
        if post := published.get(source['url']):
            source['publishedAt'] = post['publishedAt']
            source['feedTitle'] = post['title']
    except (OSError, UnicodeError, ValueError, json.JSONDecodeError) as error:
        source.update(status='unverified', reason=str(error), text=source.get('text', ''))
    return source


def audit(dist, vault):
    pages, claims, sources = inventory(dist)
    kinds = Counter()
    for claim in claims:
        kinds[claim['kind']] += len(claim['locations'])
    counts = {'pages': len(pages), 'anchors': sum(kinds.values()), 'claims': len(claims), 'occurrencesByKind': dict(kinds), 'sources': len(sources)}
    if vault is None:
        for source in sources:
            source.update(status='unverified', reason='公開HTMLの棚卸しのみ', text='')
        return {'schemaVersion': 1, 'counts': {**counts, 'confirmedSources': 0}, 'sources': sources, 'claims': claims}
    vault = vault.resolve()
    urls, dates = transcript_candidates(vault)
    profiles = publication_profiles()
    feeds, failed_feeds = collect_posts(profiles)
    published = {post['url']: post for posts in feeds.values() for post in posts}
    studio = studio_records(vault, {s['id'].split(':', 1)[1] for s in sources if s['medium'] == 'youtube' and s['kind'] == 'post'})
    with ThreadPoolExecutor(max_workers=8) as executor:
        sources = list(executor.map(lambda source: collect_source(source, vault, urls, dates, studio, profiles, published), sources))
    for source in sources:
        source['textHash'] = hashlib.sha256(source['text'].encode()).hexdigest()
    counts['confirmedSources'] = sum(s['status'] == 'confirmed' for s in sources)
    return {'schemaVersion': 1, 'counts': counts, 'sources': sources, 'claims': claims, 'failedFeeds': failed_feeds}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--dist', type=Path, required=True)
    cli.add_argument('--vault', type=Path, help='保管済み文字起こしを参照するVaultのルート')
    cli.add_argument('--inventory-only', action='store_true', help='ネットワーク・Vaultを参照せず公開HTMLのリンクと文脈だけを棚卸しする')
    cli.add_argument('--output', type=Path, required=True, help='公開対象外のJSON保存先')
    args = cli.parse_args()
    public_site = Path(__file__).resolve().parents[2] / 'site'
    if args.output.resolve().is_relative_to(args.dist.resolve()) or args.output.resolve().is_relative_to(public_site):
        cli.error('照合記録を公開ビルド内に保存できません')
    if not args.inventory_only and args.vault is None:
        cli.error('原典取得時は--vaultを指定してください')
    corpus = audit(args.dist.resolve(), None if args.inventory_only else args.vault.resolve())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_json(args.output, corpus)
    print(json.dumps(corpus['counts'], ensure_ascii=False))
    for source in corpus['sources']:
        if not args.inventory_only and source['status'] != 'confirmed':
            print(source['id'], source.get('reason'))


if __name__ == '__main__':
    main()
