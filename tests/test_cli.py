"""CLI（codemiru.cli）の振る舞いを検証するテスト。"""

import shutil
from pathlib import Path

from typer.testing import CliRunner

from codemiru import __version__
from codemiru.cli import app
from codemiru.config import config_template
from codemiru.report.json_report import load_analysis

runner = CliRunner()


def test_version_command_exits_successfully() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0


def test_version_command_prints_version() -> None:
    result = runner.invoke(app, ["version"])
    assert __version__ in result.output
    assert "0.1.0" in result.output


def test_help_exits_successfully() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0


def test_help_lists_version_command() -> None:
    result = runner.invoke(app, ["--help"])
    assert "version" in result.output


def test_help_lists_init_config_command() -> None:
    result = runner.invoke(app, ["--help"])
    assert "init-config" in result.output


def test_no_args_shows_help() -> None:
    """引数なしの場合はヘルプを表示する（no_args_is_help=True）。

    終了コードは実測で 2（Click の UsageError）。設計案の「2 = 引数・設定の不正」と一致する。
    """
    result = runner.invoke(app, [])
    assert "version" in result.output
    assert result.exit_code == 2


def test_unknown_command_exits_with_error() -> None:
    """未知のコマンドは終了コード 2 で失敗する（実測値）。"""
    result = runner.invoke(app, ["no-such-command"])
    assert result.exit_code == 2


# --- init-config ----------------------------------------------------------

EXISTING_TEXT = "上書きされてはいけない既存の内容"


def test_init_config_prints_template_to_stdout() -> None:
    result = runner.invoke(app, ["init-config"])
    assert result.exit_code == 0
    assert "version: 1" in result.output
    assert "priority:" in result.output


def test_init_config_writes_file(tmp_path: Path) -> None:
    target = tmp_path / "codemiru.yml"
    result = runner.invoke(app, ["init-config", "-o", str(target)])
    assert result.exit_code == 0
    assert target.read_text(encoding="utf-8") == config_template()


def test_init_config_refuses_to_overwrite(tmp_path: Path) -> None:
    """既存ファイルを黙って壊さない。--force が必要。"""
    target = tmp_path / "codemiru.yml"
    target.write_text(EXISTING_TEXT, encoding="utf-8")
    result = runner.invoke(app, ["init-config", "-o", str(target)])
    assert result.exit_code == 2
    assert target.read_text(encoding="utf-8") == EXISTING_TEXT


def test_init_config_force_overwrites(tmp_path: Path) -> None:
    target = tmp_path / "codemiru.yml"
    target.write_text(EXISTING_TEXT, encoding="utf-8")
    result = runner.invoke(app, ["init-config", "-o", str(target), "--force"])
    assert result.exit_code == 0
    assert target.read_text(encoding="utf-8") == config_template()


# --- scan / report / run --------------------------------------------------

FIXTURE = Path(__file__).parent / "fixtures" / "sample_project"


def test_help_lists_the_analysis_commands() -> None:
    output = runner.invoke(app, ["--help"]).output
    assert "scan" in output
    assert "report" in output
    assert "run" in output


def test_scan_creates_analysis_json(tmp_path: Path) -> None:
    result = runner.invoke(app, ["scan", str(FIXTURE), "--no-git", "--out", str(tmp_path)])
    assert result.exit_code == 0
    assert (tmp_path / "analysis.json").is_file()


def test_scan_output_can_be_loaded_back(tmp_path: Path) -> None:
    runner.invoke(app, ["scan", str(FIXTURE), "--no-git", "--out", str(tmp_path)])
    loaded = load_analysis(tmp_path / "analysis.json")
    assert loaded.schema_version == "0.1"
    assert loaded.target.python_files > 0


def test_scan_reports_progress(tmp_path: Path) -> None:
    result = runner.invoke(app, ["scan", str(FIXTURE), "--no-git", "--out", str(tmp_path)])
    assert "対象ファイル:" in result.output


def test_scan_quiet_prints_nothing(tmp_path: Path) -> None:
    result = runner.invoke(
        app, ["scan", str(FIXTURE), "--no-git", "--out", str(tmp_path), "--quiet"]
    )
    assert result.exit_code == 0
    assert result.output.strip() == ""


def test_scan_no_git_marks_churn_unknown(tmp_path: Path) -> None:
    runner.invoke(app, ["scan", str(FIXTURE), "--no-git", "--out", str(tmp_path)])
    loaded = load_analysis(tmp_path / "analysis.json")
    assert loaded.settings.git_enabled is False
    assert all(entry.churn.commits is None for entry in loaded.files)


def test_scan_top_option_is_applied(tmp_path: Path) -> None:
    runner.invoke(app, ["scan", str(FIXTURE), "--no-git", "--out", str(tmp_path), "--top", "2"])
    loaded = load_analysis(tmp_path / "analysis.json")
    assert loaded.settings.top_n == 2
    assert len(loaded.backlog) <= 2


def test_scan_exclude_option_is_applied(tmp_path: Path) -> None:
    runner.invoke(
        app,
        ["scan", str(FIXTURE), "--no-git", "--out", str(tmp_path), "--exclude", "app/heavy.py"],
    )
    loaded = load_analysis(tmp_path / "analysis.json")
    assert "app/heavy.py" in loaded.settings.exclude
    assert all(entry.path != "app/heavy.py" for entry in loaded.files)


def test_scan_since_option_is_applied(tmp_path: Path) -> None:
    runner.invoke(app, ["scan", str(FIXTURE), "--no-git", "--out", str(tmp_path), "--since", "30"])
    assert load_analysis(tmp_path / "analysis.json").settings.since_days == 30


def test_scan_missing_root_exits_with_analysis_error(tmp_path: Path) -> None:
    result = runner.invoke(app, ["scan", str(tmp_path / "no-such"), "--out", str(tmp_path)])
    assert result.exit_code == 1


def test_scan_invalid_config_exits_with_usage_error(tmp_path: Path) -> None:
    config = tmp_path / "broken.yml"
    config.write_text("priority:\n  top_n: 0\n", encoding="utf-8")
    result = runner.invoke(app, ["scan", str(FIXTURE), "--config", str(config)])
    assert result.exit_code == 2


def test_scan_rejects_invalid_option_value(tmp_path: Path) -> None:
    """CLI で上書きした値も検証する（--since 0 は不正）。"""
    result = runner.invoke(
        app, ["scan", str(FIXTURE), "--no-git", "--out", str(tmp_path), "--since", "0"]
    )
    assert result.exit_code == 2


def test_report_creates_three_files(tmp_path: Path) -> None:
    runner.invoke(app, ["scan", str(FIXTURE), "--no-git", "--out", str(tmp_path)])
    result = runner.invoke(app, ["report", str(tmp_path / "analysis.json")])
    assert result.exit_code == 0
    for name in ("report.md", "deps.mmd", "cycles.mmd"):
        assert (tmp_path / name).is_file()


def test_report_does_not_reanalyze(tmp_path: Path) -> None:
    """解析対象が消えていてもレポートは生成できる（再解析していない証拠）。"""
    copied = tmp_path / "source"
    shutil.copytree(FIXTURE, copied)
    out = tmp_path / "out"
    runner.invoke(app, ["scan", str(copied), "--no-git", "--out", str(out)])
    shutil.rmtree(copied)

    result = runner.invoke(app, ["report", str(out / "analysis.json")])
    assert result.exit_code == 0
    assert (out / "report.md").is_file()


def test_report_out_option_is_applied(tmp_path: Path) -> None:
    runner.invoke(app, ["scan", str(FIXTURE), "--no-git", "--out", str(tmp_path)])
    elsewhere = tmp_path / "elsewhere"
    result = runner.invoke(
        app, ["report", str(tmp_path / "analysis.json"), "--out", str(elsewhere)]
    )
    assert result.exit_code == 0
    assert (elsewhere / "report.md").is_file()


def test_report_missing_input_exits_with_usage_error(tmp_path: Path) -> None:
    result = runner.invoke(app, ["report", str(tmp_path / "no-such.json")])
    assert result.exit_code == 2


def test_report_broken_json_exits_with_usage_error(tmp_path: Path) -> None:
    target = tmp_path / "analysis.json"
    target.write_text("{", encoding="utf-8")
    result = runner.invoke(app, ["report", str(target)])
    assert result.exit_code == 2


def test_report_schema_mismatch_exits_with_usage_error(tmp_path: Path) -> None:
    """古い形式の JSON を黙って受け入れない。"""
    target = tmp_path / "analysis.json"
    target.write_text('{"schema_version": "0.1"}', encoding="utf-8")
    result = runner.invoke(app, ["report", str(target)])
    assert result.exit_code == 2
    assert "形式が想定と異なります" in result.output


def test_run_creates_all_outputs(tmp_path: Path) -> None:
    result = runner.invoke(app, ["run", str(FIXTURE), "--no-git", "--out", str(tmp_path)])
    assert result.exit_code == 0
    for name in ("analysis.json", "report.md", "deps.mmd", "cycles.mmd"):
        assert (tmp_path / name).is_file()


def test_run_succeeds_even_with_parse_errors(tmp_path: Path) -> None:
    """解析結果の良し悪しで終了コードを変えない（品質ゲートにしない）。"""
    result = runner.invoke(app, ["run", str(FIXTURE), "--no-git", "--out", str(tmp_path)])
    assert result.exit_code == 0
    assert load_analysis(tmp_path / "analysis.json").target.parse_errors >= 1


def test_outputs_are_utf8_lf(tmp_path: Path) -> None:
    runner.invoke(app, ["run", str(FIXTURE), "--no-git", "--out", str(tmp_path)])
    for name in ("analysis.json", "report.md", "deps.mmd", "cycles.mmd"):
        raw = (tmp_path / name).read_bytes()
        assert b"\r" not in raw
        assert not raw.startswith(b"\xef\xbb\xbf")


def test_report_reproduces_what_run_wrote(tmp_path: Path) -> None:
    """同じ analysis.json からは、run と report が同じレポートを出す。

    これが scan / report を分けている根拠。レポートの再生成に解析は要らない。

    NOTE: 2 回 scan して比べてはいけない。generated_at は実行時刻なので、
    2 回の scan が秒をまたぐとレポートが一致せずテストがフレーキーになる。
    """
    produced = tmp_path / "run"
    runner.invoke(app, ["run", str(FIXTURE), "--no-git", "--out", str(produced)])

    regenerated = tmp_path / "regenerated"
    result = runner.invoke(
        app, ["report", str(produced / "analysis.json"), "--out", str(regenerated)]
    )
    assert result.exit_code == 0

    for name in ("report.md", "deps.mmd", "cycles.mmd"):
        assert (regenerated / name).read_text(encoding="utf-8") == (produced / name).read_text(
            encoding="utf-8"
        )


def test_scan_write_failure_exits_with_analysis_error(tmp_path: Path) -> None:
    """出力先を作れない場合は解析エラーとして終了する。"""
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    result = runner.invoke(app, ["scan", str(FIXTURE), "--no-git", "--out", str(blocker / "out")])
    assert result.exit_code == 1


def test_report_write_failure_exits_with_analysis_error(tmp_path: Path) -> None:
    runner.invoke(app, ["scan", str(FIXTURE), "--no-git", "--out", str(tmp_path)])
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    result = runner.invoke(
        app, ["report", str(tmp_path / "analysis.json"), "--out", str(blocker / "out")]
    )
    assert result.exit_code == 1


def test_default_analysis_path_uses_the_configured_default() -> None:
    from codemiru.cli import _default_analysis_path

    assert _default_analysis_path() == Path("codemiru-out") / "analysis.json"
