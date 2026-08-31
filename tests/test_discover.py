"""ファイル探索（codemiru.collect.discover）のテスト。"""

from pathlib import Path

import pytest

from codemiru.collect.discover import DiscoveryError, discover, discover_paths
from codemiru.models import Config

DEFAULT_INCLUDE = ["**/*.py"]


def build_tree(root: Path, relative_paths: list[str]) -> None:
    """指定した相対パスにファイルを作成する。"""
    for relative in relative_paths:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x = 1", encoding="utf-8")


def relatives(root: Path, include: list[str], exclude: list[str]) -> list[str]:
    result = discover_paths(root=root, include=include, exclude=exclude)
    return [f.relative for f in result.files]


# --- 基本 -----------------------------------------------------------------


def test_finds_python_files_recursively(tmp_path: Path) -> None:
    build_tree(tmp_path, ["app.py", "pkg/mod.py", "pkg/sub/deep.py"])
    assert relatives(tmp_path, DEFAULT_INCLUDE, []) == [
        "app.py",
        "pkg/mod.py",
        "pkg/sub/deep.py",
    ]


def test_ignores_non_python_files(tmp_path: Path) -> None:
    build_tree(tmp_path, ["app.py", "style.css", "README.md", "query.sql"])
    assert relatives(tmp_path, DEFAULT_INCLUDE, []) == ["app.py"]


def test_returns_posix_relative_paths(tmp_path: Path) -> None:
    build_tree(tmp_path, ["pkg/sub/mod.py"])
    found = relatives(tmp_path, DEFAULT_INCLUDE, [])
    assert found == ["pkg/sub/mod.py"]
    assert all("\\" not in path for path in found)


def test_absolute_path_points_to_real_file(tmp_path: Path) -> None:
    build_tree(tmp_path, ["pkg/mod.py"])
    result = discover_paths(root=tmp_path, include=DEFAULT_INCLUDE, exclude=[])
    assert result.files[0].path.is_file()


def test_result_is_sorted(tmp_path: Path) -> None:
    build_tree(tmp_path, ["z.py", "a.py", "m/b.py"])
    found = relatives(tmp_path, DEFAULT_INCLUDE, [])
    assert found == sorted(found)


def test_empty_directory_yields_no_files(tmp_path: Path) -> None:
    assert relatives(tmp_path, DEFAULT_INCLUDE, []) == []


def test_directories_are_not_returned_as_files(tmp_path: Path) -> None:
    """`**` はディレクトリにも一致するため、ファイルだけに絞れていること。"""
    build_tree(tmp_path, ["pkg/mod.py"])
    assert relatives(tmp_path, ["**"], []) == ["pkg/mod.py"]


# --- 除外 -----------------------------------------------------------------


def test_exclude_removes_matching_files(tmp_path: Path) -> None:
    build_tree(tmp_path, ["app.py", "build/generated.py"])
    assert relatives(tmp_path, DEFAULT_INCLUDE, ["build/**"]) == ["app.py"]


def test_exclude_matches_nested_directory_anywhere(tmp_path: Path) -> None:
    build_tree(tmp_path, ["app.py", "a/migrations/0001.py", "b/migrations/0002.py"])
    assert relatives(tmp_path, DEFAULT_INCLUDE, ["**/migrations/**"]) == ["app.py"]


def test_exclude_can_target_single_file(tmp_path: Path) -> None:
    build_tree(tmp_path, ["app.py", "conf.py"])
    assert relatives(tmp_path, DEFAULT_INCLUDE, ["conf.py"]) == ["app.py"]


def test_excluded_paths_are_recorded(tmp_path: Path) -> None:
    """「何を見なかったか」を説明できるよう、除外分を記録していること。"""
    build_tree(tmp_path, ["app.py", "build/a.py", "build/b.py"])
    result = discover_paths(root=tmp_path, include=DEFAULT_INCLUDE, exclude=["build/**"])
    assert result.excluded == ("build/a.py", "build/b.py")


def test_exclude_without_glob_suffix_does_not_remove_children(tmp_path: Path) -> None:
    """`build` ではディレクトリ配下は除外されない（README に明記する挙動）。"""
    build_tree(tmp_path, ["app.py", "build/a.py"])
    assert relatives(tmp_path, DEFAULT_INCLUDE, ["build"]) == ["app.py", "build/a.py"]


# --- 隠しディレクトリ -----------------------------------------------------


def test_hidden_directories_are_not_scanned(tmp_path: Path) -> None:
    """.venv や .git は既定で走査しない（Python の glob 仕様に基づく）。"""
    build_tree(tmp_path, ["app.py", ".venv/lib/pkg.py", ".git/hooks/script.py"])
    assert relatives(tmp_path, DEFAULT_INCLUDE, []) == ["app.py"]


# --- include -------------------------------------------------------------


def test_multiple_include_patterns_are_merged_without_duplicates(tmp_path: Path) -> None:
    build_tree(tmp_path, ["app.py", "pkg/mod.py"])
    found = relatives(tmp_path, ["**/*.py", "app.py"], [])
    assert found == ["app.py", "pkg/mod.py"]


# --- エラー ---------------------------------------------------------------


def test_missing_root_raises(tmp_path: Path) -> None:
    with pytest.raises(DiscoveryError, match="見つかりません"):
        discover_paths(root=tmp_path / "no-such", include=DEFAULT_INCLUDE, exclude=[])


def test_file_as_root_raises(tmp_path: Path) -> None:
    target = tmp_path / "app.py"
    target.write_text("x = 1", encoding="utf-8")
    with pytest.raises(DiscoveryError, match="ディレクトリではありません"):
        discover_paths(root=target, include=DEFAULT_INCLUDE, exclude=[])


# --- 設定との連携 ---------------------------------------------------------


def test_discover_uses_config(tmp_path: Path) -> None:
    build_tree(tmp_path, ["app.py", "build/gen.py"])
    config = Config.model_validate({"target": {"root": str(tmp_path), "exclude": ["build/**"]}})
    assert [f.relative for f in discover(config).files] == ["app.py"]


def test_discover_uses_default_excludes(tmp_path: Path) -> None:
    build_tree(tmp_path, ["app.py", "sub/migrations/0001.py"])
    config = Config.model_validate({"target": {"root": str(tmp_path)}})
    assert [f.relative for f in discover(config).files] == ["app.py"]


# --- シンボリックリンク ---------------------------------------------------


def test_symlink_pointing_outside_root_is_skipped(tmp_path: Path) -> None:
    """ルート外を指すリンクは解析対象にせず、その事実を記録すること。

    Windows でシンボリックリンクを作るには管理者権限または開発者モードが必要なため、
    作成できない環境ではスキップする。
    """
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "ext.py").write_text("x = 1", encoding="utf-8")

    root = tmp_path / "proj"
    root.mkdir()
    (root / "app.py").write_text("x = 1", encoding="utf-8")
    try:
        (root / "linked.py").symlink_to(outside / "ext.py")
    except OSError as exc:
        pytest.skip(f"この環境ではシンボリックリンクを作成できません: {exc}")

    result = discover_paths(root=root, include=DEFAULT_INCLUDE, exclude=[])
    assert [f.relative for f in result.files] == ["app.py"]
    assert result.skipped_outside_root == ("linked.py",)
