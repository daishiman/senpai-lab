// localhost専用。署名検証を含む実際の管理ハンドラに、合成集計を渡す。
import http from 'node:http';
import { chmodSync, mkdirSync, readFileSync, existsSync } from 'node:fs';
import { DatabaseSync } from 'node:sqlite';
import { gzipSync } from 'node:zlib';
import { fileURLToPath } from 'node:url';
import { onRequest } from '../../functions/admin/analytics.js';
import { fetchKeys, mockEnv, token, journeyFixture } from './fixture.mjs';
import { previewSnapshot } from './preview-snapshot.mjs';
import { readLocalSnapshot } from './local-snapshot.mjs';
import { createContactFixtureDb, createD1Wrapper } from './contact-fixture.mjs';

// 新しい画面の確認時は、既存の永続プレビューDBを開かない合成データのモードを選べる。
const memoryPreview = process.argv.includes('--memory-preview');
const preview = process.argv.includes('--preview') || memoryPreview;
const localData = process.argv.includes('--local-data');
if (preview && localData) throw new Error('プレビューとローカル実績のモードは同時に指定できません');
const portOption = process.argv.indexOf('--port');
const port = portOption >= 0 ? Number(process.argv[portOption + 1]) : 0;
const sitePortOption = process.argv.indexOf('--site-port');
const sitePort = sitePortOption >= 0 ? Number(process.argv[sitePortOption + 1]) : 4378;
if (!Number.isInteger(sitePort) || sitePort < 1 || sitePort > 65535) throw new Error('HPのプレビューポートが不正です');
const fetchLocalAsset = globalThis.fetch;
globalThis.fetch = fetchKeys;
const demo = preview ? previewSnapshot() : null;
const previewFolder = fileURLToPath(new URL('../../knowledge/local/', import.meta.url));
const previewFile = memoryPreview ? undefined : preview ? `${previewFolder}admin-preview-contacts.sqlite3` : localData ? `${previewFolder}admin-local-contacts.sqlite3` : undefined;
if (previewFile) mkdirSync(previewFolder, { recursive: true, mode: 0o700 });
const fixture = await createContactFixtureDb(previewFile, {seed:!localData});
if (previewFile) chmodSync(previewFile, 0o600);
if (preview) {
  fixture.db.prepare("UPDATE contacts SET name='確認用サンプル',subject='業務改善についての相談',body='自社の作業をAIで効率化したいです。',metadata='{}' WHERE id='c-007' AND name LIKE '<script>%'").run();
  const example = fixture.db.prepare("SELECT body,email,metadata FROM contacts WHERE id='c-001'").first();
  if (example) {
    const metadata = JSON.parse(example.metadata || '{}');
    if (!Array.isArray(metadata.answers)) {
      metadata.answers = [
        { id: 'sample-message', title: '相談したいこと', value: example.body },
        { id: 'sample-email', title: '返信用メールアドレス', value: example.email },
      ];
      fixture.db.prepare("UPDATE contacts SET metadata=? WHERE id='c-001'").bind(JSON.stringify(metadata)).run();
    }
  }
  // 合成台帳を一度だけ作成し、以後のプレビュー内での変更はDBに保持する。
  if (fixture.db.prepare('SELECT COUNT(*) AS n FROM consultation_cases').first().n===0 && fixture.db.prepare('SELECT COUNT(*) AS n FROM case_definitions').first().n===0) {
    const stamp=new Date().toISOString();
    fixture.db.prepare("INSERT INTO case_definitions(id,version_label,effective_from,created_at,updated_at) VALUES ('demo-v1','サンプル定義 v1','2026-11-01',?,?)").bind(stamp,stamp).run();
    const groups=[['demo-case-1',['c-001','c-004'],'mixed','valid'],['demo-case-2',['c-003'],'line','pending'],['demo-case-3',['c-006'],'manual','valid'],['demo-case-4',['c-007'],'google_form','pending']];
    for(const [caseId,contactIds,channel,verdict] of groups){
      const initial=fixture.db.prepare('SELECT received_at FROM contacts WHERE id=?').bind(contactIds[0]).first();
      if(!initial)continue;
      const condition=verdict==='valid'?'fit':'unknown';
      fixture.db.prepare(`INSERT INTO consultation_cases(id,channel,service_class,inflow,condition_region,condition_service,condition_next,verdict,definition_id,definition_version,definition_effective_from,first_received_at,created_at,updated_at)
        VALUES (?,?,'workflows','不明',?,?,?,?, 'demo-v1','サンプル定義 v1','2026-11-01',?,?,?)`).bind(caseId,channel,condition,condition,condition,verdict,initial.received_at,stamp,stamp).run();
      for(const id of contactIds)fixture.db.prepare('INSERT INTO case_links(id,case_id,contact_id,linked_at) VALUES (?,?,?,?)').bind(`demo-link-${id}`,caseId,id,stamp).run();
    }
  }

}
const localAnalytics = { get: async () => readLocalSnapshot() };
const localHistory = `${previewFolder}analytics-history.sqlite3`;
let historyDb;
if (localData && existsSync(localHistory)) {
  historyDb = new DatabaseSync(localHistory, {readOnly:true});
} else if (!localData) {
  historyDb = new DatabaseSync(':memory:');
  for (const name of ['0001_analytics_history.sql', '0002_operation_runs.sql', '0003_monitor_history_indexes.sql', '0004_regional_ai_checks.sql', '0005_youtube_plans.sql']) {
    historyDb.exec(readFileSync(new URL('../../migrations/analytics/'+name, import.meta.url),'utf8'));
  }
  // 地域別のAI引用。引用あり・掲載なし・判定保留・未記録の見え方を確かめる架空の手動記録。
  (demo?.regional_ai.prompts ?? []).forEach((prompt, i) => {
    const outcome = ['cited', 'absent', 'unclear', null, 'named'][i % 5];
    if (outcome) historyDb.prepare('INSERT INTO regional_ai_checks VALUES(?,?,?,?,?,?)')
      .run(prompt.id, i % 2 ? 'gemini-web' : 'chatgpt-web', '2026-12-28', outcome, outcome === 'cited' ? '/' : null, '2026-12-28T09:00:00Z');
  });
  // YouTube収録の一覧・台本・収録済みの見え方を確かめる架空の台本。
  const workflow = {problem:'受付票を見ながら同じ内容を台帳へ打ち直している（確認用）',connections:['受付票','表計算の台帳','社内チャット'],
    steps:['受付票を読み取る','台帳の下書きを作る','担当者が確かめて登録する'],
    agent:['元の帳票は変えない','受付票が届いたとき','日付・品名・数量','内容ごとに担当へ','人が確かめてから登録','登録した日時を残す','担当者へ質問する']};
  const plans = [
    {id:'T01',title:'受付票の転記を減らす（確認用）',jobs:['総務・庶務'],industry:['倉庫'],theme:'転記',script:'',workflow,
      notes:[['最初に伝えること',['転記の時間を測る','どこで止まるかを見る']],['仕事の流れ',['受付票を読み取る','担当者が確かめる']],['まとめ',['小さく試す']]]},
    {id:'T02',title:'議事録の下書きを早く回す（確認用）',jobs:['営業'],industry:['製造'],theme:'議事録',script:'会議のあとに何を残すか',refdate:'2026-12-20'},
    {id:'T03',title:'問い合わせの振り分け（確認用）',jobs:['営業'],industry:['倉庫','製造'],theme:'問い合わせ',script:'最初の返事を早くする',refdate:'2026-12-21'},
  ];
  for (const plan of plans) historyDb.prepare('INSERT INTO youtube_plans VALUES(?,?,?)').run(plan.id,JSON.stringify(plan),Number(plan.id==='T03'));
  const observed = '2026-12-22T16:00:00+09:00';
  const record = {origin:'https://senpai-lab.com', checked_at:observed, reports:{pages:{
    status:'ok', timezone:'Asia/Tokyo', state:'provisional', start:'2026-12-20', end:'2026-12-22',
    dimensions:['dateHour','pagePath'], metrics:['screenPageViews','userEngagementDuration','scrolledUsers'],
    rows:[[['2026-12-22T11:00:00+09:00','/本人:検証/'],[999999,100,1]],
          [['2026-12-22T13:00:00+09:00','/services/'],[3,12,1]],
          [['2026-12-22T15:00:00+09:00','/'],[10,40,2]],
          [['2026-12-22T14:00:00+09:00','/contact/'],[0,0,0]]],
  }}};
  const packed = JSON.stringify({encoding:'gzip+base64',body:gzipSync(JSON.stringify(record)).toString('base64')});
  historyDb.prepare("INSERT INTO monitor_snapshots VALUES('hourly_analytics',?,?,?)").run(observed,packed,observed);
  const sha = 'a'.repeat(40), recorded = '2026-12-22T07:30:00Z';
  const published = {version:1,repository:'daishiman/senpai-lab',release:{sha,run_id:'100',attempt:1,recorded_at:recorded},truncated:false,
    changes:[{sha,committed_at:'2026-12-22T16:00:00+09:00',title:'閲覧データの表示を改善（確認用）',pr:84,
      sections:{purpose:'閲覧ページを確認できるようにする',after:'取得した速報を表示',verification:'検査合格'},
      stats:{files:1,additions:10,deletions:2,binary:0},areas:[{name:'管理画面',files:1}],pages:[],
      files:[{path:'tools/admin-analytics/dashboard.mjs',status:'M',additions:10,deletions:2}]}]};
  for (let i = 1; i <= 20; i++) {
    published.changes.push({sha:i.toString(16).padStart(12, '0').padEnd(40, '0'),title:`過去の変更（確認用）${i}`});
  }
  historyDb.prepare("INSERT INTO monitor_snapshots VALUES('change_history','main',?,?)").run(JSON.stringify(published),recorded);
  historyDb.prepare("INSERT INTO operation_runs(run_id,attempt,kind,commit_sha,status,stage,run_url,checked_at) VALUES('100',1,'deployment',?,'success','complete','https://github.com/daishiman/senpai-lab/actions/runs/100',?)").run(sha,recorded);
  for (const [kind,key,title,description] of [
    ['audience','2026-12-18','2026-12-18の訪問者データ','サンプルの訪問傾向を確認します。'],
    ['actions','query-9f8e7d6c','検索の確認事項','確認用の合成資料です。'],
    ['system','sample-monitor','点検結果の確認','確認用の合成資料です。'],
    ['improvements','2026-12-18','改善の変更・本番確認済み','確認用の合成資料です。'],
  ]) {
    const detail = {kind,key,revision:'1',title,description,observed_on:'2026-12-18'};
    historyDb.prepare("INSERT INTO monitor_snapshots VALUES('admin_review_event',?,?,?)").run(kind+':'+key,JSON.stringify({detail}),'2026-12-18T12:00:00Z');
  }
}

// 改善の候補と、最後の自動検索の結果。取得済み・途中まで・未取得と、長い検索語を狭い画面でも確かめる。
async function withLatestResults() {
  const snapshot = structuredClone(await mockEnv.ADMIN_ANALYTICS.get('latest', 'json'));
  const row = (group, values) => ({ group, date: '2026-12-18', slot: 7, planned: 35, observed: 35, hits: 0, first: null, compared: 0, gained: 0, lost: 0, up: 0, down: 0, missed_since: false, found: [], absent: [], ...values });
  const long = '兵庫県明石市の小さな会社が業務自動化と生成AIの導入支援を相談できる窓口';
  snapshot.scopes.queries.watch = [
    { term: '確認用 業務自動化', path: '/', priority: true },
    { term: long, path: '/services/', priority: false },
  ];
  const insights = snapshot.insights ??= {}, aio = insights.aio ??= {};
  aio.cycle = { ...aio.cycle, date: '2026-12-18', review_hours: [11],
    official: { date: '2026-12-18', from: '2026-12-08', end: '2026-12-15', days: 8, signals: [{ kind: 'query', path: '/services/workflows/', reason: `確認用の理由（${long}）`, evidence: ['確認用 表示40回', '確認用 クリック0回'] }] },
    current_results: [
      row('google', { hits: 2, first: 1, compared: 30, gained: 2, lost: 1, found: [{ text: '確認用 業務自動化', rank: 1 }, { text: long, rank: 8 }], absent: ['確認用 掲載なし'] }),
      row('google-local', { slot: 13, observed: 12, hits: 1, missed_since: true, found: [{ text: '確認用 業務自動化', rank: 3 }], absent: ['確認用 掲載なし'] }),
      row('bing', { planned: 35, observed: 0, hits: null }),
      row('chatgpt-web', { planned: 11, observed: 10, hits: 1, found: [{ text: long, rank: null }], absent: ['確認用 掲載なし'] }),
    ],
    round_evaluations: [{ date: '2026-12-18', slot: 7, status: 'skipped', detail: '確認用の判断', policy: ['確認用の今後の方針'], results: [] }] };
  insights.search_memory = {
    as_of: aio.cycle.date, search_end: snapshot.scopes.overall.end,
    active: [{ scope: 'web', provider: 'bing', id: 'W1', state: 'listed', path: '/', dates: ['2026-12-18','2026-12-17'] }],
    review: [{ scope: 'ai', provider: 'gemini-web', id: 'Q2', state: 'unknown', path: '/services/', dates: ['2026-12-18'] }],
    pages: [{ path: '/faq/', indexed: true, ga4: 'unseen' }],
    metrics: [], missing_periods: ['generativeAi'],
  };
  return snapshot;
}

// 実績表示では、現在確認しているHPのページ名・導線を使用する。
async function previewAssets() {
  if (!localData) return Response.json(journeyFixture);
  try {
    const response = await fetchLocalAsset(`http://127.0.0.1:${sitePort}/content-journey.json`, { redirect:'error', signal:AbortSignal.timeout(2000) });
    if (response.ok) return response;
  } catch { /* HPプレビューの未起動時は、保存済みのビルドを参照する。 */ }
  try {
    return Response.json(JSON.parse(readFileSync(new URL('../../site/dist/content-journey.json', import.meta.url), 'utf8')));
  } catch {
    return new Response(null, { status:404 });
  }
}
const env = { ...mockEnv, ...(historyDb ? { ANALYTICS_HISTORY_DB: createD1Wrapper(historyDb) } : {}), ASSETS: { fetch: previewAssets }, ...fixture.env, ...(preview ? { CONTACT_FORM_SECRET:'sample-preview-not-connected', LINE_CHANNEL_SECRET:'sample-preview-not-connected' } :{}), ...(demo ? { ADMIN_ANALYTICS: { get: async () => demo } } : localData ? { ADMIN_ANALYTICS: localAnalytics } : { ADMIN_ANALYTICS: { get: withLatestResults } }) };
const server = http.createServer(async (incoming, outgoing) => {
  try {
    const url = new URL(incoming.url, 'https://senpai-lab.com');
    if (url.pathname === '/') {
      outgoing.writeHead(302, { Location: (preview || localData) ? `http://127.0.0.1:${sitePort}/` : '/admin/analytics/' });
      outgoing.end();
      return;
    }
    // 本番では公開サイトのファイルとして配られるロゴ。見本でも同じ見た目で確かめる。
    const logo = url.pathname.match(/^\/images\/(senpai-lab-(?:mark|wordmark(?:-small)?)\.svg)$/);
    if (logo) {
      outgoing.writeHead(200, { 'Content-Type':'image/svg+xml' });
      outgoing.end(readFileSync(new URL('../../site/public/images/' + logo[1], import.meta.url)));
      return;
    }
    const headers = new Headers();
    if (preview || localData || incoming.headers['x-test-identity'] === 'admin') headers.set('Cf-Access-Jwt-Assertion', await token());
    if (incoming.headers['content-type']) headers.set('Content-Type', incoming.headers['content-type']);
    if (incoming.headers.origin === `http://127.0.0.1:${server.address().port}`) headers.set('Origin', 'https://senpai-lab.com');
    const chunks = [];
    if (!['GET','HEAD'].includes(incoming.method)) {
      for await (const chunk of incoming) chunks.push(chunk);
    }
    const request = new Request(url, { headers, method: incoming.method, ...(chunks.length ? { body: Buffer.concat(chunks) } : {}) });
    // ブラウザー自動検査時のみ設定済み画面を再現する。fetchは合成鍵のモックのため実送信・外部実行しない。
    const integrationTest = !preview && !localData && incoming.headers['x-test-contact-integrations'] === 'enabled';
    let requestEnv = integrationTest ? {...env, CONTACT_GMAIL_CLIENT_ID:'synthetic',CONTACT_GMAIL_CLIENT_SECRET:'synthetic',CONTACT_GMAIL_REFRESH_TOKEN:'synthetic',CONTACT_AI_WORKER_SECRET:'synthetic-browser-worker-secret-for-test'} : env;
    if (localData && url.searchParams.get('view') === 'estimates') {
      const { openEstimates } = await import('./local-estimates.mjs');
      requestEnv = {...requestEnv, ADMIN_CONTACTS:createD1Wrapper(openEstimates())};
    }
    const response = await onRequest({ request, env:requestEnv });
    outgoing.writeHead(response.status, Object.fromEntries(response.headers));
    outgoing.end(await response.text());
  } catch (error) {
    console.error(error);
    outgoing.writeHead(500);
    outgoing.end('プレビューを表示できません。');
  }
});
server.listen(port, '127.0.0.1', () => console.log(`http://127.0.0.1:${server.address().port}`));
