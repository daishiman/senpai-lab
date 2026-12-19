"""公開用の日本語文章を検査する。既存のURL・識別子や一次資料の原文は対象外。"""

import re
import unicodedata
from urllib.parse import urlsplit


PROHIBITED_TERMS = ('ハーネス', '化学工学', 'GitHub')


def prohibited_terms(text):
    compact = re.sub(r'\s+', '', unicodedata.normalize('NFKC', text)).casefold()
    # 対応製品としてのGitHub Copilotは利用者の環境情報であり、旧リポジトリの経歴とは別。
    compact = compact.replace('githubcopilot', '')
    return [term for term in PROHIBITED_TERMS if term.casefold() in compact]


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
