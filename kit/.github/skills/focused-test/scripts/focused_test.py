#!/usr/bin/env python3
"""Run only the tests related to the files you changed, and report in a few lines.

Running the whole suite and reading its log is one of the most expensive things
a coding agent does: the log stays in the context and is re-sent with every later
step. This script picks the related tests, runs them with quiet flags, saves the
full log to a file, and prints a short summary plus the first failure only.

Usage:
    python3 focused_test.py [FILE ...] [--all] [--cmd "..."] [--max-lines 40]

    FILE         changed files (default: `git diff --name-only HEAD` + untracked)
    --all        run the whole suite (still with the compact report)
    --cmd        run this command instead of the detected one (compact report kept)
    --max-lines  lines of failure detail to print (default 40)

Detected runners:
    Python      pytest  - test files named test_<name>.py / <name>_test.py, or the changed test files
    JS / TS     vitest `related` or jest `--findRelatedTests` (from package.json)
    Go          go test on the packages of the changed files

Exit code: 0 pass, 1 fail, 2 nothing to run / runner not found.
Standard library only, Python 3.9+.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".copilot-credit", "target", "vendor"}


def changed_files(root: Path) -> list[str]:
    out: list[str] = []
    for cmd in (["git", "diff", "--name-only", "HEAD"], ["git", "ls-files", "--others", "--exclude-standard"]):
        try:
            r = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=20)
            out += [l for l in r.stdout.splitlines() if l]
        except (OSError, subprocess.SubprocessError):
            pass
    return sorted({f for f in out if (root / f).is_file()})


def walk(root: Path, pattern: re.Pattern) -> list[Path]:
    hits = []
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP and not x.startswith(".")]
        hits += [Path(d) / f for f in files if pattern.match(f)]
    return hits


def python_targets(root: Path, files: list[str]) -> list[str]:
    tests: set[str] = set()
    for f in files:
        p = Path(f)
        if p.suffix != ".py":
            continue
        name = p.stem
        if name.startswith("test_") or name.endswith("_test"):
            tests.add(f)
            continue
        pat = re.compile(rf"^(test_{re.escape(name)}|{re.escape(name)}_test)\.py$")
        tests.update(os.path.relpath(t, root) for t in walk(root, pat))
    return sorted(tests)


def js_command(root: Path, files: list[str], run_all: bool) -> list[str] | None:
    pkg = root / "package.json"
    if not pkg.is_file():
        return None
    try:
        data = json.loads(pkg.read_text(encoding="utf-8"))
    except ValueError:
        return None
    deps = {**data.get("dependencies", {}), **data.get("devDependencies", {})}
    src = [f for f in files if re.search(r"\.(m?[jt]sx?|vue|svelte)$", f)]
    if "vitest" in deps:
        return ["npx", "vitest", "run", "--reporter=dot"] if run_all else (["npx", "vitest", "related", "--run", "--reporter=dot", *src] if src else None)
    if "jest" in deps:
        return ["npx", "jest", "--silent"] if run_all else (["npx", "jest", "--silent", "--findRelatedTests", *src] if src else None)
    return None


def go_command(root: Path, files: list[str], run_all: bool) -> list[str] | None:
    if not (root / "go.mod").is_file():
        return None
    if run_all:
        return ["go", "test", "./..."]
    pkgs = sorted({"./" + (str(Path(f).parent) if str(Path(f).parent) != "." else "") for f in files if f.endswith(".go")})
    return ["go", "test", *[p.rstrip("/") or "." for p in pkgs]] if pkgs else None


def pick(root: Path, files: list[str], run_all: bool) -> tuple[list[str] | None, str]:
    """Return (command, note)."""
    if (root / "package.json").is_file() and (cmd := js_command(root, files, run_all)):
        return cmd, "js"
    if (cmd := go_command(root, files, run_all)):
        return cmd, "go"
    py_project = any((root / n).exists() for n in ("pyproject.toml", "setup.cfg", "pytest.ini", "tox.ini", "tests")) \
        or any(f.endswith(".py") for f in files)
    if py_project:
        base = [sys.executable, "-m", "pytest", "-q", "-x", "--tb=short", "--no-header", "-p", "no:cacheprovider"]
        if run_all:
            return base, "python"
        targets = python_targets(root, files)
        return (base + targets, "python") if targets else (None, "python: no test file matches the changed files")
    return None, "no test runner detected (pytest, vitest, jest, go)"


SUMMARY_RE = re.compile(r"(\d+ (passed|failed|error|errors|skipped)|Tests?:\s+.*|ok\s+\S+|FAIL\s+\S+|PASS\s+\S+|^---\s|=+ .* =+$)")


def report(output: str, code: int, cmd: list[str], secs: float, log: Path, max_lines: int) -> str:
    lines = [l for l in output.splitlines() if l.strip()]
    summary = [l.strip().strip("= ") for l in lines
               if SUMMARY_RE.search(l) and not re.fullmatch(r"=+ [A-Za-z ]+ =+", l.strip())][-2:]
    shown = [Path(cmd[0]).name if os.path.isabs(cmd[0]) else cmd[0], *cmd[1:]]
    runner = " ".join(shlex.quote(c) for i, c in enumerate(shown)
                      if not c.startswith("-") and not (i and shown[i - 1] == "-p")
                      and not re.search(r"\.(py|m?[jt]sx?|vue|svelte|go)$|^\./|^\.$", c))
    targets = [c for c in cmd[1:] if re.search(r"\.(py|m?[jt]sx?|vue|svelte|go)$|^\./|^\.$", c)]
    head = f"{'PASS' if code == 0 else 'FAIL'} in {secs:.1f}s ({runner})"
    out = [head]
    if targets:
        out.append(f"  tests: {', '.join(targets[:5])}{' …' if len(targets) > 5 else ''}")
    out += [f"  {s}" for s in summary]
    if code != 0:
        # first failure block only
        start = next((i for i, l in enumerate(lines) if re.search(r"^(_{3,}|FAIL|--- FAIL|●|E\s|Traceback|AssertionError)", l)), max(len(lines) - max_lines, 0))
        detail = lines[start:start + max_lines]
        out += ["first failure:"] + [f"  {l[:200]}" for l in detail]
    out.append(f"full log: {log}")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("files", nargs="*")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--cmd")
    ap.add_argument("--max-lines", type=int, default=40)
    a = ap.parse_args(argv)
    root = Path.cwd()
    files = a.files or changed_files(root)

    if a.cmd:
        cmd, note = shlex.split(a.cmd), "custom"
    else:
        cmd, note = pick(root, files, a.all)
    if not cmd:
        print(f"SKIP: {note}. Changed files: {', '.join(files[:8]) or 'none'}"
              + (" …" if len(files) > 8 else "") + ". Use --all or --cmd to choose tests.")
        return 2
    log_dir = root / ".copilot-credit" / "test-logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = log_dir / f"{time.strftime('%Y%m%d-%H%M%S')}.log"
    t0 = time.time()
    try:
        r = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=1800)
        output, code = (r.stdout or "") + (r.stderr or ""), r.returncode
    except FileNotFoundError:
        print(f"SKIP: runner not found: {cmd[0]}")
        return 2
    except subprocess.TimeoutExpired:
        output, code = "timeout after 1800 s", 1
    log.write_text(output, encoding="utf-8")
    rel = os.path.relpath(log, root)
    if code == 5 and note == "python":  # pytest: no tests collected
        print(f"SKIP: pytest collected no tests. full log: {rel}")
        return 2
    print(report(output, code, cmd, time.time() - t0, Path(rel), a.max_lines))
    return 0 if code == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
