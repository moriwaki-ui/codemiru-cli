"""ソース読み込みと AST 解析（codemiru.analyze.parse）のテスト。"""

from pathlib import Path

from codemiru.analyze.parse import parse_file, parse_files, parse_source
from codemiru.collect.discover import DiscoveredFile


def test_valid_source_is_parsed() -> None:
    module = parse_source("x = 1\n", path=Path("m.py"), relative="m.py")
    assert module.ok
    assert module.parse_error is None
    assert module.lines == ("x = 1",)


def test_syntax_error_is_recorded_not_raised() -> None:
    module = parse_source("def f(:\n", path=Path("m.py"), relative="m.py")
    assert not module.ok
    assert "構文エラー" in (module.parse_error or "")


def test_syntax_error_message_contains_location() -> None:
    module = parse_source("def f(:\n", path=Path("m.py"), relative="m.py")
    assert "1 行" in (module.parse_error or "")


def test_parse_error_does_not_contain_absolute_path() -> None:
    """analysis.json に出力されるため、環境依存の絶対パスを含めない。"""
    path = Path("C:/Users/someone/project/m.py")
    module = parse_source("def f(:\n", path=path, relative="m.py")
    assert "Users" not in (module.parse_error or "")


def test_indentation_error_is_treated_as_syntax_error() -> None:
    module = parse_source("if True:\n", path=Path("m.py"), relative="m.py")
    assert not module.ok


def test_null_byte_is_handled() -> None:
    module = parse_source("x = 1\x00\n", path=Path("m.py"), relative="m.py")
    assert not module.ok


def test_reads_utf8_file(tmp_path: Path) -> None:
    target = tmp_path / "m.py"
    target.write_text("x = '日本語'\n", encoding="utf-8")
    assert parse_file(target, "m.py").ok


def test_reads_file_with_pep263_declaration(tmp_path: Path) -> None:
    """UTF-8 でない既存コードも coding 宣言に従って読めること。"""
    target = tmp_path / "m.py"
    target.write_bytes("# -*- coding: cp932 -*-\nx = '日本語'\n".encode("cp932"))
    module = parse_file(target, "m.py")
    assert module.ok
    assert "日本語" in module.source


def test_reads_file_with_bom(tmp_path: Path) -> None:
    target = tmp_path / "m.py"
    target.write_bytes(b"\xef\xbb\xbfx = 1\n")
    assert parse_file(target, "m.py").ok


def test_missing_file_is_recorded(tmp_path: Path) -> None:
    module = parse_file(tmp_path / "no-such.py", "no-such.py")
    assert not module.ok
    assert "読み込めません" in (module.parse_error or "")


def test_undecodable_file_is_recorded(tmp_path: Path) -> None:
    """UTF-8 として不正なバイト列を含み、coding 宣言も無い場合。"""
    target = tmp_path / "m.py"
    target.write_bytes(b"x = '\xff\xfe'\n")
    module = parse_file(target, "m.py")
    assert not module.ok
    assert "エンコーディング" in (module.parse_error or "")


def test_encoding_error_does_not_leak_absolute_path(tmp_path: Path) -> None:
    """tokenize はメッセージに絶対パスを埋め込むため、除去できていること。

    parse_error は analysis.json に出力されるため、環境依存の文字列を残さない。
    """
    target = tmp_path / "m.py"
    target.write_bytes(b"x = '\xff\xfe'\n")
    error = parse_file(target, "pkg/m.py").parse_error or ""
    assert str(tmp_path) not in error
    assert str(tmp_path).replace("\\", "\\\\") not in error
    assert "pkg/m.py" in error


def test_read_error_does_not_leak_absolute_path(tmp_path: Path) -> None:
    error = parse_file(tmp_path / "no-such.py", "pkg/no-such.py").parse_error or ""
    assert str(tmp_path) not in error


def test_parse_files_preserves_order(tmp_path: Path) -> None:
    names = ["a.py", "b.py", "c.py"]
    files = []
    for name in names:
        target = tmp_path / name
        target.write_text("x = 1\n", encoding="utf-8")
        files.append(DiscoveredFile(path=target, relative=name))
    assert [m.relative for m in parse_files(files)] == names
