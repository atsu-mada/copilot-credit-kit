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
    assert cfg["version"] == 1 and set(cfg["hooks"]) == {"sessionStart", "preToolUse", "postToolUse", "sessionEnd"}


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
