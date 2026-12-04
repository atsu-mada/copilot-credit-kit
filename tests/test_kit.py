import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "kit" / ".github"
RENDER = KIT / "skills" / "yaml-report-html" / "scripts" / "render_report.py"
SURVEY = KIT / "skills" / "code-survey" / "scripts" / "survey.py"
GUARD = KIT / "hooks" / "scripts" / "credit_guard.py"


def run(args, stdin=None, cwd=None):
    return subprocess.run([sys.executable, *map(str, args)], input=stdin, capture_output=True,
                          text=True, cwd=cwd, timeout=60)


def make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    shutil.copytree(KIT, repo / ".github")
    return repo


def hook(repo: Path, event: str, payload: dict) -> dict:
    payload = {"cwd": str(repo), "sessionId": "s1", **payload}
    r = run([repo / ".github/hooks/scripts/credit_guard.py", event], json.dumps(payload), cwd=repo)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# ------------------------------------------------------------------ renderer
def test_sample_renders(tmp_path):
    out = tmp_path / "s.html"
    r = run([RENDER, KIT / "skills/yaml-report-html/examples/sample.report.yaml", "-o", out])
    assert r.returncode == 0 and r.stdout.startswith("OK:"), r.stdout
    page = out.read_text(encoding="utf-8")
    assert "サンプル調査レポート" in page and "<table>" in page and "{{" not in page
    assert "<strong>重要な点</strong>" in page


def test_embed_images(tmp_path):
    out = tmp_path / "e.html"
    r = run([RENDER, KIT / "skills/yaml-report-html/examples/sample.report.yaml", "-o", out, "--embed-images"])
    assert r.returncode == 0
    assert "data:image/svg+xml;base64," in out.read_text(encoding="utf-8")


def test_check_reports_short_errors(tmp_path):
    y = tmp_path / "bad.report.yaml"
    y.write_text("title: x\nsections:\n  - heading: h\n    blocks:\n      - table: {head: [a, b], rows: [[1]]}\n"
                 "      - image: {path: nope.png}\n      - bogus: 1\n", encoding="utf-8")
    r = run([RENDER, y, "--check"])
    assert r.returncode == 1
    lines = r.stdout.strip().splitlines()
    assert len(lines) == 3 and all(l.startswith("ERROR:") for l in lines), r.stdout
    assert "1 cells, head has 2" in r.stdout and "file not found: nope.png" in r.stdout


def test_html_is_escaped(tmp_path):
    y = tmp_path / "x.report.yaml"
    y.write_text('title: "<script>alert(1)</script>"\nsections:\n  - heading: h\n    blocks:\n      - text: "<b>raw</b>"\n',
                 encoding="utf-8")
    r = run([RENDER, y])
    assert r.returncode == 0
    page = y.with_suffix(".html").read_text(encoding="utf-8")
    assert "<script>alert" not in page and "&lt;b&gt;raw" in page


# ------------------------------------------------------------------ survey
def test_survey(tmp_path):
    src = tmp_path / "proj"
    (src / "pkg").mkdir(parents=True)
    (src / "pkg" / "a.py").write_text("import os\n\nclass Foo:\n    def bar(self):\n        pass\n\ndef main():\n    pass\n")
    (src / "web.ts").write_text("export function hello() {}\nexport const X = 1\n")
    out = tmp_path / "survey.md"
    r = run([SURVEY, src, "-o", out, "--grep", "def main"], cwd=tmp_path)
    assert r.returncode == 0 and r.stdout.startswith("OK: 2 files"), r.stdout
    md = out.read_text()
    assert "Foo, main" in md and "hello, X" in md and "a.py:7: def main():" in md


# ------------------------------------------------------------------ hooks
def test_deny_handwritten_report_html(tmp_path):
    repo = make_repo(tmp_path)
    d = hook(repo, "preToolUse", {"toolName": "create", "toolArgs": json.dumps({"path": "reports/a.html"})})
    assert d["permissionDecision"] == "deny" and "render_report.py" in d["permissionDecisionReason"]


def test_deny_html_with_yaml_sibling(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "docs").mkdir()
    (repo / "docs" / "x.report.yaml").write_text("title: t\n")
    d = hook(repo, "preToolUse", {"toolName": "edit", "toolArgs": {"path": str(repo / "docs/x.report.html")}})
    assert d.get("permissionDecision") == "deny"


def test_allow_other_html(tmp_path):
    repo = make_repo(tmp_path)
    assert hook(repo, "preToolUse", {"toolName": "create", "toolArgs": {"path": "site/index.html"}}) == {}


def test_long_file_needs_range(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "big.py").write_text("x = 1\n" * 500)
    d = hook(repo, "preToolUse", {"toolName": "view", "toolArgs": {"path": "big.py"}})
    assert d["permissionDecision"] == "deny"
    assert hook(repo, "preToolUse", {"toolName": "view", "toolArgs": {"path": "big.py", "view_range": [1, 50]}}) == {}


def test_bad_payload_never_blocks(tmp_path):
    repo = make_repo(tmp_path)
    r = run([repo / ".github/hooks/scripts/credit_guard.py", "preToolUse"], "{not json", cwd=repo)
    assert r.returncode == 0 and r.stdout == "{}"
    assert (repo / ".copilot-credit" / "hook-errors.log").is_file()


def test_truncate_long_output_and_log(tmp_path):
    repo = make_repo(tmp_path)
    text = "A" * 6000 + "B" * 10000 + "C" * 3000
    d = hook(repo, "postToolUse", {"toolName": "bash", "toolArgs": {"command": "cat x"},
                                   "toolResult": {"resultType": "success", "textResultForLlm": text}})
    new = d["modifiedResult"]["textResultForLlm"]
    assert len(new) < 7500 and new.startswith("A" * 100) and new.endswith("C" * 100)
    dumps = list((repo / ".copilot-credit" / "outputs").glob("*.txt"))
    assert len(dumps) == 1 and dumps[0].read_text() == text
    hook(repo, "sessionEnd", {})
    tsv = (repo / ".copilot-credit" / "sessions.tsv").read_text().splitlines()
    assert tsv[1].split("\t")[2:5] == ["1", "19000", "12000"]


def test_short_output_untouched(tmp_path):
    repo = make_repo(tmp_path)
    assert hook(repo, "postToolUse", {"toolName": "bash", "toolResult": {"textResultForLlm": "ok"}}) == {}


def test_yaml_validation_after_edit(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "reports").mkdir()
    (repo / "reports" / "r.report.yaml").write_text("title: t\nsections: []\n")
    d = hook(repo, "postToolUse", {"toolName": "edit", "toolArgs": {"path": "reports/r.report.yaml"},
                                   "toolResult": {"textResultForLlm": "edited"}})
    assert "root.sections" in d["additionalContext"]


def test_session_start_points_to_index(tmp_path):
    repo = make_repo(tmp_path)
    assert hook(repo, "sessionStart", {"source": "startup"}) == {}
    run([repo / ".github/skills/code-survey/scripts/survey.py", ".", "-o", ".copilot-credit/survey.md"], cwd=repo)
    d = hook(repo, "sessionStart", {"source": "startup"})
    assert ".copilot-credit/survey.md" in d["additionalContext"]


def test_disabled_by_env(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    monkeypatch.setenv("COPILOT_CREDIT_GUARD", "off")
    assert hook(repo, "preToolUse", {"toolName": "create", "toolArgs": {"path": "reports/a.html"}}) == {}


def test_hook_config_is_valid():
    cfg = json.loads((KIT / "hooks" / "credit-guard.json").read_text())
    assert cfg["version"] == 1 and set(cfg["hooks"]) == {"sessionStart", "preToolUse", "postToolUse", "sessionEnd", "subagentStart", "subagentStop"}


# ------------------------------------------------------------------ installer
def test_install_is_rerunnable(tmp_path):
    target = tmp_path / "t"
    (target / ".github").mkdir(parents=True)
    (target / ".github" / "copilot-instructions.md").write_text("# Team rules\n- keep\n")
    for _ in range(2):
        r = subprocess.run(["bash", str(ROOT / "install.sh"), str(target)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    ins = (target / ".github" / "copilot-instructions.md").read_text()
    assert ins.startswith("# Team rules") and ins.count("copilot-credit-kit:begin") == 1
    assert (target / ".github/hooks/scripts/credit_guard.py").is_file()
    assert (target / ".gitignore").read_text().count(".copilot-credit/") == 1
    (target / ".github/agents/credit-reporter.agent.md").write_text("mine")
    r = subprocess.run(["bash", str(ROOT / "install.sh"), str(target)], capture_output=True, text=True)
    assert "SKIP" in r.stdout and (target / ".github/agents/credit-reporter.agent.md").read_text() == "mine"


# ------------------------------------------------------------------ themes and readability
def _render(tmp_path, body: str, *args):
    y = tmp_path / "t.report.yaml"
    y.write_text(body, encoding="utf-8")
    out = tmp_path / "t.html"
    r = run([RENDER, y, "-o", out, *args])
    assert r.returncode == 0, r.stdout
    return out.read_text(encoding="utf-8")


RICH = """title: T
theme: bento
points: [one, two]
sections:
  - heading: A
    width: half
    blocks:
      - table: {head: [名前, 件数, 状態], rows: [[x, "1,200", OK], [y, 3, 要確認], [z, 9, 未実装]], highlight: [2]}
      - kpis: [{value: 4, label: L, delta: "+2", tone: bad}]
      - code: {title: a.py, lang: python, text: "a = 1\\nb = 2", highlight: [2]}
      - warning: careful
      - text: "inline [[danger:NG]] badge"
"""


def test_theme_from_yaml_and_cli(tmp_path):
    assert 'data-theme="bento"' in _render(tmp_path, RICH)
    page = _render(tmp_path, RICH, "--theme", "enterprise")
    assert 'data-theme="enterprise"' in page and "IBM Plex Sans" in page
    assert "fonts.googleapis.com" not in page
    assert "fonts.googleapis.com" in _render(tmp_path, RICH, "--webfonts")


def test_readability_features(tmp_path):
    page = _render(tmp_path, RICH)
    assert '<span class="b ok">OK</span>' in page and '<span class="b warn">要確認</span>' in page
    assert '<span class="b danger">未実装</span>' in page and '<span class="b danger">NG</span>' in page
    assert '<td class=num data-label="件数">1,200</td>' in page
    assert '<tr class=hl><td data-label="名前">y</td>' in page
    assert 'class="sec half"' in page and 'class="points"' in page
    assert '<span class="d bad">+2</span>' in page
    assert '<span class="ln hl" data-n="2">b = 2</span>' in page
    assert 'class="call warn"' in page and 'href="#s1"' in page


def test_bad_theme_and_tone(tmp_path):
    y = tmp_path / "b.report.yaml"
    y.write_text("title: t\ntheme: neon\nsections:\n  - heading: h\n    width: wide\n    blocks:\n"
                 "      - kpis: [{value: 1, label: l, tone: great}]\n", encoding="utf-8")
    r = run([RENDER, y, "--check"])
    assert r.returncode == 1
    assert "root.theme" in r.stdout and "width: full or half" in r.stdout and "kpis.tone" in r.stdout


# ------------------------------------------------------------------ diagrams
DIAGRAM = """title: D
sections:
  - heading: G
    blocks:
      - diagram:
          direction: LR
          nodes:
            - {id: a, label: 受付, group: アプリ}
            - {id: b, label: 決済, tone: danger, group: 決済}
            - {id: c, label: 再試行, group: 決済}
          edges:
            - a -> b
            - b -> c: タイムアウト
            - {from: c, to: b, label: 再実行, style: dashed}
          legend: {danger: 不具合, dashed: 戻り}
"""


def test_diagram_renders_svg_with_lanes_legend_and_text(tmp_path):
    page = _render(tmp_path, DIAGRAM)
    assert '<svg class="dg-svg"' in page and 'class="node t-danger"' in page
    assert page.count('class="grp"') == 2 and ">アプリ</text>" in page
    assert "edge dashed back" in page and ">タイムアウト</text>" in page
    assert 'class="dg-legend"' in page and "図の内容をテキストで見る" in page
    assert "<li>決済 → 再試行（タイムアウト）</li>" in page


def test_diagram_validation_and_warnings(tmp_path):
    y = tmp_path / "d.report.yaml"
    y.write_text("title: t\nsections:\n  - heading: h\n    blocks:\n      - diagram:\n          nodes: [a, b]\n"
                 "          edges: [a -> zz, 'a -> b: this label is far too long for a line']\n", encoding="utf-8")
    r = run([RENDER, y, "--check"])
    assert r.returncode == 1 and "unknown node 'zz'" in r.stdout
    y.write_text("title: t\nsections:\n  - heading: h\n    blocks:\n      - diagram:\n          edges:\n"
                 + "".join(f"            - n{i} -> n{i + 1}\n" for i in range(14)), encoding="utf-8")
    r = run([RENDER, y, "--check"])
    assert r.returncode == 0 and "WARN:" in r.stdout and "15 nodes" in r.stdout


# ------------------------------------------------------------------ sequence and timeline
SEQ_TL = """title: S
theme: midnight
sections:
  - heading: seq
    blocks:
      - sequence:
          participants: [user, {id: api, label: API}]
          messages:
            - "user -> api: 注文"
            - {note: 待ち, over: [api]}
            - "api --> user: 完了"
            - {from: api, to: api, label: 再試行}
  - heading: tl
    blocks:
      - timeline:
          today: 2026-12-03
          tasks:
            - {label: 調査, start: 2026-12-01, end: 2026-12-05, group: A, progress: 50}
            - {label: リリース, on: 2026-12-24, group: B, tone: ok}
            - {label: 判定, date: 2026-12-22}
"""


def test_sequence_and_timeline(tmp_path):
    page = _render(tmp_path, SEQ_TL)
    assert 'data-theme="midnight"' in page
    assert page.count('class="sq-num"') == 3 and 'class="sq-note"' in page and "sq-lbl self" in page
    assert "<li>API → user：完了（応答）</li>" in page
    assert page.count('class="tl-ms') == 2 and 'class="tl-prog"' in page and "今日 12/3" in page
    assert "12/1–12/5 · 50%" in page


def test_sequence_timeline_validation(tmp_path):
    y = tmp_path / "e.report.yaml"
    y.write_text("title: t\nsections:\n  - heading: h\n    blocks:\n      - sequence:\n          participants: [a]\n"
                 "          messages: ['a -> b: x']\n      - timeline:\n          tasks:\n"
                 "            - {label: x, start: 2026-12-05, end: 2026-12-01}\n            - {label: y, start: soon}\n",
                 encoding="utf-8")
    r = run([RENDER, y, "--check"])
    assert r.returncode == 1 and "unknown participant 'b'" in r.stdout
    assert "end is before start" in r.stdout and "YYYY-MM-DD" in r.stdout


def test_all_themes_render(tmp_path):
    for t in ("enterprise", "midnight", "daylight", "clean", "bento"):
        assert f'data-theme="{t}"' in _render(tmp_path, SEQ_TL, "--theme", t)


def test_default_theme_is_midnight(tmp_path):
    page = _render(tmp_path, "title: t\nsections:\n  - heading: h\n    blocks:\n      - text: x\n")
    assert 'data-theme="midnight"' in page


# ------------------------------------------------------------------ coding support
FOCUSED = KIT / "skills" / "focused-test" / "scripts" / "focused_test.py"


def _py_project(tmp_path: Path, ok: bool = True) -> Path:
    proj = tmp_path / "proj"
    (proj / "pkg").mkdir(parents=True)
    (proj / "tests").mkdir()
    (proj / "pkg" / "__init__.py").write_text("")
    (proj / "pkg" / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    (proj / "pkg" / "other.py").write_text("X = 1\n")
    expect = 3 if ok else 4
    (proj / "tests" / "test_calc.py").write_text(f"from pkg.calc import add\n\ndef test_add():\n    assert add(1, 2) == {expect}\n")
    (proj / "tests" / "test_unrelated.py").write_text("def test_never_run():\n    raise SystemExit('should not run')\n")
    (proj / "pytest.ini").write_text("[pytest]\npythonpath = .\n")
    subprocess.run(["git", "init", "-q"], cwd=proj, check=True)
    subprocess.run(["git", "add", "-A"], cwd=proj, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init"], cwd=proj, check=True)
    return proj


def test_focused_test_runs_only_related_and_passes(tmp_path):
    proj = _py_project(tmp_path)
    (proj / "pkg" / "calc.py").write_text("def add(a, b):\n    return b + a\n")
    r = run([FOCUSED], cwd=proj)
    assert r.returncode == 0, r.stdout
    assert r.stdout.startswith("PASS") and "tests/test_calc.py" in r.stdout and "1 passed" in r.stdout
    assert "test_unrelated" not in r.stdout and len(r.stdout.splitlines()) <= 5
    assert list((proj / ".copilot-credit" / "test-logs").glob("*.log"))


def test_focused_test_reports_first_failure_briefly(tmp_path):
    proj = _py_project(tmp_path, ok=False)
    r = run([FOCUSED, "pkg/calc.py", "--max-lines", "15"], cwd=proj)
    assert r.returncode == 1 and r.stdout.startswith("FAIL")
    assert "first failure:" in r.stdout and "assert" in r.stdout and len(r.stdout.splitlines()) <= 22


def test_focused_test_skips_when_nothing_related(tmp_path):
    proj = _py_project(tmp_path)
    r = run([FOCUSED, "pkg/other.py"], cwd=proj)
    assert r.returncode == 2 and r.stdout.startswith("SKIP") and "--all" in r.stdout


def test_hook_denies_rewriting_long_file(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "big.py").write_text("x = 1\n" * 120)
    (repo / "small.py").write_text("x = 1\n")
    d = hook(repo, "preToolUse", {"toolName": "create", "toolArgs": {"path": "big.py"}})
    assert d["permissionDecision"] == "deny" and "edit tool" in d["permissionDecisionReason"]
    assert hook(repo, "preToolUse", {"toolName": "create", "toolArgs": {"path": "small.py"}}) == {}
    assert hook(repo, "preToolUse", {"toolName": "create", "toolArgs": {"path": "new.py"}}) == {}
    assert hook(repo, "preToolUse", {"toolName": "edit", "toolArgs": {"path": "big.py"}}) == {}


# ------------------------------------------------------------------ verification kit
def test_trace_mode_records_payload_and_result(tmp_path):
    repo = make_repo(tmp_path)
    cfg = repo / ".github/hooks/credit-guard.config.json"
    data = json.loads(cfg.read_text())
    assert data["trace"] is False
    data["trace"] = True
    cfg.write_text(json.dumps(data))
    hook(repo, "preToolUse", {"toolName": "create", "toolArgs": {"path": "reports/a.html"}})
    rec = json.loads((repo / ".copilot-credit/hook-trace.jsonl").read_text().splitlines()[-1])
    assert rec["event"] == "preToolUse" and "toolName" in rec["keys"]
    assert rec["result"]["permissionDecision"] == "deny"
    # broken input is still traced (raw head) and never blocks
    r = run([repo / ".github/hooks/scripts/credit_guard.py", "postToolUse"], "{bad", cwd=repo)
    assert r.stdout == "{}"


def test_sandbox_and_summary_end_to_end(tmp_path):
    sbx = tmp_path / "sbx"
    r = run([ROOT / "verify" / "make_sandbox.py", sbx])
    assert r.returncode == 0, r.stdout + r.stderr
    assert sum(1 for _ in open(sbx / "src/big_module.py")) == 520
    assert json.loads((sbx / ".github/hooks/credit-guard.config.json").read_text())["trace"] is True
    for ev, p in [("preToolUse", {"toolName": "view", "toolArgs": {"path": "src/big_module.py"}}),
                  ("preToolUse", {"toolName": "create", "toolArgs": {"path": "src/medium.py"}}),
                  ("subagentStart", {"agentName": "credit-surveyor"}),
                  ("sessionEnd", {})]:
        hook(sbx, ev, p)
    r = run([ROOT / "verify" / "summarize.py", sbx])
    assert r.returncode == 0, r.stdout + r.stderr
    assert "V4  OK" in r.stdout and "V5  OK" in r.stdout and "V10 OK" in r.stdout and "V3  未確認" in r.stdout
    assert (sbx / "reports/verification.report.html").is_file()
    assert run([ROOT / "verify" / "make_sandbox.py", sbx]).returncode == 1   # never overwrites
