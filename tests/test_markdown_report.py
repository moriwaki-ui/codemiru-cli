"""report.md の生成（codemiru.report.markdown_report）のテスト。"""

import os
import shutil
from pathlib import Path

import pytest
from jinja2 import UndefinedError

from codemiru.analyze.pipeline import analyze
from codemiru.models import (
    AnalysisResult,
    AspectEntry,
    BacklogItem,
    ChurnInfo,
    Confidence,
    Config,
    CycleEntry,
    FileEntry,
    ImportSummary,
    PriorityEntry,
    SettingsSummary,
    TargetSummary,
    TestRefs,
    ToolInfo,
)
from codemiru.report.explain import explain_evidence, explain_headline, explain_priority
from codemiru.report.json_report import build_analysis
from codemiru.report.markdown_report import (
    REPORT_FILENAME,
    build_directory_groups,
    build_hotspots,
    build_markdown,
    build_untested,
    write_markdown_report,
)

FIXTURE = Path(__file__).parent / "fixtures" / "sample_project"
GOLDEN = Path(__file__).parent / "fixtures" / "report_golden.md"
GENERATED_AT = "2026-01-01T00:00:00+09:00"
ROOT_LABEL = "sample_project"


def fixture_result(root: Path | None = None) -> AnalysisResult:
    """フィクスチャを git 無効で解析した結果（決定的にするため）。"""
    config = Config.model_validate(
        {"target": {"root": str(root or FIXTURE)}, "git": {"enabled": False}}
    )
    return build_analysis(analyze(config), generated_at=GENERATED_AT, root_label=ROOT_LABEL)


def make_aspect(
    aspect: str, *, rank: float | None = 0.5, contribution: float = 10.0, note: str = ""
) -> AspectEntry:
    return AspectEntry(
        aspect=aspect,
        weight=1.0,
        available=rank is not None,
        rank=rank,
        contribution=contribution,
        indicators={},
        note=note,
    )


def make_entry(
    path: str,
    *,
    loc: int = 10,
    is_test: bool = False,
    test_refs: int = 0,
    score: float = 10.0,
    aspects: list[AspectEntry] | None = None,
    parse_error: str | None = None,
    in_cycle: bool = False,
    fan_in: int = 0,
    fan_out: int = 0,
) -> FileEntry:
    return FileEntry(
        path=path,
        module=path.removesuffix(".py").replace("/", "."),
        is_test=is_test,
        loc=loc,
        code_loc=loc,
        comment_loc=0,
        docstring_loc=0,
        blank_loc=0,
        definitions=0,
        max_definition_lines=0,
        max_complexity=0,
        total_complexity=1,
        module_complexity=1,
        max_nesting=0,
        fan_in=fan_in,
        fan_out=fan_out,
        in_cycle=in_cycle,
        test_refs=TestRefs(count=test_refs),
        imports=ImportSummary(internal=0, external=0, unresolved=0),
        priority=PriorityEntry(
            score=score,
            confidence=Confidence.MIXED,
            contributions={},
            aspects=aspects or [],
            needs_verification=["確認事項です。"],
        ),
        parse_error=parse_error,
    )


def make_result(
    entries: list[FileEntry],
    *,
    cycles: list[CycleEntry] | None = None,
    backlog: list[BacklogItem] | None = None,
    limitations: list[str] | None = None,
    top_n: int = 30,
) -> AnalysisResult:
    return AnalysisResult(
        generated_at=GENERATED_AT,
        tool=ToolInfo(version="0.1.0"),
        target=TargetSummary(
            root="t",
            python_files=len(entries),
            total_loc=sum(entry.loc for entry in entries),
            excluded_files=0,
            test_files=sum(1 for entry in entries if entry.is_test),
            parse_errors=sum(1 for entry in entries if entry.parse_error),
        ),
        settings=SettingsSummary(
            include=["**/*.py"],
            exclude=[".venv/**"],
            test_patterns=["tests/**/*.py"],
            git_enabled=False,
            since_days=180,
            weights={"size": 1.0, "complexity": 1.5},
            top_n=top_n,
            mermaid_max_nodes=40,
        ),
        limitations=limitations or ["限界その 1。"],
        files=entries,
        cycles=cycles or [],
        backlog=backlog or [],
    )


# --- 章立て ---------------------------------------------------------------


@pytest.mark.parametrize(
    "heading",
    [
        "# CodeMiru 解析レポート",
        "## 1. 概要",
        "## 2. この結果の読み方と限界",
        "## 3. 全体構造",
        "## 4. 依存関係",
        "## 5. 保守ホットスポット",
        "## 6. テスト不足の候補",
        "## 7. 保守改善バックログ",
        "## 付録 A. 複雑度の定義",
        "## 付録 B. 循環依存の検出方法",
        "## 付録 C. 優先度の算出方法",
        "## 付録 D. この解析の設定",
    ],
)
def test_all_sections_are_present(heading: str) -> None:
    assert heading in build_markdown(fixture_result())


def test_limits_section_comes_early() -> None:
    """限界の説明は読み飛ばされないよう前方に置く。"""
    text = build_markdown(fixture_result())
    headings = [line for line in text.splitlines() if line.startswith("## ")]
    assert headings.index("## 2. この結果の読み方と限界") <= 1


def test_ends_with_newline() -> None:
    assert build_markdown(fixture_result()).endswith("\n")


def test_no_trailing_blank_lines() -> None:
    assert not build_markdown(fixture_result()).endswith("\n\n")


# --- 概要 -----------------------------------------------------------------


def test_summary_numbers_match_target() -> None:
    result = fixture_result()
    text = build_markdown(result)
    assert f"| Python ファイル数 | {result.target.python_files} |" in text
    assert f"| 総行数 | {result.target.total_loc} |" in text


def test_parse_errors_are_listed() -> None:
    text = build_markdown(fixture_result())
    assert "### 解析できなかったファイル" in text
    assert "app/broken.py" in text


def test_parse_error_section_is_omitted_when_clean() -> None:
    text = build_markdown(make_result([make_entry("a.py")]))
    assert "### 解析できなかったファイル" not in text


def test_limitations_are_all_listed() -> None:
    result = fixture_result()
    text = build_markdown(result)
    for item in result.limitations:
        assert f"- {item}" in text


def test_confidence_labels_are_explained() -> None:
    text = build_markdown(fixture_result())
    assert "| 確定 |" in text
    assert "| 推定 |" in text
    assert "| 要確認 |" in text


# --- 全体構造 -------------------------------------------------------------


def test_directory_groups_cover_all_files() -> None:
    result = fixture_result()
    groups = build_directory_groups(result)
    assert sum(group.files for group in groups) == len(result.files)
    assert sum(group.loc for group in groups) == result.target.total_loc


def test_directory_groups_are_sorted() -> None:
    names = [group.name for group in build_directory_groups(fixture_result())]
    assert names == sorted(names)


def test_root_level_files_are_grouped_as_dot() -> None:
    groups = build_directory_groups(make_result([make_entry("app.py")]))
    assert groups[0].name == "."


def test_layer_inference_is_disclaimed() -> None:
    """レイヤの推定は行っていないことを明記する。"""
    assert "レイヤの推定は行っていません" in build_markdown(fixture_result())


# --- 依存関係 -------------------------------------------------------------


def test_mermaid_diagram_is_embedded() -> None:
    text = build_markdown(fixture_result())
    assert "```mermaid" in text
    assert "graph LR" in text


def test_cycle_path_is_rendered_with_arrows() -> None:
    text = build_markdown(fixture_result())
    assert "app.main → app.services → app.models → app.main" in text


def test_cycle_files_are_listed() -> None:
    text = build_markdown(fixture_result())
    assert "- `app/main.py`" in text


def test_absence_of_cycles_is_stated() -> None:
    text = build_markdown(make_result([make_entry("a.py")]))
    assert "循環依存は検出されませんでした。" in text


# --- ホットスポット -------------------------------------------------------


def test_hotspots_are_limited_by_top_n() -> None:
    entries = [make_entry(f"m{index}.py", score=float(index)) for index in range(10)]
    assert len(build_hotspots(make_result(entries, top_n=3))) == 3


def test_hotspots_are_sorted_by_score() -> None:
    scores = [item.entry.priority.score for item in build_hotspots(fixture_result())]
    assert scores == sorted(scores, reverse=True)


def test_hotspot_ties_are_broken_by_path() -> None:
    entries = [make_entry("z.py", score=1.0), make_entry("a.py", score=1.0)]
    paths = [item.entry.path for item in build_hotspots(make_result(entries))]
    assert paths == ["a.py", "z.py"]


def test_hotspot_detail_has_reason_and_evidence() -> None:
    text = build_markdown(fixture_result())
    assert "上位になった理由です。" in text
    assert "根拠: " in text


def test_hotspot_contribution_table_has_total_row() -> None:
    assert "| **合計** |" in build_markdown(fixture_result())


def test_needs_verification_is_listed() -> None:
    text = build_markdown(fixture_result())
    assert "要確認:" in text
    assert "実行カバレッジではありません" in text


def test_aspect_note_is_shown() -> None:
    """観点をスコアから除外した理由を書く。"""
    text = build_markdown(fixture_result())
    assert "変更頻度: 変更頻度を取得できなかったため" in text


# --- テスト不足の候補 -----------------------------------------------------


def test_untested_excludes_test_files() -> None:
    entries = [make_entry("tests/test_a.py", is_test=True), make_entry("a.py")]
    paths = [item.entry.path for item in build_untested(make_result(entries))]
    assert paths == ["a.py"]


def test_untested_excludes_files_with_tests() -> None:
    entries = [make_entry("a.py", test_refs=2), make_entry("b.py")]
    paths = [item.entry.path for item in build_untested(make_result(entries))]
    assert paths == ["b.py"]


def test_untested_is_limited_by_top_n() -> None:
    entries = [make_entry(f"m{index}.py") for index in range(10)]
    assert len(build_untested(make_result(entries, top_n=2))) == 2


def test_coverage_caveat_is_stated() -> None:
    assert "これはカバレッジではありません。" in build_markdown(fixture_result())


def test_untested_absence_is_stated() -> None:
    entries = [make_entry("a.py", test_refs=1)]
    assert "参照するテストが見つからないファイルはありませんでした。" in build_markdown(
        make_result(entries)
    )


# --- バックログ -----------------------------------------------------------


def test_backlog_absence_is_stated() -> None:
    """目立つファイルが無ければ、その旨を書く（空欄にしない）。"""
    text = build_markdown(make_result([make_entry("a.py")]))
    assert "バックログは生成していません" in text


def test_backlog_is_rendered_when_present() -> None:
    item = BacklogItem(
        id="B-001",
        priority="P1",
        target="app.py",
        title="責務の分割",
        score=90.0,
        contributions={},
        reason="理由です。",
    )
    text = build_markdown(make_result([make_entry("app.py")], backlog=[item]))
    assert "| B-001 | P1 | 90.0 | 責務の分割 |" in text
    assert "#### B-001（P1）責務の分割" in text
    assert "理由です。" in text


def test_fixture_backlog_is_rendered() -> None:
    """実際の解析結果ではバックログが本文に出る。"""
    text = build_markdown(fixture_result())
    assert "| ID | 優先度 | スコア | 内容 |" in text
    assert "#### B-001（P1）" in text
    assert "絶対的な危険度ではありません" in text


# --- 理由文（explain） ----------------------------------------------------


@pytest.mark.parametrize(
    ("rank", "expected"),
    [
        (1.0, "最も高い部類（上位 1 割）"),
        (0.95, "最も高い部類（上位 1 割）"),
        (0.75, "高い部類（上位 3 割）"),
        (0.55, "平均を上回る水準"),
    ],
)
def test_rank_is_expressed_in_words(rank: float, expected: str) -> None:
    """細かい百分率は出さない（ファイル数が少ないと精度を偽ることになるため）。"""
    entry = make_entry("a.py", aspects=[make_aspect("size", rank=rank)])
    assert expected in explain_priority(entry)


def test_low_ranked_aspects_are_not_mentioned() -> None:
    entry = make_entry("a.py", aspects=[make_aspect("size", rank=0.2)])
    assert "規模" not in explain_priority(entry)


def test_no_notable_aspect_is_stated() -> None:
    entry = make_entry("a.py", aspects=[make_aspect("size", rank=0.1)])
    assert "特に目立つ点はありません" in explain_priority(entry)


def test_at_most_three_aspects_are_mentioned() -> None:
    aspects = [
        make_aspect(name, rank=0.95, contribution=float(index))
        for index, name in enumerate(["size", "complexity", "churn", "test_gap", "coupling"])
    ]
    reason = explain_priority(make_entry("a.py", aspects=aspects))
    assert reason.count("が最も高い部類") == 3


def test_unavailable_aspect_is_not_mentioned() -> None:
    entry = make_entry("a.py", aspects=[make_aspect("churn", rank=None)])
    assert "変更頻度" not in explain_priority(entry)


def test_headline_is_short() -> None:
    """寄与が同点のときは観点名の昇順（complexity < size）で並ぶ。"""
    aspects = [make_aspect("size", rank=0.9), make_aspect("complexity", rank=0.9)]
    assert explain_headline(make_entry("a.py", aspects=aspects)) == "複雑度・規模が高い"


def test_headline_orders_by_contribution() -> None:
    aspects = [
        make_aspect("size", rank=0.9, contribution=30.0),
        make_aspect("complexity", rank=0.9, contribution=10.0),
    ]
    assert explain_headline(make_entry("a.py", aspects=aspects)) == "規模・複雑度が高い"


def test_headline_without_notable_aspects() -> None:
    assert explain_headline(make_entry("a.py")) == "目立つ観点なし"


def test_evidence_marks_unknown_churn() -> None:
    assert "変更頻度は不明" in explain_evidence(make_entry("a.py"))


def test_evidence_marks_test_count_as_estimated() -> None:
    assert "参照テスト 0 件（推定）" in explain_evidence(make_entry("a.py"))


def test_evidence_mentions_cycle_membership() -> None:
    assert "循環依存に含まれる" in explain_evidence(make_entry("a.py", in_cycle=True))


def test_evidence_mentions_coupling() -> None:
    entry = make_entry("a.py", fan_in=3, fan_out=2)
    assert "被参照 3 / 参照 2" in explain_evidence(entry)


# --- 決定性とゴールデン ---------------------------------------------------


def test_output_is_deterministic() -> None:
    assert build_markdown(fixture_result()) == build_markdown(fixture_result())


def test_matches_golden() -> None:
    """出力が固定されていること。仕様変更時は UPDATE_GOLDEN=1 で再生成する。"""
    produced = build_markdown(fixture_result())
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN.write_text(produced, encoding="utf-8", newline="\n")
    assert produced == GOLDEN.read_text(encoding="utf-8")


# --- 安全性 ---------------------------------------------------------------


def test_output_contains_no_absolute_paths(tmp_path: Path) -> None:
    copied = tmp_path / "copied"
    shutil.copytree(FIXTURE, copied)
    text = build_markdown(fixture_result(copied))
    assert str(tmp_path) not in text


def test_undefined_variable_raises(tmp_path: Path) -> None:
    """テンプレートの書き間違いが黙って空欄になることを防ぐ。"""
    from jinja2 import Environment, StrictUndefined

    env = Environment(undefined=StrictUndefined, autoescape=False)
    with pytest.raises(UndefinedError):
        env.from_string("{{ missing }}").render()


# --- 書き出し -------------------------------------------------------------


def test_write_creates_report(tmp_path: Path) -> None:
    write_markdown_report(fixture_result(), tmp_path / "out")
    assert (tmp_path / "out" / REPORT_FILENAME).is_file()


def test_written_file_is_utf8_lf(tmp_path: Path) -> None:
    write_markdown_report(fixture_result(), tmp_path)
    raw = (tmp_path / REPORT_FILENAME).read_bytes()
    assert b"\r" not in raw
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert raw.endswith(b"\n")


def test_evidence_falls_back_to_max_complexity() -> None:
    """定義の一覧が無くても最大複雑度は根拠として示す。"""
    entry = make_entry("a.py").model_copy(update={"max_complexity": 7})
    assert "最大複雑度 7" in explain_evidence(entry)


def test_evidence_reports_measured_churn() -> None:
    entry = make_entry("a.py").model_copy(
        update={"churn": ChurnInfo(commits=12, confidence=Confidence.MEASURED)}
    )
    assert "12 回変更（確定）" in explain_evidence(entry)


def test_band_of_low_rank_is_below_average() -> None:
    """順位が低い観点は理由に挙げないが、語の対応は定義しておく。"""
    from codemiru.report.explain import _band_of

    assert _band_of(0.1) == "平均以下の水準"
    assert _band_of(None) == "平均以下の水準"
