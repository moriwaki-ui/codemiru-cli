"""設定ファイル（codemiru.yml）の読み込み・既定値解決・検証。

設定が無くても既定値で動作する。設定に誤りがある場合は、
どのキーが何故不正なのかを日本語で説明して停止する。
"""

from pathlib import Path

import yaml
from pydantic import ValidationError

from codemiru.models import Config

DEFAULT_CONFIG_FILENAME = "codemiru.yml"


class ConfigError(Exception):
    """設定ファイルの読み込み・検証に失敗したことを表す例外。"""


def default_config() -> Config:
    """設定ファイルが無い場合に使う既定設定を返します。"""
    return Config()


def find_config(cwd: Path) -> Path | None:
    """指定ディレクトリ直下の codemiru.yml を探します。

    Args:
        cwd: 探索するディレクトリ。

    Returns:
        見つかった設定ファイルのパス。無ければ None。
    """
    candidate = cwd / DEFAULT_CONFIG_FILENAME
    return candidate if candidate.is_file() else None


def load_config_file(path: Path) -> Config:
    """設定ファイルを読み込んで検証します。

    設定内の相対パス（target.root, output.dir）は、
    設定ファイルが置かれたディレクトリを基準に解決します。

    Args:
        path: 設定ファイルのパス。

    Returns:
        検証済みの設定。

    Raises:
        ConfigError: ファイルが無い、YAML として壊れている、
            または内容が設定スキーマに適合しない場合。
    """
    if not path.is_file():
        msg = f"設定ファイルが見つかりません: {path}"
        raise ConfigError(msg)

    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        msg = f"設定ファイルは UTF-8 で保存してください: {path}"
        raise ConfigError(msg) from exc
    except OSError as exc:
        msg = f"設定ファイルを読み込めません: {path} ({exc})"
        raise ConfigError(msg) from exc

    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        msg = f"設定ファイルの YAML 構文が不正です: {path}\n{exc}"
        raise ConfigError(msg) from exc

    # 空ファイルは「設定なし」＝既定値として扱う。
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        msg = f"設定ファイルの最上位はマッピングである必要があります: {path}"
        raise ConfigError(msg)

    try:
        config = Config.model_validate(raw)
    except ValidationError as exc:
        msg = f"設定ファイルの内容が不正です: {path}\n{_format_validation_error(exc)}"
        raise ConfigError(msg) from exc

    return _resolve_relative_paths(config, path.parent)


def load_config(path: Path | None = None, *, cwd: Path | None = None) -> Config:
    """設定を解決して読み込みます。

    - `path` が指定された場合はそのファイルを読み込む（無ければエラー）。
    - 指定が無い場合は `cwd` 直下の codemiru.yml を探し、あれば読み込む。
    - どちらも無い場合は既定設定を返す。

    Args:
        path: 明示的に指定された設定ファイルのパス。
        cwd: 自動探索の基準ディレクトリ。既定はカレントディレクトリ。

    Returns:
        検証済みの設定。

    Raises:
        ConfigError: 明示指定されたファイルが読み込めない、または内容が不正な場合。
    """
    if path is not None:
        return load_config_file(path)

    base = cwd if cwd is not None else Path.cwd()
    found = find_config(base)
    if found is not None:
        return load_config_file(found)
    return _resolve_relative_paths(default_config(), base)


def config_template() -> str:
    """設定ファイルの雛形（コメント付き YAML）を返します。"""
    return _TEMPLATE


def _resolve_relative_paths(config: Config, base_dir: Path) -> Config:
    """設定内の相対パスを base_dir 基準の絶対パスに解決します。"""
    resolved = config.model_copy(deep=True)
    resolved.target.root = (base_dir / config.target.root).resolve()
    resolved.output.directory = (base_dir / config.output.directory).resolve()
    return resolved


def _format_validation_error(exc: ValidationError) -> str:
    """Pydantic の検証エラーを、キー名つきの読みやすい行に整形します。"""
    lines: list[str] = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"]) or "(最上位)"
        lines.append(f"  - {location}: {error['msg']}")
    return "\n".join(lines)


_TEMPLATE = """\
# CodeMiru 設定ファイル
# 生成: codemiru init-config
# すべての項目は省略可能です。省略した場合は既定値が使われます。

version: 1

target:
  # 解析対象のルート。この設定ファイルからの相対パスで解決されます。
  root: "."
  include:
    - "**/*.py"
  exclude:
    - ".venv/**"
    - "**/migrations/**"
    - "**/node_modules/**"
    - "build/**"

git:
  # false にすると変更頻度を収集せず、確度は「要確認」として扱います。
  enabled: true
  since_days: 180

tests:
  # ここに一致するファイルをテストとみなします（テスト対応の推定に使用）。
  patterns:
    - "tests/**/*.py"
    - "**/test_*.py"
    - "**/*_test.py"

priority:
  # 優先度の重み。0 にするとその観点を無視します（全て 0 は不可）。
  weights:
    size: 1.0
    complexity: 1.5
    churn: 2.0
    test_gap: 1.5
    coupling: 1.0
  top_n: 30

output:
  dir: "codemiru-out"
  # Mermaid 図のノード数上限。超えた分は省略し、省略した旨をレポートに明記します。
  mermaid_max_nodes: 40
"""
