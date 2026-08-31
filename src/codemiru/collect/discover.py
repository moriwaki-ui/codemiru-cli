"""解析対象ファイルの探索と除外。

include / exclude パターンを glob で展開し、その集合差を解析対象とする。
「何を見なかったか」も記録し、レポートで説明できるようにする。
"""

import glob
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from codemiru.models import Config
from codemiru.util.paths import is_within, to_relative_posix


class DiscoveryError(Exception):
    """解析対象の探索に失敗したことを表す例外。"""


@dataclass(frozen=True, slots=True)
class DiscoveredFile:
    """探索で見つかった 1 ファイル。

    Attributes:
        path: 絶対パス。ファイルを読むときに使う。
        relative: 解析ルートからの相対パス（POSIX 区切り）。出力に使う。
    """

    path: Path
    relative: str


@dataclass(frozen=True, slots=True)
class DiscoveryResult:
    """探索の結果。

    Attributes:
        root: 解析ルートの絶対パス。
        files: 解析対象ファイル（relative の昇順で固定）。
        excluded: exclude により除外された相対パス（昇順で固定）。
        skipped_outside_root: ルート外を指していたため除外したパス。
            シンボリックリンクやジャンクションが原因。
    """

    root: Path
    files: tuple[DiscoveredFile, ...]
    excluded: tuple[str, ...]
    skipped_outside_root: tuple[str, ...]


def discover(config: Config) -> DiscoveryResult:
    """設定にしたがって解析対象ファイルを探索します。

    Args:
        config: 検証済みの設定。

    Returns:
        探索結果。

    Raises:
        DiscoveryError: 解析ルートが存在しない、またはディレクトリでない場合。
    """
    return discover_paths(
        root=config.target.root,
        include=config.target.include,
        exclude=config.target.exclude,
    )


def discover_paths(
    root: Path,
    include: Sequence[str],
    exclude: Sequence[str],
) -> DiscoveryResult:
    """指定したパターンで解析対象ファイルを探索します。

    ドット始まりのディレクトリ（`.git`, `.venv` など）は走査しません。
    Python の glob がワイルドカードで隠しファイルに一致しない仕様によるもので、
    解析対象として妥当なため、この挙動をそのまま採用しています。

    Args:
        root: 解析ルート。
        include: 対象に含める glob パターン。
        exclude: 対象から除く glob パターン。ディレクトリ全体を除く場合は
            `build/**` のように末尾へ `/**` を付けてください。

    Returns:
        探索結果。files と excluded は相対パスの昇順で固定されます。

    Raises:
        DiscoveryError: `root` が存在しない、またはディレクトリでない場合。
    """
    resolved_root = root.resolve()
    if not resolved_root.exists():
        msg = f"解析対象のディレクトリが見つかりません: {resolved_root}"
        raise DiscoveryError(msg)
    if not resolved_root.is_dir():
        msg = f"解析対象がディレクトリではありません: {resolved_root}"
        raise DiscoveryError(msg)

    included = _expand(resolved_root, include)
    excluded_all = _expand(resolved_root, exclude)

    files: list[DiscoveredFile] = []
    outside: list[str] = []
    for relative in sorted(included - excluded_all):
        absolute = resolved_root / relative
        # シンボリックリンクやジャンクションがルート外を指す場合は解析しない。
        if not is_within(absolute, resolved_root):
            outside.append(relative)
            continue
        files.append(DiscoveredFile(path=absolute, relative=relative))

    return DiscoveryResult(
        root=resolved_root,
        files=tuple(files),
        excluded=tuple(sorted(included & excluded_all)),
        skipped_outside_root=tuple(sorted(outside)),
    )


def _expand(root: Path, patterns: Sequence[str]) -> set[str]:
    """指定した glob パターンを展開し、ファイルのみの相対パス集合を返します。

    glob は OS 区切り文字を返し、ディレクトリ自体も含むため、
    ここで POSIX 区切りへ正規化し、ファイルだけに絞り込みます。
    """
    found: set[str] = set()
    for pattern in patterns:
        # NOTE: Path.glob は使わない（PTH207 を意図的に抑制）。
        # pathlib の glob はドット始まりのディレクトリにも降りてしまい、
        # .venv や .git を走査してしまう。glob.glob は隠しディレクトリを
        # 走査しないため、解析対象の既定として望ましい。
        for matched in glob.glob(pattern, root_dir=root, recursive=True):  # noqa: PTH207
            candidate = root / matched
            if not candidate.is_file():
                continue
            try:
                found.add(to_relative_posix(candidate, root))
            except ValueError:
                # ルート外を指すリンクは discover_paths 側で報告するため、
                # ここでは相対パスとして扱えないものだけを素通りさせる。
                found.add(Path(matched).as_posix())
    return found
