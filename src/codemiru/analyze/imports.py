"""import の抽出と解決。内部 / 外部 / 未解決の 3 分類を行う。

解決には解析対象のファイル一覧だけを使い、実行環境の sys.path は参照しない。
CodeMiru 自身の仮想環境に依存すると、同じコードベースでも実行環境ごとに
結果が変わってしまうため。
"""

import ast
import sys
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from codemiru.analyze.parse import ParsedModule
from codemiru.models import Confidence

ImportCategory = Literal["internal", "external", "unresolved"]

_INIT_FILENAME = "__init__.py"

# 動的 import とみなす呼び出し。静的には解決できないため「要確認」として記録する。
_DYNAMIC_IMPORT_FUNCTIONS = frozenset({"import_module", "__import__"})


@dataclass(frozen=True, slots=True)
class ModuleIndex:
    """解析対象のモジュール名とファイルの対応表。

    Attributes:
        by_module: モジュール名 -> 相対パス。
        by_relative: 相対パス -> モジュール名。
        top_level: 内部モジュールのトップレベル名の集合。
        ambiguous: 同じモジュール名になった相対パス（要確認）。
            例: `tests/test_x.py` と `other/test_x.py` はどちらも `test_x`。
    """

    by_module: Mapping[str, str]
    by_relative: Mapping[str, str]
    top_level: frozenset[str]
    ambiguous: Mapping[str, tuple[str, ...]]


@dataclass(frozen=True, slots=True)
class ImportRef:
    """1 つの import 文の解決結果。

    Attributes:
        statement: ソース上の表記（`from .models import Config` など）。
        module: 解決後の絶対モジュール名。相対 import は解決済み。
            解決できなかった場合は表記のまま。
        names: `from X import a, b` の a, b。`import X` の場合は空。
            ワイルドカードは `*` として入ります。
        lineno: import 文のある行。
        level: 相対 import の階層数。絶対 import は 0。
        category: 分類。
        confidence: 分類の確度。
        targets: 依存先の内部モジュール名（昇順）。internal のときのみ入ります。
        reason: なぜこの分類になったかの説明（自然文）。
    """

    statement: str
    module: str
    names: tuple[str, ...]
    lineno: int
    level: int
    category: ImportCategory
    confidence: Confidence
    targets: tuple[str, ...]
    reason: str


@dataclass(frozen=True, slots=True)
class ModuleImports:
    """1 モジュール分の import 解決結果。

    Attributes:
        relative: 解析ルートからの相対パス。
        module: このファイルのモジュール名。
        imports: import 文（行番号の昇順）。
        dynamic_import_lines: `importlib.import_module` や `__import__` の
            呼び出し行。静的に解決できないため依存グラフには反映されません（要確認）。
        parse_error: 解析に失敗していた場合の理由。
    """

    relative: str
    module: str
    imports: tuple[ImportRef, ...]
    dynamic_import_lines: tuple[int, ...]
    parse_error: str | None

    @property
    def internal_targets(self) -> tuple[str, ...]:
        """依存先の内部モジュール名を重複なく昇順で返します。"""
        found: set[str] = set()
        for ref in self.imports:
            found.update(ref.targets)
        return tuple(sorted(found))


def build_module_index(relatives: Sequence[str]) -> ModuleIndex:
    """相対パスの一覧からモジュール名の対応表を作ります。

    ディレクトリが `__init__.py` を含むかどうかだけでパッケージ境界を判定します。
    ファイルシステムには触れず、探索結果のみを使うため決定的です。

    例: `src/pkg/sub/mod.py` は、`src/pkg` と `src/pkg/sub` に `__init__.py` が
    あり `src` には無い場合、`pkg.sub.mod` になります。

    Args:
        relatives: 解析対象の相対パス（POSIX 区切り）。

    Returns:
        モジュール名の対応表。
    """
    package_dirs = frozenset(
        _dirname(relative) for relative in relatives if _basename(relative) == _INIT_FILENAME
    )

    by_module: dict[str, str] = {}
    by_relative: dict[str, str] = {}
    ambiguous: dict[str, list[str]] = {}

    for relative in sorted(relatives):
        name = module_name_for(relative, package_dirs)
        by_relative[relative] = name
        if name in by_module:
            ambiguous.setdefault(name, [by_module[name]]).append(relative)
            continue
        by_module[name] = relative

    return ModuleIndex(
        by_module=by_module,
        by_relative=by_relative,
        top_level=frozenset(name.split(".", 1)[0] for name in by_module),
        ambiguous={name: tuple(paths) for name, paths in sorted(ambiguous.items())},
    )


def module_name_for(relative: str, package_dirs: frozenset[str]) -> str:
    """相対パスからモジュール名を求めます。

    Args:
        relative: 相対パス（POSIX 区切り、`.py` 終わり）。
        package_dirs: `__init__.py` を含むディレクトリの相対パス集合。

    Returns:
        ドット区切りのモジュール名。
    """
    parts = relative.split("/")
    stem = parts[-1].removesuffix(".py")
    directories = parts[:-1]

    packages: list[str] = []
    index = len(directories)
    while index > 0 and "/".join(directories[:index]) in package_dirs:
        packages.insert(0, directories[index - 1])
        index -= 1

    if stem == "__init__":
        return ".".join(packages) if packages else "__init__"
    return ".".join([*packages, stem])


def resolve_imports(
    modules: Sequence[ParsedModule],
    index: ModuleIndex,
    *,
    excluded_modules: frozenset[str] = frozenset(),
) -> list[ModuleImports]:
    """モジュール群の import を抽出して分類します。

    Args:
        modules: 解析済みモジュール。
        index: モジュール名の対応表。
        excluded_modules: exclude 設定で解析対象から外れたモジュール名。
            未解決の理由を説明するために使います。

    Returns:
        相対パスの昇順で並んだ解決結果。
    """
    results = [
        resolve_module_imports(module, index, excluded_modules=excluded_modules)
        for module in modules
    ]
    return sorted(results, key=lambda r: r.relative)


def resolve_module_imports(
    module: ParsedModule,
    index: ModuleIndex,
    *,
    excluded_modules: frozenset[str] = frozenset(),
) -> ModuleImports:
    """1 モジュールの import を抽出して分類します。

    関数内や try 節の中にある import も対象にします（実行時に条件付きで
    import されるものも依存関係には違いないため）。

    Args:
        module: 解析済みモジュール。
        index: モジュール名の対応表。
        excluded_modules: 解析対象から外れたモジュール名。

    Returns:
        1 モジュール分の解決結果。
    """
    name = index.by_relative.get(module.relative, "")
    is_package = _basename(module.relative) == _INIT_FILENAME
    base_package = _package_of(name, is_package=is_package)

    if module.tree is None:
        return ModuleImports(
            relative=module.relative,
            module=name,
            imports=(),
            dynamic_import_lines=(),
            parse_error=module.parse_error,
        )

    refs = [
        ref
        for node in _iter_import_nodes(module.tree)
        for ref in _resolve_one(node, base_package, index, excluded_modules)
    ]
    return ModuleImports(
        relative=module.relative,
        module=name,
        imports=tuple(sorted(refs, key=lambda r: (r.lineno, r.statement))),
        dynamic_import_lines=tuple(sorted(_find_dynamic_imports(module.tree))),
        parse_error=None,
    )


def _iter_import_nodes(tree: ast.Module) -> Iterator[ast.Import | ast.ImportFrom]:
    """モジュール全体から import 文を取り出します（関数内・try 内も含む）。"""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            yield node


def _find_dynamic_imports(tree: ast.Module) -> set[int]:
    """動的 import の呼び出し行を集めます。"""
    lines: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute):
            called = func.attr
        elif isinstance(func, ast.Name):
            called = func.id
        else:
            continue
        if called in _DYNAMIC_IMPORT_FUNCTIONS:
            lines.add(node.lineno)
    return lines


def _resolve_one(
    node: ast.Import | ast.ImportFrom,
    base_package: str,
    index: ModuleIndex,
    excluded_modules: frozenset[str],
) -> list[ImportRef]:
    """1 つの import 文を解決します。

    `import a.b, c` のように 1 文で複数のモジュールを import する場合は、
    モジュールごとに 1 件ずつ返します。代表 1 件にまとめると、
    依存グラフのエッジを取りこぼすため。
    """
    if isinstance(node, ast.Import):
        return [
            _build_ref(
                statement=f"import {alias.name}",
                raw_module=alias.name,
                names=(),
                lineno=node.lineno,
                level=0,
                index=index,
                excluded_modules=excluded_modules,
            )
            for alias in node.names
        ]

    names = tuple(alias.name for alias in node.names)
    dots = "." * node.level
    statement = f"from {dots}{node.module or ''} import {', '.join(names)}"
    resolved = _resolve_relative(base_package, node.level, node.module)
    if resolved is None:
        return [
            ImportRef(
                statement=statement,
                module=f"{dots}{node.module or ''}",
                names=names,
                lineno=node.lineno,
                level=node.level,
                category="unresolved",
                confidence=Confidence.UNKNOWN,
                targets=(),
                reason=(
                    "相対 import が解析ルートを超えています。解析ルートの指定を確認してください。"
                ),
            )
        ]

    return [
        _build_ref(
            statement=statement,
            raw_module=resolved,
            names=names,
            lineno=node.lineno,
            level=node.level,
            index=index,
            excluded_modules=excluded_modules,
        )
    ]


def _build_ref(
    *,
    statement: str,
    raw_module: str,
    names: tuple[str, ...],
    lineno: int,
    level: int,
    index: ModuleIndex,
    excluded_modules: frozenset[str],
) -> ImportRef:
    """解決済みのモジュール名から分類と理由を決めます。"""
    targets = _internal_targets(raw_module, names, index)
    category, confidence, reason = _classify(raw_module, targets, index, excluded_modules, level)
    return ImportRef(
        statement=statement,
        module=raw_module,
        names=names,
        lineno=lineno,
        level=level,
        category=category,
        confidence=confidence,
        targets=targets,
        reason=reason,
    )


def _internal_targets(module: str, names: tuple[str, ...], index: ModuleIndex) -> tuple[str, ...]:
    """依存先の内部モジュール名を求めます。

    `from pkg import sub` のように、名前がサブモジュールを指す場合は
    そのサブモジュールを依存先とします。名前が `__init__.py` 内の変数の
    場合はパッケージ自身を依存先とします。
    """
    found: set[str] = set()
    if names:
        for name in names:
            submodule = f"{module}.{name}"
            if name != "*" and submodule in index.by_module:
                found.add(submodule)
            elif module in index.by_module:
                found.add(module)
    elif module in index.by_module:
        found.add(module)
    return tuple(sorted(found))


def _classify(
    module: str,
    targets: tuple[str, ...],
    index: ModuleIndex,
    excluded_modules: frozenset[str],
    level: int,
) -> tuple[ImportCategory, Confidence, str]:
    """分類・確度・理由を決めます。"""
    if targets:
        return ("internal", Confidence.MEASURED, "解析対象内のモジュールに解決できました。")

    top = module.split(".", 1)[0]

    if top in sys.stdlib_module_names:
        return ("external", Confidence.MEASURED, "Python 標準ライブラリです。")

    excluded_tops = {name.split(".", 1)[0] for name in excluded_modules}
    if module in excluded_modules or top in excluded_tops:
        return (
            "unresolved",
            Confidence.UNKNOWN,
            "exclude 設定で解析対象から除外されているため解決できません。",
        )

    if level > 0:
        return (
            "unresolved",
            Confidence.UNKNOWN,
            "相対 import ですが、対応するモジュールが解析対象内に見つかりません。",
        )

    if top in index.top_level:
        return (
            "unresolved",
            Confidence.UNKNOWN,
            "内部パッケージ配下に見えますが、該当するモジュールが見つかりません。",
        )

    return (
        "external",
        Confidence.ESTIMATED,
        "解析対象内に見つからず、標準ライブラリでもないため外部パッケージと推定します。",
    )


def _resolve_relative(base_package: str, level: int, module: str | None) -> str | None:
    """相対 import を絶対モジュール名に解決します。

    Args:
        base_package: import 元が属するパッケージ名。
        level: 相対 import の階層数。0 なら絶対 import。
        module: `from X import ...` の X。`from . import x` の場合は None。

    Returns:
        解決後のモジュール名。解析ルートを超える場合は None。
    """
    if level == 0:
        return module or ""

    parts = base_package.split(".") if base_package else []
    keep = len(parts) - (level - 1)
    if keep < 0:
        return None

    remaining = parts[:keep]
    if module:
        remaining = [*remaining, *module.split(".")]
    return ".".join(remaining) if remaining else None


def _package_of(module: str, *, is_package: bool) -> str:
    """モジュールが属するパッケージ名を返します。"""
    if is_package:
        return module
    head, _, _ = module.rpartition(".")
    return head


def _dirname(relative: str) -> str:
    """相対パスのディレクトリ部分を返します。"""
    head, sep, _ = relative.rpartition("/")
    return head if sep else ""


def _basename(relative: str) -> str:
    """相対パスのファイル名部分を返します。"""
    _, sep, tail = relative.rpartition("/")
    return tail if sep else relative
