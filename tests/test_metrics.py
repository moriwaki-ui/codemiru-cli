"""メトリクス算出（codemiru.analyze.metrics）のテスト。

複雑度は「なぜその数値になるか」を説明できることが重要なため、
期待値は内訳のコメントつきで直書きする。
"""

from pathlib import Path

import pytest

from codemiru.analyze.metrics import FileMetrics, measure
from codemiru.analyze.parse import parse_source


def metrics_of(source: str) -> FileMetrics:
    return measure(parse_source(source, path=Path("mem.py"), relative="mem.py"))


def complexity_of(source: str, qualname: str = "f") -> int:
    found = {d.qualname: d for d in metrics_of(source).definitions}
    return found[qualname].complexity


# --- 循環的複雑度 ---------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "expected", "reason"),
    [
        ("def f():\n    pass\n", 1, "基準値のみ"),
        ("def f(x):\n    if x:\n        pass\n", 2, "1 + if"),
        (
            "def f(x):\n    if x:\n        pass\n    elif x:\n        pass\n",
            3,
            "1 + if + elif",
        ),
        (
            "def f(x):\n    if x:\n        pass\n    else:\n        pass\n",
            2,
            "else は数えない",
        ),
        ("def f(xs):\n    for i in xs:\n        pass\n", 2, "1 + for"),
        ("def f(x):\n    while x:\n        pass\n", 2, "1 + while"),
        (
            "def f(xs):\n    for i in xs:\n        pass\n    while xs:\n        pass\n",
            3,
            "1 + for + while",
        ),
        (
            "def f():\n    try:\n        pass\n    except A:\n        pass\n"
            "    except B:\n        pass\n",
            3,
            "1 + except 2 つ",
        ),
        (
            "def f():\n    try:\n        pass\n    finally:\n        pass\n",
            1,
            "finally は数えない",
        ),
        ("def f(a, b, c):\n    return a and b or c\n", 3, "1 + and + or"),
        ("def f(a, b, c, d):\n    return a and b and c and d\n", 4, "1 + (4-1)"),
        ("def f(c, x, y):\n    return x if c else y\n", 2, "1 + 三項演算子"),
        ("def f(xs):\n    return [i for i in xs]\n", 2, "1 + 内包表記の for"),
        ("def f(xs):\n    return [i for i in xs if i]\n", 3, "1 + for + if"),
        ("def f(x):\n    assert x\n", 2, "1 + assert"),
        ("def f(x):\n    with open(x):\n        pass\n", 1, "with は分岐ではない"),
        (
            "def f(x):\n    match x:\n        case 1:\n            pass\n"
            "        case 2:\n            pass\n        case _:\n            pass\n",
            4,
            "1 + case 3 つ",
        ),
    ],
)
def test_cyclomatic_complexity(source: str, expected: int, reason: str) -> None:
    assert complexity_of(source) == expected, reason


def test_nested_function_complexity_is_not_added_to_parent() -> None:
    source = (
        "def f(x):\n    def inner(y):\n        if y:\n            pass\n    if x:\n        pass\n"
    )
    assert complexity_of(source, "f") == 2  # 1 + 外側の if のみ
    assert complexity_of(source, "f.inner") == 2  # 1 + 内側の if


def test_method_complexity_is_not_added_to_class() -> None:
    source = "class C:\n    def m(self, x):\n        if x:\n            pass\n"
    assert complexity_of(source, "C") == 1
    assert complexity_of(source, "C.m") == 2


def test_module_level_complexity_is_measured_separately() -> None:
    source = "import os\nif os.name:\n    pass\n\ndef f():\n    pass\n"
    assert metrics_of(source).module_complexity == 2  # 1 + モジュール直下の if


# --- ネスト深さ -----------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("def f():\n    pass\n", 0),
        ("def f(x):\n    if x:\n        pass\n", 1),
        ("def f(x):\n    if x:\n        for i in x:\n            pass\n", 2),
        (
            "def f(x):\n    if x:\n        for i in x:\n"
            "            while i:\n                pass\n",
            3,
        ),
        ("def f(x):\n    if x:\n        pass\n    if x:\n        pass\n", 1),
        (
            "def f(x):\n    with open(x):\n        try:\n            pass\n"
            "        except E:\n            pass\n",
            2,
        ),
    ],
)
def test_max_nesting_depth(source: str, expected: int) -> None:
    found = {d.qualname: d for d in metrics_of(source).definitions}
    assert found["f"].max_nesting == expected


# --- 引数の数 -------------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "qualname", "expected", "reason"),
    [
        ("def f():\n    pass\n", "f", 0, "引数なし"),
        ("def f(a, b):\n    pass\n", "f", 2, "位置引数 2 つ"),
        ("def f(a, *, b):\n    pass\n", "f", 2, "キーワード専用を含む"),
        ("def f(a, /, b):\n    pass\n", "f", 2, "位置専用を含む"),
        ("def f(*args, **kwargs):\n    pass\n", "f", 2, "*args と **kwargs"),
        ("class C:\n    def m(self, a):\n        pass\n", "C.m", 1, "self は除く"),
        ("class C:\n    def m(cls, a):\n        pass\n", "C.m", 1, "cls も除く"),
        ("class C:\n    def m(self):\n        pass\n", "C.m", 0, "self のみは 0"),
        ("def f(self, a):\n    pass\n", "f", 2, "関数の self は除かない"),
    ],
)
def test_argument_count(source: str, qualname: str, expected: int, reason: str) -> None:
    found = {d.qualname: d for d in metrics_of(source).definitions}
    assert found[qualname].arg_count == expected, reason


# --- 定義の収集 -----------------------------------------------------------


def test_definitions_are_sorted_by_line() -> None:
    source = "def b():\n    pass\n\ndef a():\n    pass\n"
    assert [d.qualname for d in metrics_of(source).definitions] == ["b", "a"]


def test_qualified_names_for_nested_definitions() -> None:
    source = (
        "class Outer:\n"
        "    class Inner:\n"
        "        def m(self):\n"
        "            pass\n"
        "    def n(self):\n"
        "        pass\n"
    )
    assert [d.qualname for d in metrics_of(source).definitions] == [
        "Outer",
        "Outer.Inner",
        "Outer.Inner.m",
        "Outer.n",
    ]


def test_definition_kinds() -> None:
    source = "class C:\n    def m(self):\n        pass\n\ndef f():\n    pass\n"
    kinds = {d.qualname: d.kind for d in metrics_of(source).definitions}
    assert kinds == {"C": "class", "C.m": "method", "f": "function"}


def test_line_count_excludes_decorator() -> None:
    source = "@deco\ndef f():\n    pass\n"
    found = {d.qualname: d for d in metrics_of(source).definitions}
    assert found["f"].lineno == 2
    assert found["f"].line_count == 2


def test_async_function_is_collected() -> None:
    source = "async def f(x):\n    async for i in x:\n        pass\n"
    found = {d.qualname: d for d in metrics_of(source).definitions}
    assert found["f"].kind == "function"
    assert found["f"].complexity == 2  # 1 + async for


def test_has_docstring() -> None:
    source = 'def f():\n    """説明。"""\n\n\ndef g():\n    pass\n'
    found = {d.qualname: d for d in metrics_of(source).definitions}
    assert found["f"].has_docstring is True
    assert found["g"].has_docstring is False


def test_max_complexity_ignores_classes() -> None:
    source = "class C:\n    def m(self, x):\n        if x:\n            pass\n"
    assert metrics_of(source).max_complexity == 2


def test_max_complexity_is_zero_without_definitions() -> None:
    assert metrics_of("x = 1\n").max_complexity == 0


# --- LOC ------------------------------------------------------------------


def test_loc_parts_sum_to_total() -> None:
    source = (
        '"""モジュールの説明。"""\n'
        "\n"
        "# コメント\n"
        "import os\n"
        "\n"
        "def f():\n"
        '    """関数の説明。\n'
        "\n"
        "    詳細。\n"
        '    """\n'
        "    return os\n"
    )
    m = metrics_of(source)
    assert m.loc == 11
    assert m.blank_loc + m.comment_loc + m.docstring_loc + m.code_loc == m.loc


def test_loc_breakdown_values() -> None:
    source = (
        '"""説明。"""\n'  # 1: docstring
        "\n"  # 2: blank
        "# コメント\n"  # 3: comment
        "x = 1  # 行末コメント\n"  # 4: code（行末コメントは code）
    )
    m = metrics_of(source)
    assert (m.loc, m.docstring_loc, m.blank_loc, m.comment_loc, m.code_loc) == (
        4,
        1,
        1,
        1,
        1,
    )


def test_multiline_docstring_excludes_internal_blank_lines() -> None:
    """複数行 docstring の内部にある空行は blank_loc に数える（空行は空行として扱う）。"""
    source = 'def f():\n    """1 行目。\n\n    3 行目。\n    """\n    pass\n'
    m = metrics_of(source)
    assert m.docstring_loc == 3  # 2, 4, 5 行目。3 行目は空行なので blank
    assert m.blank_loc == 1
    assert m.blank_loc + m.comment_loc + m.docstring_loc + m.code_loc == m.loc


def test_empty_file() -> None:
    m = metrics_of("")
    assert (m.loc, m.code_loc, m.definitions, m.max_complexity) == (0, 0, (), 0)


def test_string_expression_that_is_not_a_docstring_is_code() -> None:
    """本体の先頭以外にある文字列リテラルは docstring ではない。"""
    source = "def f():\n    x = 1\n    'ただの文字列'\n"
    assert metrics_of(source).docstring_loc == 0


# --- 構文エラー耐性 -------------------------------------------------------


def test_syntax_error_still_reports_line_counts() -> None:
    source = "def f(:\n    pass\n\n"
    m = metrics_of(source)
    assert m.parse_error is not None
    assert m.loc == 3
    assert m.definitions == ()
    assert m.max_complexity == 0


def test_syntax_error_counts_docstring_lines_as_code() -> None:
    """AST が無いと docstring を判別できないため、code_loc に含める。"""
    source = '"""説明。"""\ndef f(:\n'
    m = metrics_of(source)
    assert m.docstring_loc == 0
    assert m.code_loc == 2
