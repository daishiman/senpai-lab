import { spawnSync } from 'node:child_process'
import { resolveSiteOrigin } from './site-origin.mjs'

const siteDirectory = new URL('../', import.meta.url)

function run(command, args, env) {
  const result = spawnSync(command, args, { cwd: siteDirectory, env, stdio: 'inherit' })
  if (result.error) throw result.error
  if (result.status !== 0) process.exit(result.status ?? 1)
}

try {
  const origin = resolveSiteOrigin()
  const env = origin ? { ...process.env, SENPAI_SITE_ORIGIN: origin } : process.env
  const mode = process.argv[2]

  if (mode === 'refresh') {
    run('python3', ['../tools/publishing/refresh.py'], env)
    run('python3', ['../tools/publishing/akashi_events.py'], env)
  } else if (mode === 'production') {
    if (!origin) throw new Error('公開ビルドには本番のHTTPSオリジンを指定してください。')

    if (!/^G-[A-Z0-9]+$/.test(env.GA4_MEASUREMENT_ID ?? '') || env.GA4_MEASUREMENT_ID === 'G-LOCALTEST') {
      throw new Error('本番のGA4測定IDを指定してください。')
    }
    run('npm', ['run', 'check'], env)
    run('npm', ['run', 'build:publishing'], env)
    run('python3', ['../tools/aio/公開前チェック.py', '--dist', 'dist', '--origin', origin], env)
  } else {
    throw new Error('npm run refresh:publishing または npm run build:production を実行してください。')
  }
} catch (error) {
  console.error(error.message)
  process.exitCode = 1
}
