"""データモデル。main を import して循環を閉じる。"""

from app import main


class Record:
    """1 件の記録。"""

    def __init__(self, name):
        self.name = name

    def describe(self):
        """説明文を返す。"""
        return f"Record({self.name})"


def rerun(argv):
    """main へ処理を戻す（循環依存の原因）。"""
    return main.run(argv)
