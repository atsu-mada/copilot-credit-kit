#!/usr/bin/env python3
"""Summarize a copilot-credit-kit sandbox run into a verification report (YAML + HTML).

Reads what the hooks recorded in the sandbox (.copilot-credit/hook-trace.jsonl,
usage.jsonl, sessions.tsv, hook-errors.log, outputs/, test-logs/) and the
generated reports, decides each check (OK / 未確認 / NG), and writes
reports/verification.report.yaml, rendered to HTML with the kit's own renderer.

Usage:
    python3 verify/summarize.py /path/to/sandbox [--no-html]

Standard library only (rendering the HTML needs PyYAML, like the renderer).
"""
from __future__ import annotations

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path


def jsonl(path: Path) -> list[dict]:
    out = []
    if path.is_file():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def tool_of(p: dict) -> str:
    return str(p.get("toolName") or p.get("tool_name") or "")


def main(argv: list[str]) -> int:
    if not argv or argv[0].startswith("-"):
        print("usage: summarize.py /path/to/sandbox [--no-html]")
        return 2
    root = Path(argv[0]).expanduser().resolve()
    state = root / ".copilot-credit"
    trace = jsonl(state / "hook-trace.jsonl")
    usage = jsonl(state / "usage.jsonl")
    errors = (state / "hook-errors.log").read_text(encoding="utf-8").splitlines() if (state / "hook-errors.log").is_file() else []
    sessions = (state / "sessions.tsv").read_text(encoding="utf-8").splitlines()[1:] if (state / "sessions.tsv").is_file() else []

    events = Counter(t["event"] for t in trace)
    keys_by_event: dict[str, set] = {}
    for t in trace:
        keys_by_event.setdefault(t["event"], set()).update(t.get("keys") or [])
    tool_payloads = [t for t in trace if t["event"] in ("preToolUse", "PreToolUse", "postToolUse", "PostToolUse")]
    tools = Counter(tool_of(t.get("payload") or {}) or "（空）" for t in tool_payloads)
    results = [(t["event"], t.get("result") or {}, t.get("payload") or {}) for t in trace]
    reasons = [r.get("permissionDecisionReason", "") for _, r, _ in results if r.get("permissionDecision") == "deny"]

    def check(found: bool, evidence: str, missing: str, ng: bool = False) -> tuple[str, str]:
        if found:
            return "OK", evidence
        return ("NG" if ng else "未確認"), missing

    rows = []
    rows.append(("V1", "フックが呼ばれている", *check(bool(trace), f"{len(trace)} 回（{', '.join(f'{k} {v}' for k, v in events.most_common())}）",
                                                  "hook-trace.jsonl がない。trace の設定、フォルダの信頼、python3 を確認", ng=True)))
    named = [t for t in tool_payloads if tool_of(t.get("payload") or {})]
    fmt_ok = bool(named) and len(named) == len(tool_payloads)
    rows.append(("V2", "入力の項目名が想定どおり（toolName / toolArgs）",
                 *check(fmt_ok, f"{len(named)}/{len(tool_payloads)} 件でツール名を取得",
                        "ツールのイベントがまだない" if not tool_payloads else
                        f"{len(tool_payloads) - len(named)} 件でツール名が取れない。下の『受け取った項目』を見て credit_guard.py を合わせる",
                        ng=bool(tool_payloads))))
    rows.append(("V3", "レポート HTML の手書きを拒否", *check(any("is generated" in r for r in reasons), "拒否あり", "依頼 P1 を試していない、または拒否されていない")))
    rows.append(("V4", "長いファイルの全文読み込みを拒否", *check(any("line range" in r for r in reasons), "拒否あり", "依頼 P2 を試していない、または拒否されていない")))
    rows.append(("V5", "長い既存ファイルの丸ごと書き直しを拒否", *check(any("already exists" in r for r in reasons), "拒否あり", "依頼 P3 を試していない、または拒否されていない")))
    cut = sum(1 for e, r, _ in results if e.lower() == "posttooluse" and r.get("modifiedResult"))
    rows.append(("V6", "長いツール出力の切り詰め", *check(cut > 0, f"{cut} 回、全文は outputs/ に保存", "依頼 P4 を試していない、または切り詰めが起きていない")))
    yml = any("render_report --check failed" in (r.get("additionalContext") or "") for _, r, _ in results)
    rows.append(("V7", "レポート YAML の自動検証", *check(yml, "エラーをモデルに返した", "依頼 P5 を試していない")))
    focused = any("focused_test.py" in json.dumps(p.get("toolArgs", p.get("tool_input", "")), ensure_ascii=False) for _, _, p in results) \
        or any((state / "test-logs").glob("*.log"))
    rows.append(("V8", "関係するテストだけを実行（focused-test）", *check(focused, "focused_test.py の実行あり", "依頼 P6 を試していない")))
    html_ok = [p for p in (root / "reports").glob("*.html")
               if 'content="yaml-report-html"' in p.read_text(encoding="utf-8", errors="replace") and p.stem != "verification.report"]
    rows.append(("V9", "レポートをスクリプトで生成（credit-reporter）", *check(bool(html_ok), ", ".join(p.name for p in html_ok[:3]), "依頼 P7 を試していない")))
    sub = [t.get("payload") or {} for t in trace if t["event"] == "subagentStart"]
    names = sorted({str(s.get("agentName") or s.get("agent_name") or "?") for s in sub})
    rows.append(("V10", "子エージェント credit-surveyor の起動", *check(any("credit-surveyor" in n for n in names), "、".join(names),
                                                                       "subagentStart がない。依頼 P7 で子エージェントが使われたか確認")))
    hint = any(r.get("additionalContext") for e, r, _ in results if e.lower() == "sessionstart")
    rows.append(("V11", "セッション開始時に索引を案内", *check(hint, "案内あり", "survey.md を作ったあとに新しいセッションを始めていない")))
    rows.append(("V12", "セッションの記録（sessions.tsv）", *check(bool(sessions), f"{len(sessions)} セッション", "セッションを終了していない（sessionEnd がない）")))

    ok = sum(1 for r in rows if r[2] == "OK")
    ng = sum(1 for r in rows if r[2] == "NG")
    chars = sum(u.get("chars", 0) for u in usage)
    saved = sum(u.get("saved", 0) for u in usage)

    blocks_errors = [{"danger": "フックの内部エラーがある（作業は止めていない）。\n\n" + "\n".join(errors[-5:])}] if errors else \
        [{"success": "フックの内部エラーはない。"}]
    todo = [f"{r[0]} {r[1]}：{r[3]}" for r in rows if r[2] != "OK"]
    doc = {
        "title": "copilot-credit-kit 実機検証レポート",
        "kicker": "Verification",
        "subtitle": f"サンドボックス：{root.name}",
        "summary": f"12 項目のうち **OK {ok} 件**、NG {ng} 件、未確認 {12 - ok - ng} 件。"
                   + ("NG がある場合は、下の『受け取った項目』を見てフックの読み取りを合わせます。" if ng else ""),
        "sections": [
            {"heading": "主な数字", "blocks": [{"kpis": [
                {"value": f"{ok}/12", "label": "OK の項目"},
                {"value": len(trace), "label": "フックの呼び出し"},
                {"value": f"{chars:,}", "label": "ツール結果の文字数"},
                {"value": f"{saved:,}", "label": "切り詰めた文字数", **({"delta": f"{saved * 100 // chars}%", "tone": "good"} if chars and saved else {})},
            ]}]},
            {"heading": "チェック結果", "blocks": [{"table": {"head": ["ID", "確認項目", "状態", "根拠・次にやること"],
                                                         "rows": [list(r) for r in rows]}}] + blocks_errors},
            {"heading": "受け取った項目（イベントごと）", "sub": "V2 が NG のときは、この名前に credit_guard.py の読み取りを合わせる",
             "blocks": [{"table": {"head": ["イベント", "回数", "受け取った項目"],
                                   "rows": [[e, events[e], ", ".join(sorted(keys_by_event.get(e, []))) or "—"] for e in sorted(events)]
                                   or [["—", 0, "記録なし"]]}}]},
            {"heading": "使われたツール名", "width": "half",
             "blocks": [{"table": {"head": ["ツール", "回数"], "rows": [[k, v] for k, v in tools.most_common(15)] or [["—", 0]]}}]},
            {"heading": "残っている確認", "width": "half",
             "blocks": [{"list": todo or ["すべて OK"]}]},
        ],
        "footer": "生成：copilot-credit-kit verify/summarize.py",
    }
    out = root / "reports" / "verification.report.yaml"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")  # JSON is valid YAML
    print(f"OK {ok} / NG {ng} / 未確認 {12 - ok - ng}  -> {out}")
    for r in rows:
        print(f"  {r[0]:<4}{r[2]:<4}{r[1]}")
    if "--no-html" not in argv:
        renderer = root / ".github" / "skills" / "yaml-report-html" / "scripts" / "render_report.py"
        r = subprocess.run([sys.executable, str(renderer), str(out)], capture_output=True, text=True)
        print((r.stdout or r.stderr).strip().splitlines()[0] if (r.stdout or r.stderr) else "render: no output")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
