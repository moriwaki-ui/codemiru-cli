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

    count: int = 0
    confidence: Confidence = Confidence.ESTIMATED


class FileEntry(_StrictModel):
    """1 つの Python ファイルについての測定結果。"""

    path: str
    loc: int
    code_loc: int
    comment_loc: int
    docstring_loc: int
    blank_loc: int
    definitions: int
    max_complexity: int
    fan_in: int
    fan_out: int
    in_cycle: bool
    churn: ChurnInfo = Field(default_factory=ChurnInfo)
    test_refs: TestRefs = Field(default_factory=TestRefs)
    parse_error: str | None = None


class TargetSummary(_StrictModel):
    """解析対象全体の要約。"""

    root: str
    python_files: int
    total_loc: int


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
    """analysis.json の最上位モデル。"""

    schema_version: Literal["0.1"] = "0.1"
    generated_at: str
    target: TargetSummary
    limitations: list[str] = Field(default_factory=list)
    files: list[FileEntry] = Field(default_factory=list)
    cycles: list[list[str]] = Field(default_factory=list)
    backlog: list[BacklogItem] = Field(default_factory=list)
