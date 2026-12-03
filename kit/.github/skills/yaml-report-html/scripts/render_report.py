#!/usr/bin/env python3
"""Render a report YAML file into one self-contained HTML page.

The model writes only the YAML (content). This script owns the layout, so the
model never spends output tokens on HTML/CSS and the look stays identical
between runs and between models.

Usage:
    python3 render_report.py REPORT.yaml [-o OUT.html] [--embed-images] [--check]

    --check          validate only (no HTML written). Prints "OK" or short errors.
    --embed-images   inline images as data: URIs (one portable file).
    -o               output path (default: REPORT.html next to the YAML).

Output is deliberately short: one line on success, one line per problem on
failure (exit code 1), so feeding it back to the model costs few tokens.

Requires PyYAML (pip install pyyaml). Python 3.9+.
"""
from __future__ import annotations

import argparse
import base64
import html
import mimetypes
import re
import sys
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover - environment dependent
    print("ERROR: PyYAML is required: pip install pyyaml", file=sys.stderr)
    sys.exit(2)

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE.parent / "templates" / "report.html"

BLOCK_KEYS = {"text", "list", "table", "image", "images", "code", "note", "kpis"}
SECTION_KEYS = {"heading", "blocks"}
TOP_KEYS = {"title", "subtitle", "date", "summary", "sections", "footer"}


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
                errs.append(f"{p}.{k}: unknown key (allowed: heading, blocks)")
        if not isinstance(sec.get("heading"), str):
            errs.append(f"{p}.heading: required string")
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
    if kind in ("text", "note") and not isinstance(val, str):
        errs.append(f"{p}.{kind}: must be a string")
    elif kind == "list" and not (isinstance(val, list) and all(isinstance(x, (str, int, float)) for x in val)):
        errs.append(f"{p}.list: must be a list of strings")
    elif kind == "table":
        if not isinstance(val, dict) or not isinstance(val.get("rows"), list):
            errs.append(f"{p}.table: needs rows (and optional head)")
        else:
            width = len(val["head"]) if isinstance(val.get("head"), list) else None
            for r, row in enumerate(val["rows"], 1):
                if not isinstance(row, list):
                    errs.append(f"{p}.table.rows[{r}]: must be a list")
                elif width is not None and len(row) != width:
                    errs.append(f"{p}.table.rows[{r}]: {len(row)} cells, head has {width}")
    elif kind == "code":
        if not isinstance(val, dict) or not isinstance(val.get("text"), str):
            errs.append(f"{p}.code: needs text (and optional lang)")
    elif kind == "kpis":
        if not isinstance(val, list) or not all(isinstance(x, dict) and "value" in x and "label" in x for x in val):
            errs.append(f"{p}.kpis: list of {{value, label}}")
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
def inline(text: str) -> str:
    """Escape, then allow **bold**, `code` and [label](https://url)."""
    s = html.escape(str(text))
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', s)
    return s


def paragraphs(text: str) -> str:
    return "".join(f"<p>{inline(p).replace(chr(10), '<br>')}</p>" for p in re.split(r"\n\s*\n", text.strip()) if p)


def image_src(path: str, base: Path, embed: bool, out_dir: Path) -> str:
    if re.match(r"^https?://", path):
        return path
    f = (base / path).resolve()
    if embed:
        mime = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        return f"data:{mime};base64," + base64.b64encode(f.read_bytes()).decode()
    try:
        return Path(_relpath(f, out_dir)).as_posix()
    except ValueError:
        return f.as_uri()


def _relpath(target: Path, start: Path) -> str:
    import os
    return os.path.relpath(target, start)


def render_block(blk: dict, base: Path, embed: bool, out_dir: Path) -> str:
    (kind, val), = blk.items()
    if kind == "text":
        return paragraphs(val)
    if kind == "note":
        return f'<div class="note">{paragraphs(val)}</div>'
    if kind == "list":
        return "<ul>" + "".join(f"<li>{inline(x)}</li>" for x in val) + "</ul>"
    if kind == "table":
        head = val.get("head")
        h = "<thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in head) + "</tr></thead>" if head else ""
        rows = "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in val["rows"])
        return f'<div class="table-wrap"><table>{h}<tbody>{rows}</tbody></table></div>'
    if kind == "code":
        lang = html.escape(str(val.get("lang", "")))
        return f'<pre data-lang="{lang}"><code>{html.escape(val["text"])}</code></pre>'
    if kind == "kpis":
        return '<div class="kpis">' + "".join(
            f'<div class="kpi"><div class="v">{inline(k["value"])}</div><div class="l">{inline(k["label"])}</div></div>'
            for k in val) + "</div>"
    items = [val] if kind == "image" else val
    figs = []
    for it in items:
        path = it["path"] if isinstance(it, dict) else it
        cap = it.get("caption", "") if isinstance(it, dict) else ""
        alt = html.escape(cap or Path(path).name)
        src = image_src(path, base, embed, out_dir)
        figs.append(f'<figure><img src="{html.escape(src)}" alt="{alt}" loading="lazy">'
                    + (f"<figcaption>{inline(cap)}</figcaption>" if cap else "") + "</figure>")
    return f'<div class="gallery">{"".join(figs)}</div>'


def render(doc: dict, base: Path, embed: bool, out_dir: Path) -> str:
    toc, body = [], []
    for i, sec in enumerate(doc["sections"], 1):
        sid = f"s{i}"
        toc.append(f'<li><a href="#{sid}">{inline(sec["heading"])}</a></li>')
        blocks = "".join(render_block(b, base, embed, out_dir) for b in sec["blocks"])
        body.append(f'<section id="{sid}"><h2>{inline(sec["heading"])}</h2>{blocks}</section>')
    meta = " · ".join(inline(x) for x in (doc.get("subtitle"), doc.get("date")) if x)
    page = TEMPLATE.read_text(encoding="utf-8")
    values = {
        "TITLE": html.escape(doc["title"]),
        "META": meta,
        "SUMMARY": f'<div class="summary">{paragraphs(doc["summary"])}</div>' if doc.get("summary") else "",
        "TOC": "".join(toc),
        "BODY": "".join(body),
        "FOOTER": inline(doc.get("footer", "")),
    }
    return re.sub(r"\{\{(\w+)\}\}", lambda m: values.get(m.group(1), ""), page)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("yaml")
    ap.add_argument("-o", "--out")
    ap.add_argument("--embed-images", action="store_true")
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
    if a.check:
        print(f"OK: {src.name} ({len(doc['sections'])} sections)")
        return 0
    out = Path(a.out).resolve() if a.out else src.with_suffix(".html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(doc, src.parent, a.embed_images, out.parent), encoding="utf-8")
    print(f"OK: wrote {out} ({out.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
