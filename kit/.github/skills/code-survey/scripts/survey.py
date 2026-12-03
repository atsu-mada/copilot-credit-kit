#!/usr/bin/env python3
"""Build a compact index of a code base so the model does not read every file.

Lists each source file with its line count and top-level symbols (classes,
functions, exports), using only the standard library. The full index goes to a
Markdown file; stdout gets a short summary, so running it costs few tokens.

Usage:
    python3 survey.py [PATH ...] [-o .copilot-credit/survey.md] [--max-files 400]
                      [--grep REGEX] [--ext py,ts,...]

    --grep REGEX   also list matching lines (file:line: text, max 200 hits)
                   instead of letting the model open whole files to search.

Python 3.9+. No third-party packages.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

DEFAULT_EXT = {
    "py", "js", "jsx", "ts", "tsx", "mjs", "cjs", "go", "rs", "java", "kt", "swift",
    "rb", "php", "cs", "c", "h", "cpp", "hpp", "m", "scala", "sh", "sql", "vue", "svelte",
    "yaml", "yml", "toml", "json", "md",
}
SKIP_DIRS = {".git", "node_modules", "dist", "build", ".venv", "venv", "__pycache__",
             ".next", "target", "vendor", ".copilot-credit", "coverage"}
NO_SYMBOLS = {"json", "md", "yaml", "yml", "toml", "sql"}
MAX_BYTES = 1_000_000

SYMBOL_RES = [
    re.compile(r"^(?:async\s+)?def\s+(\w+)|^class\s+(\w+)"),                                    # python
    re.compile(r"^export\s+(?:default\s+)?(?:async\s+)?(?:function|class|const|let|interface|type|enum)\s+(\w+)"),
    re.compile(r"^(?:async\s+)?function\s+(\w+)|^class\s+(\w+)"),                                # js
    re.compile(r"^func\s+(?:\([^)]*\)\s*)?(\w+)|^type\s+(\w+)\s+(?:struct|interface)"),          # go
    re.compile(r"^(?:pub(?:\([^)]*\))?\s+)?(?:fn|struct|enum|trait|impl)\s+(\w+)"),              # rust
    re.compile(r"^(?:public|private|protected|internal)?\s*(?:static\s+)?(?:final\s+)?(?:abstract\s+)?(?:class|interface|enum|record|object)\s+(\w+)"),
]


def list_files(roots: list[Path], exts: set[str]) -> list[Path]:
    files: list[Path] = []
    for root in roots:
        if root.is_file():
            files.append(root)
            continue
        tracked = _git_files(root)
        if tracked is not None:
            files.extend(tracked)
            continue
        for dirpath, dirnames, names in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
            files.extend(Path(dirpath) / n for n in names)
    out = []
    for f in files:
        ext = f.suffix.lstrip(".").lower()
        if ext in exts and f.is_file() and f.stat().st_size <= MAX_BYTES and not (set(f.parts) & SKIP_DIRS):
            out.append(f)
    return sorted(set(out))


def _git_files(root: Path) -> list[Path] | None:
    try:
        r = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=root,
                           capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return [root / line for line in r.stdout.splitlines() if line]


def symbols(lines: list[str], ext: str, limit: int = 12) -> list[str]:
    if ext in NO_SYMBOLS:
        return []
    found: list[str] = []
    for line in lines:
        if line[:1] in (" ", "\t"):  # top level only
            continue
        for rx in SYMBOL_RES:
            m = rx.match(line)
            if m:
                name = next(g for g in m.groups() if g) if any(m.groups()) else None
                if name and name not in found:
                    found.append(name)
                break
        if len(found) >= limit:
            found.append("…")
            break
    return found


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="*", default=["."])
    ap.add_argument("-o", "--out", default=".copilot-credit/survey.md")
    ap.add_argument("--max-files", type=int, default=400)
    ap.add_argument("--grep")
    ap.add_argument("--ext", help="comma separated extensions (default: common source types)")
    a = ap.parse_args(argv)

    exts = {e.strip().lstrip(".").lower() for e in a.ext.split(",")} if a.ext else DEFAULT_EXT
    roots = [Path(p) for p in a.paths]
    files = list_files(roots, exts)
    cwd = Path.cwd()
    grep = re.compile(a.grep) if a.grep else None

    rows, hits, langs, total = [], [], Counter(), 0
    for f in files:
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lines = text.splitlines()
        ext = f.suffix.lstrip(".").lower()
        rel = os.path.relpath(f, cwd)
        total += len(lines)
        langs[ext] += 1
        rows.append((rel, len(lines), symbols(lines, ext)))
        if grep and len(hits) < 200:
            for n, line in enumerate(lines, 1):
                if grep.search(line):
                    hits.append(f"{rel}:{n}: {line.strip()[:160]}")
                    if len(hits) >= 200:
                        break

    shown = sorted(rows, key=lambda r: -r[1])[: a.max_files] if len(rows) > a.max_files else rows
    shown.sort(key=lambda r: r[0])
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    md = [f"# Code survey: {', '.join(a.paths)}", "",
          f"- files: {len(rows)} (shown: {len(shown)}), lines: {total}",
          "- languages: " + ", ".join(f"{k} {v}" for k, v in langs.most_common()), "",
          "| file | lines | top-level symbols |", "| --- | ---: | --- |"]
    md += [f"| {r} | {n} | {', '.join(s)} |" for r, n, s in shown]
    if grep:
        md += ["", f"## grep `{a.grep}` ({len(hits)} hits)", "", "```"] + hits + ["```"]
    out.write_text("\n".join(md) + "\n", encoding="utf-8")

    biggest = ", ".join(f"{r} ({n})" for r, n, _ in sorted(rows, key=lambda r: -r[1])[:5])
    print(f"OK: {len(rows)} files, {total} lines -> {out}")
    print(f"largest: {biggest}")
    if grep:
        print(f"grep hits: {len(hits)} (in {out})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
