// 強調の動きの正本。ページでは種類（kind / emphasis）だけを選び、動き・速さ・開始の値を直接書かない。
// 動きは「その情報をどう受け取ってほしいか」から決める。理由を書けない動きは足さない。
// 動かすのは、1ページで数字が2か所、一文が2か所まで。完成した全ページを tools/site-quality/アニメーション点検.py が数える。

/**
 * 数字の動き。正しい値は最初からHTMLにあり、途中の値は読み上げ・検索・コピー・印刷に出さない。
 * count-down … 高い額から素早く下がり、正しい額で止まる。
 * count-up   … 0から積み上がり、正しい値で止まる。増えるほど良い意味になる数だけに使う。
 */
export const numberMotions = {
  price: {
    motion: 'count-down',
    place: '料金の節の金額、サービス一覧とトップで主力サービスの料金',
    feeling: '思っていたより手が届く',
    reason: '0から増えると値上がりの印象になるため、必ず上から下げる。素早く下げ、止まった額だけを読んでもらう。「通常価格」や取り消し線は付けず、値引きとは書かない。料金が並ぶトップとサービス一覧では、主力の1つだけを動かす。全部が動くと目が散り、額を見比べにくい。ほかの料金は、そのサービスのページで動かす。',
  },
  scale: {
    motion: 'count-up',
    place: '交流会が目指す人数',
    feeling: '人の輪が広がっていく',
    reason: '人数は増えるほど良い意味になる。目標の人数なので、達成した実績のようには書かない。',
  },
  result: {
    motion: 'count-up',
    place: '試算の結果で、短くなる時間',
    feeling: '自分の時間が積み上がっていく',
    reason: '生まれる時間は増えるほど良い意味になる。時間が増えてしまう結果では動かさない。',
  },
} as const satisfies Record<string, { motion: 'count-down' | 'count-up', place: string, feeling: string, reason: string }>

/** 料金を下げ始める額。20万円を超える料金は100万円から、それ以下は次の10万円の区切りから下げる。 */
export function priceStart(amount: number) {
  return amount > 200_000 ? 1_000_000 : (Math.floor(amount / 100_000) + 1) * 100_000
}

/**
 * 要点の一文の動き。どれも左から少しだけ入り、行き過ぎずに止まる。文字の濃さは変えず、途中でも読める。
 * entry=最初の画面にあるので、読み込みの直後に動く。それ以外は読む位置に来てから動く。
 */
export const phraseMotions = {
  promise: {
    entry: true,
    place: 'トップの題名のすぐ下',
    feeling: '任せきりにせず、一緒に決めてくれる',
    reason: '題名の次に読んでほしい約束。題名が止まった後に入れ、読む順番を示す。',
  },
  principle: {
    entry: false,
    place: 'サービス詳細の「できること」の冒頭',
    feeling: '道具を売るのではなく、仕事の流れから考えてくれる',
    reason: '続く一覧の読み方を決める考え方なので、項目より先に目を留めてもらう。',
  },
  core: {
    entry: true,
    place: '記事の「この記事で伝えたいこと」',
    feeling: 'この記事の要点がすぐに分かる',
    reason: '最後まで読まない人にも、結論の一文だけは届くようにする。',
  },
  change: {
    entry: false,
    place: '実績ページの最初の「確認した変化」',
    feeling: '実際に仕事が変わった',
    reason: '取り組みの説明より、起きた変化に目を留めてもらう。並ぶ事例の1件目だけにする。',
  },
} as const satisfies Record<string, { entry: boolean, place: string, feeling: string, reason: string }>

export type NumberKind = keyof typeof numberMotions
export type PhraseKind = keyof typeof phraseMotions
