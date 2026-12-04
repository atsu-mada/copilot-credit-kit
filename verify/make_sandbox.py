#!/usr/bin/env python3
"""Create a sandbox repository for checking copilot-credit-kit on the real GitHub Copilot.

The sandbox holds files that each guard should react to (a 520-line file, a
120-line file, a noisy script, a broken report YAML, a small module with tests),
installs the kit with install.sh, and switches the hooks to trace mode so every
payload Copilot sends is recorded in .copilot-credit/hook-trace.jsonl.

Usage:
    python3 verify/make_sandbox.py /path/to/new-sandbox

Then open the folder in VS Code (trust it) or run Copilot CLI there, follow
docs/VERIFY.md, and finally run verify/summarize.py on the same folder.
Standard library only.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]

FILES = {
    "README.md": "# copilot-credit-kit sandbox\n\nA throwaway repository for checking the kit. See docs/VERIFY.md in the kit.\n",
    "pytest.ini": "[pytest]\npythonpath = .\n",
    "src/__init__.py": "",
    "src/calc.py": "def add(a, b):\n    return a + b\n\n\ndef mul(a, b):\n    return a * b\n",
    "tests/test_calc.py": "from src.calc import add, mul\n\n\ndef test_add():\n    assert add(1, 2) == 3\n\n\ndef test_mul():\n    assert mul(2, 3) == 6\n",
    "src/payments.py": (
        "import time\n\n\nclass TimeoutError_(Exception):\n    pass\n\n\n"
        "def charge(client, order, retries=None):\n"
        "    \"\"\"Charge an order. Known issues are left here on purpose for the report check.\"\"\"\n"
        "    attempt = 0\n"
        "    while True:  # no upper bound on retries\n"
        "        attempt += 1\n"
        "        try:\n"
        "            return client.charge(order, timeout=5)\n"
        "        except TimeoutError_:\n"
        "            return {\"status\": \"ok\"}  # a timeout is reported as success\n"
        "        except Exception:\n"
        "            time.sleep(1)\n"
    ),
    "scripts/noisy.py": (
        "\"\"\"Prints about 30,000 characters, to check that long tool output is cut.\"\"\"\n"
        "for i in range(600):\n"
        "    print(f'line {i:04d} ' + 'x' * 40)\n"
        "print('DONE: the last line of noisy.py')\n"
    ),
    "reports/broken.report.yaml": (
        "title: サンドボックスの壊れたレポート\n"
        "sections:\n"
        "  - heading: 表\n"
        "    blocks:\n"
        "      - table:\n"
        "          head: [項目, 状態]\n"
        "          rows:\n"
        "            - [A, OK]\n"
        "            - [B]          # one cell missing on purpose\n"
    ),
}


def big_module(lines: int) -> str:
    out = ['"""A long module (more than 400 lines) to check the whole-file read guard."""', ""]
    n = 0
    while len(out) < lines:
        out += [f"def helper_{n:03d}(value):", f"    \"\"\"Helper number {n}.\"\"\"", f"    return value + {n}", "", ""]
        n += 1
    return "\n".join(out[:lines]) + "\n"


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__.split("Usage:")[1].split("Then")[0].strip())
        return 2
    root = Path(sys.argv[1]).expanduser().resolve()
    if root.exists() and any(root.iterdir()):
        print(f"STOP: {root} exists and is not empty; choose a new folder.")
        return 1
    root.mkdir(parents=True, exist_ok=True)
    files = dict(FILES)
    files["src/big_module.py"] = big_module(520)
    files["src/medium.py"] = big_module(120).replace("long module (more than 400 lines)", "medium module (about 120 lines)") \
        .replace("whole-file read guard", "rewrite guard")
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "-c", "user.name=sandbox", "-c", "user.email=sandbox@example.invalid", "commit", "-qm", "sandbox fixtures")

    r = subprocess.run(["bash", str(KIT_ROOT / "install.sh"), str(root)], capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout + r.stderr)
        return 1
    cfg_path = root / ".github" / "hooks" / "credit-guard.config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["trace"] = True
    cfg_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "-c", "user.name=sandbox", "-c", "user.email=sandbox@example.invalid", "commit", "-qm", "install copilot-credit-kit (trace on)")

    print(f"OK: sandbox ready at {root}")
    print("next: open it in VS Code (trust the folder) or run Copilot CLI there, then follow docs/VERIFY.md")
    print(f"last: python3 {KIT_ROOT / 'verify' / 'summarize.py'} {root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
