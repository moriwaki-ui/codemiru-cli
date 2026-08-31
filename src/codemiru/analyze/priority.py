"""保守優先度の算出と寄与の分解。

単一のスコアだけを出すことはしない。5 つの観点それぞれについて
「生値・順位・スコアへの寄与」を保持し、合計が必ずスコアに一致するようにする。
「なぜこの順位なのか」を足し算で説明できることが、この製品の中心的な価値である。

絶対的な閾値は持たない。対象コードベースの規模や性質はさまざまで、
「500 行以上は危険」のような閾値は移植できないため、
すべての指標を対象コードベース内でのパーセンタイル順位に正規化する。
"""

from bisect import bisect_left
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from codemiru.models import Confidence, PriorityWeights

PRIORITY_DESCRIPTION = """
保守の優先度は、次の 5 つの観点を重み付けして合計した 0〜100 の数値です。

- size        規模。読む負荷の大きさ（行数、最大の定義の行数）
- complexity  複雑度。変更ミスの起きやすさ（最大・合計の循環的複雑度、ネスト深さ）
- churn       変更頻度。実際に触られているか（コミット数、変更行数、変更者数）
- test_gap    テスト不足。変更時の安全網の薄さ（参照するテストの少なさ）
- coupling    結合度。変更の波及範囲（fan-in、fan-out、循環依存への参加）

各指標は絶対的な閾値ではなく、対象コードベース内での順位に正規化します。

    順位 = 自分より小さい値を持つファイル数 ÷ （ファイル数 − 1）

つまり「自分以外のファイルのうち、自分より小さいものの割合」です。
同じ値のファイルが多い場合、それらは揃って低い順位になります
（全員が同じ値なら、その観点では優先順位を付けられないため）。

観点の順位は、その観点に属する指標の順位の平均です。スコアと寄与は次で求めます。

    スコア = 100 × Σ(重み × 順位) ÷ Σ(重み)
    寄与   = 100 × 重み × 順位 ÷ Σ(重み)

したがって寄与の合計は必ずスコアに一致します。

値が得られなかった観点は分母から外し、残りの重みで再正規化します。
変更頻度を 0 とみなすと「変更されていない」という誤った判断になるためです。
""".strip()

# 観点と、それを構成する指標。順序は出力の決定性のため固定する。
ASPECTS: tuple[str, ...] = ("size", "complexity", "churn", "test_gap", "coupling")

_ASPECT_INDICATORS: Mapping[str, tuple[str, ...]] = {
    "size": ("loc", "max_definition_lines"),
    "complexity": ("max_complexity", "total_complexity", "max_nesting"),
    "churn": ("churn_commits", "churn_changed_lines", "churn_authors"),
    "test_gap": ("test_gap",),
    "coupling": ("fan_in", "fan_out", "in_cycle"),
}

_TEST_ESTIMATE_CAVEAT = "テスト参照数は import と命名からの推定です。実行カバレッジではありません。"
_CHURN_MISSING_CAVEAT = "変更頻度を取得できなかったため、この観点をスコアから除外しています。"
_TEST_FILE_CAVEAT = "テストファイル自身のため、テスト不足の観点をスコアから除外しています。"
_PARSE_ERROR_CAVEAT = "構文エラーのため、複雑度と依存関係の指標を測定できていません。"


@dataclass(frozen=True, slots=True)
class FileSignals:
    """優先度算出に使う 1 ファイル分の入力値。

    各解析器の結果をここに集約してから優先度を計算する。
    こうすることで優先度の計算そのものは他のモジュールに依存せず、
    値を直接与えるだけで検証できる。

    Attributes:
        relative: 解析ルートからの相対パス。
        module: モジュール名。
        is_test: テストファイル自身かどうか。
        has_parse_error: 構文エラーで一部の指標が測れなかったかどうか。
        loc: 物理行数。
        max_definition_lines: 最も長い関数・クラスの行数。
        max_complexity: 関数・メソッドの循環的複雑度の最大値。
        total_complexity: ファイル全体の循環的複雑度の合計。
        max_nesting: 最大ネスト深さ。
        fan_in: このモジュールに依存している内部モジュール数。
        fan_out: このモジュールが依存している内部モジュール数。
        in_cycle: 循環依存に含まれるかどうか。
        test_refs: 参照しているテストの推定件数。
        churn_commits: 期間内のコミット数。取得できなかった場合は None。
        churn_changed_lines: 期間内の変更行数。取得できなかった場合は None。
        churn_authors: 期間内の変更者数。取得できなかった場合は None。
    """

    relative: str
    module: str
    is_test: bool
    has_parse_error: bool
    loc: int
    max_definition_lines: int
    max_complexity: int
    total_complexity: int
    max_nesting: int
    fan_in: int
    fan_out: int
    in_cycle: bool
    test_refs: int
    churn_commits: int | None
    churn_changed_lines: int | None
    churn_authors: int | None


@dataclass(frozen=True, slots=True)
class Indicator:
    """観点を構成する 1 つの指標。

    Attributes:
        name: 指標名。
        value: 生値。値が得られなかった場合は None。
        rank: コードベース内での順位（0.0〜1.0）。値が無い場合は None。
    """

    name: str
    value: float | None
    rank: float | None


@dataclass(frozen=True, slots=True)
class AspectScore:
    """1 つの観点のスコアへの寄与。

    Attributes:
        aspect: 観点名。
        weight: 設定された重み。
        available: この観点の値が得られたかどうか。
        rank: 観点の順位（指標の順位の平均）。値が無い場合は None。
        contribution: スコアへの寄与ポイント。全観点の合計がスコアに一致します。
        indicators: 内訳となる指標。
        note: 値が得られなかった場合の理由。
    """

    aspect: str
    weight: float
    available: bool
    rank: float | None
    contribution: float
    indicators: tuple[Indicator, ...]
    note: str


@dataclass(frozen=True, slots=True)
class PriorityScore:
    """1 ファイルの優先度。

    Attributes:
        relative: 解析ルートからの相対パス。
        module: モジュール名。
        score: 0〜100 の優先度。値が 1 つも得られない場合は 0。
        aspects: 観点ごとの寄与（ASPECTS の順で固定）。
        confidence: スコアの確度。確定値と推定値が混ざるため常に「混在」です。
        needs_verification: 人が確認すべき事項。
    """

    relative: str
    module: str
    score: float
    aspects: tuple[AspectScore, ...]
    confidence: Confidence
    needs_verification: tuple[str, ...]

    def contribution_of(self, aspect: str) -> float:
        """指定した観点の寄与ポイントを返します。

        Args:
            aspect: 観点名。

        Returns:
            寄与ポイント。未知の観点は 0。
        """
        for found in self.aspects:
            if found.aspect == aspect:
                return found.contribution
        return 0.0

    def aspect_of(self, aspect: str) -> AspectScore | None:
        """指定した観点の内訳を返します。

        Args:
            aspect: 観点名。

        Returns:
            観点の内訳。未知の観点は None。
        """
        for found in self.aspects:
            if found.aspect == aspect:
                return found
        return None


@dataclass(frozen=True, slots=True)
class PriorityResult:
    """優先度算出の結果。

    Attributes:
        scores: 優先度の高い順、同点なら相対パスの昇順。
        by_relative: 相対パス -> 優先度。
    """

    scores: tuple[PriorityScore, ...]
    by_relative: Mapping[str, PriorityScore]


def compute_priorities(signals: Sequence[FileSignals], weights: PriorityWeights) -> PriorityResult:
    """ファイルごとの保守優先度を算出します。

    計算方法は `PRIORITY_DESCRIPTION` のとおりです。

    Args:
        signals: 各ファイルの入力値。
        weights: 観点ごとの重み。

    Returns:
        優先度の高い順に並んだ結果。
    """
    ranks = _rank_indicators(signals)

    scored = [_score_one(index, signal, ranks, weights) for index, signal in enumerate(signals)]
    ordered = tuple(sorted(scored, key=lambda s: (-s.score, s.relative)))
    return PriorityResult(
        scores=ordered,
        by_relative={score.relative: score for score in ordered},
    )


def percentile_ranks(values: Sequence[float | None]) -> list[float | None]:
    """値の列をパーセンタイル順位（0.0〜1.0）に変換します。

    順位は「自分より小さい値を持つ要素の数 ÷ （値がある要素数 − 1）」です。
    None は順位を計算せず None のままにし、分母にも含めません。

    同じ値が多数ある場合、それらは揃って低い順位になります。
    例えば全体の 8 割が 0 のとき、その 8 割はすべて 0.0 になります。

    Args:
        values: 生値の列。値が無い要素は None。

    Returns:
        入力と同じ長さの順位の列。
    """
    present = sorted(value for value in values if value is not None)
    if len(present) <= 1:
        return [None if value is None else 0.0 for value in values]

    denominator = len(present) - 1
    return [
        None if value is None else bisect_left(present, value) / denominator for value in values
    ]


def _rank_indicators(signals: Sequence[FileSignals]) -> Mapping[str, list[float | None]]:
    """指標ごとに、全ファイル分の順位を求めます。"""
    ranks: dict[str, list[float | None]] = {}
    for indicators in _ASPECT_INDICATORS.values():
        for name in indicators:
            values = [_indicator_value(signal, name) for signal in signals]
            ranks[name] = percentile_ranks(values)
    return ranks


def _indicator_value(signal: FileSignals, name: str) -> float | None:
    """1 ファイルの指標の生値を返します。値が無い場合は None。"""
    if name == "test_gap":
        # テスト参照が少ないほど高い順位にしたいので符号を反転する。
        # テストファイル自身は対象外（順位付けの母集団からも外れる）。
        return None if signal.is_test else float(-signal.test_refs)
    if name == "in_cycle":
        return float(signal.in_cycle)
    value: int | None = getattr(signal, name)
    return None if value is None else float(value)


def _score_one(
    index: int,
    signal: FileSignals,
    ranks: Mapping[str, list[float | None]],
    weights: PriorityWeights,
) -> PriorityScore:
    """1 ファイル分のスコアと寄与を組み立てます。"""
    aspect_ranks: dict[str, float | None] = {}
    aspect_indicators: dict[str, tuple[Indicator, ...]] = {}

    for aspect in ASPECTS:
        indicators = tuple(
            Indicator(
                name=name,
                value=_indicator_value(signal, name),
                rank=ranks[name][index],
            )
            for name in _ASPECT_INDICATORS[aspect]
        )
        aspect_indicators[aspect] = indicators
        available = [i.rank for i in indicators if i.rank is not None]
        aspect_ranks[aspect] = sum(available) / len(available) if available else None

    weight_of = {
        "size": weights.size,
        "complexity": weights.complexity,
        "churn": weights.churn,
        "test_gap": weights.test_gap,
        "coupling": weights.coupling,
    }
    total_weight = sum(weight_of[aspect] for aspect in ASPECTS if aspect_ranks[aspect] is not None)

    aspects: list[AspectScore] = []
    score = 0.0
    for aspect in ASPECTS:
        rank = aspect_ranks[aspect]
        weight = weight_of[aspect]
        if rank is None or total_weight <= 0.0:
            contribution = 0.0
        else:
            contribution = 100.0 * weight * rank / total_weight
        score += contribution
        aspects.append(
            AspectScore(
                aspect=aspect,
                weight=weight,
                available=rank is not None,
                rank=rank,
                contribution=contribution,
                indicators=aspect_indicators[aspect],
                note=_aspect_note(aspect, signal, available=rank is not None),
            )
        )

    return PriorityScore(
        relative=signal.relative,
        module=signal.module,
        score=score,
        aspects=tuple(aspects),
        confidence=Confidence.MIXED,
        needs_verification=_needs_verification(signal, aspect_ranks),
    )


def _aspect_note(aspect: str, signal: FileSignals, *, available: bool) -> str:
    """観点ごとの補足説明を返します。"""
    if available:
        return ""
    if aspect == "churn":
        return _CHURN_MISSING_CAVEAT
    if aspect == "test_gap" and signal.is_test:
        return _TEST_FILE_CAVEAT
    # 値が欠けうるのは churn と test_gap だけなので、ここには到達しない。
    # 観点を追加したときに理由が空欄にならないよう、防御的に残している。
    return "この観点の値を得られませんでした。"  # pragma: no cover


def _needs_verification(
    signal: FileSignals, aspect_ranks: Mapping[str, float | None]
) -> tuple[str, ...]:
    """人が確認すべき事項を組み立てます。"""
    items = [_TEST_ESTIMATE_CAVEAT]
    if aspect_ranks["churn"] is None:
        items.append(_CHURN_MISSING_CAVEAT)
    if signal.is_test:
        items.append(_TEST_FILE_CAVEAT)
    if signal.has_parse_error:
        items.append(_PARSE_ERROR_CAVEAT)
    return tuple(items)
