"""複雑な関数を含むモジュール。ホットスポットの例。"""

import json
import sys


def classify(value, mode, limit, fallback, verbose):
    """入力を分類する。分岐が多く、ネストも深い。"""
    result = []
    for item in value:
        if mode == "strict":
            if item > limit:
                while item > limit:
                    item -= 1
                    if item < 0 and verbose:
                        break
                result.append(item)
            elif item < 0:
                result.append(fallback)
            else:
                result.append(0)
        elif mode == "loose" or mode == "auto":
            try:
                result.append(json.loads(item))
            except ValueError:
                result.append(fallback)
            except TypeError:
                result.append(None)
        else:
            assert item is not None
            result.append(item)
    return [r for r in result if r is not None]


def dump(rows):
    """標準出力へ書き出す。"""
    json.dump(rows, sys.stdout)
