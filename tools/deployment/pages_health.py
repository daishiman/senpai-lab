"""独自ドメイン接続前の本番Pages既定URLの配信および管理者認証を点検する。"""
import argparse
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def check(project, opener=None):
    if not re.fullmatch(r'[a-z0-9-]{1,58}', project):
        raise ValueError('Pagesプロジェクト名が不正です')
    origin = f'https://{project}.pages.dev'
    opener = opener or build_opener(NoRedirect()).open
    with opener(Request(origin + '/release-check.txt'), timeout=10) as response:
        marker = response.read(128).decode().strip()
        if response.status != 200 or not re.fullmatch(r'\d+-\d+', marker):
            raise ValueError('本番PagesのCI配信記録が確認できません')
    with opener(Request(origin + '/'), timeout=10) as response:
        if response.status != 200 or b'senpai-lab' not in response.read(1_000_000):
            raise ValueError('本番Pagesのトップページが確認できません')
    for route in ('/admin/analytics', '/admin/analytics/'):
        try:
            with opener(Request(origin + route), timeout=10) as response:
                status = response.status
        except HTTPError as error:
            status = error.code
        if status not in (302, 303, 401, 403):
            raise ValueError('管理者画面の未認証アクセス拒否が確認できません')
    print('本番Pagesの配信版と管理者画面のアクセス制限を確認しました。独自ドメインの接続待ちです。')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', required=True)
    try:
        check(parser.parse_args().project)
    except (OSError, ValueError, URLError) as error:
        print(f'Pages点検失敗（{type(error).__name__}）', file=sys.stderr)
        raise SystemExit(1)
