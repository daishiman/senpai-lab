import test from 'node:test';
import assert from 'node:assert/strict';
import { visitorSummary, visitorDetails, snsReaction } from './visitor-panel.mjs';
import { visitorFixture } from './fixture.mjs';

const catalog = new Map([['/services/','サービス一覧']]);

test('訪問傾向の要約と7・28日の詳細、期間と集計の種類を区別する', () => {
  assert.match(visitorSummary(null, catalog), /初回同期/);
  const summary = visitorSummary(visitorFixture, catalog);
  assert.match(summary,/日本・兵庫県/);
  assert.match(summary,/Safari/);
  assert.match(summary,/21時台/);
  assert.match(summary,/サービス一覧/);
  assert.match(summary,/セッション/);
  assert.match(summary,/訪問開始/);
  assert.match(summary,/蓄積している段階/);
  const detail = visitorDetails(visitorFixture,catalog,new URLSearchParams({audience_range:'28',range:'90',metric:'active_users'}));
  assert.match(detail,/実測 1\/28日/);
  assert.match(detail,/うち前回取得値を保持 1日/);
  assert.match(detail,/取得行なし1日/);
  assert.match(detail,/取得制限1日/);
  assert.match(detail,/取得失敗1日/);
  assert.match(detail,/記録なし3日/);
  assert.match(detail,/市区町村/);
  assert.match(detail,/明石市/);
  assert.match(detail,/iOS/);
  assert.match(detail,/自然検索/);
  assert.match(detail,/google \/ 自然検索/);
  assert.match(detail,/Asia\/Tokyo/);
  assert.match(detail,/21時台 6件/);
  assert.match(detail,/曜日・時間帯別の訪問開始/);
  assert.match(detail,/日本 \/ スマートフォン \/ 明石 AI/);
  assert.match(detail,/国・端末別の検索語/);
  assert.match(detail,/50回以上/);
  assert.match(detail,/range=90/);
  assert.match(detail,/metric=active_users/);
  assert.match(detail,/audience_range=28/);
});

test('検索の全日が比較開始前なら、実測を使える確定日と対象外の日数を示す', () => {
  const profile = structuredClone(visitorFixture);
  for (const length of [7, 28]) {
    const period = profile.periods[length];
    period.search_end = '2026-12-25';
    period.search_comparison_start = '2026-12-26';
    for (const report of Object.values(period.search)) {
      report.days = {ok:0, missing:0, excluded:length};
      report.rows = [];
      report.row_count = 0;
    }
    const html = visitorDetails(profile,catalog,new URLSearchParams({audience_range:String(length)}));
    const search = html.split('id="visitor-search"')[1].split('</section>')[0];
    assert.match(search,/2026-12-26以降のデータが確定すると、検索の実測を表示できます/);
    assert.equal(search.split(`実測 0/${length}日・比較開始前${length}日`).length - 1, 2);
    assert.doesNotMatch(search,/記録なし|取得失敗|取得済みの集計行はありません/);
  }
});

test('比較開始前・形式エラー・取得失敗・記録なしを区別し、保持日は実測の内数にする', () => {
  const profile = structuredClone(visitorFixture);
  const period = profile.periods['7'];
  period.ga_comparison_start = '2026-12-16';
  period.search_comparison_start = '2026-12-14';
  period.ga.hours.days = {ok:2, retained:1, excluded:2, invalid:1, unavailable:1, missing:1};
  period.search.country_devices.days = {ok:2, excluded:3, no_rows:1, missing:1};
  period.quality.quality_channels.days = {ok:5, excluded:2};
  const detail = visitorDetails(profile,catalog);
  assert.match(detail,/実測 2\/7日（うち前回取得値を保持 1日）・比較開始前2日・形式エラー1日・取得失敗1日・記録なし1日/);
  assert.match(detail,/実測 5\/7日・比較開始前2日/);
  assert.match(detail,/実測 2\/7日・比較開始前3日・取得行なし1日・記録なし1日/);
  assert.match(detail,/2026-12-14以降の検索データ/);
  assert.match(visitorSummary(profile,catalog),/2026-12-16/);
  assert.doesNotMatch(detail,/確定すると、検索の実測/);
  assert.doesNotMatch(visitorDetails(visitorFixture,catalog),/比較開始前|形式エラー|undefined/);
});

test('ボット混入の兆候は根拠と影響を示し、未取得を「兆候なし」と表示しない', () => {
  const detail = visitorDetails(visitorFixture,catalog);
  assert.match(detail,/ボット混入の点検/);
  assert.match(detail,/日本 \/ Linux \/ Chrome \/ English/);
  assert.match(detail,/読まずに多数のページを巡回（1訪問15.0閲覧、1閲覧0.5秒）/);
  assert.match(detail,/60（60(?:\.0)?%）/);
  assert.match(detail,/兆候のある区分はありません/);
  const waiting = structuredClone(visitorFixture);
  waiting.periods['7'].quality = {};
  const pending = visitorDetails(waiting,catalog);
  assert.match(pending,/点検用の集計を待っています/);
  assert.doesNotMatch(pending,/兆候のある区分はありません/);
  delete waiting.periods['7'].quality;
  assert.doesNotMatch(visitorDetails(waiting,catalog),/ボット混入の点検/);
  const unsafe = structuredClone(visitorFixture);
  unsafe.periods['7'].quality.quality_environments.flagged[0].keys[2] = '<script>';
  assert.doesNotMatch(visitorDetails(unsafe,catalog),/<script>/);
});

test('弱い集計・未知区分・記録増加・タイムゾーン混在と不正文字列を安全に表示する', () => {
  assert.match(visitorDetails(null,catalog),/初回同期/);
  const profile = structuredClone(visitorFixture);
  const period = profile.periods['7'];
  period.timing.timezone = null;
  period.ga.regions.days = {ok:7};
  period.ga.regions.total = 25;
  period.ga.regions.rows[0].keys = ['Unexpected','<script>'];
  period.ga.browsers.rows = [];
  period.ga.landings.rows[0].keys = ['/(not set)'];
  period.ga.cities.rows = Array.from({length:11},(_,i)=>({keys:['Japan','Hyogo',i===0?'':'test'+i],sessions:i,engaged_sessions:i}));
  period.ga.cities.row_count = 110;
  period.search.country_device_queries.rows = [{keys:['usa','OTHER','<img src=x>'],impressions:0,clicks:0}];
  const result = visitorDetails(profile,catalog);
  assert.match(result,/観測された上位区分/);
  assert.match(result,/時間帯の実測とタイムゾーンの確認を待っています/);
  assert.match(result,/取得済みの集計行はありません/);
  assert.match(result,/残り1件を見る/);
  assert.match(result,/上位100区分/);
  assert.match(result,/米国 \/ OTHER \/ &lt;img src=x&gt;/);
  assert.doesNotMatch(result,/<script>|<img src=x>/);
  assert.match(result,/不明/);
  const without = {periods:{'7':{...period,ga:{},search:{},timing:{}}}};
  assert.match(visitorSummary(without,catalog),/未確認/);
});

test('SNS案内は外部リンククリックを計測し、未取得をゼロ扱いしない', () => {
  assert.match(snsReaction(),/初回の表示計測を待っています/);
  const scope = {end:'2026-12-20',current:{events:{'/ / sns_follow_prompt_view':6,'/ / sns_follow_prompt_click':2,'/articles/ / sns_follow_prompt_view':2}}};
  const html = snsReaction(scope);
  assert.match(html,/SNSフォロー案内への反応/);
  assert.match(html,/SNS上の登録・フォロー完了数は各サービスの実績で確認/);
  assert.match(html,/25%/);
  assert.match(html,/33.3%/);
  assert.match(html,/0%/);
});

test('参照元と閲覧先を7日と28日で切り替え、閲覧回数と未取得を区別する', () => {
  const profile = structuredClone(visitorFixture);
  const detail = visitorDetails(profile, catalog);
  assert.match(detail,/直前のページと閲覧先[^]*note.com[^]*サービス一覧[^]*閲覧回数[^]*6<[^]*\/contact\/[^]*参照元不明/);
  const record = profile.periods['28'].ga.referrals;
  record.rows = [{keys:['example.com/blog/ai','/services/'],views:13}];
  const html = visitorDetails(profile, catalog, new URLSearchParams('audience_range=28'));
  assert.match(html,/example.com\/blog\/ai[^]*13<\/td>/);
  assert.doesNotMatch(html,/note\.com/);
  delete profile.periods['7'].ga.referrals;
  assert.match(visitorDetails(profile,catalog),/参照元データはまだありません/);
});
