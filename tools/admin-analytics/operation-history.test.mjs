import assert from 'node:assert/strict';
import test from 'node:test';
import { loadOperationHistory, renderOperationHistory } from './operation-history.mjs';

test('運用履歴は接続・取得状態と実行記録を表示する', async () => {
  assert.match(renderOperationHistory(await loadOperationHistory({})), /接続を待って/);
  const failed = {ANALYTICS_HISTORY_DB:{prepare(){throw Error('private')}}};
  assert.match(renderOperationHistory(await loadOperationHistory(failed)), /読み込めません/);
  const run = {run_id:'1',attempt:1,kind:'deployment',commit_sha:'a'.repeat(40),status:'success',stage:'complete',run_url:'https://github.com/daishiman/senpai-lab/actions/runs/1',checked_at:'2026-12-19'};
  const env = {ANALYTICS_HISTORY_DB:{prepare(){return {all:async()=>({results:[run]})}}}};
  const value = await loadOperationHistory(env);
  assert.equal(value.status,'ready');
  assert.match(renderOperationHistory(value), /成功/);
  assert.match(renderOperationHistory(value), /GitHub Actionsログ/);
  assert.match(renderOperationHistory({status:'ready',runs:[{...run,status:'unknown',stage:'unknown',kind:'health',run_url:'javascript:alert(1)'}]}), /定期監視/);
  assert.doesNotMatch(renderOperationHistory({status:'ready',runs:[{...run,run_url:'javascript:alert(1)'}]}), /javascript:/);
  assert.match(renderOperationHistory({status:'ready'}), /取得済みのデータがありません/);
  assert.deepEqual(await loadOperationHistory({ANALYTICS_HISTORY_DB:{prepare:()=>({all:async()=>({})})}}),{status:'ready',runs:[]});
});
