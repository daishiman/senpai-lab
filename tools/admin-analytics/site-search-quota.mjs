// サイト内検索のAIを、無料の回数の中に収める。検索した言葉と送信元は保存しない。
const minuteMs = 60_000;
const hourMs = 3_600_000;

// サイト全体の上限。送信元を変えながら続けられても、1日分を短時間で使い切れないようにする。
export const siteLimits = { minute: 20, hour: 120 };
// 1つの送信元の上限。全体の枠を1か所からの連続検索だけで使い切れないよう、全体より小さくする。
export const senderLimits = { minute: 10, hour: 40 };
const maxSenders = 5000;

/**
 * 1日・1時間・1分の枠をまとめて1回分取る。取れたらtrue。
 * 確認と加算を1つのSQLで行い、同時に届いても上限を超えないようにする。
 * サーバー間の時計のずれで古い時刻が届いても、数え直しは起こさない。
 */
export async function reserveSearch(db, perDay, now = Date.now()) {
  if (!db?.prepare || !(perDay > 0)) return false;
  const row = await db.prepare(`INSERT INTO site_search_quota (day, used, hour, hour_used, minute, minute_used)
    VALUES (?1, 1, ?2, 1, ?3, 1)
    ON CONFLICT(day) DO UPDATE SET
      used = used + 1,
      hour_used = CASE WHEN ?2 > hour THEN 1 ELSE hour_used + 1 END,
      hour = MAX(hour, ?2),
      minute_used = CASE WHEN ?3 > minute THEN 1 ELSE minute_used + 1 END,
      minute = MAX(minute, ?3)
    WHERE used < ?4 AND (?2 > hour OR hour_used < ?5) AND (?3 > minute OR minute_used < ?6)
    RETURNING used`)
    // Cloudflareの無料枠と同じく、UTCの日付（日本時間の午前9時）で切り替える。
    .bind(new Date(now).toISOString().slice(0, 10), Math.floor(now / hourMs), Math.floor(now / minuteMs), perDay, siteLimits.hour, siteLimits.minute)
    .first();
  return Number.isInteger(row?.used);
}

// IPv6は1つの回線に多数の番号が割り当てられるため、回線を表す前半だけを見る。
function senderKey(address) {
  if (!address.includes(':')) return address;
  const [head, tail] = address.toLowerCase().split('::');
  const front = head ? head.split(':') : [];
  const back = tail ? tail.split(':') : [];
  const groups = tail === undefined ? front : [...front, ...Array(Math.max(0, 8 - front.length - back.length)).fill('0'), ...back];
  return groups.slice(0, 4).map(group => group.replace(/^0+(?=.)/, '')).join(':');
}

/** 送信元ごとの回数を、動作中のメモリーだけで数える。1時間ごとにすべて忘れる。 */
export function createSenderLimit() {
  let hour = 0;
  let senders = new Map();
  return (address, now = Date.now()) => {
    const currentHour = Math.floor(now / hourMs);
    if (currentHour !== hour) { hour = currentHour; senders = new Map(); }
    const key = senderKey(address || '不明');
    const minute = Math.floor(now / minuteMs);
    const sender = senders.get(key) ?? { total: 0, minute, count: 0 };
    if (sender.minute !== minute) { sender.minute = minute; sender.count = 0; }
    if (sender.total >= senderLimits.hour || sender.count >= senderLimits.minute) return false;
    // 大量の送信元を使われても、メモリーを使い切らないようにする。
    if (!senders.has(key) && senders.size >= maxSenders) return false;
    sender.total++;
    sender.count++;
    senders.set(key, sender);
    return true;
  };
}
