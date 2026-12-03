"""Lay out a small directed graph (dependencies, flows) and draw it as inline SVG.

The model writes only nodes and edges; this module places them (layered layout
with crossing reduction), draws curved arrows, and styles everything through the
page theme's CSS variables, so the same YAML looks right in every theme.

Readability rules built in (from the diagram rules of the awesome-design skill):
  - every node has the same size and a centred label (one anchor for siblings)
  - emphasis (tone) changes the fill and border only; at most two are advised
  - the legend is a strip outside the drawing
  - edge labels sit beside the line on a background, about 14 characters max
  - about 9 nodes per diagram; larger graphs get a warning (split, or use a table)
  - a text version of the graph is included for screen readers and copy/paste

Standard library only.
"""
from __future__ import annotations

import html
import re
import unicodedata

TONES = ("danger", "warn", "ok", "info")
EDGE_RE = re.compile(r"^\s*(.+?)\s*->\s*(.+?)\s*(?::\s*(.+))?$")
FS = 14                     # label font size
NOTE_FS = 12
PAD_X = 20
GAP = {"TB": (40, 76), "LR": (30, 48)}  # (gap between siblings, gap between layers)
SOFT_LIMIT = 12
HARD_LIMIT = 40


# ---------------------------------------------------------------- parsing
def _norm(val: dict) -> tuple[dict, list[dict], list[str]]:
    """Return (nodes by id, edges, errors)."""
    errs: list[str] = []
    nodes: dict[str, dict] = {}
    declared = isinstance(val.get("nodes"), list)
    for n, item in enumerate(val.get("nodes") or [], 1):
        if isinstance(item, (str, int)):
            item = {"id": str(item)}
        if not isinstance(item, dict) or not item.get("id"):
            errs.append(f"nodes[{n}]: a name or {{id, label?, note?, tone?, group?}}")
            continue
        nid = str(item["id"])
        if nid in nodes:
            errs.append(f"nodes[{n}]: duplicate id {nid}")
        if item.get("tone") and item["tone"] not in TONES:
            errs.append(f"nodes[{n}].tone: one of {', '.join(TONES)}")
        nodes[nid] = {"id": nid, "label": str(item.get("label", nid)), "note": item.get("note"),
                      "tone": item.get("tone"), "group": item.get("group")}
    edges: list[dict] = []
    for n, item in enumerate(val.get("edges") or [], 1):
        # YAML reads "- a -> b: label" as the mapping {"a -> b": "label"}; accept it.
        if isinstance(item, dict) and len(item) == 1 and "->" in str(next(iter(item))):
            (k, v), = item.items()
            item = f"{k}: {v}" if v is not None else str(k)
        if isinstance(item, str):
            m = EDGE_RE.match(item)
            if not m:
                errs.append(f"edges[{n}]: write 'a -> b' or 'a -> b: label'")
                continue
            item = {"from": m.group(1), "to": m.group(2), "label": m.group(3)}
        if not isinstance(item, dict) or "from" not in item or "to" not in item:
            errs.append(f"edges[{n}]: needs from and to")
            continue
        e = {"from": str(item["from"]), "to": str(item["to"]), "label": item.get("label"),
             "style": item.get("style", "solid"), "tone": item.get("tone")}
        if e["style"] not in ("solid", "dashed"):
            errs.append(f"edges[{n}].style: solid or dashed")
        if e["tone"] and e["tone"] not in TONES:
            errs.append(f"edges[{n}].tone: one of {', '.join(TONES)}")
        for end in ("from", "to"):
            if e[end] not in nodes:
                if declared:
                    errs.append(f"edges[{n}]: unknown node '{e[end]}' (add it to nodes)")
                else:
                    nodes[e[end]] = {"id": e[end], "label": e[end], "note": None, "tone": None, "group": None}
        edges.append(e)
    return nodes, edges, errs


def validate(val: object, p: str) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) for one diagram block."""
    if not isinstance(val, dict) or not (val.get("edges") or val.get("nodes")):
        return [f"{p}: needs nodes and/or edges"], []
    if val.get("direction", "TB") not in ("TB", "LR"):
        return [f"{p}.direction: TB or LR"], []
    nodes, edges, errs = _norm(val)
    errs = [f"{p}.{e}" for e in errs]
    warns: list[str] = []
    if len(nodes) > HARD_LIMIT:
        errs.append(f"{p}: {len(nodes)} nodes (max {HARD_LIMIT}); split the diagram or use a table")
    elif len(nodes) > SOFT_LIMIT:
        warns.append(f"{p}: {len(nodes)} nodes; diagrams read best with 9 or fewer - consider splitting")
    emph = sum(1 for n in nodes.values() if n["tone"])
    if emph > 2:
        warns.append(f"{p}: {emph} emphasised nodes; keep tone on at most 2")
    for e in edges:
        if e["label"] and len(str(e["label"])) > 16:
            warns.append(f"{p}: edge label '{e['label']}' is long; keep about 14 characters")
    legend = val.get("legend")
    if legend is not None and not isinstance(legend, dict):
        errs.append(f"{p}.legend: mapping such as {{danger: 意味, dashed: 意味}}")
    return errs, warns


# ---------------------------------------------------------------- layout
def _text_w(s: str, fs: float) -> float:
    return sum(fs * (1.0 if unicodedata.east_asian_width(c) in "WF" else 0.6) for c in s)


def _wrap(label: str, max_w: float) -> list[str]:
    if _text_w(label, FS) <= max_w:
        return [label]
    # split near the middle, preferring a separator
    best, cut = None, len(label) // 2
    for i, ch in enumerate(label):
        if ch in " _/・-." and 0 < i < len(label) - 1:
            if best is None or abs(i - cut) < abs(best - cut):
                best = i + 1
    i = best or cut
    a, b = label[:i].strip(), label[i:].strip()
    while _text_w(b, FS) > max_w and len(b) > 2:
        b = b[:-2] + "…"
    return [a, b]


def _layers(ids: list[str], edges: list[dict]) -> tuple[dict, set]:
    """Longest-path layering after removing cycles. Returns (layer by id, back-edge indexes)."""
    out = {i: [] for i in ids}
    for k, e in enumerate(edges):
        out[e["from"]].append((e["to"], k))
    state, back = {}, set()

    def dfs(u):
        state[u] = 1
        for v, k in out[u]:
            if state.get(v) == 1:
                back.add(k)
            elif v not in state:
                dfs(v)
        state[u] = 2
    for i in ids:
        if i not in state:
            dfs(i)
    layer = {i: 0 for i in ids}
    changed = True
    while changed:
        changed = False
        for k, e in enumerate(edges):
            if k in back or e["from"] == e["to"]:
                continue
            if layer[e["to"]] < layer[e["from"]] + 1:
                layer[e["to"]] = layer[e["from"]] + 1
                changed = True
    return layer, back


def layout(val: dict) -> dict:
    nodes, edges, _ = _norm(val)
    d = val.get("direction", "TB")
    ids = list(nodes)
    layer, back = _layers(ids, edges)
    has_note = any(n["note"] for n in nodes.values())
    max_label = max((_text_w(n["label"], FS) for n in nodes.values()), default=60)
    w = min(max(max_label + 2 * PAD_X + 6, 112), 208 if d == "TB" else 152)
    lines = {i: _wrap(n["label"], w - 2 * PAD_X) for i, n in nodes.items()}
    two = any(len(l) > 1 for l in lines.values())
    h = 44 + (18 if two else 0) + (18 if has_note else 0)

    # dummy nodes for edges that span several layers
    order: dict[int, list[str]] = {}
    for i in ids:
        order.setdefault(layer[i], []).append(i)
    chains: dict[int, list[str]] = {}
    for k, e in enumerate(edges):
        if k in back:
            continue
        a, b = layer[e["from"]], layer[e["to"]]
        chain = []
        for L in range(a + 1, b):
            did = f"__d{k}_{L}"
            layer[did] = L
            order.setdefault(L, []).append(did)
            chain.append(did)
        chains[k] = chain
    is_dummy = lambda x: x.startswith("__d")

    # groups stay together inside a layer
    gidx: dict = {}
    for i in ids:
        g = nodes[i]["group"]
        if g is not None and g not in gidx:
            gidx[g] = len(gidx)

    up: dict[str, list[str]] = {}
    down: dict[str, list[str]] = {}
    for k, e in enumerate(edges):
        if k in back:
            continue
        path = [e["from"], *chains[k], e["to"]]
        for s, t in zip(path, path[1:]):
            down.setdefault(s, []).append(t)
            up.setdefault(t, []).append(s)

    n_layers = max(order) + 1 if order else 0
    pos = {x: float(j) for L in order for j, x in enumerate(order[L])}
    for it in range(8):  # barycentre sweeps, alternating direction
        rng = range(1, n_layers) if it % 2 == 0 else range(n_layers - 2, -1, -1)
        nb = up if it % 2 == 0 else down
        for L in rng:
            def key(x):
                ns = nb.get(x, [])
                bc = sum(pos[n] for n in ns) / len(ns) if ns else pos[x]
                g = nodes[x]["group"] if not is_dummy(x) else None
                return (gidx.get(g, -1) if gidx else 0, bc)
            order[L].sort(key=key)
            for j, x in enumerate(order[L]):
                pos[x] = float(j)

    # coordinates: along = position inside a layer, across = layer
    sib_gap, layer_gap = GAP[d]
    if any(e.get("label") for e in edges):  # room for labels on the lines
        layer_gap += 24 if d == "LR" else 8
    size_along = w if d == "TB" else h
    size_across = h if d == "TB" else w
    span = lambda x: 16 if is_dummy(x) else size_along
    coord: dict[str, float] = {}
    for L in range(n_layers):
        x = 0.0
        for v in order[L]:
            coord[v] = x + span(v) / 2
            x += span(v) + sib_gap
    for _ in range(0 if gidx else 6):  # pull nodes towards their neighbours, keep order and spacing
        for L in list(range(1, n_layers)) + list(range(n_layers - 2, -1, -1)):
            vs = order[L]
            want = []
            for v in vs:
                ns = up.get(v, []) + down.get(v, [])
                want.append(sum(coord[n] for n in ns) / len(ns) if ns else coord[v])
            new = list(want)
            for j in range(1, len(vs)):
                need = (span(vs[j - 1]) + span(vs[j])) / 2 + sib_gap
                new[j] = max(new[j], new[j - 1] + need)
            shift = (sum(want) - sum(new)) / len(new) if new else 0
            for j, v in enumerate(vs):
                coord[v] = new[j] + shift
    lanes = []
    if gidx:
        # swimlanes: every group gets its own band along the layer axis, so boxes never overlap
        owner = {}
        for k, e in enumerate(edges):
            for c in chains.get(k, []):
                owner[c] = nodes[e["from"]]["group"]
        band_of = lambda v: owner.get(v) if is_dummy(v) else nodes[v]["group"]
        names = sorted({band_of(v) for v in coord}, key=lambda g: gidx.get(g, len(gidx)))
        start = 0.0
        for g in names:
            width = 0.0
            for L in range(n_layers):
                vs = [v for v in order[L] if band_of(v) == g]
                width = max(width, sum(span(v) for v in vs) + sib_gap * max(len(vs) - 1, 0))
            width = max(width, size_along)
            for L in range(n_layers):
                vs = [v for v in order[L] if band_of(v) == g]
                used = sum(span(v) for v in vs) + sib_gap * max(len(vs) - 1, 0)
                x = start + (width - used) / 2
                for v in vs:
                    coord[v] = x + span(v) / 2
                    x += span(v) + sib_gap
            lanes.append((g, start - 14, start + width + 14))
            start += width + 28 + sib_gap
    lo = min(coord[v] - span(v) / 2 for v in coord)
    if lanes:
        lo = min(lo, min(a for _, a, _ in lanes))
        lanes = [(g, a - lo, b - lo) for g, a, b in lanes]
    for v in coord:
        coord[v] -= lo

    def xy(v):
        a = coord[v]
        c = layer[v] * (size_across + layer_gap) + size_across / 2
        return (a, c) if d == "TB" else (c, a)

    pts = {v: xy(v) for v in coord}
    across_len = n_layers * (size_across + layer_gap) - layer_gap
    return {"d": d, "w": w, "h": h, "nodes": nodes, "edges": edges, "back": back,
            "chains": chains, "pts": pts, "lines": lines, "lanes": lanes, "across": across_len}


# ---------------------------------------------------------------- drawing
def _curve(points: list[tuple[float, float]], d: str) -> str:
    s = f"M{points[0][0]:.1f},{points[0][1]:.1f}"
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        if d == "TB":
            m = (y2 - y1) / 2
            s += f" C{x1:.1f},{y1 + m:.1f} {x2:.1f},{y2 - m:.1f} {x2:.1f},{y2:.1f}"
        else:
            m = (x2 - x1) / 2
            s += f" C{x1 + m:.1f},{y1:.1f} {x2 - m:.1f},{y2:.1f} {x2:.1f},{y2:.1f}"
    return s


def render(val: dict, esc_inline) -> str:
    L = layout(val)
    d, w, h, nodes, pts = L["d"], L["w"], L["h"], L["nodes"], L["pts"]
    hw, hh = w / 2, h / 2
    parts_groups, parts_edges, parts_labels, parts_nodes = [], [], [], []

    # swimlanes (one band per group, drawn behind everything)
    gtop = 0
    gpad = 0
    for g, a, b in L["lanes"]:
        if g is None:
            continue
        lab = html.escape(str(g))
        if d == "TB":
            parts_groups.append(f'<g class="grp"><rect x="{a:.1f}" y="-34" width="{b - a:.1f}" height="{L['across'] + 50:.1f}" rx="12"/>'
                                f'<text x="{a + 12:.1f}" y="-14">{lab}</text></g>')
        else:
            parts_groups.append(f'<g class="grp"><rect x="-96" y="{a:.1f}" width="{L['across'] + 112:.1f}" height="{b - a:.1f}" rx="12"/>'
                                f'<text class="lane" x="-84" y="{(a + b) / 2 + 4:.1f}">{lab}</text></g>')
    groups = any(g is not None for g, _, _ in L["lanes"])
    if groups:
        gtop = 36 if d == "TB" else 0
        gpad = 16

    def port(v, out):
        x, y = pts[v]
        if v.startswith("__d"):
            return (x, y)
        if d == "TB":
            return (x, y + hh) if out else (x, y - hh - 2)
        return (x + hw, y) if out else (x - hw - 2, y)

    nback = 0
    for k, e in enumerate(L["edges"]):
        cls = "edge" + (" dashed" if e["style"] == "dashed" else "") + (f" t-{e['tone']}" if e["tone"] else "")
        marker = f"url(#dg-arrow-{e['tone'] or 'base'})"
        if e["from"] == e["to"] or k in L["back"]:
            # loop or cycle: bend out to the side
            (sx, sy), (tx, ty) = pts[e["from"]], pts[e["to"]]
            if d == "TB":
                a, b = (sx + hw, sy), (tx + hw + 2, ty)
                bend = max(a[0], b[0]) + 48 + 30 * nback
                path = f"M{a[0]:.1f},{a[1]:.1f} C{bend:.1f},{a[1]:.1f} {bend:.1f},{b[1]:.1f} {b[0]:.1f},{b[1]:.1f}"
                mid = (bend - 12, (a[1] + b[1]) / 2)
            else:
                a, b = (sx, sy + hh), (tx, ty + hh + 2)
                bend = max(a[1], b[1]) + 44 + 30 * nback
                path = f"M{a[0]:.1f},{a[1]:.1f} C{a[0]:.1f},{bend:.1f} {b[0]:.1f},{bend:.1f} {b[0]:.1f},{b[1]:.1f}"
                mid = ((a[0] + b[0]) / 2, bend - 10)
            cls += " back"
            nback += 1
        else:
            chain = [port(e["from"], True)] + [pts[c] for c in L["chains"][k]] + [port(e["to"], False)]
            path = _curve(chain, d)
            i = len(chain) // 2
            (x1, y1), (x2, y2) = chain[i - 1], chain[i]
            mid = ((x1 + x2) / 2, (y1 + y2) / 2)
        parts_edges.append(f'<path class="{cls}" d="{path}" marker-end="{marker}"/>')
        if e["label"]:
            text = html.escape(str(e["label"]))
            tw = _text_w(str(e["label"]), 12) + 14
            # beside the line: right of it (TB) or above it (LR)
            if "back" in cls:  # beside the bent return line
                lx, ly = (mid[0] - tw / 2, mid[1] - 10)
            else:  # on the curve's midpoint; the pill background breaks the line
                lx, ly = (mid[0] - tw / 2, mid[1] - 10)
            parts_labels.append(f'<g class="elabel"><rect x="{lx:.1f}" y="{ly:.1f}" width="{tw:.1f}" height="20" rx="10"/>'
                                f'<text x="{lx + tw / 2:.1f}" y="{ly + 14:.1f}">{text}</text></g>')

    for i, n in nodes.items():
        x, y = pts[i]
        lines = L["lines"][i]
        note = n["note"]
        block = len(lines) * 18 + (16 if note else 0)
        ty = y - block / 2 + 13
        txt = "".join(f'<text class="lbl" x="{x:.1f}" y="{ty + j * 18:.1f}">{html.escape(t)}</text>' for j, t in enumerate(lines))
        if note:
            txt += f'<text class="note" x="{x:.1f}" y="{ty + len(lines) * 18 + 1:.1f}">{html.escape(str(note))}</text>'
        cls = "node" + (f" t-{n['tone']}" if n["tone"] else "")
        parts_nodes.append(f'<g class="{cls}"><rect x="{x - hw:.1f}" y="{y - hh:.1f}" width="{w:.1f}" height="{h:.1f}" rx="10"/><rect class="bar" x="{x - hw:.1f}" y="{y - hh:.1f}" width="4" height="{h:.1f}" rx="2"/>{txt}</g>')

    xs = [p[0] for p in pts.values()]
    ys = [p[1] for p in pts.values()]
    pad = 20
    x0, y0 = min(xs) - hw - pad, min(ys) - hh - pad - (gtop if groups else 0)
    x1, y1 = max(xs) + hw + pad + (34 + 30 * len(L["back"]) if L["back"] and d == "TB" else 0) + (gpad if groups else 0), \
        max(ys) + hh + pad + (26 + 30 * len(L["back"]) if L["back"] and d == "LR" and not groups else 0) + (gpad if groups else 0)
    if any(e["label"] for e in L["edges"]) and d == "TB":
        x1 += 60
    for g, a, b in L["lanes"]:  # keep every lane inside the drawing
        if g is None:
            continue
        if d == "TB":
            x0, x1, y0, y1 = min(x0, a - 4), max(x1, b + 4), min(y0, -38), max(y1, L["across"] + 20)
        else:
            x0, x1, y0, y1 = min(x0, -100), max(x1, L["across"] + 20), min(y0, a - 4), max(y1, b + 4)
    vw, vh = x1 - x0, y1 - y0
    markers = "".join(
        f'<marker id="dg-arrow-{t}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        f'<path d="M0,0 L10,5 L0,10 z" class="arrow t-{t}"/></marker>' for t in ("base", *TONES))
    title = html.escape(str(val.get("caption") or "図"))
    svg = (f'<svg class="dg-svg" viewBox="{x0:.0f} {y0:.0f} {vw:.0f} {vh:.0f}" width="{vw:.0f}" role="img" aria-label="{title}" '
           f'style="max-width:100%;height:auto;min-width:{min(vw, max(560, vw * 0.75)):.0f}px"><defs>{markers}</defs>'
           + "".join(parts_groups) + "".join(parts_edges) + "".join(parts_nodes) + "".join(parts_labels) + "</svg>")

    legend = ""
    if isinstance(val.get("legend"), dict) and val["legend"]:
        keys = []
        for k, v in val["legend"].items():
            if k in TONES:
                sw = f'<i class="sw node t-{k}"></i>'
            elif k == "dashed":
                sw = '<i class="sw line dashed"></i>'
            else:
                sw = '<i class="sw line"></i>'
            keys.append(f"<span>{sw}{esc_inline(v)}</span>")
        legend = f'<div class="dg-legend">{"".join(keys)}</div>'
    cap = f'<figcaption>{esc_inline(val["caption"])}</figcaption>' if val.get("caption") else ""
    rows = "".join(
        f"<li>{html.escape(nodes[e['from']]['label'])} → {html.escape(nodes[e['to']]['label'])}"
        + (f"（{html.escape(str(e['label']))}）" if e["label"] else "") + "</li>" for e in L["edges"])
    alt = f'<details class="dg-alt"><summary>図の内容をテキストで見る</summary><ul>{rows}</ul></details>' if rows else ""
    return f'<figure class="dg"><div class="dg-scroll">{svg}</div>{legend}{cap}{alt}</figure>'
