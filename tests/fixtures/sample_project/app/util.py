"""単純なユーティリティ。テストから参照されない。"""


def slugify(text):
    """空白をハイフンに置き換える。"""
    return text.strip().replace(" ", "-")
