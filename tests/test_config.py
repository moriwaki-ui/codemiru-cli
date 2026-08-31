"""設定ローダ（codemiru.config）のテスト。"""

from pathlib import Path

import pytest

from codemiru.config import (
    ConfigError,
    config_template,
    default_config,
    find_config,
    load_config,
    load_config_file,
)


def write_config(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "codemiru.yml"
    path.write_text(text, encoding="utf-8")
    return path


# --- 既定値 ---------------------------------------------------------------


def test_default_config_values() -> None:
    cfg = default_config()
    assert cfg.version == 1
    assert cfg.target.include == ["**/*.py"]
    assert cfg.git.enabled is True
    assert cfg.git.since_days == 180
    assert cfg.priority.top_n == 30
    assert cfg.priority.weights.churn == 2.0
    assert cfg.output.mermaid_max_nodes == 40


def test_default_exclude_contains_venv() -> None:
    assert ".venv/**" in default_config().target.exclude


# --- 読み込み -------------------------------------------------------------


def test_load_config_file_reads_values(tmp_path: Path) -> None:
    path = write_config(tmp_path, "version: 1\ngit:\n  since_days: 30\n")
    cfg = load_config_file(path)
    assert cfg.git.since_days == 30


def test_unspecified_keys_fall_back_to_defaults(tmp_path: Path) -> None:
    path = write_config(tmp_path, "version: 1\ngit:\n  since_days: 30\n")
    cfg = load_config_file(path)
    assert cfg.git.enabled is True
    assert cfg.priority.top_n == 30


def test_empty_file_is_treated_as_defaults(tmp_path: Path) -> None:
    path = write_config(tmp_path, "")
    assert load_config_file(path).priority.top_n == 30


def test_relative_paths_are_resolved_against_config_dir(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    path = write_config(tmp_path, 'target:\n  root: "src"\n')
    cfg = load_config_file(path)
    assert cfg.target.root == (tmp_path / "src").resolve()


def test_output_dir_key_is_dir_in_yaml(tmp_path: Path) -> None:
    path = write_config(tmp_path, 'output:\n  dir: "out"\n')
    assert load_config_file(path).output.directory == (tmp_path / "out").resolve()


# --- 検証エラー -----------------------------------------------------------


def test_unknown_key_is_rejected(tmp_path: Path) -> None:
    path = write_config(tmp_path, "version: 1\ngti:\n  enabled: false\n")
    with pytest.raises(ConfigError, match="gti"):
        load_config_file(path)


def test_unknown_nested_key_is_rejected(tmp_path: Path) -> None:
    path = write_config(tmp_path, "git:\n  since_day: 30\n")
    with pytest.raises(ConfigError, match="since_day"):
        load_config_file(path)


def test_wrong_type_is_rejected(tmp_path: Path) -> None:
    path = write_config(tmp_path, 'git:\n  since_days: "むかし"\n')
    with pytest.raises(ConfigError, match="since_days"):
        load_config_file(path)


def test_out_of_range_top_n_is_rejected(tmp_path: Path) -> None:
    path = write_config(tmp_path, "priority:\n  top_n: 0\n")
    with pytest.raises(ConfigError, match="top_n"):
        load_config_file(path)


def test_unsupported_version_is_rejected(tmp_path: Path) -> None:
    path = write_config(tmp_path, "version: 2\n")
    with pytest.raises(ConfigError, match="version"):
        load_config_file(path)


def test_all_zero_weights_are_rejected(tmp_path: Path) -> None:
    path = write_config(
        tmp_path,
        "priority:\n  weights:\n"
        "    size: 0\n    complexity: 0\n    churn: 0\n"
        "    test_gap: 0\n    coupling: 0\n",
    )
    with pytest.raises(ConfigError, match="weights"):
        load_config_file(path)


def test_broken_yaml_is_rejected(tmp_path: Path) -> None:
    path = write_config(tmp_path, "version: 1\n  git: [\n")
    with pytest.raises(ConfigError, match="YAML"):
        load_config_file(path)


def test_non_mapping_top_level_is_rejected(tmp_path: Path) -> None:
    path = write_config(tmp_path, "- a\n- b\n")
    with pytest.raises(ConfigError, match="マッピング"):
        load_config_file(path)


def test_missing_file_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="見つかりません"):
        load_config_file(tmp_path / "no-such.yml")


# --- 自動探索 -------------------------------------------------------------


def test_find_config_returns_none_when_absent(tmp_path: Path) -> None:
    assert find_config(tmp_path) is None


def test_find_config_returns_path_when_present(tmp_path: Path) -> None:
    path = write_config(tmp_path, "version: 1\n")
    assert find_config(tmp_path) == path


def test_load_config_uses_found_file(tmp_path: Path) -> None:
    write_config(tmp_path, "priority:\n  top_n: 5\n")
    assert load_config(None, cwd=tmp_path).priority.top_n == 5


def test_load_config_falls_back_to_defaults(tmp_path: Path) -> None:
    assert load_config(None, cwd=tmp_path).priority.top_n == 30


def test_load_config_with_explicit_path(tmp_path: Path) -> None:
    path = tmp_path / "custom.yml"
    path.write_text("priority:\n  top_n: 7\n", encoding="utf-8")
    assert load_config(path).priority.top_n == 7


# --- 雛形 -----------------------------------------------------------------


def test_template_is_valid_config(tmp_path: Path) -> None:
    """init-config が出力する雛形が、そのまま読み込めることを保証する。"""
    path = write_config(tmp_path, config_template())
    cfg = load_config_file(path)
    assert cfg.version == 1
    assert cfg.git.since_days == 180


def test_template_matches_defaults(tmp_path: Path) -> None:
    """雛形の値が既定値と一致していること（ドキュメントと実装の乖離を防ぐ）。"""
    path = write_config(tmp_path, config_template())
    loaded = load_config_file(path)
    defaults = default_config()
    assert loaded.priority.weights == defaults.priority.weights
    assert loaded.target.exclude == defaults.target.exclude
    assert loaded.tests.patterns == defaults.tests.patterns


def test_non_utf8_file_is_rejected(tmp_path: Path) -> None:
    """PowerShell の `>` は UTF-16 で書き込むため、その誤りを明示的に案内する。"""
    path = tmp_path / "codemiru.yml"
    path.write_bytes("version: 1\n".encode("utf-16"))
    with pytest.raises(ConfigError, match="UTF-8"):
        load_config_file(path)
