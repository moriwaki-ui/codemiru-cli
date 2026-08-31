"""パッケージが正しくインストールされ、import できることを確認するスモークテスト。"""

import codemiru


def test_version_is_exposed() -> None:
    assert isinstance(codemiru.__version__, str)
    assert codemiru.__version__ == "0.1.0"
