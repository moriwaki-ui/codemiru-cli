"""解析パイプライン。各解析器をつないで 1 つの結果にまとめる。

ここでは結果の「組み立て」だけを行い、出力形式には関与しない。
JSON / Markdown / Mermaid のどの出力もこの結果を入力にする。
"""

from dataclasses import dataclass

from codemiru.analyze.graph import DependencyGraph, build_graph
from codemiru.analyze.imports import (
    ModuleImports,
    ModuleIndex,
    build_module_index,
    resolve_imports,
)
from codemiru.analyze.metrics import FileMetrics, measure
from codemiru.analyze.parse import ParsedModule, parse_files
from codemiru.analyze.priority import FileSignals, PriorityResult, compute_priorities
from codemiru.analyze.tests import TestMapping, estimate_tests, find_test_files
from codemiru.collect.churn import ChurnResult, collect_churn
from codemiru.collect.discover import DiscoveryResult, discover
from codemiru.models import Config


@dataclass(frozen=True, slots=True)
class AnalysisContext:
    """解析の全結果。出力形式ごとのモジュールがこれを読みます。

    Attributes:
        config: 使用した設定。
        discovery: ファイル探索の結果。
        modules: 解析済みモジュール（相対パス昇順）。
        metrics: 相対パス -> メトリクス。
        index: モジュール名の対応表。
        imports: 相対パス -> import 解決結果。
        graph: 依存グラフ。
        churn: 変更頻度。
        tests: テスト対応の推定。
        priorities: 優先度。
    """

    config: Config
    discovery: DiscoveryResult
    modules: tuple[ParsedModule, ...]
    metrics: dict[str, FileMetrics]
    index: ModuleIndex
    imports: dict[str, ModuleImports]
    graph: DependencyGraph
    churn: ChurnResult
    tests: TestMapping
    priorities: PriorityResult


def analyze(config: Config) -> AnalysisContext:
    """設定にしたがってコードベースを解析します。

    Args:
        config: 検証済みの設定。

    Returns:
        すべての解析結果。

    Raises:
        DiscoveryError: 解析ルートが存在しない、またはディレクトリでない場合。
    """
    discovery = discover(config)
    modules = parse_files(discovery.files)
    metrics = {module.relative: measure(module) for module in modules}

    index = build_module_index([found.relative for found in discovery.files])
    excluded_modules = frozenset(build_module_index(list(discovery.excluded)).by_module)
    import_results = resolve_imports(modules, index, excluded_modules=excluded_modules)
    graph = build_graph(import_results)

    test_files = find_test_files(config.target.root, config.tests.patterns)
    mapping = estimate_tests(import_results, test_files)

    churn = collect_churn(
        config.target.root,
        since_days=config.git.since_days,
        enabled=config.git.enabled,
    )

    signals = [
        _build_signals(module.relative, metrics, index, graph, churn, mapping) for module in modules
    ]

    return AnalysisContext(
        config=config,
        discovery=discovery,
        modules=tuple(modules),
        metrics=metrics,
        index=index,
        imports={result.relative: result for result in import_results},
        graph=graph,
        churn=churn,
        tests=mapping,
        priorities=compute_priorities(signals, config.priority.weights),
    )


def _build_signals(
    relative: str,
    metrics: dict[str, FileMetrics],
    index: ModuleIndex,
    graph: DependencyGraph,
    churn: ChurnResult,
    mapping: TestMapping,
) -> FileSignals:
    """1 ファイル分の優先度算出用の入力値を組み立てます。"""
    measured = metrics[relative]
    module = index.by_relative.get(relative, "")
    churn_info = churn.for_file(relative)
    definitions = measured.definitions

    return FileSignals(
        relative=relative,
        module=module,
        is_test=relative in mapping.test_relatives,
        has_parse_error=measured.parse_error is not None,
        loc=measured.loc,
        max_definition_lines=max((d.line_count for d in definitions), default=0),
        max_complexity=measured.max_complexity,
        total_complexity=sum(d.complexity for d in definitions) + measured.module_complexity,
        max_nesting=max((d.max_nesting for d in definitions), default=0),
        fan_in=graph.fan_in(module),
        fan_out=graph.fan_out(module),
        in_cycle=graph.in_cycle(module),
        test_refs=mapping.for_file(relative).count,
        churn_commits=churn_info.commits,
        churn_changed_lines=churn_info.changed_lines,
        churn_authors=churn_info.authors,
    )
