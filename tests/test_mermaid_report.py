"""Mermaid 図の生成（codemiru.report.mermaid_report）のテスト。"""

import os
import re
from pathlib import Path

from codemiru.analyze.pipeline import analyze
from codemiru.models import (
    AnalysisResult,
    Confidence,
    Config,
    CycleEntry,
    FileEntry,
    ImportSummary,
    PriorityEntry,
    SettingsSummary,
    TargetSummary,
    ToolInfo,
)
from codemiru.report.json_report import build_analysis
from codemiru.report.mermaid_report import (
    CYCLES_FILENAME,
    DEPS_FILENAME,
    build_cycles_mermaid,
    build_deps_mermaid,
    write_mermaid_reports,
)

FIXTURE = Path(__file__).parent / "fixtures" / "sample_project"
DEPS_GOLDEN = Path(__file__).parent / "fixtures" / "deps_golden.mmd"
CYCLES_GOLDEN = Path(__file__).parent / "fixtures" / "cycles_golden.mmd"
GENERATED_AT = "2026-01-01T00:00:00+09:00"
ROOT_LABEL = "sample_project"


def fixture_result() -> AnalysisResult:
    """フィクスチャを git 無効で解析した結果（決定的にするため）。"""
    config = Config.model_validate({"target": {"root": str(FIXTURE)}, "git": {"enabled": False}})
    return build_analysis(analyze(config), generated_at=GENERATED_AT, root_label=ROOT_LABEL)


def make_entry(
    module: str,
    *,
    loc: int = 10,
    fan_in: int = 0,
    fan_out: int = 0,
    in_cycle: bool = False,
    depends_on: list[str] | None = None,
) -> FileEntry:
    """最小限の FileEntry を組み立てる。"""
    return FileEntry(
        path=f"{module.replace('.', '/')}.py",
        module=module,
        is_test=False,
        loc=loc,
        code_loc=loc,
        comment_loc=0,
        docstring_loc=0,
        blank_loc=0,
        definitions=0,
        max_definition_lines=0,
        max_complexity=0,
        total_complexity=1,
        module_complexity=1,
        max_nesting=0,
        fan_in=fan_in,
        fan_out=fan_out,
        in_cycle=in_cycle,
        depends_on=depends_on or [],
        imports=ImportSummary(internal=0, external=0, unresolved=0),
        priority=PriorityEntry(
            score=0.0,
            confidence=Confidence.MIXED,
            contributions={},
            aspects=[],
            needs_verification=[],
        ),
    )


def make_result(
    entries: list[FileEntry],
    *,
    cycles: list[CycleEntry] | None = None,
    max_nodes: int = 40,
) -> AnalysisResult:
    return AnalysisResult(
        generated_at=GENERATED_AT,
        tool=ToolInfo(version="0.1.0"),
        target=TargetSummary(
            root="t",
            python_files=len(entries),
            total_loc=0,
            excluded_files=0,
            test_files=0,
            parse_errors=0,
        ),
        settings=SettingsSummary(
            include=[],
            exclude=[],
            test_patterns=[],
            git_enabled=False,
            since_days=180,
            weights={},
            top_n=30,
            mermaid_max_nodes=max_nodes,
        ),
        files=entries,
        cycles=cycles or [],
    )


def node_ids(text: str) -> list[str]:
    """定義されているノード ID を返す。"""
    return re.findall(r"^\s*(\w+)\[", text, flags=re.MULTILINE)


def referenced_ids(text: str) -> set[str]:
    """エッジやクラス指定で参照されている ID を返す。"""
    found: set[str] = set()
    for source, target in re.findall(r"^\s*(\w+) --> (\w+)$", text, flags=re.MULTILINE):
        found.update({source, target})
    for group in re.findall(r"^\s*class ([\w,]+) \w+;$", text, flags=re.MULTILINE):
        found.update(group.split(","))
    return found


# --- 構造 -----------------------------------------------------------------


def test_deps_starts_with_graph_declaration() -> None:
    """図の種類の宣言を先頭に置く（ビューアによる差を避けるため）。"""
    assert build_deps_mermaid(make_result([make_entry("a")])).splitlines()[0] == "graph LR"


def test_deps_ends_with_newline() -> None:
    assert build_deps_mermaid(make_result([make_entry("a")])).endswith("\n")


def test_deps_defines_one_node_per_module() -> None:
    text = build_deps_mermaid(make_result([make_entry("a"), make_entry("b")]))
    assert len(node_ids(text)) == 2


def test_deps_labels_contain_module_and_loc() -> None:
    text = build_deps_mermaid(make_result([make_entry("pkg.mod", loc=123)]))
    assert 'n0["pkg.mod<br/>123 loc"]' in text


def test_deps_draws_edges_from_depends_on() -> None:
    entries = [make_entry("a", depends_on=["b"]), make_entry("b")]
    assert "  n0 --> n1" in build_deps_mermaid(make_result(entries))


def test_deps_ignores_edges_to_unknown_modules() -> None:
    text = build_deps_mermaid(make_result([make_entry("a", depends_on=["nope"])]))
    assert "-->" not in text


def test_deps_all_referenced_ids_are_defined() -> None:
    entries = [
        make_entry("a", depends_on=["b"], in_cycle=True),
        make_entry("b", depends_on=["a"], in_cycle=True),
    ]
    text = build_deps_mermaid(make_result(entries))
    assert referenced_ids(text) <= set(node_ids(text))


def test_deps_node_ids_have_no_dots() -> None:
    """モジュール名のドットを ID に持ち込まない（Mermaid の識別子として不正）。"""
    text = build_deps_mermaid(make_result([make_entry("a.b.c")]))
    assert all("." not in identifier for identifier in node_ids(text))


def test_deps_skips_files_without_module_name() -> None:
    entry = make_entry("a")
    nameless = entry.model_copy(update={"module": ""})
    assert len(node_ids(build_deps_mermaid(make_result([entry, nameless])))) == 1


def test_deps_edges_are_sorted() -> None:
    entries = [
        make_entry("a", depends_on=["c", "b"]),
        make_entry("b"),
        make_entry("c"),
    ]
    text = build_deps_mermaid(make_result(entries))
    edges = re.findall(r"^\s*(n\d+ --> n\d+)$", text, flags=re.MULTILINE)
    assert edges == sorted(edges)


# --- 決定性 ---------------------------------------------------------------


def test_deps_is_deterministic() -> None:
    result = make_result([make_entry("a", depends_on=["b"]), make_entry("b")])
    assert build_deps_mermaid(result) == build_deps_mermaid(result)


def test_deps_ignores_input_order() -> None:
    first = make_result([make_entry("a", depends_on=["b"]), make_entry("b")])
    second = make_result([make_entry("b"), make_entry("a", depends_on=["b"])])
    assert build_deps_mermaid(first) == build_deps_mermaid(second)


# --- ノード数の上限 -------------------------------------------------------


def test_no_note_when_within_limit() -> None:
    text = build_deps_mermaid(make_result([make_entry("a"), make_entry("b")], max_nodes=5))
    assert "omitted" not in text
    assert "省略" not in text


def test_nodes_are_limited() -> None:
    entries = [make_entry(f"m{index}") for index in range(10)]
    text = build_deps_mermaid(make_result(entries, max_nodes=3))
    assert len([i for i in node_ids(text) if i != "omitted"]) == 3


def test_limit_keeps_the_most_coupled_modules() -> None:
    entries = [
        make_entry("low", fan_in=0, fan_out=0),
        make_entry("mid", fan_in=1, fan_out=1),
        make_entry("high", fan_in=5, fan_out=5),
    ]
    text = build_deps_mermaid(make_result(entries, max_nodes=2))
    assert "high" in text
    assert "mid" in text
    assert '"low' not in text


def test_note_node_is_present_when_omitting() -> None:
    """省略したことを図の中に必ず書く（黙って一部だけを見せない）。"""
    entries = [make_entry(f"m{index}") for index in range(10)]
    text = build_deps_mermaid(make_result(entries, max_nodes=3))
    assert "omitted[" in text
    assert "省略: モジュール 7 件" in text
    assert "表示上限 3 件" in text


def test_note_reports_omitted_edges() -> None:
    entries = [
        make_entry("a", fan_in=9, depends_on=["b", "c"]),
        make_entry("b", fan_in=5),
        make_entry("c", fan_in=1),
    ]
    text = build_deps_mermaid(make_result(entries, max_nodes=2))
    assert "依存 1 本" in text


def test_edges_between_dropped_nodes_are_not_drawn() -> None:
    entries = [
        make_entry("keep1", fan_in=9),
        make_entry("keep2", fan_in=8),
        make_entry("drop", fan_in=0, depends_on=["keep1"]),
    ]
    text = build_deps_mermaid(make_result(entries, max_nodes=2))
    assert "-->" not in text


def test_max_nodes_argument_overrides_settings() -> None:
    entries = [make_entry(f"m{index}") for index in range(5)]
    result = make_result(entries, max_nodes=40)
    assert len(node_ids(build_deps_mermaid(result, max_nodes=2))) == 3  # 2 + 省略ノード


# --- 循環の強調 -----------------------------------------------------------


def test_cycle_nodes_get_the_cycle_class() -> None:
    entries = [make_entry("a", in_cycle=True), make_entry("b")]
    text = build_deps_mermaid(make_result(entries))
    assert "classDef cycle" in text
    assert "class n0 cycle;" in text


def test_no_cycle_class_without_cycles() -> None:
    assert "classDef cycle" not in build_deps_mermaid(make_result([make_entry("a")]))


# --- cycles.mmd -----------------------------------------------------------


def cycle_result(*cycles: CycleEntry) -> AnalysisResult:
    modules = sorted({m for cycle in cycles for m in cycle.modules})
    return make_result([make_entry(m, in_cycle=True) for m in modules], cycles=list(cycles))


def test_cycles_creates_one_subgraph_per_cycle() -> None:
    text = build_cycles_mermaid(
        cycle_result(
            CycleEntry(modules=["a", "b"], files=["a.py", "b.py"], path=["a", "b", "a"]),
            CycleEntry(modules=["x", "y"], files=["x.py", "y.py"], path=["x", "y", "x"]),
        )
    )
    assert text.count("subgraph") == 2
    assert text.count("  end") == 2


def test_cycles_subgraph_title_has_member_count() -> None:
    text = build_cycles_mermaid(
        cycle_result(
            CycleEntry(
                modules=["a", "b", "c"],
                files=["a.py", "b.py", "c.py"],
                path=["a", "b", "c", "a"],
            )
        )
    )
    assert "循環 1（3 モジュール）" in text


def test_cycles_draws_path_edges() -> None:
    text = build_cycles_mermaid(
        cycle_result(CycleEntry(modules=["a", "b"], files=["a.py", "b.py"], path=["a", "b", "a"]))
    )
    assert "c0n0 --> c0n1" in text
    assert "c0n1 --> c0n0" in text


def test_cycles_draws_self_loop_for_self_import() -> None:
    text = build_cycles_mermaid(
        cycle_result(CycleEntry(modules=["a"], files=["a.py"], path=["a", "a"]))
    )
    assert "c0n0 --> c0n0" in text


def test_cycles_marks_all_nodes_as_cycle() -> None:
    text = build_cycles_mermaid(
        cycle_result(CycleEntry(modules=["a", "b"], files=["a.py", "b.py"], path=["a", "b", "a"]))
    )
    assert "class c0n0,c0n1 cycle;" in text


def test_cycles_reports_absence_explicitly() -> None:
    """空ファイルにしない。「循環が無い」ことを明示する。"""
    text = build_cycles_mermaid(make_result([make_entry("a")]))
    assert "循環依存は検出されませんでした" in text
    assert text.splitlines()[0] == "graph LR"


def test_cycles_all_referenced_ids_are_defined() -> None:
    text = build_cycles_mermaid(
        cycle_result(
            CycleEntry(
                modules=["a", "b", "c"],
                files=["a.py", "b.py", "c.py"],
                path=["a", "b", "c", "a"],
            )
        )
    )
    assert referenced_ids(text) <= set(node_ids(text))


# --- 安全性 ---------------------------------------------------------------


def test_quotes_in_labels_are_escaped() -> None:
    entry = make_entry("a").model_copy(update={"module": 'we"ird'})
    text = build_deps_mermaid(make_result([entry]))
    assert "#quot;" in text
    assert 'we"ird' not in text


# --- ゴールデン -----------------------------------------------------------


def test_deps_matches_golden() -> None:
    produced = build_deps_mermaid(fixture_result())
    if os.environ.get("UPDATE_GOLDEN"):
        DEPS_GOLDEN.write_text(produced, encoding="utf-8", newline="\n")
    assert produced == DEPS_GOLDEN.read_text(encoding="utf-8")


def test_cycles_matches_golden() -> None:
    produced = build_cycles_mermaid(fixture_result())
    if os.environ.get("UPDATE_GOLDEN"):
        CYCLES_GOLDEN.write_text(produced, encoding="utf-8", newline="\n")
    assert produced == CYCLES_GOLDEN.read_text(encoding="utf-8")


def test_fixture_cycle_is_drawn() -> None:
    text = build_cycles_mermaid(fixture_result())
    assert "app.main" in text
    assert "app.services" in text
    assert "app.models" in text


# --- 書き出し -------------------------------------------------------------


def test_write_creates_both_files(tmp_path: Path) -> None:
    write_mermaid_reports(fixture_result(), tmp_path / "out")
    assert (tmp_path / "out" / DEPS_FILENAME).is_file()
    assert (tmp_path / "out" / CYCLES_FILENAME).is_file()


def test_written_files_are_utf8_lf(tmp_path: Path) -> None:
    write_mermaid_reports(fixture_result(), tmp_path)
    for name in (DEPS_FILENAME, CYCLES_FILENAME):
        raw = (tmp_path / name).read_bytes()
        assert b"\r" not in raw
        assert not raw.startswith(b"\xef\xbb\xbf")
        assert raw.endswith(b"\n")


def test_output_contains_no_absolute_paths(tmp_path: Path) -> None:
    import shutil

    copied = tmp_path / "copied"
    shutil.copytree(FIXTURE, copied)
    config = Config.model_validate({"target": {"root": str(copied)}, "git": {"enabled": False}})
    result = build_analysis(analyze(config), generated_at=GENERATED_AT, root_label=ROOT_LABEL)
    text = build_deps_mermaid(result) + build_cycles_mermaid(result)
    assert str(tmp_path) not in text
