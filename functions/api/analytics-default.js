// 日本国内からの接続かどうかだけを返し、接続元の情報は保存しない。
export function onRequestGet({ request }) {
  return Response.json({ enabled: request.cf?.country === 'JP' }, {
    headers: {
      'Cache-Control': 'private, no-store',
      'X-Robots-Tag': 'noindex',
    },
  });
}
