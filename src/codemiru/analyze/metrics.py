"""コードメトリクスの算出。LOC・循環的複雑度・ネスト深さ・引数数。

数値の根拠を説明できることを重視し、外部ライブラリ（radon 等）を使わず
`ast` から自前で算出する。計算式は COMPLEXITY_DESCRIPTION に記載し、
レポートの付録にそのまま載せる。
"""

import ast
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

from codemiru.analyze.parse import ParsedModule

COMPLEXITY_DESCRIPTION = """
循環的複雑度（McCabe）は 1 から始め、
以下の分岐要素を 1 つにつき 1 加算します。

- if 文 / 三項演算子（elif は入れ子の if として数えます）
- for 文 / while 文（async for を含む）
- except 節（1 つにつき 1）
- assert 文
- and / or（項が n 個なら n-1）
- 内包表記の for（1 つにつき 1）と if（1 つにつき 1）
- match 文の case（1 つにつき 1）

with 文、try の else / finally、関数定義そのものは分岐ではないため数えません。
ネストした関数・クラスの複雑度は、その定義自身の値として別に数え、
外側の定義には合算しません。
""".strip()

DefinitionKind = Literal["function", "method", "class"]

# ネスト深さを 1 段深くする複合文。
_NESTING_NODES: tuple[type[ast.AST], ...] = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.With,
    ast.AsyncWith,
    ast.Try,
    ast.Match,
)

# 走査を打ち切る（別スコープとして扱う）ノード。
_SCOPE_NODES: tuple[type[ast.AST], ...] = (
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.ClassDef,
)


@dataclass(frozen=True, slots=True)
class DefinitionMetrics:
    """関数・メソッド・クラス 1 つ分のメトリクス。

    Attributes:
        qualname: `Outer.method` のような修飾名。
        kind: 種別。
        lineno: 定義開始行（デコレータは含めず `def` / `class` の行）。
        end_lineno: 定義終了行。
        line_count: 定義が占める物理行数。
        complexity: 循環的複雑度。ネストした定義の分は含みません。
        max_nesting: 本体内の最大ネスト深さ（本体直下を 0 とします）。
        arg_count: 引数の数。メソッドの第 1 引数 `self` / `cls` は除きます。
        has_docstring: docstring があるかどうか。
    """

    qualname: str
    kind: DefinitionKind
    lineno: int
    end_lineno: int
    line_count: int
    complexity: int
    max_nesting: int
    arg_count: int
    has_docstring: bool


@dataclass(frozen=True, slots=True)
class FileMetrics:
    """1 ファイル分のメトリクス。

    Attributes:
        relative: 解析ルートからの相対パス。
        loc: 物理行数。
        code_loc: コード行数（loc から空行・コメント行・docstring 行を引いた数）。
        comment_loc: 行全体がコメントの行数。
        docstring_loc: docstring が占める行数。
            docstring の内部にある空行は blank_loc に数えます（空行は空行として扱う）。
        blank_loc: 空行数。
        definitions: 関数・メソッド・クラスのメトリクス（定義行の昇順）。
        max_complexity: 関数・メソッドの複雑度の最大値。定義が無ければ 0。
        module_complexity: 関数の外（モジュール直下）のコードの複雑度。
        parse_error: 解析に失敗した場合の理由。
    """

    relative: str
    loc: int
    code_loc: int
    comment_loc: int
    docstring_loc: int
    blank_loc: int
    definitions: tuple[DefinitionMetrics, ...]
    max_complexity: int
    module_complexity: int
    parse_error: str | None


def measure(module: ParsedModule) -> FileMetrics:
    """解析済みモジュールからメトリクスを算出します。

    構文エラーで AST が得られなかった場合も、行数だけは算出します
    （その場合 docstring 行は 0 として扱い、code_loc に含まれます）。

    Args:
        module: `parse.parse_file` などで得た解析結果。

    Returns:
        ファイル 1 つ分のメトリクス。
    """
    blank, comment = _classify_plain_lines(module.lines)
    docstring_lines = _docstring_line_numbers(module.tree) if module.tree else set()
    docstring_lines -= blank | comment

    loc = len(module.lines)
    definitions = tuple(_collect_definitions(module.tree)) if module.tree else ()
    function_complexities = [d.complexity for d in definitions if d.kind in ("function", "method")]

    return FileMetrics(
        relative=module.relative,
        loc=loc,
        code_loc=loc - len(blank) - len(comment) - len(docstring_lines),
        comment_loc=len(comment),
        docstring_loc=len(docstring_lines),
        blank_loc=len(blank),
        definitions=definitions,
        max_complexity=max(function_complexities, default=0),
        module_complexity=cyclomatic_complexity(module.tree) if module.tree else 0,
        parse_error=module.parse_error,
    )


def cyclomatic_complexity(node: ast.AST) -> int:
    """ノードの循環的複雑度を返します。

    計算式は `COMPLEXITY_DESCRIPTION` のとおりです。
    ネストした関数・クラスの内部は数えません（別の定義として扱います）。

    Args:
        node: 対象ノード。関数定義、クラス定義、モジュールのいずれか。

    Returns:
        1 以上の整数。
    """
    complexity = 1
    for child in _walk_own_scope(node):
        complexity += _decision_points(child)
    return complexity


def max_nesting_depth(node: ast.AST) -> int:
    """本体内の最大ネスト深さを返します。

    本体直下の文を深さ 0 とし、if / for / while / with / try / match の
    内部に入るごとに 1 段深くなります。

    Args:
        node: 対象ノード。

    Returns:
        0 以上の整数。
    """
    return _depth_of_children(node, current=0)


def _decision_points(node: ast.AST) -> int:
    """1 ノードが加算する分岐数を返します。"""
    if isinstance(node, ast.If | ast.IfExp | ast.For | ast.AsyncFor | ast.While):
        return 1
    if isinstance(node, ast.ExceptHandler | ast.Assert | ast.match_case):
        return 1
    if isinstance(node, ast.BoolOp):
        return len(node.values) - 1
    if isinstance(node, ast.comprehension):
        return 1 + len(node.ifs)
    return 0


def _walk_own_scope(node: ast.AST) -> Iterator[ast.AST]:
    """自スコープ内のノードを走査します（ネストした定義には入りません）。"""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, _SCOPE_NODES):
            continue
        yield child
        yield from _walk_own_scope(child)


def _depth_of_children(node: ast.AST, current: int) -> int:
    """ネスト深さを再帰的に求めます。"""
    deepest = current
    for child in ast.iter_child_nodes(node):
        if isinstance(child, _SCOPE_NODES):
            continue
        step = 1 if isinstance(child, _NESTING_NODES) else 0
        deepest = max(deepest, _depth_of_children(child, current + step))
    return deepest


def _collect_definitions(tree: ast.Module) -> list[DefinitionMetrics]:
    """モジュール内の定義を再帰的に集め、定義行の昇順で返します。"""
    found: list[DefinitionMetrics] = []
    _visit_definitions(tree, prefix="", in_class=False, found=found)
    return sorted(found, key=lambda d: (d.lineno, d.qualname))


def _visit_definitions(
    node: ast.AST,
    *,
    prefix: str,
    in_class: bool,
    found: list[DefinitionMetrics],
) -> None:
    """定義ノードを再帰的に訪問します。"""
    for child in ast.iter_child_nodes(node):
        if not isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            _visit_definitions(child, prefix=prefix, in_class=in_class, found=found)
            continue

        qualname = f"{prefix}{child.name}"
        found.append(_measure_definition(child, qualname=qualname, in_class=in_class))
        _visit_definitions(
            child,
            prefix=f"{qualname}.",
            in_class=isinstance(child, ast.ClassDef),
            found=found,
        )


def _measure_definition(
    node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef,
    *,
    qualname: str,
    in_class: bool,
) -> DefinitionMetrics:
    """定義ノード 1 つのメトリクスを算出します。"""
    if isinstance(node, ast.ClassDef):
        kind: DefinitionKind = "class"
        arg_count = 0
    else:
        kind = "method" if in_class else "function"
        arg_count = _count_arguments(node.args, is_method=in_class)

    end_lineno = node.end_lineno or node.lineno
    return DefinitionMetrics(
        qualname=qualname,
        kind=kind,
        lineno=node.lineno,
        end_lineno=end_lineno,
        line_count=end_lineno - node.lineno + 1,
        complexity=cyclomatic_complexity(node),
        max_nesting=max_nesting_depth(node),
        arg_count=arg_count,
        has_docstring=ast.get_docstring(node) is not None,
    )


def _count_arguments(args: ast.arguments, *, is_method: bool) -> int:
    """引数の数を数えます。メソッドの第 1 引数 self / cls は除きます。"""
    positional = [*args.posonlyargs, *args.args]
    total = len(positional) + len(args.kwonlyargs)
    total += 1 if args.vararg else 0
    total += 1 if args.kwarg else 0
    if is_method and positional and positional[0].arg in ("self", "cls"):
        total -= 1
    return total


def _classify_plain_lines(lines: tuple[str, ...]) -> tuple[set[int], set[int]]:
    """空行とコメント専用行の行番号集合を返します（1 始まり）。"""
    blank: set[int] = set()
    comment: set[int] = set()
    for index, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped:
            blank.add(index)
        elif stripped.startswith("#"):
            comment.add(index)
    return blank, comment


def _docstring_line_numbers(tree: ast.Module) -> set[int]:
    """ドキュメンテーション文字列が占める行番号の集合を返します。"""
    numbers: set[int] = set()
    targets: list[ast.AST] = [tree]
    targets.extend(node for node in ast.walk(tree) if isinstance(node, _SCOPE_NODES))

    for target in targets:
        body = getattr(target, "body", None)
        if not body:
            continue
        first = body[0]
        if not isinstance(first, ast.Expr):
            continue
        if not isinstance(first.value, ast.Constant) or not isinstance(first.value.value, str):
            continue
        numbers.update(range(first.lineno, (first.end_lineno or first.lineno) + 1))
    return numbers
