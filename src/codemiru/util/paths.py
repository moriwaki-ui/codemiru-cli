r"""パスの正規化。出力の決定性と可搬性を確保するためのユーティリティ。

解析結果に含めるパスは必ず「解析ルートからの相対パス・POSIX 区切り（/）」に揃える。
Windows の `\` をそのまま出力すると、同じコードベースを別 OS で解析したときに
差分が出てしまい、ゴールデンテストも成立しないため。
"""

import os
from collections.abc import Iterable
from pathlib import Path


def resolve_path(path: Path) -> Path:
    """パスを絶対パスに解決します。

    存在しないパスでも例外にはなりません（`strict=False`）。

    Args:
        path: 解決するパス。

    Returns:
        絶対パス。
    """
    return path.resolve()


def is_within(path: Path, root: Path) -> bool:
    """`path` が `root` の配下にあるかを判定します。

    Windows のファイルシステムは大文字小文字を区別しないため、
    `os.path.normcase` で正規化してから比較します。

    Args:
        path: 判定対象のパス。
        root: 基準ディレクトリ。

    Returns:
        配下にあれば True。`path` と `root` が同一の場合も True。
    """
    resolved_path = os.path.normcase(str(resolve_path(path)))
    resolved_root = os.path.normcase(str(resolve_path(root)))
    if resolved_path == resolved_root:
        return True
    return resolved_path.startswith(resolved_root + os.sep)


def to_relative_posix(path: Path, root: Path) -> str:
    """`root` からの相対パスを POSIX 区切りの文字列で返します。

    Args:
        path: 変換対象のパス。
        root: 基準ディレクトリ。

    Returns:
        `pkg/module.py` のような相対パス文字列。

    Raises:
        ValueError: `path` が `root` の配下に無い場合。
    """
    if not is_within(path, root):
        msg = f"パスが解析ルートの外にあります: path={path}, root={root}"
        raise ValueError(msg)
    relative = resolve_path(path).relative_to(resolve_path(root))
    return relative.as_posix()


def sorted_relative_paths(paths: Iterable[str]) -> list[str]:
    """相対パス文字列を決定的な順序に並べます。

    ロケールに依存しないコードポイント順で並べます。
    同じ入力からは常に同じ順序になり、レポートの差分が安定します。

    Args:
        paths: 相対パス文字列の集合。

    Returns:
        並べ替え済みのリスト。
    """
    return sorted(paths)
