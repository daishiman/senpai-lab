// 自動集計のKVを更新しても、管理者が確認した回答の履歴は上書きされない。
export const providers = new Map([
  ['chatgpt-web', 'ChatGPT'], ['gemini-web', 'Gemini'], ['claude-web', 'Claude'],
  ['grok-web', 'Grok'], ['google-ai-mode', 'Google AIモード'], ['copilot-web', 'Copilot'],
]);
// 契約中の公式CLIで毎日確かめる参考値。画面で見る回答とは条件が違うため、手動の記録とは足さない。
export const autoProviders = new Map([
  ['codex-cli', 'Codex（ウェブ検索）'], ['claude-cli', 'Claude Code（ウェブ検索）'],
]);
export function autoChecks(report, id) {
  return (report?.auto?.results ?? []).filter(row => row.prompt_id === id
    && autoProviders.has(row.provider) && ['cited', 'named', 'absent'].includes(row.outcome));
}
export const outcomes = new Map([
  ['cited', '公式サイトを引用'], ['linked', '公式リンクのみ'], ['named', '社名のみ'],
  ['absent', '掲載なし'], ['unclear', '引用元を判定できず'],
]);
// 「判定保留」は記録済みだが、引用率の分母に入れない。リンクのみ・社名のみは引用に数えない。
export function citationCounts(answers) {
  const known = answers.filter(row => {
    const state = row.outcome ?? row.state;
    return state !== 'unclear' && outcomes.has(state);
  });
  const cited = known.filter(row => (row.outcome ?? row.state) === 'cited');
  const ratio = known.length ? cited.length + ' / ' + known.length : answers.length ? '引用未判定' : '未確認';
  return { known, cited, ratio };
}

export const todayInJapan = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Tokyo' });

export async function readChecks(db) {
  if (!db) return null;
  try {
    // 設問・媒体ごとの最新1件。過去の結果は月別の照合用に残す。
    const result = await db.prepare(`SELECT prompt_id,provider,checked_on,outcome,cited_path
      FROM regional_ai_checks AS a WHERE NOT EXISTS (
        SELECT 1 FROM regional_ai_checks AS b WHERE b.prompt_id=a.prompt_id AND b.provider=a.provider
        AND b.checked_on>a.checked_on)`).all();
    return result.results;
  } catch {
    return null;
  }
}

export async function recordCheck(form, db, prompts, origin, today = todayInJapan()) {
  const key = form.get('prompt');
  const provider = form.get('provider');
  const result = form.get('outcome');
  const day = form.get('checked_on');
  if (!prompts.some(row => row.id === key) || !providers.has(provider) || !outcomes.has(result) ||
      typeof day !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(day) || day > today || day < '2026-12-26' ||
      !Number.isFinite(Date.parse(day)) || new Date(day).toISOString().slice(0,10) !== day) return 400;
  const link = String(form.get('page') ?? '').trim();
  let path = null;
  if (['cited','linked'].includes(result)) {
    if (!URL.canParse(link)) return 400;
    const url = new URL(link);
    if (url.origin !== origin || url.username || url.password || !/^\/(?:[a-z0-9._-]+\/)*$/.test(url.pathname) ||
        url.pathname.length > 200 || /^\/(?:admin|api|_astro)\//.test(url.pathname)) return 400;
    path = url.pathname;
  } else if (link) return 400;
  await db.prepare(`INSERT INTO regional_ai_checks(prompt_id,provider,checked_on,outcome,cited_path,recorded_at)
    VALUES(?,?,?,?,?,?) ON CONFLICT(prompt_id,provider,checked_on) DO UPDATE SET
    outcome=excluded.outcome,cited_path=excluded.cited_path,recorded_at=excluded.recorded_at`)
    .bind(key,provider,day,result,path,new Date().toISOString()).run();
  return 303;
}
