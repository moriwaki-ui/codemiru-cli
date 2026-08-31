"""main のテスト。"""

from app import main


def test_run_without_args():
    assert main.run([]) is not None
