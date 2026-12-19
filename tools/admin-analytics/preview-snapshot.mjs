// 管理画面の見た目・期間切り替えを確認する合成データ。実データとは分離する。
import site from '../../site/src/data/site.json' with { type: 'json' };
import { snapshotV2 } from './fixture.mjs';

const dateShift = (day, offset) => new Date(Date.parse(`${day}T00:00:00Z`) + offset * 86400000).toISOString().slice(0, 10);
const add = values => values.reduce((total, value) => total + (value ?? 0), 0);
const distribute = (value, ratios) => {
  const counts = ratios.map(ratio => Math.floor(value * ratio));
  counts[0] += value - add(counts);
  return counts;
};

export function previewSnapshot() {
  const snapshot = structuredClone(snapshotV2);
  const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Tokyo' }).format(new Date());
  const gaEnd = dateShift(today, -1), searchEnd = dateShift(today, -4);
  const days = Array.from({ length: 180 }, (_, index) => dateShift(gaEnd, index - 179));
  const sessions = days.map((_, index) => Math.round(9 + index * 0.12 + 5 * Math.sin(index * 0.64) + (index % 7 === 4 ? 7 : 0)));
  const views = sessions.map((value, index) => value * 2 + index % 6);
  const activeUsers = sessions.map(value => Math.round(value * 0.78));
  const newUsers = activeUsers.map((value, index) => Math.max(0, Math.round(value * (0.45 + (index % 3) * .08))));
  const impressions = days.map((day, index) => day > searchEnd ? null : Math.round(85 + index * 1.4 + 24 * Math.sin(index * .42)));
  const clicks = impressions.map((value, index) => value === null ? null : Math.round(value * (.038 + .012 * Math.sin(index * .22))));
  const aiImpressions = impressions.map(value => value === null ? null : Math.round(value * .12));
  const aiClicks = aiImpressions.map(value => value === null ? null : Math.round(value * .06));
  const trend = { days, ga_end: gaEnd, search_end: searchEnd, sessions, views, active_users: activeUsers, new_users: newUsers, impressions, clicks, ai_impressions: aiImpressions, ai_clicks: aiClicks };
  const window = (series, end, previous = false) => { const stop = days.indexOf(end) + 1 - (previous ? 7 : 0); return series.slice(stop - 7, stop); };
  const paths = ['/', '/services/workflows/', '/services/ai-adoption/', '/about/', '/contact/'];
  function gaPeriod(previous = false) {
    const sessionsCount = add(window(sessions, gaEnd, previous));
    const viewCount = add(window(views, gaEnd, previous));
    const [home, workflows, adoption, about, contact] = distribute(viewCount, [.38,.25,.15,.13,.09]);
    const activity = window(activeUsers, gaEnd, previous), activeDays = add(activity);
    const clicksByDestination = [Math.round(contact * .35), Math.round(home * .05), Math.round(home * .08), Math.round(contact * .21)];
    const clickDestinations = [
      {page:'/contact/',event:'interest_click_contact_line',destination:'https://lin.ee/nXiNura',clicks:clicksByDestination[0]},
      {page:'/',event:'interest_click_home_contact',destination:'/contact/',clicks:clicksByDestination[1]},
      {page:'/',event:'interest_click_home_harness_detail',destination:'/services/workflows/',clicks:clicksByDestination[2]},
      {page:'/contact/',event:'interest_click_contact_form',destination:site.contact.formUrl,clicks:clicksByDestination[3]},
    ];
    const sources = Object.fromEntries(['google / organic','(direct) / (none)','x.com / referral','note.com / referral'].map((name,index)=>[name,distribute(sessionsCount,[.60,.19,.13,.08])[index]]));
    return { sessions: sessionsCount, pages: Object.fromEntries(paths.map((path,index)=>[path,{views:[home,workflows,adoption,about,contact][index],seconds_per_view: [38,54,46,33,45][index]}])), sources,
      entries: { '/':Math.round(sessionsCount*.63), '/services/workflows/':Math.round(sessionsCount*.22) }, attribution_days:7, landing_sources:{}, page_sources:{}, section_rates:{},
      events:Object.fromEntries(clickDestinations.map(row=>[`${row.page} / ${row.event}`,row.clicks])),
      campaigns:{'x / social / ai-workflow':Math.round(sources['x.com / referral']*.6),'note / social / ai-article':Math.round(sources['note.com / referral']*.7)},campaign_days:7,
      link_rates: Object.fromEntries(clickDestinations.map(row=>[`${row.page} / ${row.event.replace('interest_click_', 'interest_view_')}`,{views:row.page==='/'?home:contact,actions:row.clicks,rate:row.clicks/(row.page==='/'?home:contact)}])),
      click_destinations:clickDestinations, click_destination_days:7, active_user_days:activeDays, active_users_daily_average:activeDays/7,
      new_users:add(window(newUsers,gaEnd,previous)), devices:{mobile:Math.round(sessionsCount*.66),desktop:Math.round(sessionsCount*.29),tablet:Math.round(sessionsCount*.05)}, new_returning:{new:Math.round(sessionsCount*.55),returning:Math.round(sessionsCount*.45)}, device_active_user_days:{mobile:Math.round(activeDays*.66),desktop:Math.round(activeDays*.29),tablet:Math.round(activeDays*.05)}, user_segment_active_user_days:{new:Math.round(activeDays*.55),returning:Math.round(activeDays*.45)}, audience_days:7 };
  }
  function searchPeriod(previous = false, ai = false) {
    const display = add(window(ai?aiImpressions:impressions,searchEnd,previous));
    const selected = add(window(ai?aiClicks:clicks,searchEnd,previous));
    const displays = distribute(display,[.38,.25,.15,.13,.09]), selecteds = distribute(selected,[.38,.25,.15,.13,.09]);
    return Object.fromEntries(paths.map((path,index)=>[path,[displays[index],selecteds[index]]]));
  }
  const ga = gaPeriod(), prior = gaPeriod(true);
  const query = (value, label) => ({ '/services/workflows/': { 'AI 業務改善 明石':[Math.round(value['/services/workflows/'][0]*.6),Math.round(value['/services/workflows/'][1]*.6)] }, '/': { [label]:[Math.round(value['/'][0]*.3),Math.round(value['/'][1]*.3)] } });
  const search = searchPeriod(), searchPrior = searchPeriod(true);
  const scope = (end,current,previous) => ({end,current,previous,missing:[],previous_missing:[]});
  snapshot.version = 3; snapshot.demo = true; snapshot.updated_at = new Date().toISOString(); snapshot.trend = trend;
  snapshot.scopes = { ga4:{...scope(gaEnd,ga,prior),destination_status:'available'}, overall:scope(searchEnd,search,searchPrior), generativeAi:scope(searchEnd,searchPeriod(false,true),searchPeriod(true,true)), queries:scope(searchEnd,query(search,'AI 導入支援'),query(searchPrior,'AI 導入支援')) };
  snapshot.traffic = paths.map(path=>({path,views:ga.pages[path].views,change:ga.pages[path].views-prior.pages[path].views,seconds_per_view:ga.pages[path].seconds_per_view,sources:[],queries:[],sections:[],changes:[]}));
  const searchStats = search['/services/workflows/'];
  const rec = snapshot.insights.recommendations[0];
  rec.title='サービスページの検索からの訪問を改善する';
  rec.why='サービスページの検索表示に対してクリックが少ないため、見出しを確認する。';
  rec.how='検索語とサービスページの説明を照合し、相談者が知りたい内容を具体化する。';
  rec.metric='検索結果のクリック率（変更後21日）';
  rec.evidence=[`直近7日の検索表示 ${searchStats[0]}回・クリック ${searchStats[1]}回（合成データ）`];
  snapshot.insights.end=searchEnd;
  snapshot.insights.recommendations=snapshot.insights.recommendations.slice(0,2);
  snapshot.insights.ai.summary='検索表示の増加に対し、相談につながる検索語とページの内容を確認する。';
  snapshot.insights.ai.focus='サービスページの見出しと説明文';
  snapshot.insights.acquisition.queries=snapshot.insights.acquisition.queries.filter(row=>!row.query.includes('<'));
  snapshot.insights.aio.questions=snapshot.insights.aio.questions.map(row=>({...row,question:row.question.replace(/<script>.*?<\/script>/g,'')}));
  snapshot.history={database:{schema_version:1,status:'表示確認用',daily_rows:days.length*3,analysis_rows:days.length,monitor_rows:days.length,d1_status:'サンプル'}};
  return snapshot;
}
