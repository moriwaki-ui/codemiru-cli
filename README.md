# CodeMiru

既存の Python コードベースを解析し、**保守の優先順位を人間が判断するための材料**を
Markdown / JSON / Mermaid で出力するローカル CLI ツールです。

> **v0.1 開発中** — 現在は C02（CLI 骨格）まで完了しています。
> 利用できるのは `codemiru version` と `--help` のみで、解析機能は未実装です。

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

現時点で利用できるコマンドは次の 2 つです。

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
│       ├── collect/        対象ファイル探索・git 履歴収集
│       ├── analyze/        AST 解析・メトリクス・依存グラフ・優先度算出
│       ├── report/         JSON / Markdown / Mermaid 出力
│       │   └── templates/  Jinja2 テンプレート
│       └── util/           パス正規化・UTF-8 入出力
└── tests/
    ├── fixtures/           テスト用サンプルプロジェクト
    ├── test_cli.py         CLI の振る舞いのテスト
    └── test_package.py     スモークテスト
```

## ライセンス

未定
