"""CodeMiru の CLI エントリポイント。

このモジュールは Typer アプリケーション `app` を公開する。
`pyproject.toml` の `[project.scripts]` からこの `app` が呼び出される。
"""

from pathlib import Path
from typing import Annotated

import typer

from codemiru import __version__
from codemiru.config import config_template

# NOTE: help の各段落は端末幅 80 桁に収まる長さにしている。
# rich は日本語を全角幅で数えるため、長すぎると半角スペース位置で不自然に折り返される。
app = typer.Typer(
    name="codemiru",
    help=(
        "Python コードベースを解析し、保守の優先順位を判断する材料を出力します。\n\n"
        "コードの自動修正は行いません。出力は Markdown / JSON / Mermaid 形式です。"
    ),
    no_args_is_help=True,
    add_completion=False,
)


@app.callback()
def main() -> None:
    """CodeMiru: 既存 Python コードベースの保守優先順位を判断するための静的解析ツール。

    NOTE: このコールバックはサブコマンドを持つ CLI であることを Typer に明示するために必要。
    これが無いと、登録済みコマンドが 1 つだけのときに Typer がそのコマンドを
    トップレベルへ昇格させてしまい、`codemiru version` が呼べなくなる。
    """


@app.command()
def version() -> None:
    """CodeMiru のバージョンを表示します。"""
    typer.echo(f"codemiru {__version__}")


@app.command(name="init-config")
def init_config(
    output: Annotated[
        Path | None,
        typer.Option(
            "--output",
            "-o",
            help="書き出し先のファイル。省略時は標準出力に表示します。",
        ),
    ] = None,
    force: Annotated[
        bool,
        typer.Option("--force", help="--output の指定先が既に存在しても上書きします。"),
    ] = False,
) -> None:
    """設定ファイル（codemiru.yml）の雛形を出力します。"""
    template = config_template()

    if output is None:
        typer.echo(template)
        return

    if output.exists() and not force:
        typer.echo(f"エラー: ファイルが既に存在します: {output}", err=True)
        typer.echo("上書きする場合は --force を指定してください。", err=True)
        raise typer.Exit(code=2)

    # NOTE: Windows の既定エンコーディングに依存しないよう UTF-8 と LF を明示する。
    output.write_text(template, encoding="utf-8", newline="\n")
    typer.echo(f"設定ファイルの雛形を書き出しました: {output}")
