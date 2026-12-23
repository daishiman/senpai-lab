"""問い合わせ連携と業務Gmail通知の認証付きJSON通信を共通化する。"""

import json
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

# 既定の「Python-urllib」はCloudflareがアプリへ届く前に403（error code: 1010）で止める。
USER_AGENT = 'senpai-lab-contact-sync/1.0'


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # OAuthトークンや共有秘密を他の接続先へ転送しない。
        return None


def request_json(url, headers, data=None, *, timeout=25, max_response_bytes=None):
    request = Request(url, headers={'User-Agent': USER_AGENT, **headers}, data=data)
    with build_opener(NoRedirect()).open(request, timeout=timeout) as response:
        if max_response_bytes is None:
            result = json.load(response)
        else:
            content = response.read(max_response_bytes + 1)
            if len(content) > max_response_bytes:
                raise ValueError('API応答が上限を超えました')
            result = json.loads(content)
    if not isinstance(result, dict):
        raise ValueError('API応答形式が不正')
    return result


def google_gmail_headers(credentials, scopes, owner, request, *, case_insensitive=False):
    """指定した権限でトークンを更新し、検証済みの業務Gmailと照合する。"""
    fields = {key: credentials[key] for key in ('client_id', 'client_secret', 'refresh_token')}
    fields.update(grant_type='refresh_token', scope=' '.join(scopes))
    token = request('https://oauth2.googleapis.com/token', {'Content-Type': 'application/x-www-form-urlencoded'},
                    urlencode(fields).encode())['access_token']
    if not isinstance(token, str) or not token:
        raise ValueError('Gmail認証に失敗')
    headers = {'Authorization': 'Bearer ' + token}
    identity = request('https://www.googleapis.com/oauth2/v2/userinfo', headers)
    email = identity.get('email')
    if case_insensitive and isinstance(email, str):
        email = email.lower()
    if email != owner or identity.get('verified_email') is not True:
        raise ValueError('業務Gmailとの一致確認失敗')
    return headers
