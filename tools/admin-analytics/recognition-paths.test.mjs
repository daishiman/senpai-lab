import test from 'node:test';
import assert from 'node:assert/strict';
import { intakeByKey } from './intake-form.mjs';
import { recognitionResponse, recognitionSummary, RECOGNITION_OPTIONS } from './recognition-paths.mjs';

const field = intakeByKey.get('recognition_paths');
const [google, overview, chatgptSearch] = RECOGNITION_OPTIONS;
const unknown = RECOGNITION_OPTIONS.at(-1);
const after = '2026-12-23T04:00:00Z';
const row = (value, extra = {}) => ({ received_at: after,
  metadata: JSON.stringify({ answers:[{ id:'new-question', title:field.title, value }] }), ...extra });

test('選択肢・複数回答・旧回答・未回答・不明・未知の値を混同しない', () => {
  assert.deepEqual(recognitionResponse(row([chatgptSearch, google, google])), {state:'answered', paths:[google, chatgptSearch]});
  assert.deepEqual(recognitionResponse(row(overview)), {state:'answered', paths:[overview]});
  assert.deepEqual(recognitionResponse(row([unknown])), {state:'answered', paths:[unknown]});
  const oldForm = row(['Google検索（通常の検索結果）','ChatGPT検索（出典リンク付きのWeb検索）','Perplexity','その他の生成AI']);
  assert.deepEqual(recognitionResponse(oldForm), {state:'answered', paths:[google,chatgptSearch,'その他の生成AI']});
  assert.match(oldForm.metadata, /Perplexity/);
  for (const input of ['', null, []]) assert.equal(recognitionResponse(row(input)).state, 'unanswered');
  for (const input of [false, ['未定義の値'], {label:google}]) assert.equal(recognitionResponse(row(input)).state, 'invalid');
  assert.equal(recognitionResponse({metadata:'不正なJSON'}).state, 'unavailable');
  assert.equal(recognitionResponse({metadata:JSON.stringify({answers:[{id:'old',title:'旧質問',value:google}]})}).state, 'unavailable');
  const answer = {id:'new-question',title:field.title,value:[google]};
  assert.equal(recognitionResponse({received_at:after,metadata:JSON.stringify({answers:[answer,answer]})}).state, 'invalid');
  const original = field.introducedAt;
  try {
    field.introducedAt = '2026-12-21T06:00:00Z';
    assert.equal(recognitionResponse(row('', {received_at:'2026-12-19T02:00:00Z'})).state, 'unavailable');
    assert.equal(recognitionResponse(row([google], {received_at:'2026-12-19T02:00:00Z'})).state, 'answered');
    assert.equal(recognitionResponse(row('', {received_at:'2026-12-21T06:00:00Z'})).state, 'unanswered');
  } finally { field.introducedAt = original; }
});

test('フォームと案件の期間・複数受信・未案件・無効・未回答・記録なしを個別に数える', () => {
  const prior = '2026-12-20T01:00:00Z';
  const period = date => date === after ? 'current' : date === prior ? 'previous' : null;
  const contacts = [row([google, unknown], {case_id:'active'}), row([google, overview], {case_id:'active'}),
    row([unknown]), row('', {case_id:'blank'}), row(['不正'], {case_id:'invalid'}),
    {received_at:after, metadata:'{}',case_id:'missing'}, row([google], {received_at:prior, case_id:'previous'}),
    row([google], {received_at:null})];
  const valid = (id, first = after, extra = {}) => ({id,status:'active',countable:1,verdict:'valid',first_received_at:first,...extra});
  const cases = [valid('active'),valid('blank'),valid('invalid'),valid('missing'),valid('previous',prior),
    valid('inactive',after,{status:'withdrawn'}),valid('test',after,{countable:0}),valid('pending',after,{verdict:'pending'}),valid('old',null)];
  // 過去回答だけは別条件のテストとして現在の設問開始前の空欄補完ルールを避ける。
  const original = field.introducedAt;
  try {
    field.introducedAt = undefined;
    const result = recognitionSummary(contacts,cases,period);
    assert.equal(result.forms.current.total, 6);
    assert.equal(result.forms.current.confirmed, 2);
    assert.equal(result.forms.current.unknownOnly, 1);
    assert.equal(result.forms.current.unanswered, 1);
    assert.equal(result.forms.current.invalid, 1);
    assert.equal(result.forms.current.unavailable, 1);
    assert.equal(result.validCases.current.total, 4);
    assert.equal(result.validCases.current.answered, 1);
    assert.equal(result.validCases.current.selections, 3);
    assert.equal(result.validCases.current.channels[google], 1);
    assert.equal(result.validCases.current.channels[overview], 1);
    assert.equal(result.validCases.current.channels[unknown], 1);
    assert.equal(result.forms.previous.total, 1);
    assert.equal(result.validCases.previous.total, 1);
  } finally { field.introducedAt = original; }
});
