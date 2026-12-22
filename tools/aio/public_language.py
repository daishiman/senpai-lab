"""公開用の日本語文章を検査する。既存のURL・識別子や一次資料の原文は対象外。"""

import re
import unicodedata
from urllib.parse import urlsplit


PROHIBITED_TERMS = ('ハーネス', '化学工学', 'GitHub')
# 本人指定の個人的な金額目標。確認済みのサービス料金・業務費用は対象外。
PERSONAL_REVENUE_GOAL = re.compile(
    r"(?:年商|月商|年収|月収)(?:の|は|が|を|で|も|目標|約|:){0,4}(?:[0-9一二三四五六七八九十百千万億兆]|目指|稼|目標)"
    r"|売上(?:高)?(?:の)?目標[^。！？]{0,20}[0-9一二三四五六七八九十百千](?:[0-9一二三四五六七八九十百千,.]*)(?:万|億)円?"
    r"|[0-9一二三四五六七八九十百千,.]+(?:万|億)円?(?:を)?(?:目指|稼)"
)


def has_personal_revenue_goal(text):
    return bool(PERSONAL_REVENUE_GOAL.search(re.sub(r'\s+', '', unicodedata.normalize('NFKC', text))))


def prohibited_terms(text):
    compact = re.sub(r'\s+', '', unicodedata.normalize('NFKC', text)).casefold()
    # 対応製品としてのGitHub Copilotは利用者の環境情報であり、旧リポジトリの経歴とは別。
    compact = compact.replace('githubcopilot', '')
    found = [term for term in PROHIBITED_TERMS if term.casefold() in compact]
    if has_personal_revenue_goal(text):
        found.append('個人的な売上・収入の金額目標')
    return found


def validate_public_copy(*texts):
    if any(prohibited_terms(text) for text in texts):
        raise ValueError('公開文章の専門用語・掲載しない経歴を確認してください')


def github_profile_or_repository(value):
    """旧GitHubプロフィールやリポジトリの公開リンクを検出する。製品ページは許可。"""
    if not isinstance(value, str):
        return False
    try:
        url = urlsplit(value)
        if (url.hostname or '').casefold() not in {'github.com', 'www.github.com'}:
            return False
        return url.path.rstrip('/').casefold() not in {'', '/features/copilot', '/copilot'}
    except ValueError:
        return False
