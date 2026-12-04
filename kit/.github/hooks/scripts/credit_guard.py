#!/usr/bin/env python3
"""copilot-credit-kit hooks: keep agent context (and AI credits) small.

Called by .github/hooks/credit-guard.json as
    python3 credit_guard.py <event>
with the hook payload as JSON on stdin. Prints one JSON object on stdout.

Events
  sessionStart  point the agent at an existing code index (.copilot-credit/survey.md)
  preToolUse    deny hand-written report HTML; deny whole-file reads of long files;
                deny rewriting a long existing file with create (edit the lines instead)
  postToolUse   cut very long tool output (full text saved to a file);
                validate *.report.yaml after each save; log sizes
  sessionEnd    append a one-line summary of the session to .copilot-credit/sessions.tsv

Design rules
  - Standard library only, Python 3.9+.
  - Any internal error -> print {} and exit 0. preToolUse hooks are fail-closed
    in Copilot, so a crash here must never block the agent.
  - Settings: .github/hooks/credit-guard.config.json (all keys optional).
  - Set COPILOT_CREDIT_GUARD=off to disable every action.
  - Trace mode ("trace": true in the config, or COPILOT_CREDIT_GUARD=trace) records each
    payload and result in .copilot-credit/hook-trace.jsonl, to check the real payload format.
"""
from __future__ import annotations

import fnmatch
import json
import os
import subprocess
import sys
import time
from pathlib import Path

DEFAULTS = {
    "state_dir": ".copilot-credit",
    "max_output_chars": 12000,      # longer tool results are cut
    "keep_head_chars": 5000,
    "keep_tail_chars": 2000,
    "truncate_skip_tools": ["ask_user"],
    "max_view_lines": 400,          # whole-file reads above this are denied
    "max_rewrite_lines": 80,        # rewriting an existing file this long with create is denied
    "deny_html_globs": ["reports/**/*.html", "reports/*.html", "**/*.report.html"],
    "deny_html_when_yaml_sibling": True,
    "validate_report_yaml": True,
    "renderer": ".github/skills/yaml-report-html/scripts/render_report.py",
    "trace": False,                 # true: record every payload and result in hook-trace.jsonl
}
WRITE_TOOLS = {"create", "edit", "write", "str_replace", "insert", "Write", "Edit", "MultiEdit"}
VIEW_TOOLS = {"view", "read", "Read"}
CREATE_TOOLS = {"create", "write", "Write"}


# ------------------------------------------------------------------ helpers
def load_config(root: Path) -> dict:
    cfg = dict(DEFAULTS)
    f = root / ".github" / "hooks" / "credit-guard.config.json"
    try:
        cfg.update(json.loads(f.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return cfg


def tool_name(p: dict) -> str:
    return str(p.get("toolName") or p.get("tool_name") or "")


def tool_args(p: dict) -> dict:
    a = p.get("toolArgs", p.get("tool_input", {}))
    if isinstance(a, str):
        try:
            a = json.loads(a)
        except ValueError:
            return {}
    return a if isinstance(a, dict) else {}


def arg_path(args: dict) -> str:
    for k in ("path", "filePath", "file_path", "file"):
        if isinstance(args.get(k), str):
            return args[k]
    return ""


def rel_to(root: Path, path: str) -> str:
    p = Path(path)
    if p.is_absolute():
        try:
            return p.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            return p.as_posix()
    return p.as_posix()


def matches(rel: str, globs: list) -> bool:
    # fnmatch's * also matches "/", so "reports/*.html" covers sub-folders too;
    # "**/x" additionally matches "x" at the top level.
    return any(fnmatch.fnmatch(rel, g) or (g.startswith("**/") and fnmatch.fnmatch(rel, g[3:])) for g in globs)


def count_lines(f: Path, stop: int) -> int:
    n = 0
    with f.open("rb") as fh:
        for n, _ in enumerate(fh, 1):
            if n > stop:
                break
    return n


def append(path: Path, line: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


# ------------------------------------------------------------------ events
def session_start(p: dict, root: Path, cfg: dict) -> dict:
    idx = root / cfg["state_dir"] / "survey.md"
    if not idx.is_file():
        return {}
    age_h = (time.time() - idx.stat().st_mtime) / 3600
    head = idx.read_text(encoding="utf-8", errors="replace").splitlines()[:3]
    stats = next((l for l in head if l.startswith("- files:")), "").lstrip("- ")
    return {"additionalContext": (
        f"A code index exists at {cfg['state_dir']}/survey.md ({stats}, built {age_h:.0f} h ago). "
        "Read it before opening source files; rebuild it with the code-survey skill if it is stale.")}


def pre_tool_use(p: dict, root: Path, cfg: dict) -> dict:
    name, args = tool_name(p), tool_args(p)
    path = arg_path(args)
    if not path:
        return {}
    rel = rel_to(root, path)
    full = (root / rel) if not Path(rel).is_absolute() else Path(rel)

    if name in WRITE_TOOLS and rel.lower().endswith((".html", ".htm")):
        sibling = full.with_suffix(".yaml").is_file() or full.with_name(full.stem + ".report.yaml").is_file() \
            or (full.name.endswith(".report.html") and full.with_name(full.name[:-5] + ".yaml").is_file())
        if matches(rel, cfg["deny_html_globs"]) or (cfg["deny_html_when_yaml_sibling"] and sibling):
            return {"permissionDecision": "deny", "permissionDecisionReason": (
                f"{rel} is generated. Edit the report YAML and run "
                f"`python3 {cfg['renderer']} <file>.report.yaml` (yaml-report-html skill) instead of writing HTML.")}

    if name in CREATE_TOOLS and full.is_file():
        limit = int(cfg["max_rewrite_lines"])
        if limit > 0 and count_lines(full, limit) > limit:
            return {"permissionDecision": "deny", "permissionDecisionReason": (
                f"{rel} already exists and has more than {limit} lines. Rewriting it costs many output tokens: "
                "change only the lines that need it with the edit tool (str_replace).")}

    if name in VIEW_TOOLS and full.is_file():
        has_range = any(args.get(k) for k in ("view_range", "range", "offset", "limit", "startLine", "start_line"))
        limit = int(cfg["max_view_lines"])
        if not has_range and limit > 0 and count_lines(full, limit) > limit:
            return {"permissionDecision": "deny", "permissionDecisionReason": (
                f"{rel} has more than {limit} lines. Read it with a line range (view_range), "
                "or find the place first with grep / the code-survey skill.")}
    return {}


def post_tool_use(p: dict, root: Path, cfg: dict) -> dict:
    name, args = tool_name(p), tool_args(p)
    res = p.get("toolResult") or p.get("tool_result") or {}
    text = res.get("textResultForLlm", res.get("text_result_for_llm", "")) if isinstance(res, dict) else str(res)
    text = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
    rtype = (res.get("resultType") or res.get("result_type") or "success") if isinstance(res, dict) else "success"
    state = root / cfg["state_dir"]
    out: dict = {}
    notes: list[str] = []

    saved = 0
    limit = int(cfg["max_output_chars"])
    if limit > 0 and len(text) > limit and name not in cfg["truncate_skip_tools"]:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        dump = state / "outputs" / f"{stamp}-{name or 'tool'}-{os.getpid()}.txt"
        dump.parent.mkdir(parents=True, exist_ok=True)
        dump.write_text(text, encoding="utf-8")
        h, t = int(cfg["keep_head_chars"]), int(cfg["keep_tail_chars"])
        cut = len(text) - h - t
        saved = cut
        rel_dump = rel_to(root, str(dump))
        out["modifiedResult"] = {"resultType": rtype, "textResultForLlm": (
            text[:h] + f"\n\n[credit-guard: {cut} characters cut. Full output: {rel_dump} "
            f"- read only the part you need with a line range or grep.]\n\n" + text[-t:])}

    path = arg_path(args)
    if cfg["validate_report_yaml"] and name in WRITE_TOOLS and path.endswith(".report.yaml"):
        renderer = root / cfg["renderer"]
        target = root / rel_to(root, path)
        if renderer.is_file() and target.is_file():
            try:
                r = subprocess.run([sys.executable, str(renderer), str(target), "--check"],
                                   capture_output=True, text=True, timeout=20, cwd=root)
                if r.returncode != 0:
                    msg = (r.stdout or r.stderr).strip().splitlines()[:12]
                    notes.append("render_report --check failed:\n" + "\n".join(msg))
            except (OSError, subprocess.SubprocessError):
                pass
    if notes:
        out["additionalContext"] = "\n".join(notes)[:4000]

    append(state / "usage.jsonl", json.dumps({
        "ts": int(time.time()), "session": p.get("sessionId") or p.get("session_id"),
        "tool": name, "chars": len(text), "saved": saved}, ensure_ascii=False))
    return out


def session_end(p: dict, root: Path, cfg: dict) -> dict:
    state = root / cfg["state_dir"]
    sid = p.get("sessionId") or p.get("session_id")
    calls = chars = saved = 0
    tools: dict = {}
    try:
        for line in (state / "usage.jsonl").read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if sid and r.get("session") != sid:
                continue
            calls += 1
            chars += r.get("chars", 0)
            saved += r.get("saved", 0)
            tools[r.get("tool")] = tools.get(r.get("tool"), 0) + 1
    except (OSError, ValueError):
        return {}
    top = ",".join(f"{k}:{v}" for k, v in sorted(tools.items(), key=lambda x: -x[1])[:6])
    sessions = state / "sessions.tsv"
    if not sessions.exists():
        append(sessions, "date\tsession\ttool_calls\tresult_chars\tchars_cut\ttools")
    append(sessions, f"{time.strftime('%Y-%m-%d %H:%M')}\t{sid}\t{calls}\t{chars}\t{saved}\t{top}")
    return {}


HANDLERS = {
    "sessionStart": session_start, "SessionStart": session_start,
    "preToolUse": pre_tool_use, "PreToolUse": pre_tool_use,
    "postToolUse": post_tool_use, "PostToolUse": post_tool_use,
    "sessionEnd": session_end, "SessionEnd": session_end,
    # no action; registered so that trace mode records them (subagent names, models)
    "subagentStart": lambda p, r, c: {}, "subagentStop": lambda p, r, c: {},
}


def _short(v, limit=1500):
    """Shorten long strings inside a payload so the trace stays small."""
    if isinstance(v, str):
        return v if len(v) <= limit else v[:limit] + f"... [{len(v) - limit} more chars]"
    if isinstance(v, dict):
        return {k: _short(x, limit) for k, x in v.items()}
    if isinstance(v, list):
        return [_short(x, limit) for x in v[:50]]
    return v


def trace(root: Path, cfg: dict, event: str, raw: str, payload, result: dict, error: str = "") -> None:
    """Trace mode: record what the hook received and returned (for checking the real payload format)."""
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event,
           "keys": sorted(payload) if isinstance(payload, dict) else None,
           "payload": _short(payload) if payload is not None else None,
           "raw_head": None if payload is not None else raw[:500],
           "result": result, "error": error or None}
    append(root / cfg.get("state_dir", ".copilot-credit") / "hook-trace.jsonl", json.dumps(rec, ensure_ascii=False))


def main() -> int:
    event = sys.argv[1] if len(sys.argv) > 1 else ""
    result: dict = {}
    mode = os.environ.get("COPILOT_CREDIT_GUARD", "").lower()
    raw, payload, root, cfg, err = "", None, Path(os.getcwd()), dict(DEFAULTS), ""
    try:
        if mode not in ("off", "0", "false"):
            raw = sys.stdin.read()
            payload = json.loads(raw) if raw.strip() else {}
            root = Path(payload.get("cwd") or os.getcwd()) if isinstance(payload, dict) else root
            cfg = load_config(root)
            handler = HANDLERS.get(event)
            if handler:
                result = handler(payload, root, cfg) or {}
    except Exception as e:  # never block the agent because of this script
        err = f"{type(e).__name__}: {e}"
        try:
            append(Path(os.getcwd()) / ".copilot-credit" / "hook-errors.log",
                   f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{event}\t{err}")
        except Exception:
            pass
        result = {}
    if mode == "trace" or cfg.get("trace"):
        try:
            trace(root, cfg, event, raw, payload, result, err)
        except Exception:
            pass
    sys.stdout.write(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
