import { regions, places, focus } from './hyogo-areas.mjs';
import { number } from './charts.mjs';

// 同じ検索語・地点では最新の成功を使う。当日に再取得できた場合は保留を解除する。
function rankLookup(report) {
  const key = (term, city) => (city ?? focus) + ' ' + term;
  const latest = new Map();
  for (const row of Array.isArray(report?.rows) ? report.rows : []) {
    const id = key(row.term, row.city);
    if (!latest.has(id) || latest.get(id).day <= row.day) latest.set(id, row);
  }
  const issues = new Map();
  for (const item of Array.isArray(report?.issues) ? report.issues : []) {
    if (item.day && report.day && item.day !== report.day) continue;
    const id = key(item.term, item.city);
    if (!report.day || latest.get(id)?.day !== report.day) issues.set(id, item);
  }
  return (term, city) => {
    const id = key(term, city);
    return { row: latest.get(id), issue: issues.get(id) };
  };
}

export function rank(row) {
  if (row.position) return `${number(row.position)}位`;
  if (row.depth > 0 && row.depth < 5) return `取得${number(row.depth)}件のため順位は未確定`;
  return row.depth ? `${number(row.depth)}件に掲載なし` : '自然検索の結果なし';
}

// 地域は検索語の先頭。実際に検索した端末の地点・前日の順位・保留を分ける。
// 要約・確認状況・順位表で同じ当日データと検索語の並びを使う。
export function searchObservations(report) {
  const lookup = rankLookup(report);
  const daily = [...new Set(report?.daily ?? [])];
  return { lookup, daily, groups: priorityRegions(report, lookup, daily) };
}

export function searchThemes(report, daily = report?.daily) {
  const themes = new Map();
  if (!report?.day || !daily?.length || !Array.isArray(report.rows) || report.cities?.length !== 2) return themes;
  for (const term of daily) {
    const [area, ...words] = term.split(' ');
    if (!places.includes(area) || !words.length) continue;
    if (!themes.has(area)) themes.set(area, new Set());
    themes.get(area).add(words.join(' '));
  }
  return themes;
}

function priorityRegions(report, lookup, daily) {
  const themes = searchThemes(report, daily);
  if (!themes.size) return [];
  return regions.map((name, index) => {
    const area = places[index];
    const topics = [...(themes.get(area) ?? [])].map(topic => {
      const term = area + ' ' + topic;
      const observations = report.cities.map(city => {
        const { row, issue } = lookup(term, city);
        return { row: row?.day === report.day ? row : null, held: Boolean(issue) };
      });
      return {topic, observations};
    });
    const listed = topics.filter(t => t.observations.some(x => x.row?.position)).length;
    const points = topics.flatMap(t => t.observations);
    const complete = topics.filter(t => t.observations.every(x => x.row)).length;
    const known = points.filter(x => x.row).length;
    const pending = points.filter(x => x.held).length;
    const single = known - report.cities.length * complete;
    return { name, area, topics, listed, known, pending, complete, single, missing: points.length - known - pending };
  }).filter(group => group.topics.length);
}
