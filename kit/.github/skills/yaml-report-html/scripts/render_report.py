#!/usr/bin/env python3
"""Render a report YAML file into one self-contained HTML page.

The model writes only the YAML (content). This script owns the layout, so the
model never spends output tokens on HTML/CSS and the look stays identical
between runs and between models.

Usage:
    python3 render_report.py REPORT.yaml [-o OUT.html] [--theme enterprise|clean|bento]
                             [--embed-images] [--webfonts] [--check]

    --theme          page design (default: the YAML's `theme`, else enterprise).
    --check          validate only (no HTML written). Prints "OK" or short errors.
    --embed-images   inline images as data: URIs (one portable file).
    --webfonts       load the theme's fonts from Google Fonts (off by default:
                     the page then works offline and sends no request).
    -o               output path (default: REPORT.html next to the YAML).

Readability features added by the script (nothing extra for the model to write):
    side table of contents with the current section highlighted, numbered
    sections, key-point cards, status words in table cells shown as coloured
    badges, numeric columns right-aligned, zebra rows and sticky table headers,
    KPI deltas, coloured callouts, code with line numbers and highlighted lines,
    click-to-zoom images, half-width sections side by side, print styles, and
    dependency / flow diagrams laid out automatically from nodes and edges.

Output is deliberately short: one line on success, one line per problem on
failure (exit code 1), so feeding it back to the model costs few tokens.

Requires PyYAML (pip install pyyaml). Python 3.9+.
"""
from __future__ import annotations

import argparse
import base64
import html
import mimetypes
import os
import re
import sys
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover - environment dependent
    print("ERROR: PyYAML is required: pip install pyyaml", file=sys.stderr)
    sys.exit(2)

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import charts  # noqa: E402
import diagram  # noqa: E402  (bundled next to this script)

WARNINGS: list[str] = []
TPL_DIR = HERE.parent / "templates"
THEMES = ("enterprise", "midnight", "daylight", "clean", "bento")
DEFAULT_THEME = "enterprise"
WEBFONTS = {
    "enterprise": "family=IBM+Plex+Sans:wght@400;500;600;700&family=IBM+Plex+Sans+JP:wght@400;600;700&family=IBM+Plex+Mono:wght@400;500",
    "midnight": "family=IBM+Plex+Sans:wght@400;500;600;700&family=IBM+Plex+Sans+JP:wght@400;600;700&family=IBM+Plex+Mono:wght@400;500",
    "daylight": "family=IBM+Plex+Sans:wght@400;500;600;700&family=IBM+Plex+Sans+JP:wght@400;600;700&family=IBM+Plex+Mono:wght@400;500",
    "clean": "family=Roboto:wght@400;500;700&family=Poppins:wght@500;600;700&family=Inconsolata:wght@400;500",
    "bento": "family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500",
}

CALLOUTS = {"note": "info", "warning": "warn", "danger": "danger", "success": "ok"}
CALLOUT_ICON = {"info": "i", "warn": "!", "danger": "!", "ok": "✓"}
BLOCK_KEYS = {"text", "list", "table", "image", "images", "code", "kpis", "diagram", "sequence", "timeline", *CALLOUTS}
SECTION_KEYS = {"heading", "sub", "width", "blocks"}
TOP_KEYS = {"title", "kicker", "subtitle", "date", "summary", "points", "theme", "sections", "footer"}

# Table cells whose whole text is one of these words become coloured badges.
STATUS = {
    "ok": {"ok", "done", "pass", "passed", "yes", "済", "完了", "対応済", "対応済み", "合格", "良好", "正常", "成功", "◯", "○"},
    "warn": {"warn", "warning", "todo", "wip", "pending", "要確認", "確認中", "注意", "保留", "一部", "中", "未確認", "対応中", "△"},
    "danger": {"ng", "fail", "failed", "error", "要対応", "未対応", "未実装", "重大", "高", "失敗", "異常", "×", "✕"},
    "info": {"info", "低", "参考", "新規", "new"},
}
STATUS_OF = {w: k for k, words in STATUS.items() for w in words}
NUM_RE = re.compile(r"^[+\-−]?[\d,]+(\.\d+)?\s*(%|件|行|個|ms|s|KB|MB|GB|円|ドル|\$)?$|^[$¥][\d,]+(\.\d+)?$")


# ---------------------------------------------------------------- validation
def validate(doc: object, base: Path) -> list[str]:
    errs: list[str] = []
    if not isinstance(doc, dict):
        return ["root: must be a mapping"]
    for k in doc:
        if k not in TOP_KEYS:
            errs.append(f"root.{k}: unknown key (allowed: {', '.join(sorted(TOP_KEYS))})")
    if not isinstance(doc.get("title"), str) or not doc.get("title", "").strip():
        errs.append("root.title: required string")
    if "theme" in doc and doc["theme"] not in THEMES:
        errs.append(f"root.theme: one of {', '.join(THEMES)}")
    if "points" in doc and not (isinstance(doc["points"], list) and all(isinstance(x, (str, int, float)) for x in doc["points"])):
        errs.append("root.points: list of short strings")
    secs = doc.get("sections")
    if not isinstance(secs, list) or not secs:
        errs.append("root.sections: required non-empty list")
        return errs
    for i, sec in enumerate(secs, 1):
        p = f"sections[{i}]"
        if not isinstance(sec, dict):
            errs.append(f"{p}: must be a mapping")
            continue
        for k in sec:
            if k not in SECTION_KEYS:
                errs.append(f"{p}.{k}: unknown key (allowed: {', '.join(sorted(SECTION_KEYS))})")
        if not isinstance(sec.get("heading"), str):
            errs.append(f"{p}.heading: required string")
        if sec.get("width", "full") not in ("full", "half"):
            errs.append(f"{p}.width: full or half")
        blocks = sec.get("blocks")
        if not isinstance(blocks, list) or not blocks:
            errs.append(f"{p}.blocks: required non-empty list")
            continue
        for j, blk in enumerate(blocks, 1):
            errs.extend(_validate_block(blk, f"{p}.blocks[{j}]", base))
    return errs


def _validate_block(blk: object, p: str, base: Path) -> list[str]:
    if not isinstance(blk, dict) or len(blk) != 1:
        return [f"{p}: each block is a one-key mapping ({', '.join(sorted(BLOCK_KEYS))})"]
    (kind, val), = blk.items()
    if kind not in BLOCK_KEYS:
        return [f"{p}: unknown block '{kind}'"]
    errs: list[str] = []
    if (kind == "text" or kind in CALLOUTS) and not isinstance(val, str):
        errs.append(f"{p}.{kind}: must be a string")
    elif kind == "list" and not (isinstance(val, list) and all(isinstance(x, (str, int, float)) for x in val)):
        errs.append(f"{p}.list: must be a list of strings")
    elif kind == "table":
        if not isinstance(val, dict) or not isinstance(val.get("rows"), list):
            errs.append(f"{p}.table: needs rows (and optional head, highlight)")
        else:
            width = len(val["head"]) if isinstance(val.get("head"), list) else None
            for r, row in enumerate(val["rows"], 1):
                if not isinstance(row, list):
                    errs.append(f"{p}.table.rows[{r}]: must be a list")
                elif width is not None and len(row) != width:
                    errs.append(f"{p}.table.rows[{r}]: {len(row)} cells, head has {width}")
            hl = val.get("highlight", [])
            if not (isinstance(hl, list) and all(isinstance(n, int) and 1 <= n <= len(val["rows"]) for n in hl)):
                errs.append(f"{p}.table.highlight: list of 1-based row numbers")
    elif kind == "code":
        if not isinstance(val, dict) or not isinstance(val.get("text"), str):
            errs.append(f"{p}.code: needs text (and optional lang, title, highlight)")
        elif not all(isinstance(n, int) for n in val.get("highlight", [])):
            errs.append(f"{p}.code.highlight: list of line numbers")
    elif kind == "kpis":
        if not isinstance(val, list) or not all(isinstance(x, dict) and "value" in x and "label" in x for x in val):
            errs.append(f"{p}.kpis: list of {{value, label, delta?, tone?}}")
        elif any(x.get("tone", "neutral") not in ("good", "bad", "neutral") for x in val):
            errs.append(f"{p}.kpis.tone: good, bad or neutral")
    elif kind in ("diagram", "sequence", "timeline"):
        fn = {"diagram": diagram.validate, "sequence": charts.validate_sequence, "timeline": charts.validate_timeline}[kind]
        e, w = fn(val, f"{p}.{kind}")
        errs.extend(e)
        WARNINGS.extend(w)
    elif kind in ("image", "images"):
        items = [val] if kind == "image" else val
        if not isinstance(items, list):
            errs.append(f"{p}.images: must be a list")
        else:
            for n, it in enumerate(items, 1):
                path = it.get("path") if isinstance(it, dict) else it
                if not isinstance(path, str):
                    errs.append(f"{p}.{kind}[{n}]: needs path")
                elif not re.match(r"^https?://", path) and not (base / path).is_file():
                    errs.append(f"{p}.{kind}[{n}]: file not found: {path}")
    return errs


# ---------------------------------------------------------------- rendering
def inline(text: object) -> str:
    """Escape, then allow **bold**, `code`, [label](https://url) and [[ok|warn|danger|info:badge]]."""
    s = html.escape(str(text))
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"\[\[(ok|warn|danger|info):([^\]]+)\]\]", r'<span class="b \1">\2</span>', s)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', s)
    return s


def paragraphs(text: str) -> str:
    return "".join(f"<p>{inline(p).replace(chr(10), '<br>')}</p>" for p in re.split(r"\n\s*\n", text.strip()) if p)


def cell(value: object) -> tuple[str, bool]:
    """Return (html, is_number) for one table cell."""
    raw = str(value).strip()
    status = STATUS_OF.get(raw.lower()) or STATUS_OF.get(raw)
    if status:
        return f'<span class="b {status}">{html.escape(raw)}</span>', False
    return inline(raw), bool(NUM_RE.match(raw))


def image_src(path: str, base: Path, embed: bool, out_dir: Path) -> str:
    if re.match(r"^https?://", path):
        return path
    f = (base / path).resolve()
    if embed:
        mime = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        return f"data:{mime};base64," + base64.b64encode(f.read_bytes()).decode()
    try:
        return Path(os.path.relpath(f, out_dir)).as_posix()
    except ValueError:
        return f.as_uri()


def render_table(val: dict) -> str:
    head, rows = val.get("head"), val["rows"]
    hl = set(val.get("highlight", []))
    cells = [[cell(c) for c in r] for r in rows]
    ncol = max((len(r) for r in rows), default=0)
    numeric = [bool(rows) and all(len(r) > i and (cells[k][i][1] or str(r[i]).strip() in ("", "-", "—"))
                                  for k, r in enumerate(rows)) and any(len(r) > i and cells[k][i][1] for k, r in enumerate(rows))
               for i in range(ncol)]
    h = ""
    if head:
        h = "<thead><tr>" + "".join(
            f'<th{" class=num" if i < ncol and numeric[i] else ""} scope="col">{inline(c)}</th>' for i, c in enumerate(head)) + "</tr></thead>"
    labels = [html.escape(str(c)) for c in head] if head else []
    body = "".join(
        f'<tr{" class=hl" if n in hl else ""}>' + "".join(
            f'<td{" class=num" if numeric[i] else ""}{f" data-label={chr(34)}{labels[i]}{chr(34)}" if i < len(labels) else ""}>{c[0]}</td>'
            for i, c in enumerate(cr)) + "</tr>"
        for n, cr in enumerate(cells, 1))
    stack = " stack" if head else ""
    return f'<div class="tw{stack}" tabindex="0"><table>{h}<tbody>{body}</tbody></table></div>'


def render_code(val: dict) -> str:
    lines = val["text"].rstrip("\n").split("\n")
    hl = set(val.get("highlight", []))
    body = "".join(f'<span class="ln{" hl" if n in hl else ""}" data-n="{n}">{html.escape(l) or " "}</span>'
                   for n, l in enumerate(lines, 1))
    title = html.escape(str(val.get("title", "")))
    lang = html.escape(str(val.get("lang", "")))
    cap = f"<figcaption><span>{title}</span><span>{lang}</span></figcaption>" if title or lang else ""
    return f'<figure class="code">{cap}<pre><code>{body}</code></pre></figure>'


def render_block(blk: dict, base: Path, embed: bool, out_dir: Path) -> str:
    (kind, val), = blk.items()
    if kind == "text":
        return paragraphs(val)
    if kind in CALLOUTS:
        tone = CALLOUTS[kind]
        return f'<div class="call {tone}" role="note"><span class="i" aria-hidden="true">{CALLOUT_ICON[tone]}</span><div>{paragraphs(val)}</div></div>'
    if kind == "list":
        return "<ul>" + "".join(f"<li>{inline(x)}</li>" for x in val) + "</ul>"
    if kind == "table":
        return render_table(val)
    if kind == "code":
        return render_code(val)
    if kind == "diagram":
        return diagram.render(val, inline)
    if kind == "sequence":
        return charts.render_sequence(val, inline)
    if kind == "timeline":
        return charts.render_timeline(val, inline)
    if kind == "kpis":
        tiles = []
        for k in val:
            d = ""
            if k.get("delta") is not None:
                tone = k.get("tone", "neutral")
                d = f'<span class="d {tone if tone != "neutral" else ""}">{inline(k["delta"])}</span>'
            tiles.append(f'<div class="kpi"><div class="v">{inline(k["value"])}</div><div class="l">{inline(k["label"])}</div>{d}</div>')
        return '<div class="kpis">' + "".join(tiles) + "</div>"
    items = [val] if kind == "image" else val
    figs = []
    for it in items:
        path = it["path"] if isinstance(it, dict) else it
        cap = it.get("caption", "") if isinstance(it, dict) else ""
        alt = html.escape(cap or Path(path).name)
        src = image_src(path, base, embed, out_dir)
        figs.append(f'<figure><button type="button" aria-label="拡大: {alt}"><img src="{html.escape(src)}" alt="{alt}" loading="lazy"></button>'
                    + (f"<figcaption>{inline(cap)}</figcaption>" if cap else "") + "</figure>")
    return f'<div class="gallery">{"".join(figs)}</div>'


def render(doc: dict, base: Path, embed: bool, out_dir: Path, theme: str, webfonts: bool) -> str:
    toc, mtoc, body = [], [], []
    for i, sec in enumerate(doc["sections"], 1):
        sid, num = f"s{i}", f"{i:02d}"
        toc.append(f'<li><a href="#{sid}"><span class="n">{num}</span>{inline(sec["heading"])}</a></li>')
        mtoc.append(f'<li><a href="#{sid}">{inline(sec["heading"])}</a></li>')
        sub = f'<p class="sec-sub">{inline(sec["sub"])}</p>' if sec.get("sub") else ""
        blocks = "".join(render_block(b, base, embed, out_dir) for b in sec["blocks"])
        half = " half" if sec.get("width") == "half" else ""
        body.append(f'<section class="sec{half}" id="{sid}" aria-labelledby="{sid}h">'
                    f'<div class="sec-h"><span class="n">{num}</span><h2 id="{sid}h">{inline(sec["heading"])}</h2></div>{sub}{blocks}</section>')
    meta = "".join(f"<span>{inline(x)}</span>" for x in (doc.get("subtitle"), doc.get("date")) if x)
    points = doc.get("points") or []
    css = (TPL_DIR / "base.css").read_text(encoding="utf-8") + "\n" + (TPL_DIR / "themes" / f"{theme}.css").read_text(encoding="utf-8")
    fonts = ""
    if webfonts:
        fonts = ('<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
                 f'<link rel="stylesheet" href="https://fonts.googleapis.com/css2?{WEBFONTS[theme]}&display=swap">')
    values = {
        "THEME": theme,
        "TITLE": html.escape(doc["title"]),
        "KICKER": f'<div class="kicker">{inline(doc["kicker"])}</div>' if doc.get("kicker") else "",
        "META": meta,
        "SUMMARY": f'<div class="summary">{paragraphs(doc["summary"])}</div>' if doc.get("summary") else "",
        "POINTS": '<ol class="points">' + "".join(f"<li>{inline(p)}</li>" for p in points) + "</ol>" if points else "",
        "TOC": "".join(toc),
        "MTOC": "".join(mtoc),
        "BODY": "".join(body),
        "FOOTER": inline(doc.get("footer", "")),
        "CSS": css,
        "FONTS": fonts,
    }
    page = (TPL_DIR / "report.html").read_text(encoding="utf-8")
    return re.sub(r"\{\{(\w+)\}\}", lambda m: values.get(m.group(1), ""), page)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("yaml")
    ap.add_argument("-o", "--out")
    ap.add_argument("--theme", choices=THEMES)
    ap.add_argument("--embed-images", action="store_true")
    ap.add_argument("--webfonts", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)

    src = Path(a.yaml).resolve()
    if not src.is_file():
        print(f"ERROR: not found: {a.yaml}")
        return 1
    try:
        doc = yaml.safe_load(src.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f" line {mark.line + 1}" if mark else ""
        print(f"ERROR: YAML syntax{where}: {getattr(e, 'problem', e)}")
        return 1
    errs = validate(doc, src.parent)
    if errs:
        for e in errs[:20]:
            print(f"ERROR: {e}")
        if len(errs) > 20:
            print(f"ERROR: ... {len(errs) - 20} more")
        return 1
    theme = a.theme or doc.get("theme") or DEFAULT_THEME
    if a.check:
        print(f"OK: {src.name} ({len(doc['sections'])} sections, theme {theme})")
        for w in WARNINGS:
            print(f"WARN: {w}")
        return 0
    out = Path(a.out).resolve() if a.out else src.with_suffix(".html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(doc, src.parent, a.embed_images, out.parent, theme, a.webfonts), encoding="utf-8")
    print(f"OK: wrote {out} ({out.stat().st_size // 1024} KB, theme {theme})")
    for w in WARNINGS:
        print(f"WARN: {w}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
