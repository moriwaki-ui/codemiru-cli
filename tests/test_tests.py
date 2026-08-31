"""テスト対応推定（codemiru.analyze.tests）のテスト。"""

from pathlib import Path

import pytest

from codemiru.analyze.imports import ImportRef, ModuleImports
from codemiru.analyze.tests import (
    TestMapping,
    estimate_tests,
    find_test_files,
    normalize_test_stem,
)
from codemiru.models import Confidence


def module_name_of(relative: str) -> str:
    """テスト用に、相対パスから素直にモジュール名を作る。

    パッケージ境界の判定は `imports.build_module_index` 側のテストで検証済みなので、
    ここでは `src/` を剥がしてドット区切りにするだけの単純な規則を使う。
    """
    name = relative.removeprefix("src/").removesuffix(".py").replace("/", ".")
    return name.removesuffix(".__init__")


def make_module(relative: str, module: str, targets: list[str]) -> ModuleImports:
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
        relative=relative,
        module=module,
        imports=refs,
        dynamic_import_lines=(),
        parse_error=None,
    )


def mapping_of(spec: dict[str, list[str]], tests: list[str]) -> TestMapping:
    """相対パス -> 依存先モジュール名 の定義から推定結果を作る。"""
    results = [
        make_module(relative, module_name_of(relative), targets)
        for relative, targets in spec.items()
    ]
    return estimate_tests(results, tests)


# --- 語幹の正規化 ---------------------------------------------------------


@pytest.mark.parametrize(
    ("stem", "expected"),
    [
        ("test_user", "user"),
        ("user_test", "user"),
        ("test_user_service", "user_service"),
        ("conftest", None),
        ("user", None),
        ("test_", None),
        ("_test", None),
    ],
)
def test_normalize_test_stem(stem: str, expected: str | None) -> None:
    assert normalize_test_stem(stem) == expected


# --- テストファイルの探索 -------------------------------------------------


def test_find_test_files_matches_default_patterns(tmp_path: Path) -> None:
    for relative in ["tests/test_a.py", "src/b_test.py", "src/app.py"]:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x = 1", encoding="utf-8")

    found = find_test_files(tmp_path, ["tests/**/*.py", "**/test_*.py", "**/*_test.py"])
    assert found == frozenset({"tests/test_a.py", "src/b_test.py"})


def test_find_test_files_returns_empty_when_none_match(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("x = 1", encoding="utf-8")
    assert find_test_files(tmp_path, ["tests/**/*.py"]) == frozenset()


# --- import による参照 ---------------------------------------------------


def test_import_reference_is_counted() -> None:
    spec: dict[str, list[str]] = {
        "src/pkg/user.py": [],
        "tests/test_user.py": ["pkg.user"],
    }
    mapping = mapping_of(spec, ["tests/test_user.py"])
    estimate = mapping.by_relative["src/pkg/user.py"]
    assert estimate.importing_tests == ("tests/test_user.py",)
    assert estimate.count == 1
    assert estimate.confidence is Confidence.ESTIMATED


def test_import_reason_mentions_coverage_caveat() -> None:
    spec: dict[str, list[str]] = {"src/pkg/user.py": [], "tests/test_user.py": ["pkg.user"]}
    mapping = mapping_of(spec, ["tests/test_user.py"])
    assert "カバレッジではない" in mapping.by_relative["src/pkg/user.py"].reason


def test_multiple_tests_referencing_one_module() -> None:
    spec: dict[str, list[str]] = {
        "src/pkg/user.py": [],
        "tests/test_user.py": ["pkg.user"],
        "tests/test_flow.py": ["pkg.user"],
    }
    mapping = mapping_of(spec, ["tests/test_user.py", "tests/test_flow.py"])
    assert mapping.by_relative["src/pkg/user.py"].count == 2


def test_non_test_module_importing_does_not_count() -> None:
    """実装同士の import はテスト参照として数えない。"""
    spec: dict[str, list[str]] = {"src/pkg/user.py": [], "src/pkg/order.py": ["pkg.user"]}
    mapping = mapping_of(spec, [])
    assert mapping.by_relative["src/pkg/user.py"].count == 0


# --- 命名一致 -------------------------------------------------------------


def test_name_match_without_import() -> None:
    spec: dict[str, list[str]] = {"src/pkg/user.py": [], "tests/test_user.py": []}
    mapping = mapping_of(spec, ["tests/test_user.py"])
    estimate = mapping.by_relative["src/pkg/user.py"]
    assert estimate.importing_tests == ()
    assert estimate.name_matched_tests == ("tests/test_user.py",)
    assert estimate.count == 1
    assert estimate.confidence is Confidence.ESTIMATED
    assert "語幹が一致" in estimate.reason


def test_name_match_is_not_double_counted_with_import() -> None:
    """同じテストが import もしている場合、2 件と数えない。"""
    spec: dict[str, list[str]] = {"src/pkg/user.py": [], "tests/test_user.py": ["pkg.user"]}
    mapping = mapping_of(spec, ["tests/test_user.py"])
    estimate = mapping.by_relative["src/pkg/user.py"]
    assert estimate.count == 1
    assert estimate.name_matched_tests == ()


def test_name_match_ignores_directories() -> None:
    """語幹だけで一致するため、別ディレクトリの同名にも当たる（弱い証拠）。"""
    spec: dict[str, list[str]] = {"a/user.py": [], "b/user.py": [], "tests/test_user.py": []}
    mapping = mapping_of(spec, ["tests/test_user.py"])
    assert mapping.by_relative["a/user.py"].count == 1
    assert mapping.by_relative["b/user.py"].count == 1


def test_conftest_gives_no_name_evidence() -> None:
    spec: dict[str, list[str]] = {"src/pkg/user.py": [], "tests/conftest.py": []}
    mapping = mapping_of(spec, ["tests/conftest.py"])
    assert mapping.by_relative["src/pkg/user.py"].count == 0


# --- 参照が見つからない場合 -----------------------------------------------


def test_module_without_tests_is_unknown() -> None:
    """「テストが無い」と断定せず要確認にする。"""
    spec: dict[str, list[str]] = {"src/pkg/order.py": []}
    estimate = mapping_of(spec, []).by_relative["src/pkg/order.py"]
    assert estimate.count == 0
    assert estimate.confidence is Confidence.UNKNOWN
    assert "候補" in estimate.reason
    assert "要確認" in estimate.reason


def test_untested_list_contains_modules_without_references() -> None:
    spec: dict[str, list[str]] = {
        "src/pkg/user.py": [],
        "src/pkg/order.py": [],
        "tests/test_user.py": ["pkg.user"],
    }
    mapping = mapping_of(spec, ["tests/test_user.py"])
    assert mapping.untested == ("src/pkg/order.py",)


def test_untested_list_is_sorted() -> None:
    spec: dict[str, list[str]] = {"z.py": [], "a.py": [], "m.py": []}
    assert mapping_of(spec, []).untested == ("a.py", "m.py", "z.py")


# --- テストファイル自身 ---------------------------------------------------


def test_test_file_is_marked_and_excluded_from_untested() -> None:
    spec: dict[str, list[str]] = {"src/pkg/user.py": [], "tests/test_user.py": ["pkg.user"]}
    mapping = mapping_of(spec, ["tests/test_user.py"])
    estimate = mapping.by_relative["tests/test_user.py"]
    assert estimate.is_test is True
    assert "tests/test_user.py" not in mapping.untested


def test_test_relatives_are_recorded_and_sorted() -> None:
    spec: dict[str, list[str]] = {"tests/test_b.py": [], "tests/test_a.py": []}
    mapping = mapping_of(spec, ["tests/test_b.py", "tests/test_a.py"])
    assert mapping.test_relatives == ("tests/test_a.py", "tests/test_b.py")


def test_unknown_test_path_is_ignored() -> None:
    """解析対象に無いテストパスを渡しても無視する。"""
    spec: dict[str, list[str]] = {"src/pkg/user.py": []}
    mapping = mapping_of(spec, ["tests/does_not_exist.py"])
    assert mapping.test_relatives == ()


# --- TestRefs への変換 ---------------------------------------------------


def test_for_file_returns_count_and_confidence() -> None:
    spec: dict[str, list[str]] = {"src/pkg/user.py": [], "tests/test_user.py": ["pkg.user"]}
    refs = mapping_of(spec, ["tests/test_user.py"]).for_file("src/pkg/user.py")
    assert refs.count == 1
    assert refs.confidence is Confidence.ESTIMATED


def test_for_file_returns_unknown_for_untested_module() -> None:
    spec: dict[str, list[str]] = {"src/pkg/order.py": []}
    refs = mapping_of(spec, []).for_file("src/pkg/order.py")
    assert refs.count == 0
    assert refs.confidence is Confidence.UNKNOWN


def test_for_file_returns_unknown_for_unknown_path() -> None:
    spec: dict[str, list[str]] = {"a.py": []}
    refs = mapping_of(spec, []).for_file("no-such.py")
    assert refs.count == 0
    assert refs.confidence is Confidence.UNKNOWN


# --- 決定性 ---------------------------------------------------------------


def test_importing_tests_are_sorted() -> None:
    spec: dict[str, list[str]] = {
        "src/pkg/user.py": [],
        "tests/test_z.py": ["pkg.user"],
        "tests/test_a.py": ["pkg.user"],
    }
    mapping = mapping_of(spec, ["tests/test_z.py", "tests/test_a.py"])
    assert mapping.by_relative["src/pkg/user.py"].importing_tests == (
        "tests/test_a.py",
        "tests/test_z.py",
    )


def test_package_import_counts_for_the_package_only() -> None:
    """`from pkg import ...` は pkg 自身への参照であり、サブモジュールには及ばない。"""
    spec: dict[str, list[str]] = {
        "src/pkg/__init__.py": [],
        "src/pkg/user.py": [],
        "tests/test_pkg.py": ["pkg"],
    }
    mapping = mapping_of(spec, ["tests/test_pkg.py"])
    assert mapping.by_relative["src/pkg/__init__.py"].count == 1
    assert mapping.by_relative["src/pkg/user.py"].count == 0
