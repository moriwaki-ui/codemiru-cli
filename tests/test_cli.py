"""CLI（codemiru.cli）の振る舞いを検証するテスト。"""

from pathlib import Path

from typer.testing import CliRunner

from codemiru import __version__
from codemiru.cli import app
from codemiru.config import config_template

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
