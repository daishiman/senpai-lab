"""検索・地域比較・公開文の地名点検に使う重点7市と県名。観測地点は別に指定する。"""
import json
import re
from pathlib import Path

_AREAS = json.loads(Path(__file__).with_name('hyogo-areas.json').read_text(encoding='utf-8'))
NAMES = {name[:-1]: name for name in _AREAS}
PLACES = tuple(NAMES)
CITIES = tuple(short for short, full in NAMES.items() if full.endswith('市'))
FIRST = CITIES[0]
PREFECTURE = next(name for name in _AREAS if name.endswith('県'))
PREFECTURE_KEY = PREFECTURE[:-1]

_PREFIX = re.compile(PREFECTURE + r'\s*(' + '|'.join(NAMES[city] for city in CITIES) + ')')


def remove_prefecture(query):
    # 「兵庫県伊丹市」「兵庫県 伊丹市」は伊丹市。同一文中の他の地域も残す。
    return _PREFIX.sub(r'\1', query)
