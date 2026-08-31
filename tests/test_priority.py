"""優先度算出（codemiru.analyze.priority）のテスト。"""

import pytest

from codemiru.analyze.priority import (
    ASPECTS,
    FileSignals,
    PriorityResult,
    compute_priorities,
    percentile_ranks,
)
from codemiru.models import Confidence, PriorityWeights


def signal(
    relative: str,
    *,
    is_test: bool = False,
    has_parse_error: bool = False,
    loc: int = 0,
    max_definition_lines: int = 0,
    max_complexity: int = 0,
    total_complexity: int = 0,
    max_nesting: int = 0,
    fan_in: int = 0,
    fan_out: int = 0,
    in_cycle: bool = False,
    test_refs: int = 0,
    churn_commits: int = 0,
    churn_changed_lines: int = 0,
    churn_authors: int = 0,
    has_churn: bool = True,
) -> FileSignals:
    """既定値を持つ FileSignals を作る。指定した項目だけ上書きする。

    `has_churn=False` にすると変更頻度の 3 指標をすべて None にする
    （git が使えなかった状況を再現する）。
    """
    return FileSignals(
        relative=relative,
        module=relative.removesuffix(".py").replace("/", "."),
        is_test=is_test,
        has_parse_error=has_parse_error,
        loc=loc,
        max_definition_lines=max_definition_lines,
        max_complexity=max_complexity,
        total_complexity=total_complexity,
        max_nesting=max_nesting,
        fan_in=fan_in,
        fan_out=fan_out,
        in_cycle=in_cycle,
        test_refs=test_refs,
        churn_commits=churn_commits if has_churn else None,
        churn_changed_lines=churn_changed_lines if has_churn else None,
        churn_authors=churn_authors if has_churn else None,
    )


def result_of(*signals: FileSignals, weights: PriorityWeights | None = None) -> PriorityResult:
    return compute_priorities(signals, weights or PriorityWeights())


# --- パーセンタイル順位 ---------------------------------------------------


def test_percentile_ranks_of_distinct_values() -> None:
    assert percentile_ranks([10.0, 20.0, 30.0]) == [0.0, 0.5, 1.0]


def test_percentile_ranks_smallest_is_zero_and_largest_is_one() -> None:
    ranks = [r for r in percentile_ranks([5.0, 1.0, 9.0, 3.0]) if r is not None]
    assert min(ranks) == 0.0
    assert max(ranks) == 1.0


def test_percentile_ranks_ties_share_the_lower_rank() -> None:
    """同値は「自分より小さい数」で決まるため、揃って低い順位になる。"""
    assert percentile_ranks([0.0, 0.0, 0.0, 4.0]) == [0.0, 0.0, 0.0, 1.0]


def test_percentile_ranks_all_equal_are_all_zero() -> None:
    """全員同じなら、その観点では順位を付けられない。"""
    assert percentile_ranks([7.0, 7.0, 7.0]) == [0.0, 0.0, 0.0]


def test_percentile_ranks_single_value_is_zero() -> None:
    assert percentile_ranks([42.0]) == [0.0]


def test_percentile_ranks_empty() -> None:
    assert percentile_ranks([]) == []


def test_percentile_ranks_keeps_none() -> None:
    assert percentile_ranks([1.0, None, 3.0]) == [0.0, None, 1.0]


def test_percentile_ranks_excludes_none_from_denominator() -> None:
    """None は分母に含めない。1.0 と 3.0 の 2 値として順位を付ける。"""
    assert percentile_ranks([1.0, None, None, 3.0]) == [0.0, None, None, 1.0]


# --- 寄与の合計はスコアに一致する -----------------------------------------


@pytest.mark.parametrize("count", [1, 2, 5, 20])
def test_contributions_sum_to_score(count: int) -> None:
    """この不変条件が本製品の説明可能性の根拠。"""
    signals = [
        signal(f"f{index}.py", loc=index * 10, max_complexity=index, fan_in=index)
        for index in range(count)
    ]
    for score in compute_priorities(signals, PriorityWeights()).scores:
        total = sum(aspect.contribution for aspect in score.aspects)
        assert total == pytest.approx(score.score)


def test_contributions_sum_to_score_with_missing_churn() -> None:
    signals = [
        signal("a.py", loc=100, has_churn=False),
        signal("b.py", loc=10, has_churn=False),
    ]
    for score in compute_priorities(signals, PriorityWeights()).scores:
        total = sum(aspect.contribution for aspect in score.aspects)
        assert total == pytest.approx(score.score)


# --- スコアの範囲と順序 ---------------------------------------------------


def test_score_is_between_zero_and_hundred() -> None:
    signals = [signal(f"f{i}.py", loc=i * 7, max_complexity=i) for i in range(10)]
    for score in compute_priorities(signals, PriorityWeights()).scores:
        assert 0.0 <= score.score <= 100.0


def test_worst_file_scores_highest() -> None:
    result = result_of(
        signal("small.py", loc=10),
        signal("big.py", loc=1000, max_complexity=50, fan_in=9, test_refs=0),
    )
    assert result.scores[0].relative == "big.py"


def test_scores_are_sorted_descending() -> None:
    result = result_of(
        signal("a.py", loc=1),
        signal("b.py", loc=100),
        signal("c.py", loc=50),
    )
    values = [s.score for s in result.scores]
    assert values == sorted(values, reverse=True)


def test_ties_are_broken_by_relative_path() -> None:
    result = result_of(signal("z.py"), signal("a.py"), signal("m.py"))
    assert [s.relative for s in result.scores] == ["a.py", "m.py", "z.py"]


def test_identical_files_get_identical_scores() -> None:
    result = result_of(signal("a.py", loc=10), signal("b.py", loc=10))
    assert result.scores[0].score == result.scores[1].score


def test_single_file_scores_zero() -> None:
    """比較対象が無ければ順位を付けられない。"""
    assert result_of(signal("only.py", loc=9999)).scores[0].score == 0.0


def test_empty_input() -> None:
    result = compute_priorities([], PriorityWeights())
    assert result.scores == ()
    assert result.by_relative == {}


def test_result_is_deterministic_regardless_of_input_order() -> None:
    first = result_of(signal("a.py", loc=10), signal("b.py", loc=20))
    second = result_of(signal("b.py", loc=20), signal("a.py", loc=10))
    assert [(s.relative, s.score) for s in first.scores] == [
        (s.relative, s.score) for s in second.scores
    ]


# --- 観点ごとの寄与 -------------------------------------------------------


def test_all_aspects_are_present_in_fixed_order() -> None:
    score = result_of(signal("a.py"), signal("b.py")).scores[0]
    assert tuple(aspect.aspect for aspect in score.aspects) == ASPECTS


def test_zero_weight_yields_zero_contribution() -> None:
    weights = PriorityWeights(size=0.0, complexity=1.0)
    result = result_of(signal("a.py", loc=1), signal("b.py", loc=100), weights=weights)
    assert result.by_relative["b.py"].contribution_of("size") == 0.0


def test_only_size_weighted_gives_full_score_to_largest() -> None:
    weights = PriorityWeights(size=1.0, complexity=0.0, churn=0.0, test_gap=0.0, coupling=0.0)
    result = result_of(
        signal("a.py", loc=1, max_definition_lines=1),
        signal("b.py", loc=100, max_definition_lines=100),
        weights=weights,
    )
    assert result.by_relative["b.py"].score == pytest.approx(100.0)
    assert result.by_relative["a.py"].score == pytest.approx(0.0)


def test_aspect_rank_is_the_mean_of_indicator_ranks() -> None:
    """size は loc と max_definition_lines の順位の平均。"""
    result = result_of(
        signal("a.py", loc=1, max_definition_lines=100),
        signal("b.py", loc=100, max_definition_lines=1),
    )
    size = result.by_relative["a.py"].aspect_of("size")
    assert size is not None
    assert size.rank == pytest.approx(0.5)


def test_indicator_values_are_reported() -> None:
    result = result_of(signal("a.py", loc=42), signal("b.py", loc=1))
    size = result.by_relative["a.py"].aspect_of("size")
    assert size is not None
    assert {i.name: i.value for i in size.indicators}["loc"] == 42.0


def test_aspect_of_unknown_name_is_none() -> None:
    assert result_of(signal("a.py"), signal("b.py")).scores[0].aspect_of("nope") is None


# --- test_gap の反転 ------------------------------------------------------


def test_more_tests_means_lower_test_gap_rank() -> None:
    result = result_of(
        signal("tested.py", test_refs=5),
        signal("untested.py", test_refs=0),
    )
    tested = result.by_relative["tested.py"].aspect_of("test_gap")
    untested = result.by_relative["untested.py"].aspect_of("test_gap")
    assert tested is not None
    assert untested is not None
    assert tested.rank is not None
    assert untested.rank is not None
    assert untested.rank > tested.rank


def test_test_file_is_excluded_from_test_gap() -> None:
    result = result_of(
        signal("tests/test_a.py", is_test=True),
        signal("app.py", test_refs=1),
    )
    aspect = result.by_relative["tests/test_a.py"].aspect_of("test_gap")
    assert aspect is not None
    assert aspect.available is False
    assert aspect.contribution == 0.0
    assert "テストファイル自身" in aspect.note


# --- 欠測の扱い -----------------------------------------------------------


def test_missing_churn_is_excluded_not_zero() -> None:
    result = result_of(
        signal("a.py", loc=100, has_churn=False),
        signal("b.py", loc=1, has_churn=False),
    )
    aspect = result.by_relative["a.py"].aspect_of("churn")
    assert aspect is not None
    assert aspect.available is False
    assert aspect.contribution == 0.0
    assert "取得できなかった" in aspect.note


def test_missing_churn_does_not_lower_the_maximum_score() -> None:
    """churn が無くても、他の観点で最悪のファイルは 100 点になる。"""
    weights = PriorityWeights(size=1.0, complexity=0.0, churn=2.0, test_gap=0.0, coupling=0.0)
    result = result_of(
        signal("a.py", loc=100, max_definition_lines=100, has_churn=False),
        signal("b.py", loc=1, max_definition_lines=1, has_churn=False),
        weights=weights,
    )
    assert result.by_relative["a.py"].score == pytest.approx(100.0)


def test_churn_present_is_used() -> None:
    weights = PriorityWeights(size=0.0, complexity=0.0, churn=1.0, test_gap=0.0, coupling=0.0)
    result = result_of(
        signal("hot.py", churn_commits=50, churn_changed_lines=500, churn_authors=3),
        signal("cold.py", churn_commits=0, churn_changed_lines=0, churn_authors=0),
        weights=weights,
    )
    assert result.by_relative["hot.py"].score == pytest.approx(100.0)


def test_all_weights_on_unavailable_aspect_yields_zero_score() -> None:
    weights = PriorityWeights(size=0.0, complexity=0.0, churn=1.0, test_gap=0.0, coupling=0.0)
    result = result_of(
        signal("a.py", has_churn=False),
        signal("b.py", has_churn=False),
        weights=weights,
    )
    assert result.by_relative["a.py"].score == 0.0


# --- 確度と要確認事項 -----------------------------------------------------


def test_confidence_is_always_mixed() -> None:
    """確定値と推定値が必ず混ざるため、断定的な確度は付けない。"""
    score = result_of(signal("a.py"), signal("b.py")).scores[0]
    assert score.confidence is Confidence.MIXED


def test_needs_verification_always_mentions_test_estimation() -> None:
    score = result_of(signal("a.py"), signal("b.py")).scores[0]
    assert any("カバレッジ" in item for item in score.needs_verification)


def test_needs_verification_mentions_missing_churn() -> None:
    result = result_of(
        signal("a.py", has_churn=False),
        signal("b.py", has_churn=False),
    )
    assert any("変更頻度" in item for item in result.by_relative["a.py"].needs_verification)


def test_needs_verification_mentions_parse_error() -> None:
    result = result_of(signal("broken.py", has_parse_error=True), signal("ok.py"))
    assert any("構文エラー" in item for item in result.by_relative["broken.py"].needs_verification)


def test_needs_verification_mentions_test_file() -> None:
    result = result_of(signal("tests/test_a.py", is_test=True), signal("app.py"))
    items = result.by_relative["tests/test_a.py"].needs_verification
    assert any("テストファイル自身" in item for item in items)


def test_contribution_of_unknown_aspect_is_zero() -> None:
    score = result_of(signal("a.py"), signal("b.py")).scores[0]
    assert score.contribution_of("no-such-aspect") == 0.0
