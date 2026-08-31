"""保守改善バックログの生成。

順位そのものではなく「何を検討すべきか」を候補として並べる。
これは自動修正ツールではないため、見出しはすべて「検討」で終える。
何をするかを決めるのは人である。

P1/P2/P3 は絶対的な危険度ではなく、**このバックログの中での順序**である。
スコアが対象コードベース内での相対順位である以上、絶対的な閾値は置けない。
"""

import math
from collections.abc import Sequence
from typing import Literal

from codemiru.models import AspectEntry, BacklogItem, Confidence, FileEntry
from codemiru.report.explain import explain_evidence, explain_priority

# バックログに載せる下限。どの観点も平均以下のファイルは対象にしない。
NOTABLE_RANK = 0.5

# 優先度ラベルの割り当て割合（上位から順に）。
P1_RATIO = 0.2
P2_RATIO = 0.3

# 支配的な観点ごとの見出し。断定を避け「検討」で終える。
_TITLE_BY_ASPECT: dict[str, str] = {
    "size": "`{path}` の分割を検討",
    "complexity": "`{path}` の複雑な処理の整理を検討",
    "churn": "`{path}` は変更が多い。設計の見直しを検討",
    "test_gap": "`{path}` のテスト追加を検討",
    "coupling": "`{path}` の依存関係の整理を検討",
}

PRIORITY_CAVEAT = (
    "P1/P2/P3 はこのバックログ内での順序です。"
    "絶対的な危険度ではありません（スコアは対象コードベース内での相対順位です）。"
)


def build_backlog(files: Sequence[FileEntry], *, top_n: int) -> list[BacklogItem]:
    """改善バックログを組み立てます。

    いずれかの観点が平均以上のファイルだけを対象にし、優先度の高い順に
    最大 `top_n` 件を選びます。P1/P2/P3 はその中での順位で決まります。

    Args:
        files: 解析結果のファイル一覧。
        top_n: バックログに載せる最大件数。

    Returns:
        優先度の高い順に並んだバックログ項目。
    """
    candidates = [entry for entry in files if _dominant_aspect(entry) is not None]
    ordered = sorted(candidates, key=lambda e: (-e.priority.score, e.path))[:top_n]

    return [
        _build_item(entry, index=index, total=len(ordered)) for index, entry in enumerate(ordered)
    ]


def priority_label(index: int, total: int) -> Literal["P1", "P2", "P3"]:
    """バックログ内の順位から優先度ラベルを決めます。

    上位 20%（最低 1 件）が P1、次の 30% が P2、残りが P3 です。
    絶対的な閾値を使わないのは、スコアが対象コードベース内での
    相対順位であり、他のコードベースと比較できないためです。

    Args:
        index: 0 から始まる順位。
        total: バックログの総件数。

    Returns:
        "P1" / "P2" / "P3" のいずれか。
    """
    first = max(1, math.ceil(total * P1_RATIO))
    second = math.ceil(total * P2_RATIO)
    if index < first:
        return "P1"
    if index < first + second:
        return "P2"
    return "P3"


def build_title(entry: FileEntry) -> str:
    """支配的な観点から見出しを作ります。

    Args:
        entry: 対象ファイル。

    Returns:
        「〜を検討」で終わる見出し。
    """
    aspect = _dominant_aspect(entry)
    if aspect is None:
        return f"`{entry.path}` の状況確認"
    return _TITLE_BY_ASPECT[aspect.aspect].format(path=entry.path)


def _build_item(entry: FileEntry, *, index: int, total: int) -> BacklogItem:
    """バックログ項目 1 件を組み立てます。"""
    return BacklogItem(
        id=f"B-{index + 1:03d}",
        priority=priority_label(index, total),
        target=entry.path,
        title=build_title(entry),
        score=entry.priority.score,
        contributions=dict(entry.priority.contributions),
        reason=explain_priority(entry),
        evidence=explain_evidence(entry),
        confidence=Confidence.MIXED,
        needs_verification=[*entry.priority.needs_verification, PRIORITY_CAVEAT],
    )


def _dominant_aspect(entry: FileEntry) -> AspectEntry | None:
    """最も順位の高い観点を返します。

    NOTE: 寄与ではなく順位で選ぶ。寄与は重みの影響を受けるため、
    「重みが大きい観点」が常に見出しになってしまう。見出しが答えるべきは
    「このファイルの何を見ればよいか」であり、それは他のファイルと比べて
    最も極端な観点（＝順位）である。総合的な緊急度はスコアが表す。

    同順位のときは寄与の大きい順、それも同じなら観点名の昇順です。

    平均以上（順位 0.5 以上）の観点が無い場合は None を返します。
    どの観点も平均以下のファイルは、改善候補として挙げる根拠がないためです。
    """
    candidates = [
        aspect
        for aspect in entry.priority.aspects
        if aspect.available and aspect.rank is not None and aspect.rank >= NOTABLE_RANK
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda a: (-(a.rank or 0.0), -a.contribution, a.aspect))
