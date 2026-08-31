"""Python ソースの読み込みと AST 解析。構文エラーに耐えること。

解析対象は「AI が生成した可能性のある既存コードベース」であり、
構文エラーを含むファイルや、UTF-8 でないファイルが混ざりうる。
1 ファイルの失敗で解析全体を止めず、失敗したという事実を記録して先へ進む。
"""

import ast
import tokenize
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from codemiru.collect.discover import DiscoveredFile


@dataclass(frozen=True, slots=True)
class ParsedModule:
    """1 ファイルの読み込み・解析結果。

    Attributes:
        relative: 解析ルートからの相対パス（POSIX 区切り）。
        path: 絶対パス。
        source: 読み込めたソース。読み込みに失敗した場合は空文字列。
        lines: ソースの物理行（改行を除く）。
        tree: 解析できた場合の AST。失敗した場合は None。
        parse_error: 失敗理由。成功した場合は None。
            絶対パスを含めない（analysis.json に出力されるため）。
    """

    relative: str
    path: Path
    source: str
    lines: tuple[str, ...]
    tree: ast.Module | None
    parse_error: str | None

    @property
    def ok(self) -> bool:
        """解析に成功したかどうかを返します。"""
        return self.tree is not None


def parse_file(path: Path, relative: str) -> ParsedModule:
    """ファイルを読み込んで AST に解析します。

    エンコーディングは `tokenize.open` で判定します。PEP 263 の
    `# -*- coding: ... -*-` 宣言と BOM を尊重するため、UTF-8 以外の
    既存コードも読めます。

    Args:
        path: 読み込むファイルの絶対パス。
        relative: 解析ルートからの相対パス。エラーメッセージに使います。

    Returns:
        解析結果。失敗しても例外は送出せず、`parse_error` に理由を入れます。
    """
    try:
        with tokenize.open(path) as handle:
            source = handle.read()
    except (SyntaxError, UnicodeDecodeError, LookupError) as exc:
        # SyntaxError: coding 宣言が不正。LookupError: 未知のエンコーディング名。
        # tokenize はメッセージにファイルの絶対パスを埋め込むため、必ず除去する。
        reason = _strip_absolute_path(str(exc), path=path, relative=relative)
        return _failed(path, relative, f"エンコーディングを判定できません: {reason}")
    except OSError as exc:
        reason = _strip_absolute_path(str(exc.strerror or exc), path=path, relative=relative)
        return _failed(path, relative, f"ファイルを読み込めません: {reason}")

    return parse_source(source, path=path, relative=relative)


def parse_source(source: str, *, path: Path, relative: str) -> ParsedModule:
    """ソース文字列を AST に解析します。

    Args:
        source: Python ソース。
        path: 元のファイルパス（結果に保持するだけで読み込みはしません）。
        relative: 解析ルートからの相対パス。

    Returns:
        解析結果。構文エラーでも例外は送出しません。
    """
    lines = tuple(source.splitlines())
    try:
        tree = ast.parse(source, filename=relative)
    except SyntaxError as exc:
        # IndentationError も SyntaxError の派生。null バイトもここに来る（実測）。
        location = f"{exc.lineno or '?'} 行 {exc.offset or '?'} 桁"
        return ParsedModule(
            relative=relative,
            path=path,
            source=source,
            lines=lines,
            tree=None,
            parse_error=f"構文エラー: {location}: {exc.msg}",
        )
    except (ValueError, RecursionError) as exc:
        # RecursionError: 極端に深いネスト。ValueError: 想定外の入力。
        return ParsedModule(
            relative=relative,
            path=path,
            source=source,
            lines=lines,
            tree=None,
            parse_error=f"解析できません: {type(exc).__name__}: {exc}",
        )

    return ParsedModule(
        relative=relative,
        path=path,
        source=source,
        lines=lines,
        tree=tree,
        parse_error=None,
    )


def parse_files(files: Sequence[DiscoveredFile]) -> list[ParsedModule]:
    """探索結果のファイル群を順に解析します。

    入力順（相対パス昇順）を保つため、出力も決定的になります。

    Args:
        files: 探索で見つかったファイル。

    Returns:
        解析結果のリスト。失敗したファイルも含まれます。
    """
    return [parse_file(f.path, f.relative) for f in files]


def _strip_absolute_path(message: str, *, path: Path, relative: str) -> str:
    r"""例外メッセージに含まれる絶対パスを相対パスに置き換えます。

    `parse_error` は analysis.json に出力されるため、環境依存の文字列を残すと
    実行環境ごとに差分が出てゴールデンテストが成立しない。
    標準ライブラリは `repr()` 形式（Windows では `\\` が二重）でパスを
    埋め込むことがあるため、複数の表記を順に置換する。
    """
    forms: set[str] = set()
    for candidate in {str(path), str(path.resolve())}:
        forms.add(candidate)
        forms.add(repr(candidate))
        forms.add(candidate.replace("\\", "\\\\"))
    for form in sorted(forms, key=len, reverse=True):
        message = message.replace(form, relative)
    return message


def _failed(path: Path, relative: str, reason: str) -> ParsedModule:
    """読み込み自体に失敗したモジュールを表す結果を作ります。"""
    return ParsedModule(
        relative=relative,
        path=path,
        source="",
        lines=(),
        tree=None,
        parse_error=reason,
    )
