"""report.md の生成。

入力は analysis.json に対応する `AnalysisResult` だけである。
解析をやり直さずにレポートを再生成できるようにするため。

数値だけを並べたレポートにはしない。上位に来た理由を自然文で示し、
その根拠と、人が確認すべき事項を必ず併記する。
"""

from dataclasses import dataclass
from pathlib import Path

from jinja2 import Environment, PackageLoader, StrictUndefined

from codemiru.analyze.graph import TARJAN_DESCRIPTION
from codemiru.analyze.metrics import COMPLEXITY_DESCRIPTION
from codemiru.analyze.priority import PRIORITY_DESCRIPTION
from codemiru.models import AnalysisResult, FileEntry
from codemiru.report.explain import (
    ASPECT_LABELS,
    explain_evidence,
    explain_headline,
    explain_priority,
)
from codemiru.report.mermaid_report import build_deps_mermaid
from codemiru.util.textio import write_text

REPORT_FILENAME = "report.md"
TEMPLATE_NAME = "report.md.j2"


@dataclass(frozen=True, slots=True)
class DirectoryGroup:
    """ディレクトリ単位の集計。"""

    name: str
    files: int
    loc: int
    tests: int


@dataclass(frozen=True, slots=True)
class HotspotItem:
    """ホットスポット 1 件分の表示用データ。"""

    entry: FileEntry
    headline: str
    reason: str
    evidence: list[str]


@dataclass(frozen=True, slots=True)
class UntestedItem:
    """テスト不足候補 1 件分の表示用データ。"""

    entry: FileEntry
    headline: str


def build_markdown(result: AnalysisResult) -> str:
    """report.md の内容を作ります。

    Args:
        result: 解析結果。

    Returns:
        Markdown のテキスト。末尾に改行が付きます。
    """
    template = _environment().get_template(TEMPLATE_NAME)
    text = template.render(
        result=result,
        failed=[entry for entry in result.files if entry.parse_error],
        directories=build_directory_groups(result),
        deps_diagram=build_deps_mermaid(result).rstrip("\n"),
        hotspots=build_hotspots(result),
        untested=build_untested(result),
        aspect_labels=ASPECT_LABELS,
        complexity_description=COMPLEXITY_DESCRIPTION,
        tarjan_description=TARJAN_DESCRIPTION,
        priority_description=PRIORITY_DESCRIPTION,
    )
    return text.rstrip("\n") + "\n"


def write_markdown_report(result: AnalysisResult, out_dir: Path) -> None:
    """report.md を書き出します。

    Args:
        result: 解析結果。
        out_dir: 出力先ディレクトリ。
    """
    write_text(out_dir / REPORT_FILENAME, build_markdown(result))


def build_directory_groups(result: AnalysisResult) -> list[DirectoryGroup]:
    """ディレクトリごとの分布を集計します。

    レイヤの推定は行いません（静的解析では根拠を示せないため）。

    Args:
        result: 解析結果。

    Returns:
        ディレクトリ名の昇順で並んだ集計。
    """
    groups: dict[str, list[FileEntry]] = {}
    for entry in result.files:
        head, separator, _ = entry.path.rpartition("/")
        groups.setdefault(head if separator else ".", []).append(entry)

    return [
        DirectoryGroup(
            name=name,
            files=len(entries),
            loc=sum(entry.loc for entry in entries),
            tests=sum(1 for entry in entries if entry.is_test),
        )
        for name, entries in sorted(groups.items())
    ]


def build_hotspots(result: AnalysisResult) -> list[HotspotItem]:
    """優先度の高い順に上位のファイルを組み立てます。

    Args:
        result: 解析結果。

    Returns:
        優先度の降順、同点なら相対パスの昇順で並んだ表示用データ。
    """
    ordered = sorted(result.files, key=lambda e: (-e.priority.score, e.path))
    return [
        HotspotItem(
            entry=entry,
            headline=explain_headline(entry),
            reason=explain_priority(entry),
            evidence=explain_evidence(entry),
        )
        for entry in ordered[: result.settings.top_n]
    ]


def build_untested(result: AnalysisResult) -> list[UntestedItem]:
    """参照するテストが見つからないファイルを組み立てます。

    テストファイル自身は対象外です。

    Args:
        result: 解析結果。

    Returns:
        優先度の降順、同点なら相対パスの昇順で並んだ表示用データ。
    """
    candidates = [
        entry for entry in result.files if not entry.is_test and entry.test_refs.count == 0
    ]
    ordered = sorted(candidates, key=lambda e: (-e.priority.score, e.path))
    return [
        UntestedItem(entry=entry, headline=explain_headline(entry))
        for entry in ordered[: result.settings.top_n]
    ]


def _environment() -> Environment:
    """Jinja2 の環境を作ります。

    未定義の変数は黙って空文字にせずエラーにします（テンプレートの書き間違いを
    レポートに紛れ込ませないため）。

    Markdown を生成するため HTML の自動エスケープは行いません。
    テンプレートに渡すのは自分で生成した解析結果だけです。
    """
    return Environment(
        loader=PackageLoader("codemiru.report", "templates"),
        undefined=StrictUndefined,
        autoescape=False,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
