"""Mermaid 図（deps.mmd / cycles.mmd）の生成。

入力は analysis.json に対応する `AnalysisResult` だけである。
解析をやり直さずに図を再生成できるようにするため、
グラフを描くのに必要な情報はすべてこのモデルから取る。

ノード数には上限がある。数百のモジュールを 1 枚の図にしても読めないため、
結合度の高いものに絞る。ただし**省略したことは必ず図の中に明記する**。
黙って一部だけを見せると「これが全体だ」と誤解させてしまうため。
"""

from collections.abc import Mapping, Sequence
from pathlib import Path

from codemiru.models import AnalysisResult, FileEntry
from codemiru.util.textio import write_text

DEPS_FILENAME = "deps.mmd"
CYCLES_FILENAME = "cycles.mmd"

_CYCLE_STYLE = "classDef cycle fill:#ffe0e0,stroke:#cc3333,stroke-width:2px;"
_NOTE_STYLE = "classDef note fill:#fff8dc,stroke:#999999,stroke-dasharray:4 2;"


def build_deps_mermaid(result: AnalysisResult, *, max_nodes: int | None = None) -> str:
    """依存関係図（deps.mmd）の内容を作ります。

    内部モジュール間の import だけを描きます。外部・未解決の import は
    グラフに含めません（レポート本文で件数として扱います）。

    ノード数が上限を超える場合は、結合度（fan-in + fan-out）の高い順に絞り、
    省略した件数を図の中に注記として表示します。

    Args:
        result: 解析結果。
        max_nodes: ノード数の上限。省略時は設定値を使います。

    Returns:
        Mermaid のテキスト。末尾に改行が付きます。
    """
    limit = max_nodes if max_nodes is not None else result.settings.mermaid_max_nodes
    entries = _entries_by_module(result)
    selected = _select_nodes(entries, limit)
    kept = {entry.module for entry in selected}

    all_edges = _all_edges(entries)
    edges = [(source, target) for source, target in all_edges if source in kept and target in kept]

    ids = {entry.module: f"n{index}" for index, entry in enumerate(selected)}
    omitted_nodes = len(entries) - len(selected)
    omitted_edges = len(all_edges) - len(edges)
    has_note = bool(omitted_nodes or omitted_edges)

    # NOTE: 図の種類の宣言を必ず先頭に置く。先頭のコメントは Mermaid の仕様上
    # 読み飛ばされるが、ビューアによる差が出ないよう宣言のあとにコメントを書く。
    lines = [
        "graph LR",
        "  %% CodeMiru が生成した依存関係図です。",
        "  %% 内部モジュール間の import のみを描いています（外部・未解決は含みません）。",
    ]
    if has_note:
        lines.append(
            f"  %% ノード数の上限 {limit} を超えたため、"
            "結合度（fan-in + fan-out）の高い順に絞り込んでいます。"
        )

    for entry in selected:
        label = _escape(f"{entry.module}<br/>{entry.loc} loc")
        lines.append(f'  {ids[entry.module]}["{label}"]')

    for source, target in edges:
        lines.append(f"  {ids[source]} --> {ids[target]}")

    if has_note:
        note = _escape(
            f"省略: モジュール {omitted_nodes} 件 / 依存 {omitted_edges} 本"
            f"<br/>（表示上限 {limit} 件）"
        )
        lines.append(f'  omitted["{note}"]')

    lines.extend(_styles(selected, ids, has_note=has_note))
    return "\n".join(lines) + "\n"


def build_cycles_mermaid(result: AnalysisResult) -> str:
    """循環依存図（cycles.mmd）の内容を作ります。

    循環ごとに 1 つのサブグラフを作り、代表的な循環経路を描きます。
    表示する経路は代表例であり、同じ循環に別の経路も存在しえます。

    Args:
        result: 解析結果。

    Returns:
        Mermaid のテキスト。末尾に改行が付きます。
    """
    lines = [
        "graph LR",
        "  %% CodeMiru が生成した循環依存図です。",
        "  %% 表示している経路は代表例です。同じ循環に別の経路も存在しえます。",
    ]

    if not result.cycles:
        lines.append('  none["循環依存は検出されませんでした"]')
        lines.append(f"  {_NOTE_STYLE}")
        lines.append("  class none note;")
        return "\n".join(lines) + "\n"

    node_ids: list[str] = []
    for index, cycle in enumerate(result.cycles):
        title = _escape(f"循環 {index + 1}（{len(cycle.modules)} モジュール）")
        lines.append(f'  subgraph c{index}["{title}"]')

        ids = {module: f"c{index}n{position}" for position, module in enumerate(cycle.modules)}
        node_ids.extend(ids.values())
        for module in cycle.modules:
            lines.append(f'    {ids[module]}["{_escape(module)}"]')
        for source, target in _path_edges(cycle.path):
            if source in ids and target in ids:
                lines.append(f"    {ids[source]} --> {ids[target]}")

        lines.append("  end")

    lines.append(f"  {_CYCLE_STYLE}")
    lines.append(f"  class {','.join(node_ids)} cycle;")
    return "\n".join(lines) + "\n"


def write_mermaid_reports(result: AnalysisResult, out_dir: Path) -> None:
    """deps.mmd と cycles.mmd を書き出します。

    Args:
        result: 解析結果。
        out_dir: 出力先ディレクトリ。
    """
    write_text(out_dir / DEPS_FILENAME, build_deps_mermaid(result))
    write_text(out_dir / CYCLES_FILENAME, build_cycles_mermaid(result))


def _entries_by_module(result: AnalysisResult) -> list[FileEntry]:
    """モジュール名を持つファイルを、モジュール名の昇順で返します。"""
    return sorted(
        (entry for entry in result.files if entry.module),
        key=lambda entry: entry.module,
    )


def _select_nodes(entries: Sequence[FileEntry], limit: int) -> list[FileEntry]:
    """表示するノードを選びます。

    結合度（fan-in + fan-out）が高い順に選び、同点はモジュール名の昇順です。
    選んだあとは表示順を安定させるためモジュール名の昇順に並べ直します。
    """
    if len(entries) <= limit:
        return list(entries)
    ranked = sorted(entries, key=lambda e: (-(e.fan_in + e.fan_out), e.module))
    return sorted(ranked[:limit], key=lambda e: e.module)


def _all_edges(entries: Sequence[FileEntry]) -> list[tuple[str, str]]:
    """全ての依存エッジを昇順で返します。"""
    known = {entry.module for entry in entries}
    edges = {
        (entry.module, target)
        for entry in entries
        for target in entry.depends_on
        if target in known
    }
    return sorted(edges)


def _path_edges(path: Sequence[str]) -> list[tuple[str, str]]:
    """循環経路を辺の並びに変換します。"""
    return [(path[index], path[index + 1]) for index in range(len(path) - 1)]


def _styles(selected: Sequence[FileEntry], ids: Mapping[str, str], *, has_note: bool) -> list[str]:
    """スタイル定義とクラス割り当てを作ります。"""
    lines: list[str] = []
    in_cycle = [ids[entry.module] for entry in selected if entry.in_cycle]
    if in_cycle:
        lines.append(f"  {_CYCLE_STYLE}")
        lines.append(f"  class {','.join(in_cycle)} cycle;")
    if has_note:
        lines.append(f"  {_NOTE_STYLE}")
        lines.append("  class omitted note;")
    return lines


def _escape(text: str) -> str:
    """Mermaid のラベルとして安全な文字列にします。

    ラベルは二重引用符で囲むため、文字列中の引用符は実体参照に置き換えます。
    """
    return text.replace('"', "#quot;")
