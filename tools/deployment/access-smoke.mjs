import { readFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import { ADMIN_ROUTES, isPublicOrigin, probeAdminAccess } from './access-probe.mjs';

export async function main(args, fetcher = fetch) {
  try {
    const { values } = parseArgs({
      args,
      options: { config: { type: 'string' }, origin: { type: 'string' } },
    });
    if (!values.config || !isPublicOrigin(values.origin)) throw Error('点検設定が不正です');
    const config = JSON.parse(await readFile(values.config, 'utf8'));
    const issuer = config.vars?.ACCESS_ISSUER ?? '';
    const results = await Promise.all(ADMIN_ROUTES.map(path => probeAdminAccess(values.origin, path, {
      issuer, emailAuth: config.vars?.ADMIN_EMAIL_AUTH === true, fetcher, userAgent: 'senpai-lab-deployment-smoke/1.0',
    })));
    for (const result of results) console.log(`${result.label} ${result.http_status ?? '未取得'} ${result.detail}`);
    if (results.some(result => result.status !== 'ok')) return 1;
    console.log('未認証アクセス制限確認済み。管理者本人のログインは公開時の確認対象です。');
    return 0;
  } catch {
    // 設定ファイルの内容や転送URLは、公開される可能性のあるCIログへ出力しない。
    console.error('管理者ページの点検設定を確認してください。');
    return 1;
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  process.exitCode = await main(process.argv.slice(2));
}
