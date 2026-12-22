"""公開ページ全体を、公開文の生成・独立評価で同じ根拠として照合する。"""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "monitoring"))

from public_checks import MAX_ROUTES, Page, fetch, public_sitemap_routes, required_routes, sitemap_urls

INSTRUCTION = (
    'site_pagesの全ページを候補と意味で照合する。各URLについて候補の主張・条件と既存の該当記述、'
    '時点・対象・例示と実績の違いを調べ、site_consistencyに具体的な根拠とPASS/FAIL/未確認を返す。'
    '関連する主張がないページも何を確認して該当なしと判断したか記録する。矛盾・不明な点は両方のURLと'
    '該当する文言、相違の理由、必要な修正または本人確認を示し、不合格とする。'
    'quoteには各ページの関連する実際の公開文を8〜200文字で正確に引用する。'
    'タイトル・本文・FAQ・メタ情報・構造化データ・事業条件の意味を照合し、単なる語句の一致で合格にしない。'
)


class TextPage(Page):
    """文章を分割する装飾spanを連結し、段落や見出しの境界を維持する。"""

    BLOCKS = {'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li', 'dt', 'dd',
              'div', 'section', 'article', 'main', 'header', 'footer', 'nav',
              'summary', 'details', 'td', 'th', 'br', 'blockquote'}

    def __init__(self, html):
        self.blocks = []
        self.parts = []
        super().__init__(html)
        self.flush()

    def flush(self):
        text = ''.join(self.parts).strip()
        if text:
            self.blocks.append(text)
        self.parts.clear()

    def handle_starttag(self, tag, attrs):
        if tag in self.BLOCKS:
            self.flush()
        super().handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in self.BLOCKS:
            self.flush()
        super().handle_endtag(tag)

    def handle_data(self, data):
        previous = (len(self.public_text), len(self.main_text))
        super().handle_data(data)
        if (len(self.public_text), len(self.main_text)) != previous:
            self.parts.append(data)


def routes(origin, reader=fetch):
    body, mime, _ = reader(origin + '/sitemap.xml')
    if mime not in {'application/xml', 'text/xml'}:
        raise ValueError('整合性検証用のサイトマップを取得できません')
    paths = public_sitemap_routes(sitemap_urls(body), origin)
    if len(paths) > MAX_ROUTES or not required_routes() <= paths:
        raise ValueError('整合性検証の公開ページに不足があります')
    return sorted(paths)


def capture(origin, reader=fetch):
    def read(path):
        body, mime, _ = reader(origin + path)
        if mime != 'text/html':
            raise ValueError(f'{path} の公開本文を取得できません')
        page = TextPage(body.decode('utf-8'))
        if not page.main_text or not page.titles:
            raise ValueError(f'{path} の公開本文またはタイトルが空です')
        return path, {
            'title': page.titles, 'description': page.descriptions,
            'text': page.blocks, 'structured_data': page.entities,
            'social': page.social,
        }

    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(pool.map(read, routes(origin, reader)))


def review_schema(base, paths):
    schema = deepcopy(base)
    properties = {
        'status': {'type': 'string', 'enum': ['PASS', 'FAIL', '未確認']},
        'evidence': {'type': 'string'},
        'quote': {'type': 'string'},
    }
    entry = {'type': 'object', 'additionalProperties': False,
             'properties': properties, 'required': list(properties)}
    pages = {path: entry for path in sorted(paths)}
    schema['properties']['site_consistency'] = {
        'type': 'object', 'additionalProperties': False,
        'properties': pages, 'required': list(pages),
    }
    schema['required'].append('site_consistency')
    return schema


def compact(text):
    return re.sub(r'\s+', '', text)


def passed(review, pages):
    checks = review.get('site_consistency')
    if not pages or not isinstance(checks, dict) or set(checks) != set(pages):
        return False
    for path, row in checks.items():
        if (not isinstance(row, dict) or set(row) != {'status', 'evidence', 'quote'}
                or row['status'] != 'PASS' or not isinstance(row['evidence'], str) or not row['evidence'].strip()
                or not isinstance(row['quote'], str)):
            return False
        quote = compact(row['quote'])
        if not 8 <= len(quote) <= 200 or quote not in compact(''.join(pages[path]['text'])):
            return False
    return True


def require_unchanged(origin, pages):
    if capture(origin) != pages:
        raise ValueError('公開ページが評価中に変更されたため整合性の再評価が必要です')


def compare_technical_builds(before, after, origin):
    """技術改善PRでは既存の全タイトル・概要・公開本文を前後ビルドで保存する。"""
    def paths(dist):
        return public_sitemap_routes(sitemap_urls((dist / 'sitemap.xml').read_bytes()), origin)

    previous_paths = paths(before)
    if not required_routes() <= previous_paths or previous_paths != paths(after):
        raise ValueError('技術改善で公開ページの一覧が変わりました')
    for path in sorted(previous_paths):
        def meaning(dist):
            page = Page((dist / path.lstrip('/') / 'index.html').read_text(encoding='utf-8'))
            return (page.titles, page.descriptions, compact(''.join(page.public_text)),
                    compact(''.join(page.main_text)))
        if meaning(before) != meaning(after):
            raise ValueError(f'{path} のタイトル・概要または公開文が技術改善で変更されました')
    return len(previous_paths)
