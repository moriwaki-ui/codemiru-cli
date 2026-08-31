"""動的 import を使うモジュール。静的解析では依存を追えない例。"""

import importlib


def load(name):
    """名前からモジュールを読み込む。"""
    return importlib.import_module(name)
