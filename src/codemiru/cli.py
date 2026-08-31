"""CodeMiru の CLI エントリポイント。

このモジュールは Typer アプリケーション `app` を公開する。
`pyproject.toml` の `[project.scripts]` からこの `app` が呼び出される。
"""

import typer

from codemiru import __version__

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
