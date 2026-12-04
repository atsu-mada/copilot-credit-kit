# copilot-credit-kit 導入手順

GitHub Copilot（VS Code の Agent モード、Copilot CLI、Copilot cloud agent）で、コード調査・HTML レポート作成・コーディングを少ない AI Credits で行うための、スキル・エージェント・フック一式である。

## 1. 導入されるもの

| 種類 | 置き場所 | 役割 |
| --- | --- | --- |
| スキル `code-survey` | `.github/skills/code-survey/` | ファイル一覧・行数・トップレベルの関数名を索引にまとめる。全ファイルを読む代わりに使う |
| スキル `yaml-report-html` | `.github/skills/yaml-report-html/` | モデルは YAML だけを書き、HTML・図・表はスクリプトとテンプレートで生成する |
| スキル `focused-test` | `.github/skills/focused-test/` | 変更したファイルに関係するテストだけを実行し、結果を数行と最初の失敗だけにまとめる |
| エージェント `credit-reporter` | `.github/agents/credit-reporter.agent.md` | 親エージェント（Sonnet 想定）。調査 → YAML → HTML の流れを進める |
| エージェント `credit-coder` | `.github/agents/credit-coder.agent.md` | コーディング担当（Sonnet 想定）。場所を絞って読み、変更する行だけを編集し、関係するテストだけで確認する |
| エージェント `credit-surveyor` | `.github/agents/credit-surveyor.agent.md` | 子エージェント（Haiku 想定）。ファイルを読み、YAML の断片だけを返す |
| フック `credit-guard` | `.github/hooks/credit-guard.json`、`.github/hooks/scripts/credit_guard.py` | 長すぎるツール出力の切り詰め、HTML の手書き禁止、長いファイルの全文読み込み禁止、長い既存ファイルの丸ごと書き直し禁止、YAML の自動検証、使用量のログ |
| フックの設定 | `.github/hooks/credit-guard.config.json` | しきい値などの設定（5章） |
| 常駐ルール | `.github/copilot-instructions.md`（マーカーで囲んだ部分） | 上記のスキル・エージェント・フックの使い方を、7行で常に伝える |

### 効果の仕組み（2026年6月以降のトークン課金）

- 課金は **入力・出力・キャッシュ済み入力のトークン量 × モデル単価** で決まる。出力の単価は入力の5倍。
- HTML をモデルに書かせると、出力トークンが最もかさむ。YAML だけを書かせれば、出力量は数分の一になる。
- Agent モードでは、読んだファイルやコマンドの出力が会話に残り、以降の呼び出しのたびに入力として送り直される。長い出力をフックで切り詰め、ファイルの読み込みを子エージェントに任せれば、親エージェントの文脈は小さいまま保てる。
- コーディングでは、既存ファイルを丸ごと書き直すと出力トークンが大きくなり、テストを全部流してログを読むと入力トークンが大きくなる。変更する行だけを編集し、関係するテストだけを流して結果の要約を読めば、どちらも小さく抑えられる。
- Haiku の単価は Sonnet の約20分の1。ただし入力が 100K トークンを超えると単価が5倍になるため、子エージェントに渡すファイルは小分けにする。

## 2. 前提

- 対象リポジトリを、VS Code（**Copilot** ハーネス）、Copilot CLI、または Copilot cloud agent で使っている。
- `python3`（3.9 以上）が使える。Windows の PowerShell から動くフックは `python` コマンドを使う。
- `install.sh` は bash のスクリプトである。Windows では Git Bash または WSL から実行する。
- PyYAML（HTML の生成と YAML の検証に使う）が入っている。入っていなければ次を実行する。

```bash
python3 -m pip install pyyaml
```

- VS Code では、対象リポジトリのフォルダを**信頼済み**にしておく。信頼されていないフォルダでは、リポジトリのフックは動かない。

## 3. 導入

以下のコマンドは、このキットのリポジトリ（`install.sh` がある場所）のルートで実行する。`/path/to/your-repo` は導入先リポジトリのパスに置き換える。

### 3-1. 変更内容を確認する（何も書き込まない）

```bash
./install.sh /path/to/your-repo --dry-run
```

### 3-2. ファイルをコピーする

```bash
./install.sh /path/to/your-repo
```

`install.sh` は次の処理を自動で行う。手作業は要らない。

- 1章の表のファイル（`.github/copilot-instructions.md` を除く）を、導入先の `.github/` にコピーする。既にあって内容が違うファイルは上書きせず、`SKIP` と表示する。置き換えたいときだけ `--force` を付けて実行し直す。
- `.github/copilot-instructions.md` が既にあれば、元の文章は残したまま、開始マーカー `<!-- copilot-credit-kit:begin -->` から終了マーカー `<!-- copilot-credit-kit:end -->` までのブロックだけを追加または更新する。何度実行してもブロックは1つのままである。
- 導入先の `.gitignore` に `.copilot-credit/` を追加する。このフォルダには、コード索引、切り詰めたツール出力の全文、使用量のログが保存される。

### 3-3. モデル名を確認する（導入時に1回）

エージェント定義ファイルの `model:` には候補が並んでおり、先頭から順に、使えるモデルが選ばれる。

- `.github/agents/credit-reporter.agent.md` と `.github/agents/credit-coder.agent.md`: `Claude Sonnet 5.5 (copilot)`、次に `Claude Sonnet 4.6 (copilot)`
- `.github/agents/credit-surveyor.agent.md`: `Claude Haiku 5.5 (copilot)`、次に `Claude Haiku 4.5 (copilot)`

この表記は、公式ドキュメントで具体例を確認できていない。そのため、VS Code で**導入先リポジトリ**の上の3ファイルを開き、`model:` 行の補完に出るモデル名と一致しているかを確認する。一致しない場合は、補完に出る名前に書き換える（キット側のファイルではなく、導入先のファイルを書き換える）。この確認には VS Code の補完を使う。Copilot CLI や cloud agent だけを使うチームでも、確認のときだけ VS Code で開く。

書き換えずに名前が一致しないままでも、`model-policy: preferred` の指定により、その時点で選ばれているモデルが使われるため、エラーにはならない。ただし、Haiku で安くファイルを読ませる効果はなくなる。組織のポリシーで Claude モデルが無効になっている場合は、管理者に有効化を依頼するか、使えるモデル名に書き換える。

### 3-4. コミットして既定ブランチに反映する

既定ブランチへ直接プッシュできない（プルリクエスト経由でマージする）運用の場合は、先に作業用ブランチを作って切り替えてから、次のコマンドを実行する。

```bash
cd /path/to/your-repo
git add .github .gitignore
git commit -m "Add copilot-credit-kit (skills, agents, hooks)"
git push
```

Copilot cloud agent でフックを使うには、これらのファイルが**既定ブランチ**に入っている必要がある。チームの運用に合わせて、プルリクエスト経由で既定ブランチにマージする。

## 4. 動作確認

4-1 と 4-2 のコマンドは、導入先リポジトリのルートで、bash（macOS・Linux のターミナル、Windows では Git Bash または WSL）から実行する。PowerShell ではクォートの書き方が異なるため、そのままでは動かない。

### 4-1. スクリプト単体

```bash
python3 .github/skills/code-survey/scripts/survey.py . -o .copilot-credit/survey.md
python3 .github/skills/yaml-report-html/scripts/render_report.py .github/skills/yaml-report-html/examples/sample.report.yaml -o /tmp/sample.html
python3 .github/skills/focused-test/scripts/focused_test.py --all
```

上の2つは `OK:` で始まる1〜2行、3つ目は `PASS`、`FAIL`、または `SKIP`（テストがない場合）で始まる数行が出力されれば成功である。

### 4-2. フック単体（Copilot を使わずに試す）

```bash
echo '{"toolName":"create","toolArgs":{"path":"reports/a.html"},"cwd":"'"$PWD"'"}' | python3 .github/hooks/scripts/credit_guard.py preToolUse
```

`"permissionDecision": "deny"` が返れば成功である。

### 4-3. Copilot からの実行

#### 調査・レポート作成（credit-reporter）

1. VS Code の Chat で、エージェントの一覧から **credit-reporter** を選ぶ。CLI ではエージェント選択コマンドを使う（コマンド名は CLI の `/help` で確認する）。
2. 4-1 で作った `.copilot-credit/survey.md` を削除しておく（4-3 で新しく作られたことを確認するため）。
3. 次のように調査を依頼する。例：「`src/` を調査して、エラー処理の問題点を reports/error-handling.report.yaml にまとめて HTML にして」
4. 次の点を確認する。
   - 最初に `survey.py` が実行され、`.copilot-credit/survey.md` ができている。
   - `reports/error-handling.report.html` が `render_report.py` で生成されている。Copilot が最初から `render_report.py` を使った場合も正常である。HTML を直接書こうとした場合は、フックに拒否されて `render_report.py` の実行に切り替わる。
   - `.copilot-credit/` の下の `usage.jsonl` と `sessions.tsv` に記録が残る。

#### コーディング（credit-coder）

1. エージェントの一覧から **credit-coder** を選ぶ。CLI ではエージェント選択コマンドを使う。
2. 次のように依頼する（ファイル名は導入先リポジトリにある既存のファイルに置き換える）。例：「`src/payments/retry.py` の再試行に上限 3 回を設定して、テストも追加して」
3. 次の点を確認する。
   - 編集が、変更する行だけの部分編集になっている（80行を超える既存ファイルを丸ごと書き直そうとすると、フックに拒否される）。
   - 確認のテストに `focused_test.py` が使われ、`PASS` または `FAIL` で始まる数行の結果だけが返っている。テストの全ログは `.copilot-credit/test-logs/` に保存される。

実際の Copilot で、各フックやエージェントが想定どおりに動くかを一通り確かめたい場合は、検証用のサンドボックスを使う手順（[VERIFY.md](VERIFY.md)）を参照する。

## 5. 設定

設定ファイルは `.github/hooks/credit-guard.config.json` である（3-2 でコピー済み）。どのキーも省略でき、省略したキーは既定値になる。

| キー | 既定値 | 意味 |
| --- | --- | --- |
| `max_output_chars` | 12000 | これより長いツール出力を切り詰める（0 で無効） |
| `keep_head_chars` / `keep_tail_chars` | 5000 / 2000 | 切り詰めたときに残す、先頭と末尾の文字数 |
| `max_view_lines` | 400 | これより長いファイルは、行範囲を指定しないと読めない（0 で無効） |
| `max_rewrite_lines` | 80 | これより長い既存ファイルは、丸ごと書き直せない。部分編集を使う（0 で無効） |
| `deny_html_globs` | `reports/**/*.html`、`reports/*.html`、`**/*.report.html` | 手書きを禁止する HTML のパス |
| `deny_html_when_yaml_sibling` | true | 同じ名前の `.yaml` または `.report.yaml` がある HTML も、手書きを禁止する |
| `trace` | false | true にすると、フックが受け取った入力と返した結果を `.copilot-credit/hook-trace.jsonl` に記録する（検証用。本番では使わない） |
| `validate_report_yaml` | true | `*.report.yaml` の保存後に `render_report.py --check`（検証だけを行うオプション）を実行し、エラーだけをモデルに返す |

このキットのフックの動作を一時的にすべて止めたいときは、環境変数 `COPILOT_CREDIT_GUARD=off` を設定する。フックは Copilot が起動したプロセスの環境変数を引き継ぐため、Copilot CLI では CLI を起動するシェルで設定し、VS Code では VS Code を起動する前の環境で設定する。cloud agent では環境変数を渡す手段を確認していないため、止めたい機能の値を設定ファイルで `0` や `false` にする。VS Code では、ユーザー設定 `chat.useHooks` を `false` にすると、リポジトリのフック全体が止まる。

## 6. 効果の測り方

次のいずれかの方法で測る。

- github.com の **Settings → Billing → AI usage** で、導入前と導入後の1週間の消費量を比べる。Copilot CLI では `/usage` と `/context` も使える。
- `.copilot-credit/sessions.tsv` の `chars_cut` 列を確認する。この列は、フックが会話から外した文字数である（英語はおよそ4文字で1トークン、日本語は1〜2文字で1トークン）。外した出力は、以降の呼び出しで再送されずに済む。
- 同じ調査依頼を、キットなしとキットありで1回ずつ実行して比べる。最も確実な方法である。

## 7. 注意と制限

- **`preToolUse` フックは、失敗すると拒否として扱われる**仕様である。そのため `credit_guard.py` は、内部エラーが起きたときは必ず `{}`（許可）を返す。エラーの内容は `.copilot-credit/hook-errors.log` に残る。
- Copilot cloud agent では、`.github/hooks/credit-guard.json` の `bash` の行だけが実行され、`powershell` の行は使われない。フックのコマンドを書き換えるときは、`bash` の行を必ず残す。
- VS Code の **Local** ハーネス（2027年2月に廃止予定）では、フックの形式が異なる。このキットは **Copilot** ハーネス用である。
- 出力を切り詰めると、まれにモデルが必要な行を見落とす。その場合、モデルは切り詰めた箇所に挿入される案内文に従い、`.copilot-credit/outputs/` に保存された全文を行範囲で読む。頻繁に起きる場合は、`max_output_chars` を大きくする。
- 料金表は変わることがある。最新の単価は、公式の [Models and pricing](https://docs.github.com/en/copilot/reference/copilot-billing/models-and-pricing) で確認する。

## 8. 削除

1. 次のファイルとフォルダを削除する。
   - `.github/skills/code-survey/`
   - `.github/skills/yaml-report-html/`
   - `.github/skills/focused-test/`
   - `.github/agents/credit-reporter.agent.md`、`.github/agents/credit-coder.agent.md`、`.github/agents/credit-surveyor.agent.md`
   - `.github/hooks/credit-guard.json`、`.github/hooks/credit-guard.config.json`、`.github/hooks/scripts/credit_guard.py`
2. `.github/copilot-instructions.md` から、開始マーカーと終了マーカーで囲んだブロックを削除する。
3. 必要に応じて、`.gitignore` の `.copilot-credit/` の行と、`.copilot-credit/` フォルダ（ローカルの索引とログ）を削除する。

## 参考（公式）

- [Hooks configuration](https://docs.github.com/en/copilot/reference/hooks-configuration)
- [Use hooks (cloud agent)](https://docs.github.com/en/copilot/how-tos/use-copilot-agents/coding-agent/use-hooks)
- [VS Code: Hooks](https://code.visualstudio.com/docs/copilot/customization/hooks)
- [About agent skills](https://docs.github.com/en/copilot/concepts/agents/about-agent-skills)
- [VS Code: Custom agent file reference](https://code.visualstudio.com/docs/agents/reference/custom-agent-file-reference)
- [Optimize AI usage](https://docs.github.com/en/copilot/tutorials/optimize-ai-usage)
