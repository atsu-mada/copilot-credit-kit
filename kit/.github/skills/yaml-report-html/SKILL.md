---
name: yaml-report-html
description: Turn analysis results into an HTML report by writing only a small YAML file and running a bundled script that renders the HTML. Use whenever a report, summary page, comparison page, or any HTML document must be produced from investigation or analysis results. Never write the HTML by hand.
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

## Schema

```yaml
title: 必須の文字列
subtitle: 任意
date: 2026-12-03          # 任意
summary: |                # 任意。冒頭の要約（2〜4文）
  ...
sections:                 # 必須
  - heading: 見出し
    blocks:               # 各ブロックは1キーのマッピング
      - text: 段落。空行で段落を分ける。**太字** `code` [リンク](https://example.com)
      - note: 注意書き
      - list: [項目1, 項目2]
      - table: {head: [列1, 列2], rows: [[a, b], [c, d]]}
      - kpis: [{value: 42, label: ファイル数}]
      - code: {lang: python, text: "print('hi')"}
      - image: {path: images/a.png, caption: 説明}
      - images: [{path: images/b.png, caption: 説明}, images/c.png]
footer: 任意
```

A full example is in [examples/sample.report.yaml](./examples/sample.report.yaml).
The page design lives in [templates/report.html](./templates/report.html); change
the look there, never per report.
