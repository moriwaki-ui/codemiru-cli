"""CLI（codemiru.cli）の振る舞いを検証するテスト。"""

from typer.testing import CliRunner

from codemiru import __version__
from codemiru.cli import app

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
