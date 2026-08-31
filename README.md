# CodeMiru

既存の Python コードベースを解析し、**保守の優先順位を人間が判断するための材料**を
Markdown / JSON / Mermaid で出力するローカル CLI ツールです。

> **v0.1 開発中** — 現在は C03（設定ローダ）まで完了しています。
> 利用できるのは `version` / `init-config` / `--help` のみで、解析機能は未実装です。

## これは何をするツールか

- コード全体の構造（モジュール・クラス・関数の分布）を可視化する
- import 依存関係と循環依存を抽出する
- 保守ホットスポット（巨大・複雑・変更頻度が高い箇所）を抽出する
- テスト不足の候補を推定する
- 保守改善バックログを、**優先理由の説明つき**で生成する

## これは何をしないツールか

- **コードを自動修正しません。** 変更提案の提示までが役割です。
- **「AI が生成したコードだ」と断定しません。** そのような判定項目を持ちません。
- **スコアの数値だけを出しません。** 必ず根拠と確度をセットで表示します。
- ネットワーク通信、外部 SaaS、データベース、Web UI を使いません。
- Python 以外の言語の構造解析は行いません（v0.1 の対象は Python のみ）。

## 情報の確度表示

出力される情報には、次の 3 段階のラベルが付きます。

| ラベル | 意味 |
| --- | --- |
| 確定 | ソースコードや git 履歴から直接測定した値 |
| 推定 | 命名規約やディレクトリ構成から推論した値 |
| 要確認 | 静的解析では判定できず、人間の確認が必要な事項 |

## 必要環境

- Python 3.12
- [uv](https://docs.astral.sh/uv/)
- git（変更頻度の解析に使用。無い場合は「不明」として扱い、解析自体は継続します）

## セットアップ

```bash
uv sync
```

## 使い方

現時点で利用できるコマンドは次の 3 つです。

バージョン表示:

```bash
uv run codemiru version
```

```
codemiru 0.1.0
```

ヘルプ表示:

```bash
uv run codemiru --help
```

設定ファイルの雛形を出力:

```bash
uv run codemiru init-config
```

ファイルに直接書き出す場合（PowerShell の `>` は UTF-16 で書き込むため、
こちらを使ってください）:

```bash
uv run codemiru init-config -o codemiru.yml
```

## 設定ファイル

設定は `codemiru.yml`（YAML）で行います。**設定ファイルが無くても既定値で動作します。**

- 探索順: `--config` の指定 → カレントディレクトリの `codemiru.yml` → 既定値
- `target.root` と `output.dir` の相対パスは、**設定ファイルが置かれたディレクトリ**を基準に解決されます
- 未知のキーはエラーになります（`gti:` のような打ち間違いを黙って無視しないため）
- 省略した項目は既定値が使われます

| キー | 既定値 | 意味 |
| --- | --- | --- |
| `version` | `1` | 設定ファイルの形式バージョン（現在は `1` のみ） |
| `target.root` | `"."` | 解析対象のルートディレクトリ |
| `target.include` | `["**/*.py"]` | 解析対象に含めるパターン |
| `target.exclude` | `.venv/**` ほか | 解析対象から除外するパターン |
| `git.enabled` | `true` | 変更頻度を git から収集するか |
| `git.since_days` | `180` | 変更頻度の集計期間（日） |
| `tests.patterns` | `tests/**/*.py` ほか | テストとみなすファイルのパターン |
| `priority.weights.size` | `1.0` | 規模（行数）の重み |
| `priority.weights.complexity` | `1.5` | 複雑度の重み |
| `priority.weights.churn` | `2.0` | 変更頻度の重み |
| `priority.weights.test_gap` | `1.5` | テスト不足の重み |
| `priority.weights.coupling` | `1.0` | 結合度の重み |
| `priority.top_n` | `30` | ホットスポット・バックログの表示件数 |
| `output.dir` | `"codemiru-out"` | 出力先ディレクトリ |
| `output.mermaid_max_nodes` | `40` | Mermaid 図のノード数上限 |

重みは全てを `0` にすることはできません（順位付けが無意味になるため）。

## 開発コマンド

依存関係の同期:

```bash
uv sync
```

フォーマット確認（formatter）:

```bash
uv run ruff format --check .
```

フォーマット適用:

```bash
uv run ruff format .
```

Lint:

```bash
uv run ruff check .
```

型チェック（Windows のアプリケーション制御ポリシーが mypy.exe の起動を
ブロックすることがあるため、モジュールとして起動する）:

```bash
uv run python -m mypy
```

テスト:

```bash
uv run pytest
```

カバレッジつきテスト:

```bash
uv run pytest --cov=codemiru --cov-report=term-missing
```

## ディレクトリ構成

```
codemiru-cli/
├── pyproject.toml          プロジェクト設定・依存・ruff/mypy/pytest 設定
├── uv.lock                 依存のロックファイル
├── README.md               このファイル
├── CLAUDE.md               開発ルール
├── src/
│   └── codemiru/
│       ├── __init__.py     バージョン定義
│       ├── cli.py          Typer による CLI エントリポイント
│       ├── config.py       設定 YAML の読み込み・既定値・検証
│       ├── models.py       Pydantic データモデル（設定・解析結果）
│       ├── collect/        対象ファイル探索・git 履歴収集
│       ├── analyze/        AST 解析・メトリクス・依存グラフ・優先度算出
│       ├── report/         JSON / Markdown / Mermaid 出力
│       │   └── templates/  Jinja2 テンプレート
│       └── util/           パス正規化・UTF-8 入出力
└── tests/
    ├── fixtures/           テスト用サンプルプロジェクト
    ├── test_cli.py         CLI の振る舞いのテスト
    ├── test_config.py      設定ローダのテスト
    ├── test_models.py      データモデルのテスト
    └── test_package.py     スモークテスト
```

## ライセンス

未定
