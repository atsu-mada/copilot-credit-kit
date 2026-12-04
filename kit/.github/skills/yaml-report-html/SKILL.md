---
name: yaml-report-html
description: Turn analysis results into an HTML report by writing only a small YAML file and running a bundled script that renders the HTML in one of five designs (midnight by default, enterprise, daylight, clean, bento), including auto-laid-out dependency, flow, sequence and timeline diagrams. Use whenever a report, summary page, comparison page, or any HTML document must be produced from investigation or analysis results. Never write the HTML by hand.
---

# YAML report → HTML

Write the content as YAML. The script owns the layout. Do not create or edit the
`.html` file yourself: a hook denies it, and hand-written HTML costs many output
tokens and changes look between runs.

## Steps

1. Write `reports/<name>.report.yaml` following the schema below. Keep text short
   and factual; put long evidence in tables or lists, not paragraphs.
2. Image paths are **relative to the YAML file**. Do not guess them: list the real
   files first (for example `ls reports/images`) and copy the names.
3. Validate: `python3 .github/skills/yaml-report-html/scripts/render_report.py reports/<name>.report.yaml --check`
   (the edit hook also runs this and reports errors after each save).
4. Fix only the lines named in the errors, then render:
   `python3 .github/skills/yaml-report-html/scripts/render_report.py reports/<name>.report.yaml`
   Add `--embed-images` when the HTML must be one portable file.
5. Report the output path in one line. Do not paste the HTML or the YAML back into the chat.

## Designs

| theme | look | use for |
| --- | --- | --- |
| `midnight` (default) | deep navy, blueprint grid behind diagrams, coloured bars on nodes | everyday reports, architecture and design reviews |
| `enterprise` | dark, glass panels, IBM Plex Sans, blue #0C5CAB | reports read for a long time |
| `daylight` | light edition of enterprise, white cards with soft depth | reports shared with non-engineers, printing |
| `clean` | white, no shadows, Roboto + Poppins, blue #3B82F6 | plain documents |
| `bento` | cream cards, peach and blue tiles, Inter | dashboards and weekly numbers |

Set `theme:` in the YAML or pass `--theme`. Fonts fall back to system fonts unless
`--webfonts` is given.

## Schema

```yaml
title: 必須の文字列
kicker: Code Audit        # 任意。タイトル上の小見出し
subtitle: 任意
date: 2026-12-03          # 任意
theme: midnight           # 任意。midnight（既定）| enterprise | daylight | clean | bento
summary: |                # 任意。冒頭の要約（2〜4文）
  ...
points: [要点1, 要点2]     # 任意。番号付きの要点カード（3つまでが読みやすい）
sections:                 # 必須
  - heading: 見出し
    sub: 任意の一行説明
    width: half           # 任意。half を2つ続けると横に並ぶ
    blocks:               # 各ブロックは1キーのマッピング
      - text: 段落。空行で段落を分ける。**太字** `code` [リンク](https://example.com) [[ok:済]]
      - note: 補足（青）      # warning（黄）/ danger（赤）/ success（緑）も同じ書き方
      - list: [項目1, 項目2]
      - table: {head: [列1, 状態], rows: [[a, OK], [b, 要確認]], highlight: [2]}
      - kpis: [{value: 42, label: ファイル数, delta: "-38%", tone: good}]   # tone: good | bad | neutral
      - code: {title: src/a.py, lang: python, text: "...", highlight: [4]}
      - diagram: {...}    # 依存関係・フローの図（下の「図」を参照）
      - sequence: {...}   # 呼び出しの順番（シーケンス図）
      - timeline: {...}   # 日付と作業（ガント）
      - image: {path: images/a.png, caption: 説明}
      - images: [{path: images/b.png, caption: 説明}, images/c.png]
footer: 任意
```

The script adds the rest: a side table of contents, numbered sections, status
words in table cells (OK, 済, 完了, 要確認, 一部, 中, 未実装, NG, 高, 低 …) as
coloured badges, right-aligned number columns, tables that become one card per row
on phones, line numbers in code, click-to-zoom images, and print styles. Write
plain status words; do not add markup for them.

## Diagrams (dependencies, flows)

Write nodes and edges only; the script places them, draws curved arrows, and
colours them with the page theme. Never draw SVG, Mermaid, or images by hand.

```yaml
- diagram:
    direction: TB          # TB = 上→下（依存・階層）/ LR = 左→右（処理の流れ）
    caption: 一行の説明
    nodes:                 # 省略すると edges から自動で作る
      - api                                          # 名前だけ
      - {id: db, label: legacy_db, note: テスト 0 件, tone: danger, group: データ層}
    edges:
      - api -> db                                    # 矢印
      - "api -> auth: 認証"                          # ラベル付き（引用符で囲む）
      - {from: db, to: api, label: 再実行, style: dashed, tone: warn}
    legend: {danger: 移行の障害, dashed: 戻りの処理}  # 図の下に1行で出る
```

Rules that keep diagrams readable (the script warns with `WARN:` lines):

- **9 nodes or fewer** per diagram. More than 12 gives a warning; split the graph
  or put the rest in a table.
- **`tone` on at most 2 nodes** - the point the reader must see. Everything else stays neutral.
- **Edge labels about 14 characters.** Longer explanations go in a `note` or the text.
- **`group`** draws swimlanes (one band per group): teams, services, layers.
- Use `TB` for dependencies and hierarchies, `LR` for processes in time order.
  A cycle (retry, loop) is drawn as a dashed line bending around the nodes.
- Prefer a table when the relation has no direction, and a list when it has no branches.

## Sequence diagrams and timelines

```yaml
- sequence:
    participants: [ユーザー, {id: api, label: 注文 API}, 決済]   # 左から右の順。省略可
    messages:
      - "ユーザー -> api: 注文する"          # 呼び出し（番号は自動）
      - "決済 --> api: 応答"                 # 応答（点線）
      - {note: 5 秒で応答なし, over: [api, 決済]}
      - {from: api, to: api, label: 再試行}   # 自分自身への呼び出し
- timeline:
    today: 2026-12-03                       # 任意。今日の線
    tasks:
      - {label: 調査, start: 2026-11-24, end: 2026-12-02, group: 調査, progress: 100}
      - {label: リリース, date: 2026-12-24, tone: ok}   # マイルストーン（◆）
```

- Quote lines that contain `: ` (`"a -> b: text"`); unquoted ones are accepted too.
- Use `date:` for milestones. YAML reads a bare `on:` key as `true`; the script accepts it, but `date:` is clearer.
- About 6 participants and 16 messages per sequence, 12 rows per timeline (the script warns above that).

A full example is in [examples/sample.report.yaml](./examples/sample.report.yaml).
Change the look in [templates/](./templates/) (`base.css` for layout,
`themes/<name>.css` for colours and fonts), never per report.
