// テスト用の一時鍵と集計値。実際の認証情報やGoogleの実績は使用しない。
export const fixtureEnv = {
  ADMIN_ACCESS_ISSUER: 'https://example-test.cloudflareaccess.com',
  ADMIN_ACCESS_AUD: 'fixture-aud',
  ADMIN_EMAILS: 'administrator@example.invalid',
};
export const now = () => Math.floor(Date.now() / 1000);
export const keys = await crypto.subtle.generateKey({ name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256', modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]) }, true, ['sign', 'verify']);
export const jwk = { ...await crypto.subtle.exportKey('jwk', keys.publicKey), kid: 'test-key', alg: 'RS256' };
const encode = value => Buffer.from(JSON.stringify(value)).toString('base64url');
export async function token(claims = {}, metadata = {}) {
  const prefix = `${encode({ alg: 'RS256', kid: jwk.kid, ...metadata })}.${encode({ iss: fixtureEnv.ADMIN_ACCESS_ISSUER, aud: [fixtureEnv.ADMIN_ACCESS_AUD], type: 'app', iat: now() - 1, exp: now() + 600, email: fixtureEnv.ADMIN_EMAILS, ...claims })}`;
  const signature = await crypto.subtle.sign('RSASSA-PKCS1-v1_5', keys.privateKey, new TextEncoder().encode(prefix));
  return `${prefix}.${Buffer.from(signature).toString('base64url')}`;
}
export const fetchKeys = async () => Response.json({ keys: [jwk] });
const ga = {
  sessions: 48, pages: { '/services/': { views: 120, seconds_per_view: 32 }, '<img src=x onerror=alert(1)>': { views: 1, seconds_per_view: 0 } },
  sources: { 'google / organic': 35 }, entries: { '/': 25 },
  attribution_days: 7, landing_sources: { '/services/': { 'google / organic': 25 } },
  page_sources: { '/services/': { 'google / organic': 35 } },
  link_rates: { '/ / interest_view_contact': { views: 30, actions: 6, rate: 0.2 } },
  section_rates: { '/ / interest_section_view_services': { views: 20, actions: 9, rate: 0.45 } },
};
const search = { '/': [200, 14], '/services/': [140, 3] };
const queries = { '/services/': { 'AI 構築': [120, 12], '<script>private</script>': [5, 0] } };
const scope = (current, previous = current) => ({ end: '2026-12-18', missing: [], previous_missing: [], current, previous });
export const snapshot = {
  version: 1, origin: 'https://senpai-lab.com', updated_at: new Date().toISOString(), configured: ['GA4', 'Search Console'],
  collection_failed: false, scopes: { ga4: scope(ga), overall: scope(search), generativeAi: scope({ '/': [12, 2] }),
    queries: scope(queries, { '/services/': { 'AI 構築': [100, 6] } }) },
  traffic: [{path: '/services/', views: 120, change: 10, seconds_per_view: 32, sources: [{ source: 'google / organic', views: 35, change: 5 }],
    queries: [{query: 'AI 構築', impressions: 120, clicks: 12, change: 6}], sections: [{label: 'サービス', views: 20, actions: 9, rate: 0.45}]}],
};
// v2 は日次推移と施策を加えた形式。欠測日（null）と外部由来の危険な文字列を含める。
const days = Array.from({ length: 28 }, (_, index) => new Date(Date.UTC(2026, 10, 21 + index)).toISOString().slice(0, 10));
const wave = (base, step, index) => Math.round(base + step * index + 4 * Math.sin(index / 2));
const searchEnd = '2026-12-15';
const trend = {
  days, ga_end: '2026-12-18', search_end: searchEnd,
  sessions: days.map((day, index) => index === 9 ? null : wave(4, 0.18, index)),
  views: days.map((day, index) => index === 9 ? null : wave(10, 0.5, index)),
  impressions: days.map((day, index) => day > searchEnd || index === 15 ? null : wave(40, 1.6, index)),
  clicks: days.map((day, index) => day > searchEnd || index === 15 ? null : Math.max(0, wave(1, 0.12, index))),
  ai_impressions: days.map((day, index) => day > searchEnd || index < 6 ? null : wave(2, 0.2, index)),
  ai_clicks: days.map(() => null),
};
const recommendation = (id, area, area_label, title, priority, automation, automation_label, effort, extra = {}) => ({
  id, area, area_label, title, why: `${title}の理由`, how: `${title}の進め方`, metric: 'クリック率', evidence: ['表示 140回'],
  impact: 0.7, confidence: 0.8, urgency: 0.5, effort, automation, automation_label, priority, ...extra,
});
const scopesV2 = structuredClone(snapshot.scopes);
scopesV2.ga4.previous = { ...scopesV2.ga4.previous, sessions: 40, pages: { '/services/': { views: 96, seconds_per_view: 28 } } };
scopesV2.overall.previous = { '/': [180, 9], '/services/': [120, 4] };
scopesV2.generativeAi.previous = { '/': [8, 1] };
// 訪問者属性の合成値。取得状況・入口・時間帯の表示をブラウザーでも検証する。
const visitorRecord = (keys, sessions=6, engaged_sessions=4) => ({
  days:{ok:1,no_rows:1,limited:1,unavailable:1,missing:3,retained:1},total:sessions,row_count:1,
  rows:[{keys,sessions,engaged_sessions}],
});
const visitorSearch = (keys) => ({days:{ok:1,no_rows:2,limited:0,unavailable:0,missing:4},total:20,row_count:1,rows:[{keys,impressions:20,clicks:3}]});
const visitorPeriod = length => ({
  length,ga_start:'2026-12-14',ga_end:'2026-12-20',search_start:'2026-12-11',search_end:'2026-12-17',
  ga:{
    countries:visitorRecord(['Japan']),regions:visitorRecord(['Japan','Hyogo']),cities:visitorRecord(['Japan','Hyogo','Akashi']),
    browsers:visitorRecord(['Safari']),operating_systems:visitorRecord(['iOS']),channels:visitorRecord(['Organic Search']),
    sources:visitorRecord(['google','organic']),landings:visitorRecord(['/services/']),
    hours:visitorRecord(['21']),region_landings:visitorRecord(['Japan','Hyogo','/services/']),
    channel_landings:visitorRecord(['Organic Search','/services/']),source_landings:visitorRecord(['google','organic','/services/']),
  },
  search:{country_devices:visitorSearch(['jpn','MOBILE']),country_device_queries:visitorSearch(['jpn','MOBILE','明石 AI'])},
  quality:{
    quality_channels:{days:{ok:1,missing:length-1},row_count:3,checked:3,insufficient:2,flagged:[]},
    quality_environments:{days:{ok:1,missing:length-1},row_count:4,checked:4,insufficient:3,flagged:[{
      keys:['Japan','Linux','Chrome','English'],sessions:4,views:60,session_share:0.2,view_share:0.6,verdict:'要確認',
      signs:[{key:'crawl',label:'読まずに多数のページを巡回',evidence:'1訪問15.0閲覧、1閲覧0.5秒'}],
    }]},
  },
  timing:{timezone:'Asia/Tokyo',weekdays:Array.from({length:7},(_,weekday)=>({weekday,days:weekday===6?1:0,slots:weekday===6?[0,0,0,6]:[0,0,0,0]}))},
});
export const visitorFixture = {periods:{'7':visitorPeriod(7),'28':visitorPeriod(28)}};
export const snapshotV2 = {
  ...structuredClone(snapshot), version: 2, trend, scopes: scopesV2,
  insights: {
    audience: visitorFixture,
    end: searchEnd,
    recommendations: [
      recommendation('ctr-1a2b3c4d', 'search', '検索', '/services/ の検索結果の見出しを見直す', 82, 'auto', '自動で実行', 'small'),
      recommendation('query-9f8e7d6c', 'search', '検索', '「AI 構築」で見つけた人に答える段落を足す', 64, 'semi', '自動の候補・確認が必要', 'medium', { impact: 0.5, confidence: 0.3 }),
      recommendation('aio-Q01', 'aio', 'AI検索', '<script>alert(1)</script>の質問で引用されるよう本文を整える', 51, 'semi', '自動の候補・確認が必要', 'medium', { evidence: ['<img src=x onerror=alert(2)>'] }),
      recommendation('engage-55aa66bb', 'content', '本文・導線', '/about/ の滞在時間が短い', 38, 'manual', '手動で対応', 'large', { urgency: 0.2 }),
      recommendation('article-resume', 'article', '記事・発信', '週次記事を再開する', 30, 'manual', '手動で対応', 'small'),
    ],
    acquisition: {
      channels: [{ source: 'google / organic', sessions: 35, previous: 30, change: 5 }, { source: '(direct) / (none)', sessions: 9, previous: 11, change: -2 }, { source: 'x.com / referral', sessions: 4, previous: null, change: null }],
      queries: [{ query: 'AI 構築', path: '/services/', impressions: 120, clicks: 12, ctr: 0.1, change: 6 }, { query: '<b>相談</b>', path: '/', impressions: 40, clicks: 0, ctr: 0, change: null }],
      search: {},
    },
    aio: { end: '2026-12-14', status: 'updated', detail: '3問を観測', questions: [
      { id: 'Q01', question: '中小企業のAI導入は誰に相談する？', target: '/services/', cited: true, official_urls: 2, provider: 'Codex' },
      { id: 'Q02', question: '<script>q</script>業務自動化の進め方', target: '/', cited: false, official_urls: 0, provider: 'Codex' },
      { id: 'Q03', question: '生成AIの社内研修', target: '/services/', cited: null, official_urls: 0, provider: null },
    ] },
    readings: [
      { weekEnd: '2026-12-13', status: 'updated', detail: '公開', title: '道具より先に、仕事の流れを書き出す', slug: 'weekly-2026-12-13', coreMessage: 'AI導入は道具選びより先に、仕事の流れを言葉にすることから始まる。', sources: 3, checks: { essence: true, sources: true, claims: true }, signals: [{ claims: ['流れの可視化'] }] },
      { weekEnd: '2026-12-06', status: 'rejected', detail: '独立評価不合格', title: null, slug: '../evil', coreMessage: null, sources: 0, checks: { essence: false, sources: true }, signals: [] },
    ],
    improvements: [
      { period_end: '2026-12-01', status: 'updated', detail: '見出しを変更', path: '/services/', next_evaluation: '2026-12-15', after: { title: 'AI構築の相談', cta: '<a href=x>相談する</a>' },
        ai: { decision: 'update', reason: '検索語との一致', review_passed: true, review_reason: '原則に適合', checks: {} },
        effect: { scope: 'overall', baseline_rate: 0.05, observed_rate: 0.062, difference: 0.012, views: 300, observation_end: '2026-12-14' } },
      { period_end: '2026-12-08', status: 'pending', detail: 'AI実行は設定確認待ち', path: null, next_evaluation: null, after: {}, ai: {}, effect: null },
    ],
    essence: { main_service: 'AI構築支援', services: [], principles: ['一次情報は本人の公開発信に限る', '根拠のない成果・料金・導入事例を作らない'], core_messages: [], x_claims: ['流れの可視化', '<i>小さく始める</i>'] },
    system: { configured: ['GA4', 'Search Console'], ai_enabled: false, auto_reload_off_confirmed: false,
      collection: { date: '2026-12-19', detail: '収集完了', exit_code: 0, admin_sync: '成功' }, release: { status: 'pending', detail: '公開CI/CD・独自ドメインの接続待ち。' },
      days: { ga4: 7, overall: 7, generativeAi: 6, queries: 7 } },
    ai: { status: 'generated', end: searchEnd, summary: '検索の表示は伸びていますが、<script>x</script>クリックが追いついていません。', focus: '/services/ の見出しと説明文', actions: {
      'ctr-1a2b3c4d': { analysis: '表示に対してクリックが少ない', hypothesis: '見出しが検索語と合っていない', first_step: '検索語を見出しに含める', risk: '主力サービスの表現を変えない' },
    } },
  },
};
export const mockEnv = { ...fixtureEnv, ADMIN_ANALYTICS: { get: async (key, format) => {
  if (key !== 'latest' || format !== 'json') throw new Error('unapproved key');
  return snapshotV2;
} } };
export async function request(claims, metadata, url = 'https://senpai-lab.com/admin/analytics/') {
  return new Request(url, { headers: { 'Cf-Access-Jwt-Assertion': await token(claims, metadata) } });
}

export const journeyFixture = {
  version: 1, builtAt: '2026-12-20T01:00:00Z',
  nodes: [
    {path:'/',title:'トップ',stage:'入口'},
    {path:'/articles/example/',title:'業務の具体例',stage:'知る・学ぶ'},
    {path:'/services/',title:'サービス一覧',stage:'支援を検討する'},
    {path:'/contact/',title:'初回無料相談',stage:'無料相談'},
    {path:'google-form',title:'Googleフォーム',stage:'無料相談'},
  ],
  edges: [
    {from:'/',to:'/articles/example/',relation:'具体的な情報を読む',location:'本文'},
    {from:'/',to:'/contact/',relation:'無料相談',location:'共通ナビ'},
    {from:'/articles/example/',to:'/services/',relation:'支援を検討する',location:'本文'},
    {from:'/articles/example/',to:'/contact/',relation:'無料相談',location:'本文'},
    {from:'/services/',to:'/contact/',relation:'無料相談',location:'本文'},
    {from:'/contact/',to:'google-form',relation:'Googleフォームへ進む',location:'本文'},
  ],
  searchIntents: { source:'ラッコキーワード（検索数未取得）',updatedOn:'2026-12-20',clusters:[
    {intent:'明石でAI業務効率化を相談したい', priority:'high', queries:['明石 AI 業務効率化'],primaryPath:'/services/',relatedPaths:['/articles/example/','/contact/'],nextAction:'具体例を読んで無料相談'},
  ]},
};
