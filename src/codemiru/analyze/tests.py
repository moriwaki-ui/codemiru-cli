"""テストと実装の対応推定。

出すのは「このモジュールを参照しているテストが N 件ある」という**推定**であり、
実行カバレッジではない。静的解析では、テストが実際にそのコードを実行したか
どうかは分からない。参照が見つからないことも「テストが無い」証明にはならない
（動的な呼び出し、統合テスト、別リポジトリのテストがありうる）。
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from codemiru.analyze.imports import ModuleImports
from codemiru.collect.discover import discover_paths
from codemiru.models import Confidence, TestRefs

# テストファイル名の語幹から取り除く接頭辞・接尾辞。
_TEST_PREFIX = "test_"
_TEST_SUFFIX = "_test"


@dataclass(frozen=True, slots=True)
class TestEstimate:
    """1 モジュールについてのテスト対応の推定。

    Attributes:
        module: モジュール名。
        relative: 解析ルートからの相対パス。
        is_test: このファイル自身がテストかどうか。
        importing_tests: このモジュールを import しているテストの相対パス（昇順）。
        name_matched_tests: 語幹が一致するだけのテストの相対パス（昇順）。
            import による参照があるものはここには含めません。
        count: 参照しているテストの数（import 参照と命名一致の和集合）。
        confidence: 推定の確度。参照が見つからない場合は「要確認」。
        reason: どの証拠からこの結果になったかの説明（自然文）。
    """

    # pytest がこのクラスをテストクラスとして収集しようとしないための指定。
    __test__ = False

    module: str
    relative: str
    is_test: bool
    importing_tests: tuple[str, ...]
    name_matched_tests: tuple[str, ...]
    count: int
    confidence: Confidence
    reason: str


@dataclass(frozen=True, slots=True)
class TestMapping:
    """テスト対応推定の全体結果。

    Attributes:
        test_relatives: テストとみなしたファイルの相対パス（昇順）。
        by_relative: 相対パス -> 推定結果。
        untested: 参照するテストが見つからなかった実装ファイル（昇順）。
            テストファイル自身は含みません。
    """

    # pytest がこのクラスをテストクラスとして収集しようとしないための指定。
    __test__ = False

    test_relatives: tuple[str, ...]
    by_relative: Mapping[str, TestEstimate]
    untested: tuple[str, ...]

    def for_file(self, relative: str) -> TestRefs:
        """1 ファイル分の TestRefs を返します。

        Args:
            relative: 解析ルートからの相対パス。

        Returns:
            analysis.json に載せる形式のテスト参照数。
            推定対象外のファイルは 0 件・要確認を返します。
        """
        found = self.by_relative.get(relative)
        if found is None:
            return TestRefs(count=0, confidence=Confidence.UNKNOWN)
        return TestRefs(count=found.count, confidence=found.confidence)


def find_test_files(root: Path, patterns: Sequence[str]) -> frozenset[str]:
    """設定のパターンに一致するテストファイルを探します。

    解析対象の探索（`collect.discover`）と同じ glob 実装を使うため、
    include / exclude と同じ意味論で一致します。

    Args:
        root: 解析ルート。
        patterns: テストとみなすパターン（`tests.patterns`）。

    Returns:
        テストファイルの相対パス集合（POSIX 区切り）。
    """
    result = discover_paths(root=root, include=patterns, exclude=())
    return frozenset(found.relative for found in result.files)


def estimate_tests(results: Sequence[ModuleImports], test_relatives: Iterable[str]) -> TestMapping:
    """テストと実装の対応を推定します。

    Args:
        results: `imports.resolve_imports` の結果。
        test_relatives: テストとみなすファイルの相対パス。
            解析対象に含まれないものは無視します。

    Returns:
        推定結果。並び順はすべて相対パスの昇順で固定されます。
    """
    known_relatives = {result.relative for result in results}
    tests = frozenset(test_relatives) & known_relatives

    importers = _collect_importers(results, tests)
    name_matches = _collect_name_matches(results, tests)

    estimates: dict[str, TestEstimate] = {}
    untested: list[str] = []
    for result in sorted(results, key=lambda r: r.relative):
        estimate = _estimate_one(
            result=result,
            is_test=result.relative in tests,
            importing=importers.get(result.module, frozenset()),
            name_matched=name_matches.get(result.relative, frozenset()),
        )
        estimates[result.relative] = estimate
        if not estimate.is_test and estimate.count == 0:
            untested.append(result.relative)

    return TestMapping(
        test_relatives=tuple(sorted(tests)),
        by_relative=estimates,
        untested=tuple(untested),
    )


def normalize_test_stem(stem: str) -> str | None:
    """テストファイルの語幹から、対応する実装の語幹を求めます。

    `test_user` -> `user`、`user_test` -> `user` のように変換します。
    どちらの形式でもない場合（`conftest` など）は None を返します。

    Args:
        stem: 拡張子を除いたファイル名。

    Returns:
        対応する実装の語幹。判定できない場合は None。
    """
    if stem.startswith(_TEST_PREFIX):
        candidate = stem[len(_TEST_PREFIX) :]
        return candidate or None
    if stem.endswith(_TEST_SUFFIX):
        candidate = stem[: -len(_TEST_SUFFIX)]
        return candidate or None
    return None


def _collect_importers(
    results: Sequence[ModuleImports], tests: frozenset[str]
) -> dict[str, frozenset[str]]:
    """モジュール名 -> それを import しているテストの相対パス集合。"""
    found: dict[str, set[str]] = {}
    for result in results:
        if result.relative not in tests:
            continue
        for target in result.internal_targets:
            found.setdefault(target, set()).add(result.relative)
    return {module: frozenset(paths) for module, paths in found.items()}


def _collect_name_matches(
    results: Sequence[ModuleImports], tests: frozenset[str]
) -> dict[str, frozenset[str]]:
    """実装の相対パス -> 語幹が一致するテストの相対パス集合。"""
    by_stem: dict[str, set[str]] = {}
    for relative in sorted(tests):
        stem = normalize_test_stem(_stem_of(relative))
        if stem is None:
            continue
        by_stem.setdefault(stem, set()).add(relative)

    found: dict[str, frozenset[str]] = {}
    for result in results:
        if result.relative in tests:
            continue
        matched = by_stem.get(_stem_of(result.relative))
        if matched:
            found[result.relative] = frozenset(matched)
    return found


def _estimate_one(
    *,
    result: ModuleImports,
    is_test: bool,
    importing: frozenset[str],
    name_matched: frozenset[str],
) -> TestEstimate:
    """1 モジュール分の推定を組み立てます。"""
    if is_test:
        return TestEstimate(
            module=result.module,
            relative=result.relative,
            is_test=True,
            importing_tests=(),
            name_matched_tests=(),
            count=0,
            confidence=Confidence.ESTIMATED,
            reason="テストファイル自身のため、推定の対象外です。",
        )

    name_only = name_matched - importing
    total = len(importing | name_matched)

    if importing:
        reason = (
            f"import で参照しているテストが {len(importing)} 件あります。"
            "実行カバレッジではないため、実際にこのコードが動いているかは要確認です。"
        )
        confidence = Confidence.ESTIMATED
    elif name_only:
        reason = (
            f"ファイル名の語幹が一致するテストが {len(name_only)} 件ありますが、"
            "import による参照は見つかりません。対応しているかは要確認です。"
        )
        confidence = Confidence.ESTIMATED
    else:
        reason = (
            "参照するテストが見つかりません。テスト不足の候補です。"
            "統合テストや動的な呼び出しで検証されている可能性があるため要確認です。"
        )
        confidence = Confidence.UNKNOWN

    return TestEstimate(
        module=result.module,
        relative=result.relative,
        is_test=False,
        importing_tests=tuple(sorted(importing)),
        name_matched_tests=tuple(sorted(name_only)),
        count=total,
        confidence=confidence,
        reason=reason,
    )


def _stem_of(relative: str) -> str:
    """相対パスから拡張子を除いたファイル名を取り出します。"""
    _, _, tail = relative.rpartition("/")
    return tail.removesuffix(".py")
