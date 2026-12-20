"""同じ施策IDの観測根拠を一つにまとめる。"""


def merge_recommendations(items):
    """受け取った順位のまま、同一IDの最上位の行に異なる根拠を集める。

    最上位の行は同一オブジェクトを使う。自動改善の候補との対応を保つため。
    優先度を再計算したり、根拠が複数あることを理由に加点したりしない。
    """
    merged = {}
    for item in items:
        identifier = item['id']
        if identifier not in merged:
            merged[identifier] = item
            continue
        current = merged[identifier]
        reasons = list(dict.fromkeys(reason for row in (current, item)
                                     for reason in row.get('why_details', [row.get('why')]) if reason))
        if reasons:
            current['why_details'] = reasons
            current['why'] = ' '.join(reasons)
        evidence = list(dict.fromkeys(value for row in (current, item) for value in row.get('evidence', [])))
        if evidence:
            current['evidence'] = evidence
    return list(merged.values())
