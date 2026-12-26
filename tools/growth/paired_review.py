"""CodexとClaude Codeの独立した判断をそろえる共通部品。担当の名前、回答の形、引用の確認と、過去の他社照合で両者が挙げた不足の読み取り。"""

from datetime import date, timedelta
from pathlib import Path
import re
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'monitoring'))
from monitor_common import read_json


REVIEWERS = ('codex', 'claude')
LABELS = {'codex': 'Codex', 'claude': 'Claude Code'}
MIN_QUOTE = 8
ADOPTION_DAYS = 14
STRING = {'type': 'string'}
ADOPTION_RULE = ('他社の情報源と照合したCodexとClaude Codeが、同じページで不足を指摘した箇所。改善の着眼点としてだけ使う。'
                 '自社の公開済みの事実だけで説明できる場合に限って反映し、他社の文言・実績・資格・制度を写さない。'
                 '既に書かれている内容の繰り返しや、情報を増やして散らかす変更はしない。')


def object_schema(properties):
    """AIの回答の形。決めた項目だけを、すべて書かせる。"""
    return {'type': 'object', 'additionalProperties': False, 'required': list(properties), 'properties': properties}


def answers_by(rows, key):
    """対象ごとの回答を返す。同じ対象に食い違う回答が重なったときは、結論を選べないため回答なしとして扱う。"""
    found = {}
    for row in rows:
        found.setdefault(row[key], []).append(row)
    return {identifier: entries[0] for identifier, entries in found.items() if all(entry == entries[0] for entry in entries)}


def plain(text):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', text))


def quoted(quote, text):
    """AIの引用が原文に実在するかを、空白と文字幅の違いだけを除いて確かめる。"""
    return len(plain(quote)) >= MIN_QUOTE and plain(quote) in plain(text)


def own_text(page):
    return page['content'] if isinstance(page['content'], str) else '\n'.join(page['content'])


def adoptions_for(history, path, day):
    """直近の照合で両AIが挙げた不足のうち、対象ページのものだけを返す。"""
    found = []
    for file in sorted((history / 'competitor-reviews').glob('????-??-??/*/result.json'), reverse=True):
        observed_on = date.fromisoformat(file.parent.parent.name)
        if not day - timedelta(days=ADOPTION_DAYS) <= observed_on <= day:
            continue
        found.extend({**row, 'observed_on': observed_on.isoformat()} for row in read_json(file, {}).get('adoptions', []) if row.get('path') == path)
    return found[:6]
