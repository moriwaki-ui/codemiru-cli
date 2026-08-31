"""データモデル（codemiru.models）のテスト。"""

from codemiru.models import (
    AnalysisResult,
    AspectEntry,
    BacklogItem,
    Confidence,
    CycleEntry,
    FileEntry,
    ImportSummary,
    PriorityEntry,
    SettingsSummary,
    TargetSummary,
    ToolInfo,
)


def make_priority() -> PriorityEntry:
    return PriorityEntry(
        score=52.4171,
        confidence=Confidence.MIXED,
        contributions={"size": 12.9, "complexity": 18.4171, "churn": 21.1},
        aspects=[
            AspectEntry(
                aspect="size",
                weight=1.0,
                available=True,
                rank=0.9032,
                contribution=12.9,
                indicators={"loc": 13170.0, "max_definition_lines": 420.0},
                note="",
            )
        ],
        needs_verification=["テスト参照数は推定です。"],
    )


def make_file_entry() -> FileEntry:
    return FileEntry(
        path="app.py",
        module="app",
        is_test=False,
        loc=13170,
        code_loc=11020,
        comment_loc=900,
        docstring_loc=400,
        blank_loc=850,
        definitions=214,
        max_definition_lines=420,
        max_complexity=87,
        total_complexity=1230,
        module_complexity=3,
        max_nesting=7,
        fan_in=12,
        fan_out=31,
        in_cycle=True,
        depends_on=["services", "util"],
        imports=ImportSummary(internal=8, external=12, unresolved=1),
        priority=make_priority(),
    )


def make_result() -> AnalysisResult:
    return AnalysisResult(
        generated_at="2026-08-31T12:00:00+09:00",
        tool=ToolInfo(version="0.1.0"),
        target=TargetSummary(
            root="my-app",
            python_files=87,
            total_loc=31200,
            excluded_files=3,
            test_files=12,
            parse_errors=1,
        ),
        settings=SettingsSummary(
            include=["**/*.py"],
            exclude=[".venv/**"],
            test_patterns=["tests/**/*.py"],
            git_enabled=True,
            since_days=180,
            weights={"size": 1.0},
            top_n=30,
            mermaid_max_nodes=40,
        ),
        files=[make_file_entry()],
        cycles=[
            CycleEntry(
                modules=["app", "services"],
                files=["app.py", "services.py"],
                path=["app", "services", "app"],
            )
        ],
        backlog=[
            BacklogItem(
                id="B-001",
                priority="P1",
                target="app.py",
                title="app.py の責務分割",
                score=92.4,
                contributions={"size": 20.0, "churn": 30.0},
                reason="変更頻度が最も高い一方でテスト参照が少ない（推定）。",
                evidence=["loc=13170"],
                needs_verification=["テスト対応は命名からの推定"],
            )
        ],
    )


def test_churn_defaults_to_unknown_confidence() -> None:
    """git 情報が無い場合、確度は「要確認」でなければならない。"""
    assert make_file_entry().churn.confidence is Confidence.UNKNOWN


def test_test_refs_default_to_estimated_confidence() -> None:
    """テスト対応は常に推定であり、確定として扱ってはならない。"""
    assert make_file_entry().test_refs.confidence is Confidence.ESTIMATED


def test_analysis_result_round_trip() -> None:
    result = make_result()
    assert AnalysisResult.model_validate(result.model_dump(mode="json")) == result


def test_schema_version_is_fixed() -> None:
    assert make_result().schema_version == "0.1"


def test_priority_contributions_are_kept() -> None:
    entry = make_file_entry()
    assert set(entry.priority.contributions) == {"size", "complexity", "churn"}


def test_import_summary_defaults_to_no_dynamic_imports() -> None:
    assert make_file_entry().imports.dynamic_import_lines == []


def test_depends_on_is_kept() -> None:
    """依存関係図を JSON だけから再生成できるよう、依存先そのものを持つ。"""
    assert make_file_entry().depends_on == ["services", "util"]
