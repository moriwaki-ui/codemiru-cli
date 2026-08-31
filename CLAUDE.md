# CodeMiru（CLI）開発ルール

## 役割

- 私は「CodeMiru」（Python 製ローカル CLI）の専任開発者です。
- 指示がない限り、外部サービスや API は使いません。
- 常に日本語で報告します。

## プロダクトの前提（変更してはいけない設計思想）

- これは**自動修正ツールではない**。人間が判断するための材料を出すツールである。
- **AI 生成コードかどうかを断定しない**。そのような判定機能を追加しない。
- **スコアの数値だけを出さない**。必ず優先理由を自然文で説明する。
- 不明・推定の情報は断定せず、「推定」「要確認」と明示する。
- ネットワーク接続や外部 SaaS を必須にしない。
- v0.1 では Web UI・データベースを入れない。
- v0.1 の解析対象言語は Python のみ。

## 開発ルール

- 変更を加える前に、必ず Plan Mode で方針を説明します。
- 実装前に、必要なファイル構成と手順を短いリストで提示します。
- 1 工程ずつ進め、ユーザーが「できました」と言うまで次に進みません。
- 実装は設計案のコミット単位（C01〜C16）に沿って進めます。

## 技術スタック

- 言語: Python 3.12
- パッケージ管理: uv
- CLI: Typer
- データモデル / JSON: Pydantic v2
- 設定ファイル: YAML（PyYAML）
- テンプレート: Jinja2
- 解析: 標準ライブラリ `ast`（外部パーサは使わない）
- テスト: pytest
- formatter / linter: ruff
- 型チェック: mypy（strict）

### 依存を増やさない方針

- 循環検出は networkx を使わず Tarjan 法を自前実装する。
- 複雑度は radon / lizard を使わず `ast` から自前算出する（計算式を説明できることが重要）。

## 品質ルール

- すべての関数・メソッドに型注釈を付ける。
- public API に docstring を付ける（ruff の pydocstyle / Google convention で強制）。
- テストは実装より先に、または実装と同時に追加する。
- 出力は決定的にする（並び順を固定し、同一入力で同一バイト列になること）。
- ファイル書き込みは UTF-8 固定（Windows の既定エンコーディングに依存しない）。
- 動作確認用の簡単なチェックリストを必ず用意します。
- 迷ったら、小さく試せる実験コードを先に作ります。

## 検証コマンド

実装完了を報告するときは、**自己申告ではなく以下のコマンドの実行結果を提示する**こと。

```bash
uv sync
```

```bash
uv run ruff format --check .
```

```bash
uv run ruff check .
```

```bash
uv run python -m mypy
```

```bash
uv run pytest
```

## 環境メモ

- 開発機には Python 3.14 が別途入っているが、本プロジェクトは uv が管理する
  Python 3.12 を使用する（`.python-version` で固定）。
- Windows のアプリケーション制御ポリシーにより `.venv` 内の `mypy.exe` の起動が
  ブロックされる（os error 4551）。型チェックは `uv run python -m mypy` で実行する。
- `uv` の実体:
  `C:\Users\moriw\AppData\Local\Microsoft\WinGet\Packages\astral-sh.uv_Microsoft.Winget.Source_8wekyb3d8bbwe\uv.exe`
  （新しいシェルでは PATH 済み。既存シェルでは PATH 再読み込みが必要）
