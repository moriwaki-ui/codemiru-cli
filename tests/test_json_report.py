"""analysis.json の生成（codemiru.report.json_report）のテスト。"""

import json
import os
import shutil
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from codemiru import __version__
from codemiru.analyze.pipeline import AnalysisContext, analyze
from codemiru.models import AnalysisResult, Config
from codemiru.report.json_report import (
    TOP_DEFINITIONS,
    analysis_schema,
    build_analysis,
    build_limitations,
    dumps_analysis,
    write_analysis,
)

FIXTURE = Path(__file__).parent / "fixtures" / "sample_project"
GOLDEN = Path(__file__).parent / "fixtures" / "analysis_golden.json"
GENERATED_AT = "2026-01-01T00:00:00+09:00"
ROOT_LABEL = "sample_project"


def analyze_fixture(root: Path | None = None) -> AnalysisContext:
    """フィクスチャを git 無効で解析する（決定的にするため）。"""
    config = Config.model_validate(
        {"target": {"root": str(root or FIXTURE)}, "git": {"enabled": False}}
    )
    return analyze(config)


def build_fixture_result(root: Path | None = None) -> AnalysisResult:
    return build_analysis(analyze_fixture(root), generated_at=GENERATED_AT, root_label=ROOT_LABEL)


def payload_of(root: Path | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = json.loads(dumps_analysis(build_fixture_result(root)))
    return payload


# --- ゴールデン -----------------------------------------------------------


def test_matches_golden() -> None:
    """出力が固定されていること。仕様変更時は UPDATE_GOLDEN=1 で再生成する。"""
    produced = dumps_analysis(build_fixture_result())
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN.write_text(produced, encoding="utf-8", newline="\n")
    assert produced == GOLDEN.read_text(encoding="utf-8")


def test_output_is_byte_identical_across_runs() -> None:
    """同じ入力からは同じバイト列になること。"""
    assert dumps_analysis(build_fixture_result()) == dumps_analysis(build_fixture_result())


def test_output_contains_no_absolute_paths(tmp_path: Path) -> None:
    """環境依存の絶対パスが混ざらないこと。"""
    copied = tmp_path / "copied"
    shutil.copytree(FIXTURE, copied)
    produced = dumps_analysis(build_fixture_result(copied))
    assert str(tmp_path) not in produced
    assert str(tmp_path).replace("\\", "\\\\") not in produced


def test_output_uses_forward_slashes() -> None:
    assert all("\\" not in entry["path"] for entry in payload_of()["files"])


# --- スキーマ -------------------------------------------------------------


def test_schema_has_expected_top_level_keys() -> None:
    schema = analysis_schema()
    assert set(schema["required"]) >= {"generated_at", "tool", "target", "settings"}


def test_schema_version_is_fixed() -> None:
    assert build_fixture_result().schema_version == "0.1"


def test_schema_rejects_unknown_keys() -> None:
    payload = payload_of()
    payload["unknown_key"] = 1
    with pytest.raises(ValidationError):
        AnalysisResult.model_validate(payload)


def test_round_trip_through_json() -> None:
    result = build_fixture_result()
    assert AnalysisResult.model_validate(json.loads(dumps_analysis(result))) == result


# --- 内容 -----------------------------------------------------------------


def test_files_are_sorted_by_path() -> None:
    paths = [entry["path"] for entry in payload_of()["files"]]
    assert paths == sorted(paths)


def test_cycle_is_reported_with_path() -> None:
    payload = payload_of()
    assert payload["cycles"]
    cycle = payload["cycles"][0]
    assert cycle["path"][0] == cycle["path"][-1]
    assert len(cycle["modules"]) >= 2


def test_cycle_lists_corresponding_files() -> None:
    cycle = payload_of()["cycles"][0]
    assert all(path.endswith(".py") for path in cycle["files"])


def test_parse_error_is_reported() -> None:
    payload = payload_of()
    broken = next(e for e in payload["files"] if e["path"].endswith("broken.py"))
    assert broken["parse_error"] is not None
    assert payload["target"]["parse_errors"] >= 1


def test_contributions_sum_to_score_in_json() -> None:
    """丸めたあとでも寄与の合計はスコアに一致すること。"""
    for entry in payload_of()["files"]:
        priority = entry["priority"]
        assert sum(priority["contributions"].values()) == pytest.approx(priority["score"])


def test_churn_is_unknown_when_disabled() -> None:
    for entry in payload_of()["files"]:
        assert entry["churn"]["confidence"] == "unknown"
        assert entry["churn"]["commits"] is None


def test_top_definitions_are_limited_and_sorted() -> None:
    for entry in payload_of()["files"]:
        definitions = entry["top_definitions"]
        assert len(definitions) <= TOP_DEFINITIONS
        values = [d["complexity"] for d in definitions]
        assert values == sorted(values, reverse=True)


def test_import_summary_counts() -> None:
    main = next(e for e in payload_of()["files"] if e["path"].endswith("app/main.py"))
    assert main["imports"]["internal"] >= 1
    assert main["imports"]["external"] >= 1


def test_dynamic_import_lines_are_recorded() -> None:
    dynamic = next(e for e in payload_of()["files"] if e["path"].endswith("dynamic.py"))
    assert dynamic["imports"]["dynamic_import_lines"]


def test_test_file_is_marked() -> None:
    entry = next(e for e in payload_of()["files"] if e["path"].endswith("test_main.py"))
    assert entry["is_test"] is True


def test_settings_are_recorded_for_reproducibility() -> None:
    settings = payload_of()["settings"]
    assert settings["git_enabled"] is False
    assert set(settings["weights"]) == {
        "size",
        "complexity",
        "churn",
        "test_gap",
        "coupling",
    }


def test_tool_version_is_recorded() -> None:
    assert payload_of()["tool"]["version"] == __version__


def test_target_summary_counts() -> None:
    payload = payload_of()
    assert payload["target"]["root"] == ROOT_LABEL
    assert payload["target"]["python_files"] == len(payload["files"])
    assert payload["target"]["total_loc"] == sum(e["loc"] for e in payload["files"])
    assert payload["target"]["test_files"] >= 1


# --- 限界の記載 -----------------------------------------------------------


def test_limitations_always_mention_test_estimation() -> None:
    assert any("カバレッジ" in item for item in build_limitations(analyze_fixture()))


def test_limitations_mention_missing_churn() -> None:
    assert any("変更頻度" in item for item in build_limitations(analyze_fixture()))


def test_limitations_mention_parse_errors() -> None:
    assert any("解析できません" in item for item in build_limitations(analyze_fixture()))


def test_limitations_mention_dynamic_imports() -> None:
    assert any("動的 import" in item for item in build_limitations(analyze_fixture()))


# --- 書き出し -------------------------------------------------------------


def test_write_analysis_creates_utf8_lf_file(tmp_path: Path) -> None:
    target = tmp_path / "out" / "analysis.json"
    write_analysis(build_fixture_result(), target)
    raw = target.read_bytes()
    assert b"\r" not in raw
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert raw.endswith(b"\n")


def test_written_file_is_valid_json(tmp_path: Path) -> None:
    target = tmp_path / "analysis.json"
    write_analysis(build_fixture_result(), target)
    assert json.loads(target.read_text(encoding="utf-8"))["schema_version"] == "0.1"


def test_japanese_is_not_escaped(tmp_path: Path) -> None:
    """日本語をそのまま読めるようにする（\\uXXXX にしない）。"""
    target = tmp_path / "analysis.json"
    write_analysis(build_fixture_result(), target)
    assert "推定" in target.read_text(encoding="utf-8")


# --- 限界の記載（条件つきの項目） -----------------------------------------


def build_context(root: Path, exclude: list[str] | None = None) -> AnalysisContext:
    config = Config.model_validate(
        {
            "target": {"root": str(root), "exclude": exclude or []},
            "git": {"enabled": False},
        }
    )
    return analyze(config)


def test_limitations_mention_excluded_files(tmp_path: Path) -> None:
    for relative in ["app.py", "build/gen.py"]:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x = 1\n", encoding="utf-8")

    items = build_limitations(build_context(tmp_path, exclude=["build/**"]))
    assert any("exclude" in item for item in items)


def test_limitations_mention_ambiguous_modules(tmp_path: Path) -> None:
    """同じモジュール名になるファイルがあることを伝える。"""
    for relative in ["a/user.py", "b/user.py"]:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x = 1\n", encoding="utf-8")

    items = build_limitations(build_context(tmp_path))
    assert any("同じモジュール名" in item for item in items)


def test_limitations_are_minimal_for_a_clean_project(tmp_path: Path) -> None:
    """問題が無ければ、常に載せる 3 件だけになる（git 無効の分を除く）。"""
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    items = build_limitations(build_context(tmp_path))
    assert not any("exclude" in item for item in items)
    assert not any("動的 import" in item for item in items)


def test_load_analysis_rejects_non_utf8(tmp_path: Path) -> None:
    """PowerShell の `>` は UTF-16 で書き込むため、その誤りを明示的に案内する。"""
    from codemiru.report.json_report import AnalysisLoadError, load_analysis

    target = tmp_path / "analysis.json"
    target.write_bytes('{"schema_version": "0.1"}'.encode("utf-16"))
    with pytest.raises(AnalysisLoadError, match="UTF-8"):
        load_analysis(target)


def test_load_analysis_round_trips_the_fixture(tmp_path: Path) -> None:
    from codemiru.report.json_report import load_analysis

    target = tmp_path / "analysis.json"
    write_analysis(build_fixture_result(), target)
    assert load_analysis(target) == build_fixture_result()
