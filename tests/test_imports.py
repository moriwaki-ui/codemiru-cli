"""import 解決（codemiru.analyze.imports）のテスト。"""

from pathlib import Path

import pytest

from codemiru.analyze.imports import (
    ImportRef,
    ModuleIndex,
    build_module_index,
    module_name_for,
    resolve_imports,
    resolve_module_imports,
)
from codemiru.analyze.parse import parse_source
from codemiru.models import Confidence

SRC_LAYOUT = [
    "src/pkg/__init__.py",
    "src/pkg/models.py",
    "src/pkg/sub/__init__.py",
    "src/pkg/sub/mod.py",
    "tests/test_mod.py",
    "app.py",
]


def index_of(relatives: list[str]) -> ModuleIndex:
    return build_module_index(relatives)


def refs_of(
    source: str,
    relative: str,
    relatives: list[str],
    excluded: set[str] | None = None,
) -> tuple[ImportRef, ...]:
    module = parse_source(source, path=Path(relative), relative=relative)
    result = resolve_module_imports(
        module,
        index_of(relatives),
        excluded_modules=frozenset(excluded or set()),
    )
    return result.imports


def one_ref(
    source: str,
    relative: str = "src/pkg/sub/mod.py",
    relatives: list[str] | None = None,
) -> ImportRef:
    return refs_of(source, relative, relatives or SRC_LAYOUT)[0]


# --- モジュール名の決定 ---------------------------------------------------


@pytest.mark.parametrize(
    ("relative", "expected"),
    [
        ("src/pkg/sub/mod.py", "pkg.sub.mod"),
        ("src/pkg/models.py", "pkg.models"),
        ("src/pkg/__init__.py", "pkg"),
        ("src/pkg/sub/__init__.py", "pkg.sub"),
        ("tests/test_mod.py", "test_mod"),
        ("app.py", "app"),
    ],
)
def test_module_names_for_src_layout(relative: str, expected: str) -> None:
    assert index_of(SRC_LAYOUT).by_relative[relative] == expected


def test_flat_layout_module_names() -> None:
    relatives = ["pkg/__init__.py", "pkg/mod.py", "main.py"]
    by_relative = index_of(relatives).by_relative
    assert by_relative["pkg/mod.py"] == "pkg.mod"
    assert by_relative["main.py"] == "main"


def test_directory_without_init_is_not_a_package() -> None:
    """`__init__.py` が無いディレクトリはパッケージ境界にならない。"""
    relatives = ["scripts/tool.py"]
    assert index_of(relatives).by_relative["scripts/tool.py"] == "tool"


def test_top_level_names_are_collected() -> None:
    assert index_of(SRC_LAYOUT).top_level == frozenset({"pkg", "test_mod", "app"})


def test_ambiguous_module_names_are_recorded() -> None:
    """同名になるファイルは黙って捨てず記録する（要確認）。"""
    relatives = ["tests/test_x.py", "other/test_x.py"]
    result = index_of(relatives)
    assert result.ambiguous == {"test_x": ("other/test_x.py", "tests/test_x.py")}


def test_module_name_for_uses_package_dirs() -> None:
    assert module_name_for("a/b/c.py", frozenset({"a", "a/b"})) == "a.b.c"


# --- 抽出 -----------------------------------------------------------------


def test_extracts_plain_import() -> None:
    ref = one_ref("import os\n")
    assert (ref.module, ref.names, ref.lineno, ref.level) == ("os", (), 1, 0)


def test_extracts_from_import() -> None:
    ref = one_ref("from os import path, sep\n")
    assert (ref.module, ref.names) == ("os", ("path", "sep"))


def test_extracts_import_with_alias() -> None:
    ref = one_ref("import os.path as p\n")
    assert ref.module == "os.path"


def test_extracts_star_import() -> None:
    ref = one_ref("from os import *\n")
    assert ref.names == ("*",)


def test_extracts_import_inside_function() -> None:
    """関数内の import も依存関係として拾う。"""
    refs = refs_of("def f():\n    import os\n", "app.py", SRC_LAYOUT)
    assert len(refs) == 1
    assert refs[0].lineno == 2


def test_extracts_import_inside_try() -> None:
    source = "try:\n    import os\nexcept ImportError:\n    os = None\n"
    assert len(refs_of(source, "app.py", SRC_LAYOUT)) == 1


def test_imports_are_sorted_by_line() -> None:
    source = "import sys\nimport os\n"
    assert [r.lineno for r in refs_of(source, "app.py", SRC_LAYOUT)] == [1, 2]


def test_no_imports_yields_empty() -> None:
    assert refs_of("x = 1\n", "app.py", SRC_LAYOUT) == ()


# --- 絶対 import の解決 ---------------------------------------------------


def test_internal_absolute_import() -> None:
    ref = one_ref("import pkg.models\n")
    assert ref.category == "internal"
    assert ref.confidence is Confidence.MEASURED
    assert ref.targets == ("pkg.models",)


def test_internal_from_import_of_submodule() -> None:
    """`from pkg import models` は サブモジュール pkg.models への依存。"""
    ref = one_ref("from pkg import models\n")
    assert ref.targets == ("pkg.models",)


def test_from_package_importing_a_name_targets_the_package() -> None:
    """`__init__.py` 内の名前を import した場合はパッケージ自身への依存。"""
    ref = one_ref("from pkg import SOMETHING\n")
    assert ref.targets == ("pkg",)


def test_from_module_importing_a_name() -> None:
    ref = one_ref("from pkg.models import Config\n")
    assert ref.targets == ("pkg.models",)


def test_stdlib_import_is_external_and_measured() -> None:
    ref = one_ref("import os\n")
    assert ref.category == "external"
    assert ref.confidence is Confidence.MEASURED
    assert "標準ライブラリ" in ref.reason


def test_future_import_is_external() -> None:
    ref = one_ref("from __future__ import annotations\n")
    assert ref.category == "external"


def test_third_party_import_is_external_but_estimated() -> None:
    """外部パッケージであることは静的には確認できないため推定に留める。"""
    ref = one_ref("import pydantic\n")
    assert ref.category == "external"
    assert ref.confidence is Confidence.ESTIMATED
    assert "推定" in ref.reason


def test_unknown_name_from_internal_package_resolves_to_the_package() -> None:
    """存在しない名前でも `__init__.py` の変数と区別できないため、
    パッケージ自身への依存として扱う（仕様上の限界）。
    """
    ref = one_ref("from pkg import nosuch_module\n")
    assert ref.targets == ("pkg",)
    assert ref.category == "internal"


def test_missing_internal_module_is_unresolved() -> None:
    ref = one_ref("import pkg.nosuch.deep\n")
    assert ref.category == "unresolved"
    assert ref.confidence is Confidence.UNKNOWN
    assert "見つかりません" in ref.reason


def test_excluded_module_is_unresolved_with_reason() -> None:
    ref = refs_of("import legacy.old\n", "app.py", SRC_LAYOUT, excluded={"legacy.old"})[0]
    assert ref.category == "unresolved"
    assert "exclude" in ref.reason


# --- 相対 import の解決 ---------------------------------------------------


def test_relative_import_level_one() -> None:
    """pkg.sub.mod から `from . import mod` は pkg.sub を指す。"""
    ref = one_ref("from . import mod\n")
    assert ref.module == "pkg.sub"
    assert ref.targets == ("pkg.sub.mod",)


def test_relative_import_of_sibling_module() -> None:
    ref = one_ref("from .mod import thing\n")
    assert ref.module == "pkg.sub.mod"


def test_relative_import_level_two() -> None:
    """pkg.sub.mod から `from ..models import X` は pkg.models。"""
    ref = one_ref("from ..models import Config\n")
    assert ref.module == "pkg.models"
    assert ref.category == "internal"


def test_relative_import_from_package_init() -> None:
    """`__init__.py` 自身はパッケージなので、level 1 は自分自身の階層。"""
    ref = one_ref("from .mod import thing\n", relative="src/pkg/sub/__init__.py")
    assert ref.module == "pkg.sub.mod"


def test_relative_import_beyond_root_is_unresolved() -> None:
    ref = one_ref("from .... import x\n")
    assert ref.category == "unresolved"
    assert "解析ルートを超えて" in ref.reason


def test_unmatched_relative_import_is_unresolved_not_external() -> None:
    ref = one_ref("from .nosuch import x\n")
    assert ref.category == "unresolved"


# --- 動的 import ----------------------------------------------------------


def test_importlib_call_is_recorded() -> None:
    source = "import importlib\n\n\ndef load(name):\n    return importlib.import_module(name)\n"
    module = parse_source(source, path=Path("app.py"), relative="app.py")
    result = resolve_module_imports(module, index_of(SRC_LAYOUT))
    assert result.dynamic_import_lines == (5,)


def test_dunder_import_call_is_recorded() -> None:
    source = "def load(name):\n    return __import__(name)\n"
    module = parse_source(source, path=Path("app.py"), relative="app.py")
    assert resolve_module_imports(module, index_of(SRC_LAYOUT)).dynamic_import_lines == (2,)


def test_no_dynamic_import_yields_empty() -> None:
    module = parse_source("import os\n", path=Path("app.py"), relative="app.py")
    assert resolve_module_imports(module, index_of(SRC_LAYOUT)).dynamic_import_lines == ()


# --- 集約 -----------------------------------------------------------------


def test_internal_targets_are_deduplicated_and_sorted() -> None:
    source = "from pkg import models\nimport pkg.models\nfrom pkg.sub import mod\n"
    module = parse_source(source, path=Path("app.py"), relative="app.py")
    result = resolve_module_imports(module, index_of(SRC_LAYOUT))
    assert result.internal_targets == ("pkg.models", "pkg.sub.mod")


# --- 構文エラー耐性 -------------------------------------------------------


def test_parse_error_module_yields_no_imports() -> None:
    module = parse_source("import os\ndef f(:\n", path=Path("app.py"), relative="app.py")
    result = resolve_module_imports(module, index_of(SRC_LAYOUT))
    assert result.imports == ()
    assert result.parse_error is not None


# --- 1 文で複数モジュール ------------------------------------------------


def test_multiple_modules_in_one_import_statement() -> None:
    """`import os, sys` は 2 件として記録する（依存エッジを取りこぼさないため）。"""
    refs = refs_of("import os, sys\n", "app.py", SRC_LAYOUT)
    assert [r.module for r in refs] == ["os", "sys"]


def test_multiple_internal_modules_in_one_import_statement() -> None:
    refs = refs_of("import pkg.models, pkg.sub.mod\n", "app.py", SRC_LAYOUT)
    assert [r.targets for r in refs] == [("pkg.models",), ("pkg.sub.mod",)]


def test_internal_targets_include_all_modules_of_one_statement() -> None:
    module = parse_source(
        "import pkg.models, pkg.sub.mod\n", path=Path("app.py"), relative="app.py"
    )
    result = resolve_module_imports(module, index_of(SRC_LAYOUT))
    assert result.internal_targets == ("pkg.models", "pkg.sub.mod")


# --- 一括解決 -------------------------------------------------------------


def test_resolve_imports_sorts_by_relative_path() -> None:
    sources = {"src/pkg/models.py": "import os\n", "app.py": "import sys\n"}
    modules = [parse_source(text, path=Path(rel), relative=rel) for rel, text in sources.items()]
    results = resolve_imports(modules, index_of(SRC_LAYOUT))
    assert [r.relative for r in results] == ["app.py", "src/pkg/models.py"]


def test_resolve_imports_returns_one_entry_per_module() -> None:
    modules = [
        parse_source("import os\n", path=Path(rel), relative=rel)
        for rel in ("app.py", "src/pkg/models.py")
    ]
    assert len(resolve_imports(modules, index_of(SRC_LAYOUT))) == 2


# --- 動的 import の判定漏れ ----------------------------------------------


def test_call_with_non_name_callee_is_ignored() -> None:
    """`loaders[0](name)` のように呼び出し対象が名前でない場合は無視する。"""
    source = "def f(loaders, name):\n    return loaders[0](name)\n"
    module = parse_source(source, path=Path("app.py"), relative="app.py")
    assert resolve_module_imports(module, index_of(SRC_LAYOUT)).dynamic_import_lines == ()
