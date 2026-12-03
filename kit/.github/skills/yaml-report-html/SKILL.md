---
name: yaml-report-html
description: Turn analysis results into an HTML report by writing only a small YAML file and running a bundled script that renders the HTML in one of three designs (enterprise, clean, bento). Use whenever a report, summary page, comparison page, or any HTML document must be produced from investigation or analysis results. Never write the HTML by hand.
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
| `enterprise` (default) | dark, glass panels, IBM Plex Sans, blue #0C5CAB | everyday reports and reviews |
| `clean` | white, no shadows, Roboto + Poppins, blue #3B82F6 | documents to print or share widely |
| `bento` | cream cards, peach and blue tiles, Inter | dashboards and weekly numbers |

Set `theme:` in the YAML or pass `--theme`. Fonts fall back to system fonts unless
`--webfonts` is given.

## Schema

```yaml
title: 必須の文字列
kicker: Code Audit        # 任意。タイトル上の小見出し
subtitle: 任意
date: 2026-12-03          # 任意
theme: enterprise         # 任意。enterprise | clean | bento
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
      - image: {path: images/a.png, caption: 説明}
      - images: [{path: images/b.png, caption: 説明}, images/c.png]
footer: 任意
```

The script adds the rest: a side table of contents, numbered sections, status
words in table cells (OK, 済, 完了, 要確認, 一部, 中, 未実装, NG, 高, 低 …) as
coloured badges, right-aligned number columns, tables that become one card per row
on phones, line numbers in code, click-to-zoom images, and print styles. Write
plain status words; do not add markup for them.

A full example is in [examples/sample.report.yaml](./examples/sample.report.yaml).
Change the look in [templates/](./templates/) (`base.css` for layout,
`themes/<name>.css` for colours and fonts), never per report.
