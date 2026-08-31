"""モジュール依存グラフの構築と循環検出。

循環検出は Tarjan の強連結成分アルゴリズムを自前実装する（networkx を使わない）。
再帰ではなく明示的なスタックで実装しているのは、依存の連鎖が深い場合に
Python の再帰上限で解析全体が止まるのを避けるため。
"""

from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from codemiru.analyze.imports import ModuleImports

TARJAN_DESCRIPTION = """
循環依存は、モジュール依存グラフの強連結成分（SCC）として検出します。
SCC とは「その中のどのモジュールからどのモジュールへも辿り着ける」集合のことで、
2 つ以上のモジュールを含む SCC は必ず循環しています。

検出には Tarjan のアルゴリズムを使います。各ノードに発見順の番号を振り、
「自分から辿り着ける中で最も古い番号」を伝播させ、その値が自分の番号と
一致したノードを根として 1 つの SCC を切り出します。グラフ全体を 1 回
走査するだけで済みます。

表示する循環経路は、SCC 内で名前が最小のモジュールから幅優先探索して
求めた最短経路の 1 つです。同じ SCC には他の経路も存在しえます。
""".strip()


@dataclass(frozen=True, slots=True)
class Cycle:
    """1 つの循環依存。

    Attributes:
        members: 強連結成分に含まれるモジュール名（昇順）。
        path: 代表的な循環経路。先頭と末尾は同じモジュールです。
            例: `("a", "b", "c", "a")`。同じ循環に別の経路もありえます。
    """

    members: tuple[str, ...]
    path: tuple[str, ...]

    @property
    def size(self) -> int:
        """循環に含まれるモジュール数を返します。"""
        return len(self.members)


@dataclass(frozen=True, slots=True)
class DependencyGraph:
    """内部モジュールの依存グラフ。

    Attributes:
        nodes: モジュール名（昇順）。
        edges: モジュール -> 依存先モジュール（昇順・重複なし）。
        reverse_edges: モジュール -> 依存元モジュール（昇順・重複なし）。
        cycles: 検出した循環（メンバの先頭名の昇順）。
        self_imports: 自分自身を import しているモジュール（昇順）。
            エッジとしては保持しません（fan-out を水増ししないため）。
        cycle_members: 何らかの循環に含まれるモジュールの集合。
    """

    nodes: tuple[str, ...]
    edges: Mapping[str, tuple[str, ...]]
    reverse_edges: Mapping[str, tuple[str, ...]]
    cycles: tuple[Cycle, ...]
    self_imports: tuple[str, ...]
    cycle_members: frozenset[str]

    def fan_out(self, module: str) -> int:
        """そのモジュールが依存している内部モジュールの数を返します。

        Args:
            module: モジュール名。

        Returns:
            依存先の数。未知のモジュールは 0。
        """
        return len(self.edges.get(module, ()))

    def fan_in(self, module: str) -> int:
        """そのモジュールに依存している内部モジュールの数を返します。

        Args:
            module: モジュール名。

        Returns:
            依存元の数。未知のモジュールは 0。
        """
        return len(self.reverse_edges.get(module, ()))

    def in_cycle(self, module: str) -> bool:
        """そのモジュールが循環に含まれるかどうかを返します。

        Args:
            module: モジュール名。

        Returns:
            循環に含まれていれば True。
        """
        return module in self.cycle_members


def build_graph(results: Sequence[ModuleImports]) -> DependencyGraph:
    """解決済みの import から依存グラフを構築します。

    内部モジュール同士のエッジだけを張ります。外部・未解決の import は
    依存グラフには含めません（レポートでは別途件数として扱います）。

    同じモジュール名になったファイルが複数ある場合（`ambiguous`）は、
    それらの依存先を合算します。

    Args:
        results: `imports.resolve_imports` の結果。

    Returns:
        依存グラフ。
    """
    forward: dict[str, set[str]] = {}
    reverse: dict[str, set[str]] = {}
    self_imports: set[str] = set()

    for result in results:
        if not result.module:
            continue
        forward.setdefault(result.module, set())
        reverse.setdefault(result.module, set())

    for result in results:
        source = result.module
        if not source:
            continue
        for target in result.internal_targets:
            if target == source:
                self_imports.add(source)
                continue
            forward.setdefault(source, set()).add(target)
            forward.setdefault(target, set())
            reverse.setdefault(target, set()).add(source)
            reverse.setdefault(source, set())

    nodes = tuple(sorted(forward))
    edges = {name: tuple(sorted(targets)) for name, targets in sorted(forward.items())}
    reverse_edges = {name: tuple(sorted(sources)) for name, sources in sorted(reverse.items())}

    cycles = _build_cycles(nodes, edges, self_imports)
    members: set[str] = set()
    for cycle in cycles:
        members.update(cycle.members)

    return DependencyGraph(
        nodes=nodes,
        edges=edges,
        reverse_edges=reverse_edges,
        cycles=cycles,
        self_imports=tuple(sorted(self_imports)),
        cycle_members=frozenset(members),
    )


def strongly_connected_components(
    nodes: Sequence[str], edges: Mapping[str, Sequence[str]]
) -> list[tuple[str, ...]]:
    """Tarjan のアルゴリズムで強連結成分を求めます。

    再帰ではなく明示的なスタックで実装しています。依存の連鎖が
    Python の再帰上限を超える深さでも動作させるためです。

    Args:
        nodes: 走査の起点にするノード（この順に走査するため、
            決定的な結果を得るには昇順で渡してください）。
        edges: ノード -> 隣接ノード。値の順序が結果の順序に影響します。

    Returns:
        強連結成分のリスト。各成分のメンバは昇順、成分は先頭名の昇順。
    """
    order: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    components: list[tuple[str, ...]] = []
    counter = 0

    for root in nodes:
        if root in order:
            continue

        # (ノード, 次に見る隣接ノードの添字) を積む明示的なスタック。
        work: list[tuple[str, int]] = [(root, 0)]
        while work:
            node, child_index = work[-1]

            if child_index == 0:
                order[node] = counter
                lowlink[node] = counter
                counter += 1
                stack.append(node)
                on_stack.add(node)

            descended = False
            children = edges.get(node, ())
            for position in range(child_index, len(children)):
                child = children[position]
                if child not in order:
                    work[-1] = (node, position + 1)
                    work.append((child, 0))
                    descended = True
                    break
                if child in on_stack:
                    lowlink[node] = min(lowlink[node], order[child])
            if descended:
                continue

            if lowlink[node] == order[node]:
                component: list[str] = []
                while True:
                    popped = stack.pop()
                    on_stack.discard(popped)
                    component.append(popped)
                    if popped == node:
                        break
                components.append(tuple(sorted(component)))

            work.pop()
            if work:
                parent = work[-1][0]
                lowlink[parent] = min(lowlink[parent], lowlink[node])

    return sorted(components)


def find_cycle_path(members: Sequence[str], edges: Mapping[str, Sequence[str]]) -> tuple[str, ...]:
    """強連結成分の中から代表的な循環経路を 1 つ求めます。

    メンバのうち名前が最小のものを起点に、幅優先探索で自分自身へ戻る
    最短経路を求めます。同じ成分には他の経路も存在しえます。

    Args:
        members: 強連結成分のメンバ。
        edges: ノード -> 隣接ノード。

    Returns:
        `("a", "b", "a")` のように先頭と末尾が同じ経路。
        経路が見つからない場合は空。
    """
    if not members:
        return ()

    inside = set(members)
    start = min(members)

    # 幅優先探索。previous[node] は「その手前のノード」。
    queue: deque[str] = deque([start])
    previous: dict[str, str] = {}
    visited: set[str] = {start}

    while queue:
        current = queue.popleft()
        for neighbour in edges.get(current, ()):
            if neighbour not in inside:
                continue
            if neighbour == start:
                return (*_trace_back(current, previous, start), start)
            if neighbour in visited:
                continue
            visited.add(neighbour)
            previous[neighbour] = current
            queue.append(neighbour)

    return ()


def _trace_back(node: str, previous: Mapping[str, str], start: str) -> tuple[str, ...]:
    """`previous` を辿って start から node までの経路を復元します。"""
    path = [node]
    while node != start:
        node = previous[node]
        path.append(node)
    return tuple(reversed(path))


def _build_cycles(
    nodes: Sequence[str],
    edges: Mapping[str, Sequence[str]],
    self_imports: set[str],
) -> tuple[Cycle, ...]:
    """SCC と自己 import から循環の一覧を作ります。"""
    found: list[Cycle] = []
    for component in strongly_connected_components(nodes, edges):
        if len(component) < 2:
            continue
        found.append(Cycle(members=component, path=find_cycle_path(component, edges)))

    for module in sorted(self_imports):
        found.append(Cycle(members=(module,), path=(module, module)))

    return tuple(sorted(found, key=lambda c: (c.members[0], c.members)))
