"""analysis.json の生成。

このファイルが解析結果の唯一の正であり、Markdown と Mermaid は
ここから再生成できる。そのため、レポートに必要な情報はすべてここに含める。

出力は決定的でなければならない。同じ入力からは同じバイト列になるよう、
並び順を固定し、絶対パスを含めず、小数を丸め、生成時刻は引数で受け取る。
"""

import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from codemiru import __version__
from codemiru.analyze.metrics import DefinitionMetrics
from codemiru.analyze.pipeline import AnalysisContext
from codemiru.analyze.priority import PriorityScore
from codemiru.models import (
    AnalysisResult,
    AspectEntry,
    CycleEntry,
    DefinitionEntry,
    FileEntry,
    ImportSummary,
    PriorityEntry,
    SettingsSummary,
    TargetSummary,
    ToolInfo,
)
from codemiru.report.backlog import build_backlog
from codemiru.util.textio import write_text

# 小数の丸め桁数。環境差による末尾のゆらぎを避け、読みやすくするため。
DECIMALS = 4

# ファイルごとに載せる定義の最大数（複雑度の高い順）。
TOP_DEFINITIONS = 5


def build_analysis(
    context: AnalysisContext, *, generated_at: str, root_label: str
) -> AnalysisResult:
    """解析結果から analysis.json のモデルを組み立てます。

    Args:
        context: 解析パイプラインの結果。
        generated_at: 生成時刻（ISO 8601）。決定的な出力のため引数で受け取ります。
        root_label: 解析ルートを表すラベル。絶対パスは渡さないでください。

    Returns:
        analysis.json に対応するモデル。
    """
    files = [_build_file_entry(module.relative, context) for module in context.modules]
    return AnalysisResult(
        schema_version="0.1",
        generated_at=generated_at,
        tool=ToolInfo(name="codemiru", version=__version__),
        target=_build_target(root_label, context, files),
        settings=_build_settings(context),
        limitations=build_limitations(context),
        files=files,
        cycles=_build_cycles(context),
        backlog=build_backlog(files, top_n=context.config.priority.top_n),
    )


def write_analysis(result: AnalysisResult, path: Path) -> None:
    """analysis.json を UTF-8 / LF で書き出します。

    Args:
        result: 書き出すモデル。
        path: 出力先。
    """
    write_text(path, dumps_analysis(result))


def dumps_analysis(result: AnalysisResult) -> str:
    """モデルを JSON 文字列にします（末尾に改行を付けます）。

    キーはモデルの定義順、日本語はそのまま出力します。

    Args:
        result: 変換するモデル。

    Returns:
        JSON 文字列。
    """
    payload = result.model_dump(mode="json")
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + "\n"


class AnalysisLoadError(Exception):
    """analysis.json の読み込みに失敗したことを表す例外。"""


def load_analysis(path: Path) -> AnalysisResult:
    """analysis.json を読み込みます。

    レポートの再生成に使います。スキーマに合わない場合は、どのキーが
    不正なのかを説明して失敗します（古い形式の JSON を黙って受け入れると、
    欠けた情報のままレポートを作ってしまうため）。

    Args:
        path: 読み込む JSON のパス。

    Returns:
        検証済みの解析結果。

    Raises:
        AnalysisLoadError: ファイルが無い、JSON として壊れている、
            またはスキーマに適合しない場合。
    """
    if not path.is_file():
        msg = f"解析結果のファイルが見つかりません: {path}"
        raise AnalysisLoadError(msg)

    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        msg = f"解析結果は UTF-8 で保存されている必要があります: {path}"
        raise AnalysisLoadError(msg) from exc
    except OSError as exc:
        msg = f"解析結果を読み込めません: {path} ({exc.strerror or exc})"
        raise AnalysisLoadError(msg) from exc

    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        msg = f"解析結果の JSON が壊れています: {path} ({exc})"
        raise AnalysisLoadError(msg) from exc

    try:
        return AnalysisResult.model_validate(payload)
    except ValidationError as exc:
        detail = _format_validation_error(exc)
        msg = f"解析結果の形式が想定と異なります: {path}\n{detail}"
        raise AnalysisLoadError(msg) from exc


def _format_validation_error(exc: ValidationError) -> str:
    """検証エラーを、キー名つきの読みやすい行に整形します。

    NOTE: `config.py` にも同じ整形がある。設定と解析結果でメッセージの形を
    揃えるためだが、3 箇所目が出たら共通化すること。
    """
    lines: list[str] = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"]) or "(最上位)"
        lines.append(f"  - {location}: {error['msg']}")
    return "\n".join(lines)


def analysis_schema() -> dict[str, Any]:
    """analysis.json の JSON Schema を返します。

    Returns:
        Pydantic モデルから生成したスキーマ。
    """
    return AnalysisResult.model_json_schema()


def build_limitations(context: AnalysisContext) -> list[str]:
    """この解析結果を読むときの限界を列挙します。

    常に載せるものに加えて、実際に発生した事象だけを追加します。

    Args:
        context: 解析パイプラインの結果。

    Returns:
        限界の説明（自然文）のリスト。
    """
    items = [
        "テスト対応は import と命名からの推定であり、実行カバレッジではありません。",
        "動的な参照（importlib、getattr、文字列からの参照）は追跡できません。",
        "優先度は対象コードベース内での相対順位です。別のコードベースとは比較できません。",
    ]
    if not context.churn.available:
        reason = context.churn.reason.rstrip("。")
        items.append(f"変更頻度を取得できませんでした（{reason}）。")
    errors = sum(1 for measured in context.metrics.values() if measured.parse_error)
    if errors:
        items.append(f"{errors} 件のファイルを解析できませんでした（parse_error を参照）。")
    dynamic = sum(len(found.dynamic_import_lines) for found in context.imports.values())
    if dynamic:
        items.append(
            f"動的 import が {dynamic} 箇所あります。依存グラフには反映されていません（要確認）。"
        )
    if context.index.ambiguous:
        ambiguous = len(context.index.ambiguous)
        items.append(f"同じモジュール名になるファイルが {ambiguous} 組あります（要確認）。")
    if context.discovery.excluded:
        items.append(f"exclude により {len(context.discovery.excluded)} 件を解析していません。")
    if context.discovery.skipped_outside_root:
        skipped = len(context.discovery.skipped_outside_root)
        items.append(f"解析ルート外を指すリンク {skipped} 件を除外しました。")
    return items


def _build_target(
    root_label: str, context: AnalysisContext, files: list[FileEntry]
) -> TargetSummary:
    """解析対象の要約を作ります。"""
    return TargetSummary(
        root=root_label,
        python_files=len(files),
        total_loc=sum(entry.loc for entry in files),
        excluded_files=len(context.discovery.excluded),
        test_files=len(context.tests.test_relatives),
        parse_errors=sum(1 for entry in files if entry.parse_error),
    )


def _build_settings(context: AnalysisContext) -> SettingsSummary:
    """設定の要約を作ります。"""
    config = context.config
    weights = config.priority.weights
    return SettingsSummary(
        include=list(config.target.include),
        exclude=list(config.target.exclude),
        test_patterns=list(config.tests.patterns),
        git_enabled=config.git.enabled,
        since_days=config.git.since_days,
        weights={
            "size": weights.size,
            "complexity": weights.complexity,
            "churn": weights.churn,
            "test_gap": weights.test_gap,
            "coupling": weights.coupling,
        },
        top_n=config.priority.top_n,
        mermaid_max_nodes=config.output.mermaid_max_nodes,
    )


def _build_file_entry(relative: str, context: AnalysisContext) -> FileEntry:
    """1 ファイル分のエントリを作ります。"""
    measured = context.metrics[relative]
    module = context.index.by_relative.get(relative, "")
    imports = context.imports[relative]
    score = context.priorities.by_relative[relative]
    definitions = measured.definitions

    return FileEntry(
        path=relative,
        module=module,
        is_test=relative in context.tests.test_relatives,
        loc=measured.loc,
        code_loc=measured.code_loc,
        comment_loc=measured.comment_loc,
        docstring_loc=measured.docstring_loc,
        blank_loc=measured.blank_loc,
        definitions=len(definitions),
        max_definition_lines=max((d.line_count for d in definitions), default=0),
        max_complexity=measured.max_complexity,
        total_complexity=sum(d.complexity for d in definitions) + measured.module_complexity,
        module_complexity=measured.module_complexity,
        max_nesting=max((d.max_nesting for d in definitions), default=0),
        fan_in=context.graph.fan_in(module),
        fan_out=context.graph.fan_out(module),
        in_cycle=context.graph.in_cycle(module),
        depends_on=list(context.graph.edges.get(module, ())),
        churn=context.churn.for_file(relative),
        test_refs=context.tests.for_file(relative),
        imports=ImportSummary(
            internal=sum(1 for ref in imports.imports if ref.category == "internal"),
            external=sum(1 for ref in imports.imports if ref.category == "external"),
            unresolved=sum(1 for ref in imports.imports if ref.category == "unresolved"),
            dynamic_import_lines=list(imports.dynamic_import_lines),
        ),
        top_definitions=_top_definitions(definitions),
        priority=_build_priority(score),
        parse_error=measured.parse_error,
    )


def _top_definitions(definitions: tuple[DefinitionMetrics, ...]) -> list[DefinitionEntry]:
    """複雑度の高い定義を上位いくつかだけ載せます。

    13,000 行規模のファイルには数百の定義があり、全件載せると JSON が
    実用に耐えない大きさになるため、根拠として示せる数に絞ります。
    """
    ordered = sorted(definitions, key=lambda d: (-d.complexity, d.lineno, d.qualname))
    return [
        DefinitionEntry(
            qualname=found.qualname,
            kind=found.kind,
            lineno=found.lineno,
            line_count=found.line_count,
            complexity=found.complexity,
            max_nesting=found.max_nesting,
            arg_count=found.arg_count,
            has_docstring=found.has_docstring,
        )
        for found in ordered[:TOP_DEFINITIONS]
    ]


def _build_priority(score: PriorityScore) -> PriorityEntry:
    """優先度の内訳を作ります。

    寄与を丸めてからスコアを合計し直すため、JSON 上でも
    「寄与の合計＝スコア」が厳密に成り立ちます。
    """
    aspects = [
        AspectEntry(
            aspect=aspect.aspect,
            weight=aspect.weight,
            available=aspect.available,
            rank=None if aspect.rank is None else round(aspect.rank, DECIMALS),
            contribution=round(aspect.contribution, DECIMALS),
            indicators={indicator.name: indicator.value for indicator in aspect.indicators},
            note=aspect.note,
        )
        for aspect in score.aspects
    ]
    contributions = {aspect.aspect: aspect.contribution for aspect in aspects}
    return PriorityEntry(
        score=round(sum(contributions.values()), DECIMALS),
        confidence=score.confidence,
        contributions=contributions,
        aspects=aspects,
        needs_verification=list(score.needs_verification),
    )


def _build_cycles(context: AnalysisContext) -> list[CycleEntry]:
    """循環依存の一覧を作ります。"""
    return [
        CycleEntry(
            modules=list(cycle.members),
            files=sorted(
                context.index.by_module[name]
                for name in cycle.members
                if name in context.index.by_module
            ),
            path=list(cycle.path),
        )
        for cycle in context.graph.cycles
    ]
