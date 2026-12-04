# copilot-credit-kit

GitHub Copilot で「コード調査 → 解析 → HTML レポート」と「コーディング」を、品質を保ったまま少ない AI Credits で回すためのスキル・エージェント・フック一式。

- **モデルは YAML だけを書き、HTML はスクリプトが作る**（出力トークンを最小にし、見た目を固定する）
- **索引を先に作り、全文を読まない**（`code-survey`）
- **読む作業は安いモデルの子エージェントへ**（`credit-surveyor` → YAML の断片だけを返す）
- **見た目は5テーマ**（`midnight` 既定・`enterprise`・`daylight`・`clean`・`bento`）。目次、状態バッジ、スマホでのカード表示、依存図・フロー図・シーケンス図・タイムラインの自動描画はスクリプトが受け持つ
- **コーディングは部分編集と関係テストだけ**（`credit-coder` と `focused-test`。長い既存ファイルの丸ごと書き直しはフックが止める）
- **フックで文脈の肥大を防ぐ**（長い出力の切り詰め、HTML の手書き禁止、長いファイルの全文読み込み禁止、YAML の自動検証、使用量のログ）

導入手順は [docs/INSTALL.md](docs/INSTALL.md)、実際の Copilot での検証手順は [docs/VERIFY.md](docs/VERIFY.md)。

```text
kit/.github/
  copilot-instructions.md          常駐ルール（7行）
  skills/code-survey/              索引スクリプト
  skills/yaml-report-html/         YAML → HTML 変換、図、テーマ、見本
  skills/focused-test/             関係するテストだけを実行して要約
  agents/credit-coder.agent.md     コーディング担当（Sonnet 想定）
  agents/credit-reporter.agent.md  親（Sonnet 想定）
  agents/credit-surveyor.agent.md  子（Haiku 想定）
  hooks/credit-guard.json          フックの定義
  hooks/credit-guard.config.json   しきい値の設定
  hooks/scripts/credit_guard.py    フック本体（標準ライブラリのみ）
install.sh                         対象リポジトリへのコピー（上書きしない）
verify/make_sandbox.py             検証用サンドボックスの作成（トレースモード付き）
verify/summarize.py                検証の記録を集計して検証レポート（HTML）を作成
tests/                             pytest
```

テスト:

```bash
uv run --with pytest --with pyyaml pytest -q
```

## License

[MIT](LICENSE)
