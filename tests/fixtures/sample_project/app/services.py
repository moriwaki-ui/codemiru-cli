"""業務処理。models を import して循環をつなぐ。"""

from app import models


def default():
    """既定の結果を返す。"""
    return models.Record("default")


def handle(name, cwd):
    """名前と作業ディレクトリから結果を組み立てる。"""
    if not name:
        raise ValueError(name)
    if cwd and name.startswith("/"):
        return models.Record(name)
    return models.Record(f"{cwd}:{name}")
