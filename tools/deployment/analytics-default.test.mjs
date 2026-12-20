import assert from 'node:assert/strict';
import { test } from 'node:test';
import { onRequestGet } from '../../functions/api/analytics-default.js';

test('日本からのアクセスだけ初期計測を有効にする', async () => {
  for (const [request, enabled] of [
    [{ cf: { country: 'JP' } }, true],
    [{ cf: { country: 'DE' } }, false],
    [{ cf: { country: 'XX' } }, false],
    [{}, false],
  ]) {
    const response = onRequestGet({ request });
    assert.equal(response.headers.get('Cache-Control'), 'private, no-store');
    assert.deepEqual(await response.json(), { enabled });
  }
});
