"""自動の改善で書き換えてよい、site.json にある本文の文字列1つを扱う。

場所は services.<サービス>.<項目> で示す。一覧にない項目（題名・大見出し・料金・契約条件・地域・連絡先・実績）と、
新しい項目の追加は扱わない。
"""
import json
import re

FILE = 'site/src/data/site.json'
_PAIR = r'(?:title|description)'
_EXAMPLE = rf'(?:{_PAIR}|steps\.\d+\.(?:title|description|text))'
PLACE = re.compile(r'services\.(?P<slug>workflows|ai-adoption|training)\.(?P<item>description|guideDescription|concern|scenarios\.\d+'
                   rf'|(?:supportItems|approach)\.\d+\.{_PAIR}|example\.{_EXAMPLE}|(?:examples|additionalExamples)\.\d+\.{_EXAMPLE})')
# 料金は料金の欄だけで案内し、条件の抜けた金額が説明文だけで広まらないようにする。
PRICE = re.compile('円|料金|金額|価格|費用')
RESTRICTED = re.compile(PRICE.pattern + '|契約|実績')


def _strings(value, prefix):
    if isinstance(value, str):
        yield prefix, value
    elif isinstance(value, (dict, list)):
        for key, inner in value.items() if isinstance(value, dict) else enumerate(value):
            yield from _strings(inner, f'{prefix}.{key}')


def texts(site):
    """書き換えてよい場所と、今の文。"""
    return {place: text for service in site.get('services', []) for place, text in _strings(service, f'services.{service.get("slug")}')
            if PLACE.fullmatch(place) and not RESTRICTED.search(text)}


def page_of(place):
    """その文が載るページ。サービスを選ぶための案内は一覧に、ほかは各サービスのページに載る。"""
    found = PLACE.fullmatch(place)
    return None if not found else '/services/' if found['item'] in ('guideDescription', 'concern') else f'/services/{found["slug"]}/'


def heading(place):
    return place.endswith('.title')


def _set(site, place, value):
    _, slug, *keys = place.split('.')
    target = next(service for service in site['services'] if service['slug'] == slug)
    for key in keys[:-1]:
        target = target[int(key) if isinstance(target, list) else key]
    last = int(keys[-1]) if isinstance(target, list) else keys[-1]
    target[last] = value


def replaced(raw, place, before, after):
    """指定した1つの文だけを置き換えた site.json の全文。ほかの文字は、書式も含めて変えない。"""
    site = json.loads(raw)
    if texts(site).get(place) != before:
        raise ValueError('書き換える文が、検収した時点の本文と一致しません')
    _set(site, place, after)
    old, new = (json.dumps(text, ensure_ascii=False) for text in (before, after))
    for found in re.finditer(re.escape(old), raw):
        candidate = raw[:found.start()] + new + raw[found.end():]
        if json.loads(candidate) == site:
            return candidate
    raise ValueError('書き換える文を site.json の中で特定できません')


def reviewed(base, raw, item):
    """base との違いが、検収した1つの文だけか。"""
    try:
        return raw == replaced(base, item['place'], item['before']['body'], item['after']['body'])
    except (ValueError, KeyError, TypeError):
        return False
