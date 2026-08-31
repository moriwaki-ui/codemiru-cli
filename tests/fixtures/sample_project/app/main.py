"""エントリポイント。services を経由して循環依存の一部になる。"""

import os

from app import services


def run(argv):
    """引数を処理して実行する。"""
    if not argv:
        return services.default()
    return services.handle(argv[0], os.getcwd())
