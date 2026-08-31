"""優先理由の自然文と根拠の生成。

スコアの数値だけを出さないことが本製品の中心的な約束であり、
「なぜこの順位なのか」を人が読める文にするのがこのモジュールの役割である。

生成に使うのは analysis.json に含まれる値だけである。解析をやり直さずに
説明文を作り直せるようにするため、また同じ入力から同じ文が出るようにするため。
"""

from codemiru.models import AspectEntry, FileEntry

# 観点の表示名。
ASPECT_LABELS: dict[str, str] = {
    "size": "規模",
    "complexity": "複雑度",
    "churn": "変更頻度",
    "test_gap": "テスト不足",
    "coupling": "結合度",
}

# 順位を言葉にするときの区切り。
# 数値の精度を偽らないため「上位 12.3%」のような細かい表現は使わない。
# ファイル数が少ないと順位の刻みは粗く、細かい数字は根拠のない精度になるため。
_RANK_BANDS: tuple[tuple[float, str], ...] = (
    (0.9, "最も高い部類（上位 1 割）"),
    (0.7, "高い部類（上位 3 割）"),
    (0.5, "平均を上回る水準"),
)

# 理由文に挙げる観点の最大数。
_MAX_REASONS = 3

# 表の「主な理由」に挙げる観点の順位の下限。
_HEADLINE_THRESHOLD = 0.7


def explain_priority(entry: FileEntry) -> str:
    """このファイルが上位に来た理由を自然文で返します。

    寄与の大きい観点から順に、順位を言葉で表して並べます。
    目立つ観点が無い場合はその旨を書きます。

    Args:
        entry: 対象ファイルの解析結果。

    Returns:
        1〜2 文の説明。
    """
    notable = _notable_aspects(entry, threshold=_RANK_BANDS[-1][0])
    if not notable:
        return (
            "どの観点も平均以下で、特に目立つ点はありません。"
            "他のファイルと比べた相対順位であることに注意してください。"
        )

    parts = [f"{ASPECT_LABELS[a.aspect]}が{_band_of(a.rank)}" for a in notable]
    return "、".join(parts) + "であることが、上位になった理由です。"


def explain_headline(entry: FileEntry) -> str:
    """表に載せる短い理由を返します。

    Args:
        entry: 対象ファイルの解析結果。

    Returns:
        「複雑度・規模が高い」のような短い語句。
    """
    notable = _notable_aspects(entry, threshold=_HEADLINE_THRESHOLD)
    if not notable:
        return "目立つ観点なし"
    return "・".join(ASPECT_LABELS[a.aspect] for a in notable[:2]) + "が高い"


def explain_evidence(entry: FileEntry) -> list[str]:
    """理由の根拠になる測定値を並べます。

    推定値には「推定」、取得できなかった値には「不明」と明示します。

    Args:
        entry: 対象ファイルの解析結果。

    Returns:
        根拠を表す短い文字列のリスト。
    """
    items = [f"{entry.loc} 行"]

    if entry.top_definitions:
        worst = entry.top_definitions[0]
        items.append(f"最大複雑度 {worst.complexity}（`{worst.qualname}` {worst.lineno} 行目）")
    elif entry.max_complexity:
        items.append(f"最大複雑度 {entry.max_complexity}")

    if entry.churn.commits is None:
        items.append("変更頻度は不明")
    else:
        items.append(f"{entry.churn.commits} 回変更（確定）")

    items.append(f"参照テスト {entry.test_refs.count} 件（推定）")

    if entry.in_cycle:
        items.append("循環依存に含まれる")
    if entry.fan_in or entry.fan_out:
        items.append(f"被参照 {entry.fan_in} / 参照 {entry.fan_out}")
    return items


def _notable_aspects(entry: FileEntry, *, threshold: float) -> list[AspectEntry]:
    """理由として挙げるに足る観点を、寄与の大きい順に返します。"""
    candidates = [
        aspect
        for aspect in entry.priority.aspects
        if aspect.available and aspect.rank is not None and aspect.rank >= threshold
    ]
    candidates.sort(key=lambda a: (-a.contribution, a.aspect))
    return candidates[:_MAX_REASONS]


def _band_of(rank: float | None) -> str:
    """順位を言葉に変換します。"""
    for threshold, label in _RANK_BANDS:
        if rank is not None and rank >= threshold:
            return label
    return "平均以下の水準"
