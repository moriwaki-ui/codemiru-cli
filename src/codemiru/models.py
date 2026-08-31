"""CodeMiru のデータモデル定義。

設定ファイル（codemiru.yml）と解析結果（analysis.json）の構造を Pydantic で定義する。
このモジュールが JSON 出力スキーマの唯一の源であり、仕様を二重管理しない。
"""

from enum import StrEnum
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

# ---------------------------------------------------------------------------
# 共通
# ---------------------------------------------------------------------------


class Confidence(StrEnum):
    """情報の確度。数値だけを断定しないための必須ラベル。

    Attributes:
        MEASURED: 確定。ソースコードや git 履歴から直接測定した値。
        ESTIMATED: 推定。命名規約やディレクトリ構成から推論した値。
        UNKNOWN: 要確認。静的解析では判定できず、人間の確認が必要。
        MIXED: 複数の確度が混在している（バックログ項目など集約された情報）。
    """

    MEASURED = "measured"
    ESTIMATED = "estimated"
    UNKNOWN = "unknown"
    MIXED = "mixed"


class _StrictModel(BaseModel):
    """未知のキーを拒否する基底モデル。

    設定ファイルのキー名を打ち間違えたとき、黙って既定値で動くのではなく
    エラーにする。誤った前提で解析結果を信じてしまうことを防ぐため。
    """

    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------------------
# 設定（codemiru.yml）
# ---------------------------------------------------------------------------

DEFAULT_EXCLUDE: tuple[str, ...] = (
    ".venv/**",
    "**/migrations/**",
    "**/node_modules/**",
    "build/**",
)

DEFAULT_TEST_PATTERNS: tuple[str, ...] = (
    "tests/**/*.py",
    "**/test_*.py",
    "**/*_test.py",
)


class TargetConfig(_StrictModel):
    """解析対象の範囲設定。"""

    root: Path = Path()
    include: list[str] = Field(default_factory=lambda: ["**/*.py"], min_length=1)
    exclude: list[str] = Field(default_factory=lambda: list(DEFAULT_EXCLUDE))


class GitConfig(_StrictModel):
    """git 履歴（変更頻度）の収集設定。"""

    enabled: bool = True
    since_days: int = Field(default=180, ge=1)


class TestsConfig(_StrictModel):
    """テストファイルとみなすパスのパターン。"""

    # pytest がこのクラスをテストクラスとして収集しようとしないための指定。
    __test__ = False

    patterns: list[str] = Field(default_factory=lambda: list(DEFAULT_TEST_PATTERNS), min_length=1)


class PriorityWeights(_StrictModel):
    """優先度算出の重み。5 つの観点それぞれの寄与度を調整する。"""

    size: float = Field(default=1.0, ge=0.0)
    complexity: float = Field(default=1.5, ge=0.0)
    churn: float = Field(default=2.0, ge=0.0)
    test_gap: float = Field(default=1.5, ge=0.0)
    coupling: float = Field(default=1.0, ge=0.0)

    @model_validator(mode="after")
    def _at_least_one_positive(self) -> Self:
        """重みが全て 0 だと順位付けが無意味になるため拒否する。"""
        values = (self.size, self.complexity, self.churn, self.test_gap, self.coupling)
        if all(weight == 0.0 for weight in values):
            msg = "priority.weights は少なくとも 1 つを 0 より大きくしてください"
            raise ValueError(msg)
        return self


class PriorityConfig(_StrictModel):
    """優先度算出と表示件数の設定。"""

    weights: PriorityWeights = Field(default_factory=PriorityWeights)
    top_n: int = Field(default=30, ge=1)


class OutputConfig(_StrictModel):
    """出力先とレポート表現の設定。"""

    # YAML 上のキーは `dir`。Python 側は組み込み関数 dir() と紛らわしいため directory とする。
    directory: Path = Field(default=Path("codemiru-out"), alias="dir")
    mermaid_max_nodes: int = Field(default=40, ge=1)

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Config(_StrictModel):
    """codemiru.yml 全体に対応する設定モデル。"""

    version: Literal[1] = 1
    target: TargetConfig = Field(default_factory=TargetConfig)
    git: GitConfig = Field(default_factory=GitConfig)
    tests: TestsConfig = Field(default_factory=TestsConfig)
    priority: PriorityConfig = Field(default_factory=PriorityConfig)
    output: OutputConfig = Field(default_factory=OutputConfig)


# ---------------------------------------------------------------------------
# 解析結果（analysis.json）
# ---------------------------------------------------------------------------


class ToolInfo(_StrictModel):
    """生成したツールの情報。"""

    name: str = "codemiru"
    version: str


class SettingsSummary(_StrictModel):
    """結果を再現するために必要な設定の要約。

    同じ設定なら同じ結果になることを、読む側が確認できるようにするため。
    """

    include: list[str]
    exclude: list[str]
    test_patterns: list[str]
    git_enabled: bool
    since_days: int
    weights: dict[str, float]
    top_n: int
    mermaid_max_nodes: int


class TargetSummary(_StrictModel):
    """解析対象全体の要約。

    Attributes:
        root: 解析ルートのラベル。**絶対パスは入れません**
            （環境ごとに差分が出て、同一入力で同一出力にならなくなるため）。
        python_files: 解析した Python ファイル数。
        total_loc: 物理行数の合計。
        excluded_files: exclude により除外したファイル数。
        test_files: テストとみなしたファイル数。
        parse_errors: 解析に失敗したファイル数。
    """

    root: str
    python_files: int
    total_loc: int
    excluded_files: int
    test_files: int
    parse_errors: int


class ChurnInfo(_StrictModel):
    """git 履歴から得た変更頻度。git が使えない場合は値を None、確度を UNKNOWN にする。"""

    commits: int | None = None
    changed_lines: int | None = None
    authors: int | None = None
    confidence: Confidence = Confidence.UNKNOWN


class TestRefs(_StrictModel):
    """このモジュールを参照しているテストの推定件数。

    実行カバレッジではなく、import と命名からの推定である。
    """

    # pytest がこのクラスをテストクラスとして収集しようとしないための指定。
    __test__ = False

    count: int = 0
    confidence: Confidence = Confidence.ESTIMATED


class DefinitionEntry(_StrictModel):
    """関数・メソッド・クラス 1 つの測定結果。"""

    qualname: str
    kind: Literal["function", "method", "class"]
    lineno: int
    line_count: int
    complexity: int
    max_nesting: int
    arg_count: int
    has_docstring: bool


class ImportSummary(_StrictModel):
    """1 ファイルの import の内訳。

    Attributes:
        internal: 解析対象内に解決できた import の数。
        external: 外部（標準ライブラリを含む）と判断した import の数。
        unresolved: 解決できなかった import の数（要確認）。
        dynamic_import_lines: 動的 import の行番号。依存グラフには反映されません。
    """

    internal: int
    external: int
    unresolved: int
    dynamic_import_lines: list[int] = Field(default_factory=list)


class AspectEntry(_StrictModel):
    """優先度の 1 観点の寄与。"""

    aspect: str
    weight: float
    available: bool
    rank: float | None
    contribution: float
    indicators: dict[str, float | None]
    note: str


class PriorityEntry(_StrictModel):
    """1 ファイルの優先度と、その内訳。

    `contributions` の合計は `score` に一致します。
    """

    score: float
    confidence: Confidence
    contributions: dict[str, float]
    aspects: list[AspectEntry]
    needs_verification: list[str] = Field(default_factory=list)


class FileEntry(_StrictModel):
    """1 つの Python ファイルについての測定結果。

    Attributes:
        depends_on: 依存している内部モジュール名（昇順）。
            依存関係図を analysis.json だけから再生成できるようにするため、
            本数（fan_out）だけでなく依存先そのものを保持します。
    """

    path: str
    module: str
    is_test: bool
    loc: int
    code_loc: int
    comment_loc: int
    docstring_loc: int
    blank_loc: int
    definitions: int
    max_definition_lines: int
    max_complexity: int
    total_complexity: int
    module_complexity: int
    max_nesting: int
    fan_in: int
    fan_out: int
    in_cycle: bool
    depends_on: list[str] = Field(default_factory=list)
    churn: ChurnInfo = Field(default_factory=ChurnInfo)
    test_refs: TestRefs = Field(default_factory=TestRefs)
    imports: ImportSummary
    top_definitions: list[DefinitionEntry] = Field(default_factory=list)
    priority: PriorityEntry
    parse_error: str | None = None


class CycleEntry(_StrictModel):
    """1 つの循環依存。

    Attributes:
        modules: 循環に含まれるモジュール名（昇順）。
        files: 対応するファイルの相対パス（昇順）。
        path: 代表的な循環経路。先頭と末尾は同じモジュールです。
    """

    modules: list[str]
    files: list[str]
    path: list[str]


class BacklogItem(_StrictModel):
    """保守改善バックログの 1 項目。

    スコアだけでなく、寄与の内訳・自然文の理由・根拠・要確認事項を必ず伴う。
    """

    id: str
    priority: Literal["P1", "P2", "P3"]
    target: str
    title: str
    score: float
    contributions: dict[str, float]
    reason: str
    evidence: list[str] = Field(default_factory=list)
    confidence: Confidence = Confidence.MIXED
    needs_verification: list[str] = Field(default_factory=list)


class AnalysisResult(_StrictModel):
    """analysis.json の最上位モデル。

    このモデルが解析結果の唯一の正であり、Markdown と Mermaid は
    ここから再生成できる。
    """

    schema_version: Literal["0.1"] = "0.1"
    generated_at: str
    tool: ToolInfo
    target: TargetSummary
    settings: SettingsSummary
    limitations: list[str] = Field(default_factory=list)
    files: list[FileEntry] = Field(default_factory=list)
    cycles: list[CycleEntry] = Field(default_factory=list)
    backlog: list[BacklogItem] = Field(default_factory=list)
