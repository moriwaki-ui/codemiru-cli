"""CodeMiru の CLI エントリポイント。

このモジュールは Typer アプリケーション `app` を公開する。
`pyproject.toml` の `[project.scripts]` からこの `app` が呼び出される。

`scan` と `report` を分けているのは、解析結果を analysis.json に固定し、
レポート形式を変えても解析をやり直さずに済むようにするため。
"""

from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, NoReturn

import typer
from pydantic import ValidationError

from codemiru import __version__
from codemiru.analyze.pipeline import analyze
from codemiru.collect.discover import DiscoveryError
from codemiru.config import ConfigError, config_template, load_config
from codemiru.models import AnalysisResult, Config
from codemiru.report.json_report import (
    AnalysisLoadError,
    build_analysis,
    load_analysis,
    write_analysis,
)
from codemiru.report.markdown_report import REPORT_FILENAME, write_markdown_report
from codemiru.report.mermaid_report import (
    CYCLES_FILENAME,
    DEPS_FILENAME,
    write_mermaid_reports,
)
from codemiru.util.textio import TextIOError

ANALYSIS_FILENAME = "analysis.json"

# 終了コード。解析結果の良し悪しでは変えない（判断するのは人であるため）。
EXIT_ANALYSIS_ERROR = 1
EXIT_USAGE_ERROR = 2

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
        raise typer.Exit(code=EXIT_USAGE_ERROR)

    # NOTE: Windows の既定エンコーディングに依存しないよう UTF-8 と LF を明示する。
    output.write_text(template, encoding="utf-8", newline="\n")
    typer.echo(f"設定ファイルの雛形を書き出しました: {output}")


PathArgument = Annotated[
    Path | None,
    typer.Argument(help="解析ルート。省略時は設定ファイルの target.root を使います。"),
]
ConfigOption = Annotated[
    Path | None,
    typer.Option("--config", help="設定ファイル。省略時はカレントの codemiru.yml。"),
]
OutOption = Annotated[
    Path | None,
    typer.Option("--out", help="出力先ディレクトリ。省略時は設定の output.dir。"),
]
ExcludeOption = Annotated[
    list[str] | None,
    typer.Option("--exclude", help="除外パターンを追加します（複数指定可）。"),
]
NoGitOption = Annotated[
    bool,
    typer.Option("--no-git", help="変更頻度を収集しません。出力が完全に決定的になります。"),
]
SinceOption = Annotated[
    int | None,
    typer.Option("--since", help="変更頻度の集計期間（日）。"),
]
TopOption = Annotated[
    int | None,
    typer.Option("--top", help="ホットスポットとバックログの表示件数。"),
]
QuietOption = Annotated[bool, typer.Option("--quiet", help="進捗を表示しません。")]


@app.command()
def scan(
    path: PathArgument = None,
    config_path: ConfigOption = None,
    out: OutOption = None,
    exclude: ExcludeOption = None,
    no_git: NoGitOption = False,
    since: SinceOption = None,
    top: TopOption = None,
    quiet: QuietOption = False,
) -> None:
    """コードベースを解析し、analysis.json を生成します。"""
    config = _resolve_config(
        path=path,
        config_path=config_path,
        out=out,
        exclude=exclude,
        no_git=no_git,
        since=since,
        top=top,
    )
    _run_scan(config, quiet=quiet)


@app.command()
def report(
    analysis: Annotated[
        Path | None,
        typer.Argument(help="読み込む analysis.json。省略時は codemiru-out/analysis.json。"),
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option("--out", help="出力先。省略時は analysis.json と同じディレクトリ。"),
    ] = None,
    quiet: QuietOption = False,
) -> None:
    """analysis.json からレポートを生成します（解析はやり直しません）。"""
    source = analysis if analysis is not None else _default_analysis_path()
    try:
        result = load_analysis(source)
    except AnalysisLoadError as exc:
        _fail(str(exc), EXIT_USAGE_ERROR)

    out_dir = (
        out.expanduser().resolve() if out is not None else source.expanduser().resolve().parent
    )
    _write_reports(result, out_dir, quiet=quiet)


@app.command()
def run(
    path: PathArgument = None,
    config_path: ConfigOption = None,
    out: OutOption = None,
    exclude: ExcludeOption = None,
    no_git: NoGitOption = False,
    since: SinceOption = None,
    top: TopOption = None,
    quiet: QuietOption = False,
) -> None:
    """解析とレポート生成をまとめて実行します。"""
    config = _resolve_config(
        path=path,
        config_path=config_path,
        out=out,
        exclude=exclude,
        no_git=no_git,
        since=since,
        top=top,
    )
    result = _run_scan(config, quiet=quiet)
    _write_reports(result, config.output.directory, quiet=quiet)


def _resolve_config(
    *,
    path: Path | None,
    config_path: Path | None,
    out: Path | None,
    exclude: list[str] | None,
    no_git: bool,
    since: int | None,
    top: int | None,
) -> Config:
    """設定を読み、CLI オプションで上書きします。

    CLI オプションは設定ファイルより優先します。CLI から渡されたパスは
    カレントディレクトリ基準、設定ファイル内のパスは設定ファイル基準で
    解決します（利用者の直感に合わせるため）。

    上書き後の値も検証します。`--since 0` のような不正な値を
    素通りさせないためです。
    """
    try:
        config = load_config(config_path)
    except ConfigError as exc:
        _fail(str(exc), EXIT_USAGE_ERROR)

    data: dict[str, Any] = config.model_dump()
    if path is not None:
        data["target"]["root"] = path.expanduser().resolve()
    if exclude:
        data["target"]["exclude"] = [*data["target"]["exclude"], *exclude]
    if no_git:
        data["git"]["enabled"] = False
    if since is not None:
        data["git"]["since_days"] = since
    if top is not None:
        data["priority"]["top_n"] = top
    if out is not None:
        data["output"]["directory"] = out.expanduser().resolve()

    try:
        return Config.model_validate(data)
    except ValidationError as exc:
        _fail(f"指定された値が不正です:\n{_format_errors(exc)}", EXIT_USAGE_ERROR)


def _run_scan(config: Config, *, quiet: bool) -> AnalysisResult:
    """解析して analysis.json を書き出します。"""
    root = config.target.root
    _say(f"解析中: {root}", quiet=quiet)

    try:
        context = analyze(config)
    except DiscoveryError as exc:
        _fail(str(exc), EXIT_ANALYSIS_ERROR)

    result = build_analysis(
        context,
        generated_at=_generated_at(),
        root_label=root.name or str(root),
    )
    _say(f"  対象ファイル: {result.target.python_files} 件", quiet=quiet)
    if result.target.parse_errors:
        _say(f"  解析できなかったファイル: {result.target.parse_errors} 件", quiet=quiet)
    if not context.churn.available:
        _say(f"  変更頻度: 取得できませんでした（{context.churn.reason}）", quiet=quiet)

    target = config.output.directory / ANALYSIS_FILENAME
    try:
        write_analysis(result, target)
    except TextIOError as exc:
        _fail(str(exc), EXIT_ANALYSIS_ERROR)
    _say(f"書き出し: {target}", quiet=quiet)
    return result


def _write_reports(result: AnalysisResult, out_dir: Path, *, quiet: bool) -> None:
    """report.md / deps.mmd / cycles.mmd を書き出します。"""
    try:
        write_markdown_report(result, out_dir)
        write_mermaid_reports(result, out_dir)
    except TextIOError as exc:
        _fail(str(exc), EXIT_ANALYSIS_ERROR)

    _say("レポートを生成しました:", quiet=quiet)
    for name in (REPORT_FILENAME, DEPS_FILENAME, CYCLES_FILENAME):
        _say(f"  {out_dir / name}", quiet=quiet)


def _default_analysis_path() -> Path:
    """レポート生成の既定の入力パスを返します。"""
    return Config().output.directory / ANALYSIS_FILENAME


def _generated_at() -> str:
    """生成時刻を ISO 8601（秒精度、ローカルタイムゾーン）で返します。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _format_errors(exc: ValidationError) -> str:
    """検証エラーを、キー名つきの読みやすい行に整形します。"""
    lines: list[str] = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"]) or "(最上位)"
        lines.append(f"  - {location}: {error['msg']}")
    return "\n".join(lines)


def _say(message: str, *, quiet: bool) -> None:
    """進捗を標準出力に表示します。"""
    if not quiet:
        typer.echo(message)


def _fail(message: str, code: int) -> NoReturn:
    """エラーを標準エラーに出して終了します。"""
    typer.echo(message, err=True)
    raise typer.Exit(code=code)
