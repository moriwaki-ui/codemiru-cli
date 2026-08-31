"""依存グラフと循環検出（codemiru.analyze.graph）のテスト。"""

from codemiru.analyze.graph import (
    DependencyGraph,
    build_graph,
    find_cycle_path,
    strongly_connected_components,
)
from codemiru.analyze.imports import ImportRef, ModuleImports
from codemiru.models import Confidence


def make_module(name: str, targets: list[str]) -> ModuleImports:
    """依存先だけを持つ ModuleImports を組み立てる。"""
    refs = tuple(
        ImportRef(
            statement=f"import {target}",
            module=target,
            names=(),
            lineno=index + 1,
            level=0,
            category="internal",
            confidence=Confidence.MEASURED,
            targets=(target,),
            reason="テスト用",
        )
        for index, target in enumerate(targets)
    )
    return ModuleImports(
        relative=f"{name.replace('.', '/')}.py",
        module=name,
        imports=refs,
        dynamic_import_lines=(),
        parse_error=None,
    )


def graph_of(spec: dict[str, list[str]]) -> DependencyGraph:
    return build_graph([make_module(name, targets) for name, targets in spec.items()])


# --- ノードとエッジ -------------------------------------------------------


def test_empty_input_yields_empty_graph() -> None:
    graph = graph_of({})
    assert graph.nodes == ()
    assert graph.cycles == ()


def test_nodes_are_sorted() -> None:
    assert graph_of({"c": [], "a": [], "b": []}).nodes == ("a", "b", "c")


def test_edges_are_recorded() -> None:
    graph = graph_of({"a": ["b"], "b": []})
    assert graph.edges["a"] == ("b",)


def test_edges_are_sorted_and_deduplicated() -> None:
    graph = graph_of({"a": ["c", "b", "c"], "b": [], "c": []})
    assert graph.edges["a"] == ("b", "c")


def test_reverse_edges_are_recorded() -> None:
    graph = graph_of({"a": ["c"], "b": ["c"], "c": []})
    assert graph.reverse_edges["c"] == ("a", "b")


def test_import_target_becomes_a_node_even_if_not_analyzed() -> None:
    """依存先が結果一覧に無くてもノードとして現れる。"""
    assert graph_of({"a": ["b"]}).nodes == ("a", "b")


def test_module_without_name_is_ignored() -> None:
    """モジュール名を決められなかったファイルはグラフに入れない。"""
    graph = build_graph([make_module("", ["a"])])
    assert graph.nodes == ()


def test_ambiguous_modules_are_merged() -> None:
    """同名モジュールが 2 つある場合、依存先を合算する。"""
    graph = build_graph([make_module("dup", ["a"]), make_module("dup", ["b"])])
    assert graph.edges["dup"] == ("a", "b")


# --- fan-in / fan-out -----------------------------------------------------


def test_fan_out_counts_dependencies() -> None:
    graph = graph_of({"a": ["b", "c"], "b": [], "c": []})
    assert graph.fan_out("a") == 2


def test_fan_in_counts_dependents() -> None:
    graph = graph_of({"a": ["c"], "b": ["c"], "c": []})
    assert graph.fan_in("c") == 2


def test_fan_in_and_out_are_zero_for_leaf() -> None:
    graph = graph_of({"a": ["b"], "b": []})
    assert (graph.fan_in("a"), graph.fan_out("b")) == (0, 0)


def test_fan_counts_for_unknown_module_are_zero() -> None:
    graph = graph_of({"a": []})
    assert (graph.fan_in("nope"), graph.fan_out("nope")) == (0, 0)


def test_duplicate_imports_count_once() -> None:
    """同じモジュールを 2 回 import しても fan-out は 1。"""
    assert graph_of({"a": ["b", "b"], "b": []}).fan_out("a") == 1


# --- 循環なし -------------------------------------------------------------


def test_chain_has_no_cycles() -> None:
    assert graph_of({"a": ["b"], "b": ["c"], "c": []}).cycles == ()


def test_diamond_has_no_cycles() -> None:
    spec = {"a": ["b", "c"], "b": ["d"], "c": ["d"], "d": []}
    assert graph_of(spec).cycles == ()


def test_in_cycle_is_false_without_cycles() -> None:
    assert graph_of({"a": ["b"], "b": []}).in_cycle("a") is False


# --- 循環あり -------------------------------------------------------------


def test_two_node_cycle_is_detected() -> None:
    graph = graph_of({"a": ["b"], "b": ["a"]})
    assert [c.members for c in graph.cycles] == [("a", "b")]


def test_three_node_cycle_is_detected() -> None:
    graph = graph_of({"a": ["b"], "b": ["c"], "c": ["a"]})
    assert [c.members for c in graph.cycles] == [("a", "b", "c")]


def test_cycle_members_are_sorted() -> None:
    graph = graph_of({"c": ["b"], "b": ["a"], "a": ["c"]})
    assert graph.cycles[0].members == ("a", "b", "c")


def test_two_disjoint_cycles_are_detected() -> None:
    spec = {"a": ["b"], "b": ["a"], "x": ["y"], "y": ["x"]}
    assert [c.members for c in graph_of(spec).cycles] == [("a", "b"), ("x", "y")]


def test_cycle_with_a_tail() -> None:
    """循環に入っていないノードは循環のメンバに含めない。"""
    spec = {"entry": ["a"], "a": ["b"], "b": ["a"]}
    graph = graph_of(spec)
    assert [c.members for c in graph.cycles] == [("a", "b")]
    assert graph.in_cycle("entry") is False


def test_in_cycle_is_true_for_members() -> None:
    graph = graph_of({"a": ["b"], "b": ["a"]})
    assert graph.in_cycle("a") and graph.in_cycle("b")


def test_cycles_are_sorted_deterministically() -> None:
    spec = {"x": ["y"], "y": ["x"], "a": ["b"], "b": ["a"]}
    assert [c.members[0] for c in graph_of(spec).cycles] == ["a", "x"]


def test_cycle_size() -> None:
    assert graph_of({"a": ["b"], "b": ["c"], "c": ["a"]}).cycles[0].size == 3


# --- 自己 import ----------------------------------------------------------


def test_self_import_is_recorded_separately() -> None:
    graph = graph_of({"a": ["a"]})
    assert graph.self_imports == ("a",)


def test_self_import_does_not_inflate_fan_out() -> None:
    assert graph_of({"a": ["a"]}).fan_out("a") == 0


def test_self_import_is_reported_as_a_cycle() -> None:
    graph = graph_of({"a": ["a"]})
    assert [c.members for c in graph.cycles] == [("a",)]
    assert graph.in_cycle("a") is True


# --- 循環経路 -------------------------------------------------------------


def test_cycle_path_starts_and_ends_at_the_same_module() -> None:
    path = graph_of({"a": ["b"], "b": ["c"], "c": ["a"]}).cycles[0].path
    assert path[0] == path[-1] == "a"


def test_cycle_path_edges_all_exist() -> None:
    graph = graph_of({"a": ["b"], "b": ["c"], "c": ["a"]})
    path = graph.cycles[0].path
    for source, target in zip(path[:-1], path[1:], strict=True):
        assert target in graph.edges[source]


def test_cycle_path_is_the_shortest_one() -> None:
    """a→b→a と a→c→d→a の両方があるとき、短いほうを示す。"""
    spec = {"a": ["b", "c"], "b": ["a"], "c": ["d"], "d": ["a"]}
    assert graph_of(spec).cycles[0].path == ("a", "b", "a")


def test_find_cycle_path_returns_empty_without_a_cycle() -> None:
    assert find_cycle_path(["a", "b"], {"a": ["b"], "b": []}) == ()


def test_find_cycle_path_returns_empty_for_empty_members() -> None:
    assert find_cycle_path([], {}) == ()


# --- Tarjan 単体 ----------------------------------------------------------


def test_scc_of_isolated_nodes() -> None:
    assert strongly_connected_components(["a", "b"], {}) == [("a",), ("b",)]


def test_scc_separates_components() -> None:
    edges = {"a": ["b"], "b": ["a"], "c": ["d"], "d": []}
    result = strongly_connected_components(["a", "b", "c", "d"], edges)
    assert result == [("a", "b"), ("c",), ("d",)]


def test_scc_handles_nested_cycles() -> None:
    """大きな循環の中に小さな循環がある場合、1 つの SCC にまとまる。"""
    edges = {"a": ["b"], "b": ["c", "a"], "c": ["a"]}
    result = strongly_connected_components(["a", "b", "c"], edges)
    assert result == [("a", "b", "c")]


def test_scc_is_deterministic_regardless_of_input_order() -> None:
    edges = {"a": ["b"], "b": ["a"], "c": []}
    first = strongly_connected_components(["a", "b", "c"], edges)
    second = strongly_connected_components(sorted(["c", "b", "a"]), edges)
    assert first == second


def test_scc_does_not_hit_recursion_limit() -> None:
    """再帰実装なら落ちる深さでも動くこと（反復実装であることの検証）。"""
    size = 2000
    names = [f"m{index:05d}" for index in range(size)]
    edges = {names[i]: [names[i + 1]] for i in range(size - 1)}
    result = strongly_connected_components(names, edges)
    assert len(result) == size


def test_scc_of_a_long_cycle_does_not_hit_recursion_limit() -> None:
    size = 2000
    names = [f"m{index:05d}" for index in range(size)]
    edges = {names[i]: [names[(i + 1) % size]] for i in range(size)}
    result = strongly_connected_components(names, edges)
    assert len(result) == 1
    assert len(result[0]) == size


def test_cycle_path_ignores_edges_leaving_the_component() -> None:
    """循環の外へ出るエッジは経路探索の対象にしない。"""
    spec = {"a": ["b", "outside"], "b": ["a"], "outside": []}
    graph = graph_of(spec)
    assert graph.cycles[0].members == ("a", "b")
    assert graph.cycles[0].path == ("a", "b", "a")


def test_cycle_path_handles_multiple_routes_to_the_same_node() -> None:
    """同じノードへ複数経路がある場合でも 1 度だけ辿る。"""
    spec = {"a": ["b", "c"], "b": ["d"], "c": ["d"], "d": ["a"]}
    graph = graph_of(spec)
    assert graph.cycles[0].members == ("a", "b", "c", "d")
    assert graph.cycles[0].path == ("a", "b", "d", "a")
