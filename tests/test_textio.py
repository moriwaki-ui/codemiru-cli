"""テキスト入出力（codemiru.util.textio）のテスト。"""

from pathlib import Path

import pytest

from codemiru.util.textio import TextIOError, read_text, write_text


def test_write_text_uses_utf8_without_bom(tmp_path: Path) -> None:
    target = tmp_path / "out.md"
    write_text(target, "見出し")
    raw = target.read_bytes()
    assert raw == "見出し".encode()
    assert not raw.startswith(b"\xef\xbb\xbf")


def test_write_text_uses_lf_newlines(tmp_path: Path) -> None:
    """Windows で書いても CRLF にしない（出力を決定的にするため）。"""
    target = tmp_path / "out.md"
    write_text(target, "a\nb\n")
    assert b"\r" not in target.read_bytes()


def test_write_text_normalizes_crlf_input(tmp_path: Path) -> None:
    target = tmp_path / "out.md"
    write_text(target, "a\r\nb\r\n")
    assert target.read_bytes() == b"a\nb\n"


def test_write_text_creates_parent_directories(tmp_path: Path) -> None:
    target = tmp_path / "a" / "b" / "out.md"
    write_text(target, "x")
    assert target.is_file()


def test_round_trip(tmp_path: Path) -> None:
    target = tmp_path / "out.md"
    write_text(target, "日本語テキスト\n")
    assert read_text(target) == "日本語テキスト\n"


def test_read_text_rejects_non_utf8(tmp_path: Path) -> None:
    target = tmp_path / "out.md"
    target.write_bytes("テキスト".encode("utf-16"))
    with pytest.raises(TextIOError, match="UTF-8"):
        read_text(target)


def test_read_text_reports_missing_file(tmp_path: Path) -> None:
    with pytest.raises(TextIOError, match="読み込めません"):
        read_text(tmp_path / "no-such.md")


def test_write_text_reports_error_when_parent_is_a_file(tmp_path: Path) -> None:
    """親がファイルでディレクトリを作れない場合、原因つきで失敗すること。"""
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    with pytest.raises(TextIOError, match="書き込めません"):
        write_text(blocker / "sub" / "out.md", "x")
