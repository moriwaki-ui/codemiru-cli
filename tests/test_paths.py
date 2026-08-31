"""パス正規化（codemiru.util.paths）のテスト。"""

from pathlib import Path

import pytest

from codemiru.util.paths import (
    is_within,
    resolve_path,
    sorted_relative_paths,
    to_relative_posix,
)


def test_resolve_path_returns_absolute(tmp_path: Path) -> None:
    assert resolve_path(tmp_path).is_absolute()


def test_resolve_path_accepts_missing_path(tmp_path: Path) -> None:
    """存在しないパスでも例外にしない。"""
    assert resolve_path(tmp_path / "no-such").is_absolute()


# --- is_within ------------------------------------------------------------


def test_is_within_true_for_child(tmp_path: Path) -> None:
    assert is_within(tmp_path / "pkg" / "mod.py", tmp_path)


def test_is_within_true_for_same_path(tmp_path: Path) -> None:
    assert is_within(tmp_path, tmp_path)


def test_is_within_false_for_parent(tmp_path: Path) -> None:
    assert not is_within(tmp_path.parent, tmp_path)


def test_is_within_false_for_sibling(tmp_path: Path) -> None:
    assert not is_within(tmp_path.parent / "other-dir", tmp_path)


def test_is_within_is_case_insensitive_on_windows(tmp_path: Path) -> None:
    """Windows は大文字小文字を区別しないため、表記揺れで誤判定しないこと。"""
    upper = Path(str(tmp_path).upper()) / "mod.py"
    assert is_within(upper, tmp_path) is (Path("A") == Path("a"))


def test_is_within_false_for_prefix_lookalike(tmp_path: Path) -> None:
    """`/root2` を `/root` の配下と誤判定しないこと。"""
    root = tmp_path / "root"
    root.mkdir()
    assert not is_within(tmp_path / "root2" / "mod.py", root)


# --- to_relative_posix ----------------------------------------------------


def test_to_relative_posix_uses_forward_slash(tmp_path: Path) -> None:
    target = tmp_path / "pkg" / "sub" / "mod.py"
    assert to_relative_posix(target, tmp_path) == "pkg/sub/mod.py"


def test_to_relative_posix_for_file_at_root(tmp_path: Path) -> None:
    assert to_relative_posix(tmp_path / "app.py", tmp_path) == "app.py"


def test_to_relative_posix_never_contains_backslash(tmp_path: Path) -> None:
    result = to_relative_posix(tmp_path / "a" / "b" / "c.py", tmp_path)
    assert "\\" not in result


def test_to_relative_posix_rejects_outside_path(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    with pytest.raises(ValueError, match="解析ルートの外"):
        to_relative_posix(tmp_path / "other.py", root)


# --- sorted_relative_paths ------------------------------------------------


def test_sorted_relative_paths_is_deterministic() -> None:
    paths = ["b/a.py", "a/z.py", "a/b.py", "app.py"]
    assert sorted_relative_paths(paths) == sorted_relative_paths(reversed(paths))


def test_sorted_relative_paths_orders_by_codepoint() -> None:
    assert sorted_relative_paths(["b.py", "A.py", "a.py"]) == ["A.py", "a.py", "b.py"]
