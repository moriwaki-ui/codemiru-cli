"""変更頻度の収集（codemiru.collect.churn）のテスト。"""

import os
import subprocess
from pathlib import Path

import pytest

from codemiru.collect.churn import ChurnResult, collect_churn, parse_numstat
from codemiru.models import Confidence

RS = "\x1e"
US = "\x1f"


def log_output(*commits: tuple[str, list[str]]) -> str:
    """`git log --numstat` 相当の出力を組み立てる。

    commits の各要素は (著者名, ["<追加>\t<削除>\t<パス>", ...])。
    """
    blocks = []
    for index, (author, stats) in enumerate(commits):
        header = f"{RS}{'a' * 39}{index}{US}{author}"
        blocks.append("\n".join([header, "", *stats]))
    return "\n".join(blocks) + "\n"


# --- 出力の解析 -----------------------------------------------------------


def test_empty_output_yields_nothing() -> None:
    assert parse_numstat("") == {}


def test_single_commit_single_file() -> None:
    result = parse_numstat(log_output(("moriwaki", ["10\t2\tapp.py"])))
    assert result["app.py"].commits == 1
    assert result["app.py"].changed_lines == 12
    assert result["app.py"].authors == 1


def test_commits_are_counted_per_file() -> None:
    output = log_output(
        ("moriwaki", ["1\t0\tapp.py"]),
        ("moriwaki", ["2\t0\tapp.py", "3\t0\tother.py"]),
    )
    result = parse_numstat(output)
    assert result["app.py"].commits == 2
    assert result["other.py"].commits == 1


def test_changed_lines_are_summed() -> None:
    output = log_output(("a", ["10\t5\tapp.py"]), ("a", ["1\t1\tapp.py"]))
    assert parse_numstat(output)["app.py"].changed_lines == 17


def test_distinct_authors_are_counted() -> None:
    output = log_output(("alice", ["1\t0\tapp.py"]), ("bob", ["1\t0\tapp.py"]))
    assert parse_numstat(output)["app.py"].authors == 2


def test_same_author_counted_once() -> None:
    output = log_output(("alice", ["1\t0\tapp.py"]), ("alice", ["1\t0\tapp.py"]))
    assert parse_numstat(output)["app.py"].authors == 1


def test_binary_diff_counts_commit_but_no_lines() -> None:
    """バイナリ差分は `-` で表される。コミットは数え、行数は 0 とする。"""
    result = parse_numstat(log_output(("a", ["-\t-\tlogo.png"])))
    assert result["logo.png"].commits == 1
    assert result["logo.png"].changed_lines == 0


def test_malformed_lines_are_ignored() -> None:
    output = log_output(("a", ["こわれた行", "1\t0\tapp.py", "x\ty\tz.py"]))
    assert list(parse_numstat(output)) == ["app.py"]


def test_empty_path_is_ignored() -> None:
    assert parse_numstat(log_output(("a", ["1\t0\t"]))) == {}


def test_header_without_separator_is_ignored() -> None:
    """区切りの無い見出しは著者を特定できないため、その先の統計を捨てる。"""
    output = f"{RS}sha-only\n\n1\t0\tapp.py\n"
    assert parse_numstat(output) == {}


def test_stats_before_any_header_are_ignored() -> None:
    """見出しの前に現れた行は著者が不明なため捨てる。"""
    assert parse_numstat("1\t0\tapp.py\n") == {}


def test_non_ascii_path_is_kept() -> None:
    result = parse_numstat(log_output(("a", ["1\t0\tsrc/日本語.py"])))
    assert "src/日本語.py" in result


def test_result_is_sorted_by_path() -> None:
    output = log_output(("a", ["1\t0\tz.py", "1\t0\ta.py"]))
    assert list(parse_numstat(output)) == ["a.py", "z.py"]


# --- 接頭辞の処理 ---------------------------------------------------------


def test_prefix_is_stripped() -> None:
    result = parse_numstat(log_output(("a", ["1\t0\tsub/app.py"])), prefix="sub/")
    assert "app.py" in result


def test_paths_outside_prefix_are_dropped() -> None:
    output = log_output(("a", ["1\t0\tsub/app.py", "1\t0\tother/x.py"]))
    assert list(parse_numstat(output, prefix="sub/")) == ["app.py"]


def test_no_prefix_keeps_paths() -> None:
    result = parse_numstat(log_output(("a", ["1\t0\tsub/app.py"])))
    assert "sub/app.py" in result


# --- ChurnInfo への変換 ---------------------------------------------------


def make_result(output: str) -> ChurnResult:
    return ChurnResult(
        available=True,
        confidence=Confidence.MEASURED,
        reason="テスト",
        since_days=180,
        by_relative=parse_numstat(output),
        total_commits=1,
    )


def test_for_file_returns_measured_values() -> None:
    info = make_result(log_output(("a", ["3\t1\tapp.py"]))).for_file("app.py")
    assert (info.commits, info.changed_lines, info.authors) == (1, 4, 1)
    assert info.confidence is Confidence.MEASURED


def test_for_file_returns_measured_zero_when_untouched() -> None:
    """git は使えたが期間内に変更が無かった場合は 0 の「確定」。"""
    info = make_result("").for_file("app.py")
    assert info.commits == 0
    assert info.confidence is Confidence.MEASURED


def test_for_file_returns_unknown_when_unavailable() -> None:
    """git が使えなかった場合は 0 ではなく不明。"""
    info = collect_churn(Path(), since_days=180, enabled=False).for_file("app.py")
    assert info.commits is None
    assert info.confidence is Confidence.UNKNOWN


# --- フォールバック -------------------------------------------------------


def test_disabled_returns_unavailable(tmp_path: Path) -> None:
    result = collect_churn(tmp_path, since_days=180, enabled=False)
    assert result.available is False
    assert result.confidence is Confidence.UNKNOWN
    assert "無効" in result.reason


def test_missing_git_executable_returns_unavailable(tmp_path: Path) -> None:
    result = collect_churn(tmp_path, since_days=180, executable="git-does-not-exist-codemiru")
    assert result.available is False
    assert result.total_commits == 0
    assert result.by_relative == {}


def test_non_repository_returns_unavailable(tmp_path: Path) -> None:
    """git はあるがリポジトリではない場合。"""
    result = collect_churn(tmp_path, since_days=180)
    assert result.available is False
    assert "リポジトリ" in result.reason


def test_unavailable_reason_has_no_absolute_path(tmp_path: Path) -> None:
    """reason はレポートに出るため、環境依存の絶対パスを含めない。"""
    result = collect_churn(tmp_path, since_days=180)
    assert str(tmp_path) not in result.reason


# --- 実際の git リポジトリ -----------------------------------------------


def git(repo: Path, *args: str, date: str | None = None) -> None:
    """テスト用の git コマンドを実行する。

    `date` を指定すると著者日時とコミット日時の両方を固定する。
    `--since` はコミット日時で絞り込むため、両方を設定しないと期間の
    テストが実行時刻に依存してしまう。
    """
    env = dict(os.environ)
    if date is not None:
        env["GIT_AUTHOR_DATE"] = date
        env["GIT_COMMITTER_DATE"] = date
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=Tester",
            "-c",
            "user.email=tester@example.com",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        check=True,
        capture_output=True,
        env=env,
    )


def make_repo(root: Path) -> None:
    """テスト用の git リポジトリを作る。git が無ければスキップする。"""
    try:
        subprocess.run(["git", "--version"], check=True, capture_output=True)
    except (OSError, subprocess.SubprocessError) as exc:  # pragma: no cover
        pytest.skip(f"git を実行できません: {exc}")
    git(root, "init", "-q")


def commit_file(
    repo: Path, relative: str, text: str, message: str, date: str | None = None
) -> None:
    path = repo / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    git(repo, "add", relative)
    git(repo, "commit", "-q", "-m", message, date=date)


def test_real_repository_counts_commits(tmp_path: Path) -> None:
    make_repo(tmp_path)
    commit_file(tmp_path, "app.py", "x = 1\n", "1 回目")
    commit_file(tmp_path, "app.py", "x = 2\n", "2 回目")

    result = collect_churn(tmp_path, since_days=180)
    assert result.available is True
    assert result.confidence is Confidence.MEASURED
    assert result.by_relative["app.py"].commits == 2


def test_real_repository_counts_changed_lines(tmp_path: Path) -> None:
    make_repo(tmp_path)
    commit_file(tmp_path, "app.py", "a\nb\nc\n", "追加")
    assert collect_churn(tmp_path, since_days=180).by_relative["app.py"].changed_lines == 3


def test_real_repository_counts_total_commits(tmp_path: Path) -> None:
    make_repo(tmp_path)
    commit_file(tmp_path, "a.py", "x = 1\n", "1")
    commit_file(tmp_path, "b.py", "y = 1\n", "2")
    assert collect_churn(tmp_path, since_days=180).total_commits == 2


def test_real_repository_reports_untracked_file_as_measured_zero(tmp_path: Path) -> None:
    make_repo(tmp_path)
    commit_file(tmp_path, "app.py", "x = 1\n", "初回")
    (tmp_path / "new.py").write_text("y = 2\n", encoding="utf-8")

    info = collect_churn(tmp_path, since_days=180).for_file("new.py")
    assert info.commits == 0
    assert info.confidence is Confidence.MEASURED


def test_real_repository_with_subdirectory_root(tmp_path: Path) -> None:
    """解析ルートがリポジトリのサブディレクトリでも正しく対応づける。"""
    make_repo(tmp_path)
    commit_file(tmp_path, "sub/app.py", "x = 1\n", "初回")
    commit_file(tmp_path, "outside.py", "y = 2\n", "範囲外")

    result = collect_churn(tmp_path / "sub", since_days=180)
    assert list(result.by_relative) == ["app.py"]


def test_real_repository_excludes_commits_older_than_the_window(tmp_path: Path) -> None:
    """期間より古いコミットは集計しない。

    NOTE: コミット日時を固定して検証する。`--since=N.days.ago` は
    「N×24 時間前の時刻」であり日境界ではないため、日時を固定しないと
    テストが実行時刻に依存してしまう。
    """
    make_repo(tmp_path)
    commit_file(tmp_path, "old.py", "x = 1\n", "古い", date="2020-01-01T00:00:00+09:00")
    commit_file(tmp_path, "new.py", "y = 1\n", "新しい")

    result = collect_churn(tmp_path, since_days=180)
    assert result.available is True
    assert "new.py" in result.by_relative
    assert "old.py" not in result.by_relative


def test_real_repository_includes_old_commits_with_a_wide_window(tmp_path: Path) -> None:
    """期間を十分に広げれば古いコミットも集計される。

    NOTE: 極端に大きな値（Unix 紀元より前を指す日数）は git が解釈できず、
    黙って空の結果になる。現実的な範囲の値を使うこと。
    """
    make_repo(tmp_path)
    commit_file(tmp_path, "old.py", "x = 1\n", "古い", date="2020-01-01T00:00:00+09:00")

    result = collect_churn(tmp_path, since_days=3000)
    assert result.by_relative["old.py"].commits == 1


def test_repository_without_commits_returns_unavailable(tmp_path: Path) -> None:
    """コミットが 1 つも無いリポジトリでは git log が失敗する。

    履歴が無い以上「変更 0 回」と断定せず、不明として扱う。
    """
    make_repo(tmp_path)
    result = collect_churn(tmp_path, since_days=180)
    assert result.available is False
    assert "git log" in result.reason
