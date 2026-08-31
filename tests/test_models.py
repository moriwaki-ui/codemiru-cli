"""データモデル（codemiru.models）のテスト。"""

from codemiru.models import (
    AnalysisResult,
    BacklogItem,
    Confidence,
    FileEntry,
    TargetSummary,
)


def make_file_entry() -> FileEntry:
    return FileEntry(
        path="app.py",
        loc=13170,
        code_loc=11020,
        comment_loc=900,
        docstring_loc=400,
        blank_loc=850,
        definitions=214,
        max_complexity=87,
        fan_in=12,
        fan_out=31,
        in_cycle=True,
    )


def test_churn_defaults_to_unknown_confidence() -> None:
    """git 情報が無い場合、確度は「要確認」でなければならない。"""
    assert make_file_entry().churn.confidence is Confidence.UNKNOWN


def test_test_refs_default_to_estimated_confidence() -> None:
    """テスト対応は常に推定であり、確定として扱ってはならない。"""
    assert make_file_entry().test_refs.confidence is Confidence.ESTIMATED


def test_analysis_result_round_trip() -> None:
    result = AnalysisResult(
        generated_at="2026-08-31T12:00:00+09:00",
        target=TargetSummary(root="../my-app", python_files=87, total_loc=31200),
        files=[make_file_entry()],
        cycles=[["app.py", "services/user.py"]],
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
    restored = AnalysisResult.model_validate(result.model_dump(mode="json"))
    assert restored == result


def test_schema_version_is_fixed() -> None:
    result = AnalysisResult(
        generated_at="2026-08-31T12:00:00+09:00",
        target=TargetSummary(root=".", python_files=0, total_loc=0),
    )
    assert result.schema_version == "0.1"
