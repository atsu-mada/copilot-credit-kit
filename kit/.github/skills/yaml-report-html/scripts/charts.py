"""Sequence diagrams and timelines (Gantt) drawn as inline SVG from short YAML.

sequence: participants in columns, messages top to bottom, numbered; replies
          dashed; self calls as small loops; notes spanning columns.
timeline: tasks as bars on a date axis grouped into lanes, milestones as
          diamonds, optional progress fill and a "today" line.

Both use the page theme's CSS variables and add a text version of the content.
Standard library only.
"""
from __future__ import annotations

import datetime as dt
import html
import re

from diagram import TONES, _text_w  # shared helpers

MSG_RE = re.compile(r"^\s*(.+?)\s*(-->|->)\s*(.+?)\s*(?::\s*(.+))?$")


def _esc(s) -> str:
    return html.escape(str(s))


def _figure(svg: str, val: dict, esc_inline, rows: list[str], legend: list[tuple[str, str]]) -> str:
    leg = ""
    if legend:
        leg = '<div class="dg-legend">' + "".join(f"<span>{sw}{esc_inline(t)}</span>" for sw, t in legend) + "</div>"
    cap = f'<figcaption>{esc_inline(val["caption"])}</figcaption>' if val.get("caption") else ""
    alt = (f'<details class="dg-alt"><summary>図の内容をテキストで見る</summary><ol>{"".join(f"<li>{r}</li>" for r in rows)}</ol></details>'
           if rows else "")
    return f'<figure class="dg"><div class="dg-scroll">{svg}</div>{leg}{cap}{alt}</figure>'


def _legend_from(val: dict) -> list[tuple[str, str]]:
    out = []
    for k, v in (val.get("legend") or {}).items():
        if k in TONES:
            out.append((f'<i class="sw node t-{k}"></i>', v))
        elif k in ("dashed", "reply"):
            out.append(('<i class="sw line dashed"></i>', v))
        elif k == "milestone":
            out.append(('<i class="sw ms"></i>', v))
        else:
            out.append(('<i class="sw line"></i>', v))
    return out


def _svg(x0, y0, vw, vh, label, body) -> str:
    markers = "".join(
        f'<marker id="sq-arrow-{t}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        f'<path d="M0,0 L10,5 L0,10 z" class="arrow t-{t}"/></marker>' for t in ("base", *TONES))
    return (f'<svg class="dg-svg" viewBox="{x0:.0f} {y0:.0f} {vw:.0f} {vh:.0f}" width="{vw:.0f}" role="img" aria-label="{_esc(label)}" '
            f'style="max-width:100%;height:auto;min-width:{min(vw, max(560, vw * 0.75)):.0f}px"><defs>{markers}</defs>{body}</svg>')


# ================================================================= sequence
def _seq_norm(val: dict):
    errs: list[str] = []
    parts: list[tuple[str, str]] = []
    seen = set()

    def add(pid, label=None):
        if pid not in seen:
            seen.add(pid)
            parts.append((pid, str(label if label is not None else pid)))
    declared = isinstance(val.get("participants"), list)
    for n, p in enumerate(val.get("participants") or [], 1):
        if isinstance(p, (str, int)):
            add(str(p))
        elif isinstance(p, dict) and p.get("id"):
            add(str(p["id"]), p.get("label"))
        else:
            errs.append(f"participants[{n}]: a name or {{id, label}}")
    steps: list[dict] = []
    for n, m in enumerate(val.get("messages") or [], 1):
        if isinstance(m, dict) and len(m) == 1 and re.search(r"-?->", str(next(iter(m)))):
            (k, v), = m.items()
            m = f"{k}: {v}" if v is not None else str(k)
        if isinstance(m, str):
            g = MSG_RE.match(m)
            if not g:
                errs.append(f"messages[{n}]: write 'a -> b: text' (reply: 'a --> b: text')")
                continue
            m = {"from": g.group(1), "to": g.group(3), "label": g.group(4), "reply": g.group(2) == "-->"}
        if not isinstance(m, dict):
            errs.append(f"messages[{n}]: a string or mapping")
            continue
        if "note" in m:
            over = m.get("over") or []
            over = [over] if isinstance(over, str) else [str(o) for o in over]
            steps.append({"note": str(m["note"]), "over": over})
            continue
        if "from" not in m or "to" not in m:
            errs.append(f"messages[{n}]: needs from and to")
            continue
        if m.get("tone") and m["tone"] not in TONES:
            errs.append(f"messages[{n}].tone: one of {', '.join(TONES)}")
        st = {"from": str(m["from"]), "to": str(m["to"]), "label": m.get("label"),
              "reply": bool(m.get("reply")) or m.get("style") == "dashed", "tone": m.get("tone")}
        steps.append(st)
    for n, st in enumerate(steps, 1):
        ends = st.get("over", []) if "note" in st else [st["from"], st["to"]]
        for e in ends:
            if e not in seen:
                if declared:
                    errs.append(f"messages[{n}]: unknown participant '{e}' (add it to participants)")
                else:
                    add(e)
    return parts, steps, errs


def validate_sequence(val, p):
    if not isinstance(val, dict) or not val.get("messages"):
        return [f"{p}: needs messages"], []
    parts, steps, errs = _seq_norm(val)
    warns = []
    if len(parts) > 6:
        warns.append(f"{p}: {len(parts)} participants; sequences read best with 6 or fewer")
    if len(steps) > 16:
        warns.append(f"{p}: {len(steps)} messages; split long sequences into phases")
    return [f"{p}.{e}" for e in errs], warns


def render_sequence(val: dict, esc_inline) -> str:
    parts, steps, _ = _seq_norm(val)
    colw = max(150, min(240, max(_text_w(l, 14) for _, l in parts) + 48))
    longest = max((_text_w(str(s.get("label") or ""), 12) for s in steps if "note" not in s), default=0)
    gap = max(colw, min(longest + 56, 320))
    x = {pid: i * gap for i, (pid, _) in enumerate(parts)}
    head_h, row = 40, 46
    body, rows = [], []
    y = head_h + 30
    num = 0
    for st in steps:
        if "note" in st:
            xs = [x[o] for o in st["over"]] or [0]
            a, b = min(xs) - colw / 2 + 12, max(xs) + colw / 2 - 12
            body.append(f'<g class="sq-note"><rect x="{a:.1f}" y="{y - 14:.1f}" width="{b - a:.1f}" height="28" rx="6"/>'
                        f'<text x="{(a + b) / 2:.1f}" y="{y + 4:.1f}">{_esc(st["note"])}</text></g>')
            rows.append(f"（メモ）{_esc(st['note'])}")
            y += row
            continue
        num += 1
        cls = "edge" + (" dashed" if st["reply"] else "") + (f" t-{st['tone']}" if st["tone"] else "")
        mk = f"url(#sq-arrow-{st['tone'] or 'base'})"
        x1, x2 = x[st["from"]], x[st["to"]]
        lab = _esc(st["label"]) if st["label"] else ""
        if x1 == x2:  # self call
            body.append(f'<path class="{cls}" d="M{x1:.1f},{y:.1f} h40 v18 h-38" marker-end="{mk}"/>')
            if lab:
                body.append(f'<text class="sq-lbl self" x="{x1 + 50:.1f}" y="{y + 13:.1f}">{lab}</text>')
            ny = y + 18
        else:
            end = x2 - 3 if x2 > x1 else x2 + 3
            body.append(f'<path class="{cls}" d="M{x1:.1f},{y:.1f} L{end:.1f},{y:.1f}" marker-end="{mk}"/>')
            if lab:
                body.append(f'<text class="sq-lbl" x="{(x1 + x2) / 2:.1f}" y="{y - 8:.1f}">{lab}</text>')
            ny = y
        body.append(f'<g class="sq-num"><circle cx="{x1:.1f}" cy="{y:.1f}" r="9"/><text x="{x1:.1f}" y="{y + 4:.1f}">{num}</text></g>')
        name = dict(parts)
        rows.append(f"{_esc(name[st['from']])} → {_esc(name[st['to']])}" + (f"：{lab}" if lab else "") + ("（応答）" if st["reply"] else ""))
        y = ny + row
    end_y = y - row / 2
    heads = []
    for pid, label in parts:
        cx = x[pid]
        heads.append(f'<line class="sq-life" x1="{cx:.1f}" y1="{head_h:.1f}" x2="{cx:.1f}" y2="{end_y:.1f}"/>')
        for hy in (0, end_y):
            heads.append(f'<g class="node"><rect x="{cx - colw / 2 + 8:.1f}" y="{hy:.1f}" width="{colw - 16:.1f}" height="{head_h:.1f}" rx="8"/><rect class="bar" x="{cx - colw / 2 + 8:.1f}" y="{hy:.1f}" width="4" height="{head_h:.1f}" rx="2"/>'
                         f'<text class="lbl" x="{cx:.1f}" y="{hy + 25:.1f}">{_esc(label)}</text></g>')
    x0 = -colw / 2 - 8
    vw = (len(parts) - 1) * gap + colw + 16 + (60 if any(s.get("from") == s.get("to") for s in steps if "note" not in s) else 0)
    vh = end_y + head_h + 12
    svg = _svg(x0, -8, vw, vh + 8, val.get("caption") or "シーケンス図", "".join(heads) + "".join(body))
    legend = _legend_from(val)
    return _figure(svg, val, esc_inline, rows, legend)


# ================================================================= timeline
def _date(v):
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    return dt.date.fromisoformat(str(v))


def _tl_norm(val: dict):
    errs, tasks = [], []
    for n, t in enumerate(val.get("tasks") or [], 1):
        if not isinstance(t, dict) or not t.get("label"):
            errs.append(f"tasks[{n}]: needs label and start/end (or date: for a milestone)")
            continue
        try:
            # milestone: `date:` (YAML 1.1 reads a bare `on:` key as true, so accept that too)
            when = next((t[k] for k in ("date", "on", True) if k in t), None)
            if when is not None:
                s = e = _date(when)
                ms = True
            else:
                s, e, ms = _date(t["start"]), _date(t["end"]), False
        except (KeyError, ValueError, TypeError):
            errs.append(f"tasks[{n}]: dates must be YYYY-MM-DD (start and end, or date)")
            continue
        if e < s:
            errs.append(f"tasks[{n}]: end is before start")
            continue
        if t.get("tone") and t["tone"] not in TONES:
            errs.append(f"tasks[{n}].tone: one of {', '.join(TONES)}")
        pr = t.get("progress")
        if pr is not None and not (isinstance(pr, (int, float)) and 0 <= pr <= 100):
            errs.append(f"tasks[{n}].progress: 0-100")
            pr = None
        tasks.append({"label": str(t["label"]), "s": s, "e": e, "ms": ms, "tone": t.get("tone"),
                      "group": t.get("group"), "progress": pr})
    return tasks, errs


def validate_timeline(val, p):
    if not isinstance(val, dict) or not val.get("tasks"):
        return [f"{p}: needs tasks"], []
    tasks, errs = _tl_norm(val)
    for k in ("start", "end", "today"):
        if val.get(k) is not None:
            try:
                _date(val[k])
            except (ValueError, TypeError):
                errs.append(f"{k}: YYYY-MM-DD")
    warns = [f"{p}: {len(tasks)} rows; timelines read best with 12 or fewer"] if len(tasks) > 15 else []
    return [f"{p}.{e}" for e in errs], warns


def render_timeline(val: dict, esc_inline) -> str:
    tasks, _ = _tl_norm(val)
    start = _date(val["start"]) if val.get("start") else min(t["s"] for t in tasks)
    end = _date(val["end"]) if val.get("end") else max(t["e"] for t in tasks)
    span = max((end - start).days + 1, 1)
    unit = "day" if span <= 21 else "week" if span <= 120 else "month"
    label_w = min(max(max(_text_w(t["label"], 14) for t in tasks) + 28, 120), 240)
    chart_w = 760
    px = chart_w / span
    X = lambda d: label_w + (d - start).days * px
    row, head = 34, 36
    # rows with group headers
    order, groups = [], []
    for t in tasks:
        if t["group"] not in groups:
            groups.append(t["group"])
    for g in groups:
        if g is not None:
            order.append(("g", g))
        order += [("t", t) for t in tasks if t["group"] == g]
    total_h = head + len(order) * row + 8
    body = [f'<rect class="tl-bg" x="{label_w:.1f}" y="{head:.1f}" width="{chart_w:.1f}" height="{total_h - head - 8:.1f}"/>']
    # ticks
    d = start
    if unit == "week":
        d = start + dt.timedelta(days=(7 - start.weekday()) % 7)
    elif unit == "month":
        d = start.replace(day=1)
        if d < start:
            d = (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    while d <= end:
        xx = X(d)
        lab = f"{d.month}/{d.day}" if unit != "month" else f"{d.year}/{d.month}" if d.month == 1 or d == start.replace(day=1) else f"{d.month}月"
        body.append(f'<line class="tl-grid" x1="{xx:.1f}" y1="{head - 6:.1f}" x2="{xx:.1f}" y2="{total_h - 8:.1f}"/>'
                    f'<text class="tl-tick" x="{xx + 4:.1f}" y="{head - 12:.1f}">{lab}</text>')
        d = d + dt.timedelta(days=1 if unit == "day" else 7) if unit != "month" else (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    rows = []
    y = head
    for kind, item in order:
        if kind == "g":
            body.append(f'<text class="tl-group" x="4" y="{y + 22:.1f}">{_esc(item)}</text>'
                        f'<line class="tl-grid" x1="0" y1="{y + row - 2:.1f}" x2="{label_w + chart_w:.1f}" y2="{y + row - 2:.1f}"/>')
            y += row
            continue
        t = item
        cy = y + row / 2
        body.append(f'<text class="tl-label" x="{14 if groups != [None] else 4}" y="{cy + 5:.1f}">{_esc(t["label"])}</text>')
        tone = f" t-{t['tone']}" if t["tone"] else ""
        if t["ms"]:
            xx = X(t["s"]) + px / 2
            body.append(f'<path class="tl-ms{tone}" d="M{xx:.1f},{cy - 9:.1f} l9,9 l-9,9 l-9,-9 z"/>'
                        f'<text class="tl-date" x="{xx + 14:.1f}" y="{cy + 4:.1f}">{t["s"].month}/{t["s"].day}</text>')
            rows.append(f"{_esc(t['label'])}：{t['s'].isoformat()}（マイルストーン）")
        else:
            x1, x2 = X(t["s"]), X(t["e"]) + px
            body.append(f'<rect class="tl-bar{tone}" x="{x1:.1f}" y="{cy - 9:.1f}" width="{max(x2 - x1, 4):.1f}" height="18" rx="5"/>')
            if t["progress"] is not None:
                body.append(f'<rect class="tl-prog{tone}" x="{x1:.1f}" y="{cy - 9:.1f}" width="{max((x2 - x1) * t["progress"] / 100, 0):.1f}" height="18" rx="5"/>')
            txt = f"{t['s'].month}/{t['s'].day}–{t['e'].month}/{t['e'].day}" + (f" · {t['progress']:.0f}%" if t["progress"] is not None else "")
            inside = _text_w(txt, 11) + 16 < x2 - x1
            body.append(f'<text class="tl-date{" in" if inside else ""}" x="{(x1 + 8 if inside else x2 + 6):.1f}" y="{cy + 4:.1f}">{txt}</text>')
            rows.append(f"{_esc(t['label'])}：{t['s'].isoformat()} 〜 {t['e'].isoformat()}" + (f"（{t['progress']:.0f}%）" if t["progress"] is not None else ""))
        y += row
    if val.get("today"):
        td = _date(val["today"])
        if start <= td <= end:
            xx = X(td) + px / 2
            body.append(f'<line class="tl-today" x1="{xx:.1f}" y1="{head - 4:.1f}" x2="{xx:.1f}" y2="{total_h - 8:.1f}"/>'
                        f'<text class="tl-today-l" x="{xx:.1f}" y="{total_h + 8:.1f}">今日 {td.month}/{td.day}</text>')
    svg = _svg(-4, 0, label_w + chart_w + 90, total_h + 16, val.get("caption") or "タイムライン", "".join(body))
    legend = _legend_from(val)
    return _figure(svg, val, esc_inline, rows, legend)
