"""テキストファイルの入出力。エンコーディングと改行を固定する。

Windows の既定エンコーディング（CP932）に依存すると、生成した Markdown や
YAML が他の環境で読めなくなる。読み書きは常に UTF-8（BOM 無し）・LF に固定する。

NOTE: このモジュールは CodeMiru 自身の生成物（設定・レポート）向けである。
解析対象のソースコードは UTF-8 とは限らないため、AST 解析では
`tokenize.open()` を使い PEP 263 のエンコーディング宣言を尊重して読むこと。
"""

from pathlib import Path

ENCODING = "utf-8"
NEWLINE = "\n"


class TextIOError(Exception):
    """テキストファイルの読み書きに失敗したことを表す例外。"""


def write_text(path: Path, text: str) -> None:
    """UTF-8（BOM 無し）・LF 改行でテキストを書き込みます。

    親ディレクトリが無い場合は作成します。

    Args:
        path: 書き込み先のパス。
        text: 書き込む内容。

    Raises:
        TextIOError: 書き込みに失敗した場合。
    """
    # 文字列中に CRLF が混ざっていても LF に揃える（出力を決定的にするため）。
    normalized = text.replace("\r\n", NEWLINE).replace("\r", NEWLINE)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(normalized, encoding=ENCODING, newline=NEWLINE)
    except OSError as exc:
        msg = f"ファイルを書き込めません: {path} ({exc})"
        raise TextIOError(msg) from exc


def read_text(path: Path) -> str:
    """UTF-8 としてテキストを読み込みます。

    Args:
        path: 読み込むファイルのパス。

    Returns:
        ファイルの内容。改行は LF に揃えられます。

    Raises:
        TextIOError: ファイルが無い、UTF-8 でない、または読み込みに失敗した場合。
    """
    try:
        raw = path.read_text(encoding=ENCODING)
    except UnicodeDecodeError as exc:
        msg = f"ファイルが UTF-8 ではありません: {path}"
        raise TextIOError(msg) from exc
    except OSError as exc:
        msg = f"ファイルを読み込めません: {path} ({exc})"
        raise TextIOError(msg) from exc
    return raw.replace("\r\n", NEWLINE).replace("\r", NEWLINE)
