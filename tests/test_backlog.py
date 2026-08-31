"""バックログ生成（codemiru.report.backlog）のテスト。"""

from pathlib import Path

import pytest

from codemiru.analyze.pipeline import analyze
from codemiru.models import (
    AnalysisResult,
    AspectEntry,
    Confidence,
    Config,
    FileEntry,
    ImportSummary,
    PriorityEntry,
    TestRefs,
)
from codemiru.report.backlog import (
    PRIORITY_CAVEAT,
    build_backlog,
    build_title,
    priority_label,
)
from codemiru.report.explain import explain_evidence, explain_priority
from codemiru.report.json_report import build_analysis

FIXTURE = Path(__file__).parent / "fixtures" / "sample_project"


def fixture_result() -> AnalysisResult:
    config = Config.model_validate({"target": {"root": str(FIXTURE)}, "git": {"enabled": False}})
    return build_analysis(
        analyze(config), generated_at="2026-01-01T00:00:00+09:00", root_label="sample_project"
    )


def make_aspect(
    aspect: str, *, rank: float | None = 0.9, contribution: float = 10.0
) -> AspectEntry:
    return AspectEntry(
        aspect=aspect,
        weight=1.0,
        available=rank is not None,
        rank=rank,
        contribution=contribution,
        indicators={},
        note="",
    )


def make_entry(
    path: str,
    *,
    score: float = 10.0,
    aspects: list[AspectEntry] | None = None,
    is_test: bool = False,
    contributions: dict[str, float] | None = None,
    needs_verification: list[str] | None = None,
) -> FileEntry:
    return FileEntry(
        path=path,
        module=path.removesuffix(".py").replace("/", "."),
        is_test=is_test,
        loc=10,
        code_loc=10,
        comment_loc=0,
        docstring_loc=0,
        blank_loc=0,
        definitions=0,
        max_definition_lines=0,
        max_complexity=0,
        total_complexity=1,
        module_complexity=1,
        max_nesting=0,
        fan_in=0,
        fan_out=0,
        in_cycle=False,
        test_refs=TestRefs(count=0),
        imports=ImportSummary(internal=0, external=0, unresolved=0),
        priority=PriorityEntry(
            score=score,
            confidence=Confidence.MIXED,
            contributions=contributions or {},
            aspects=aspects if aspects is not None else [make_aspect("size")],
            needs_verification=needs_verification or ["元の確認事項。"],
        ),
    )


def entries(count: int) -> list[FileEntry]:
    return [make_entry(f"m{index:02d}.py", score=float(100 - index)) for index in range(count)]


# --- 優先度ラベル ---------------------------------------------------------


@pytest.mark.parametrize(
    ("total", "expected"),
    [
        (1, ["P1"]),
        (5, ["P1", "P2", "P2", "P3", "P3"]),
        (9, ["P1", "P1", "P2", "P2", "P2", "P3", "P3", "P3", "P3"]),
    ],
)
def test_priority_label_distribution(total: int, expected: list[str]) -> None:
    assert [priority_label(index, total) for index in range(total)] == expected


def test_priority_label_for_thirty_items() -> None:
    labels = [priority_label(index, 30) for index in range(30)]
    assert labels.count("P1") == 6
    assert labels.count("P2") == 9
    assert labels.count("P3") == 15


def test_at_least_one_p1_exists() -> None:
    for total in range(1, 20):
        labels = [priority_label(index, total) for index in range(total)]
        assert "P1" in labels


def test_labels_never_get_stricter_further_down() -> None:
    """順位が下がるほど緩くなる（P1 のあとに P1 が戻らない）。"""
    order = {"P1": 0, "P2": 1, "P3": 2}
    labels = [priority_label(index, 17) for index in range(17)]
    values = [order[label] for label in labels]
    assert values == sorted(values)


def test_backlog_uses_the_labels() -> None:
    items = build_backlog(entries(9), top_n=30)
    assert [item.priority for item in items] == [
        "P1",
        "P1",
        "P2",
        "P2",
        "P2",
        "P3",
        "P3",
        "P3",
        "P3",
    ]


# --- 選別 -----------------------------------------------------------------


def test_files_without_notable_aspects_are_excluded() -> None:
    """どの観点も平均以下のファイルは改善候補として挙げない。"""
    dull = make_entry("dull.py", aspects=[make_aspect("size", rank=0.2)])
    notable = make_entry("hot.py", aspects=[make_aspect("size", rank=0.9)])
    assert [item.target for item in build_backlog([dull, notable], top_n=30)] == ["hot.py"]


def test_file_at_the_threshold_is_included() -> None:
    entry = make_entry("edge.py", aspects=[make_aspect("size", rank=0.5)])
    assert len(build_backlog([entry], top_n=30)) == 1


def test_unavailable_aspect_does_not_qualify() -> None:
    entry = make_entry("a.py", aspects=[make_aspect("churn", rank=None)])
    assert build_backlog([entry], top_n=30) == []


def test_top_n_limits_the_backlog() -> None:
    assert len(build_backlog(entries(10), top_n=3)) == 3


def test_test_files_can_appear() -> None:
    """テストファイルも保守対象なので、規模や複雑度で挙がりうる。"""
    entry = make_entry("tests/test_big.py", is_test=True)
    assert build_backlog([entry], top_n=30)[0].target == "tests/test_big.py"


def test_empty_input_yields_empty_backlog() -> None:
    assert build_backlog([], top_n=30) == []


# --- ID と並び順 ----------------------------------------------------------


def test_ids_are_sequential_and_zero_padded() -> None:
    items = build_backlog(entries(3), top_n=30)
    assert [item.id for item in items] == ["B-001", "B-002", "B-003"]


def test_items_are_sorted_by_score_descending() -> None:
    scores = [item.score for item in build_backlog(entries(5), top_n=30)]
    assert scores == sorted(scores, reverse=True)


def test_ties_are_broken_by_path() -> None:
    items = build_backlog([make_entry("z.py", score=1.0), make_entry("a.py", score=1.0)], top_n=30)
    assert [item.target for item in items] == ["a.py", "z.py"]


def test_result_is_deterministic() -> None:
    files = entries(5)
    assert build_backlog(files, top_n=30) == build_backlog(files, top_n=30)


def test_input_order_does_not_matter() -> None:
    files = entries(5)
    assert build_backlog(files, top_n=30) == build_backlog(list(reversed(files)), top_n=30)


# --- 見出し ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("aspect", "expected"),
    [
        ("size", "`a.py` の分割を検討"),
        ("complexity", "`a.py` の複雑な処理の整理を検討"),
        ("churn", "`a.py` は変更が多い。設計の見直しを検討"),
        ("test_gap", "`a.py` のテスト追加を検討"),
        ("coupling", "`a.py` の依存関係の整理を検討"),
    ],
)
def test_title_reflects_dominant_aspect(aspect: str, expected: str) -> None:
    entry = make_entry("a.py", aspects=[make_aspect(aspect)])
    assert build_title(entry) == expected


def test_dominant_aspect_is_the_highest_rank() -> None:
    """寄与ではなく順位で選ぶ（寄与は重みの影響を受けるため）。"""
    aspects = [
        make_aspect("complexity", rank=0.6, contribution=30.0),
        make_aspect("coupling", rank=0.9, contribution=10.0),
    ]
    assert build_title(make_entry("a.py", aspects=aspects)) == "`a.py` の依存関係の整理を検討"


def test_dominant_aspect_ties_are_broken_by_contribution() -> None:
    aspects = [
        make_aspect("size", rank=0.9, contribution=10.0),
        make_aspect("complexity", rank=0.9, contribution=30.0),
    ]
    assert build_title(make_entry("a.py", aspects=aspects)) == "`a.py` の複雑な処理の整理を検討"


def test_dominant_aspect_ties_are_broken_by_name_last() -> None:
    aspects = [
        make_aspect("size", rank=0.9, contribution=10.0),
        make_aspect("complexity", rank=0.9, contribution=10.0),
    ]
    assert build_title(make_entry("a.py", aspects=aspects)) == "`a.py` の複雑な処理の整理を検討"


def test_title_without_notable_aspects() -> None:
    entry = make_entry("a.py", aspects=[make_aspect("size", rank=0.1)])
    assert build_title(entry) == "`a.py` の状況確認"


def test_all_titles_avoid_asserting_what_to_do() -> None:
    """自動修正ツールではないため、断定せず「検討」「確認」で終える。"""
    items = build_backlog(fixture_result().files, top_n=30)
    assert items
    assert all(item.title.endswith(("検討", "確認")) for item in items)


# --- 内容 -----------------------------------------------------------------


def test_reason_matches_explain_priority() -> None:
    entry = make_entry("a.py")
    assert build_backlog([entry], top_n=30)[0].reason == explain_priority(entry)


def test_evidence_matches_explain_evidence() -> None:
    entry = make_entry("a.py")
    assert build_backlog([entry], top_n=30)[0].evidence == explain_evidence(entry)


def test_contributions_are_carried_over() -> None:
    entry = make_entry("a.py", score=30.0, contributions={"size": 10.0, "churn": 20.0})
    item = build_backlog([entry], top_n=30)[0]
    assert item.contributions == {"size": 10.0, "churn": 20.0}
    assert sum(item.contributions.values()) == pytest.approx(item.score)


def test_needs_verification_keeps_original_items() -> None:
    entry = make_entry("a.py", needs_verification=["元の注意 1。", "元の注意 2。"])
    item = build_backlog([entry], top_n=30)[0]
    assert "元の注意 1。" in item.needs_verification
    assert "元の注意 2。" in item.needs_verification


def test_needs_verification_always_explains_the_labels() -> None:
    """P1 を絶対的な危険度と誤解させないための注意書きを必ず入れる。"""
    item = build_backlog([make_entry("a.py")], top_n=30)[0]
    assert PRIORITY_CAVEAT in item.needs_verification
    assert "絶対的な危険度ではありません" in PRIORITY_CAVEAT


def test_confidence_is_mixed() -> None:
    assert build_backlog([make_entry("a.py")], top_n=30)[0].confidence is Confidence.MIXED


def test_target_is_the_file_path() -> None:
    assert build_backlog([make_entry("pkg/a.py")], top_n=30)[0].target == "pkg/a.py"


# --- 実際の解析結果 -------------------------------------------------------


def test_backlog_is_generated_for_the_fixture() -> None:
    result = fixture_result()
    assert result.backlog
    assert result.backlog[0].id == "B-001"
    assert result.backlog[0].priority == "P1"


def test_fixture_backlog_excludes_dull_files() -> None:
    """`__init__.py` のような目立たないファイルは載らない。"""
    targets = [item.target for item in fixture_result().backlog]
    assert "app/__init__.py" not in targets


def test_fixture_backlog_contributions_sum_to_score() -> None:
    for item in fixture_result().backlog:
        assert sum(item.contributions.values()) == pytest.approx(item.score)
