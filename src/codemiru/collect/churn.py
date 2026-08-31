"""git 履歴からの変更頻度（churn）収集。

git が使えない環境でも解析を止めない。取得できなかった場合は 0 ではなく
「不明（要確認）」として扱う。0 と不明を混同すると「このファイルは変更されて
いない」という誤った結論を導いてしまうため。
"""

import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from codemiru.models import ChurnInfo, Confidence

# コミット見出しの区切り。ファイル名や著者名には現れない制御文字を使う。
_RECORD_SEPARATOR = "\x1e"
_UNIT_SEPARATOR = "\x1f"

_LOG_FORMAT = f"--format={_RECORD_SEPARATOR}%H{_UNIT_SEPARATOR}%an"

DEFAULT_TIMEOUT_SECONDS = 120.0


@dataclass(frozen=True, slots=True)
class FileChurn:
    """1 ファイルの変更頻度。

    Attributes:
        relative: 解析ルートからの相対パス（POSIX 区切り）。
        commits: 期間内にこのファイルを変更したコミット数。
        changed_lines: 追加行と削除行の合計。バイナリ差分は 0 として数えます。
        authors: 期間内にこのファイルを変更した人数（著者名の異なり数）。
    """

    relative: str
    commits: int
    changed_lines: int
    authors: int


@dataclass(frozen=True, slots=True)
class ChurnResult:
    """変更頻度の収集結果。

    Attributes:
        available: git から取得できたかどうか。
        confidence: 取得できた場合は「確定」、できなかった場合は「要確認」。
        reason: 取得できた／できなかった理由の説明（自然文）。
        since_days: 集計対象とした日数。
        by_relative: 相対パス -> 変更頻度。期間内に変更が無いファイルは含まれません。
        total_commits: 期間内に解析対象ファイルを変更したコミット数。
    """

    available: bool
    confidence: Confidence
    reason: str
    since_days: int
    by_relative: Mapping[str, FileChurn]
    total_commits: int

    def for_file(self, relative: str) -> ChurnInfo:
        """1 ファイル分の ChurnInfo を返します。

        git が使えなかった場合は値を None、確度を「要確認」にします。
        git が使えて期間内に変更が無かった場合は 0 の「確定」です。

        Args:
            relative: 解析ルートからの相対パス。

        Returns:
            analysis.json に載せる形式の変更頻度。
        """
        if not self.available:
            return ChurnInfo(confidence=Confidence.UNKNOWN)

        found = self.by_relative.get(relative)
        if found is None:
            return ChurnInfo(commits=0, changed_lines=0, authors=0, confidence=Confidence.MEASURED)
        return ChurnInfo(
            commits=found.commits,
            changed_lines=found.changed_lines,
            authors=found.authors,
            confidence=Confidence.MEASURED,
        )


def collect_churn(
    root: Path,
    *,
    since_days: int,
    enabled: bool = True,
    executable: str = "git",
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> ChurnResult:
    """変更頻度を git 履歴から収集します。

    リポジトリ全体に対して `git log --numstat` を 1 回だけ実行します
    （ファイルごとに呼ぶと大規模なコードベースで極端に遅くなるため）。

    失敗しても例外は送出せず、`available=False` の結果を返します。

    Args:
        root: 解析ルート。
        since_days: 集計する日数。
        enabled: False の場合は git を呼ばず「不明」を返します。
        executable: git 実行ファイル名。テストで差し替えます。
        timeout: git コマンドのタイムアウト（秒）。

    Returns:
        収集結果。
    """
    if not enabled:
        return _unavailable(since_days, "設定で git 履歴の収集が無効になっています。")

    prefix = _repository_prefix(root, executable=executable, timeout=timeout)
    if prefix is None:
        return _unavailable(
            since_days,
            "解析ルートが git リポジトリではないか、git を実行できませんでした。",
        )

    command = [
        executable,
        "-C",
        str(root),
        "-c",
        "core.quotePath=false",
        "log",
        f"--since={since_days}.days.ago",
        "--no-merges",
        "--no-renames",
        "--numstat",
        _LOG_FORMAT,
    ]
    completed = _run(command, timeout=timeout)
    if completed is None or completed.returncode != 0:
        return _unavailable(since_days, "git log の実行に失敗しました。")

    return ChurnResult(
        available=True,
        confidence=Confidence.MEASURED,
        reason=f"直近 {since_days} 日の git 履歴から集計しました。",
        since_days=since_days,
        by_relative=parse_numstat(completed.stdout, prefix=prefix),
        total_commits=_count_commits(completed.stdout, prefix=prefix),
    )


def parse_numstat(output: str, *, prefix: str = "") -> dict[str, FileChurn]:
    """`git log --numstat` の出力をファイル別に集計します。

    Args:
        output: git の標準出力。
        prefix: リポジトリルートから解析ルートまでの接頭辞（`sub/dir/` 形式）。
            これに一致しないパスは解析範囲外として捨てます。

    Returns:
        相対パス -> 変更頻度。相対パスは接頭辞を剥がしたものです。
    """
    commits: dict[str, int] = {}
    lines_changed: dict[str, int] = {}
    authors: dict[str, set[str]] = {}

    current_author: str | None = None
    for line in _iter_lines(output):
        if line.startswith(_RECORD_SEPARATOR):
            current_author = _parse_header(line)
            continue

        parsed = _parse_numstat_line(line)
        if parsed is None or current_author is None:
            continue

        added, deleted, path = parsed
        relative = _strip_prefix(path, prefix)
        if relative is None:
            continue

        commits[relative] = commits.get(relative, 0) + 1
        lines_changed[relative] = lines_changed.get(relative, 0) + added + deleted
        authors.setdefault(relative, set()).add(current_author)

    return {
        relative: FileChurn(
            relative=relative,
            commits=count,
            changed_lines=lines_changed[relative],
            authors=len(authors[relative]),
        )
        for relative, count in sorted(commits.items())
    }


def _count_commits(output: str, *, prefix: str) -> int:
    """解析対象のファイルに触れたコミット数を数えます。"""
    total = 0
    counted = False
    for line in _iter_lines(output):
        if line.startswith(_RECORD_SEPARATOR):
            counted = False
            continue
        parsed = _parse_numstat_line(line)
        if parsed is None or counted:
            continue
        if _strip_prefix(parsed[2], prefix) is not None:
            total += 1
            counted = True
    return total


def _iter_lines(output: str) -> list[str]:
    """出力を行に分割します。

    NOTE: `str.splitlines()` は使ってはならない。Python の `splitlines()` は改行
    だけでなく FS（0x1C）・GS（0x1D）・RS（0x1E）も行区切りとして扱うため、
    見出しの目印に使っている RS が行区切りとして消費され、コミット見出しを
    検出できなくなる（実測で判明）。
    """
    return [line.rstrip("\r") for line in output.split("\n")]


def _parse_header(line: str) -> str | None:
    """コミット見出し行から著者名を取り出します。"""
    body = line[len(_RECORD_SEPARATOR) :]
    _, separator, author = body.partition(_UNIT_SEPARATOR)
    return author if separator else None


def _parse_numstat_line(line: str) -> tuple[int, int, str] | None:
    """1 行の numstat を（追加行, 削除行, パス）に分解します。

    バイナリ差分は `-` で表されるため 0 行として扱います。
    形式に合わない行は None を返します。
    """
    parts = line.split("\t")
    if len(parts) != 3:
        return None
    added_text, deleted_text, path = parts
    added = _parse_count(added_text)
    deleted = _parse_count(deleted_text)
    if added is None or deleted is None or not path:
        return None
    return (added, deleted, path)


def _parse_count(text: str) -> int | None:
    """行数欄（numstat）を数値にします。バイナリ差分の `-` は 0 です。"""
    if text == "-":
        return 0
    return int(text) if text.isdigit() else None


def _strip_prefix(path: str, prefix: str) -> str | None:
    """リポジトリ相対パスを解析ルート相対パスにします。

    Returns:
        解析ルート配下でなければ None。
    """
    if not prefix:
        return path
    if not path.startswith(prefix):
        return None
    return path[len(prefix) :]


def _repository_prefix(root: Path, *, executable: str, timeout: float) -> str | None:
    """リポジトリルートから解析ルートまでの接頭辞を返します。

    Returns:
        `sub/dir/` 形式の接頭辞。解析ルートがリポジトリ直下なら空文字列。
        リポジトリでない、または git を実行できない場合は None。
    """
    completed = _run([executable, "-C", str(root), "rev-parse", "--show-prefix"], timeout=timeout)
    if completed is None or completed.returncode != 0:
        return None
    return completed.stdout.strip()


def _run(command: list[str], *, timeout: float) -> subprocess.CompletedProcess[str] | None:
    """外部コマンドを実行します。失敗した場合は None を返します。

    コマンドは固定の配列で渡し、シェルは経由しません
    （パスに空白や特殊文字が含まれていても安全にするため）。
    """
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        # git が無い（FileNotFoundError）、タイムアウト、権限エラーなど。
        return None


def _unavailable(since_days: int, reason: str) -> ChurnResult:
    """変更頻度を取得できなかったことを表す結果を作ります。"""
    return ChurnResult(
        available=False,
        confidence=Confidence.UNKNOWN,
        reason=reason,
        since_days=since_days,
        by_relative={},
        total_commits=0,
    )
