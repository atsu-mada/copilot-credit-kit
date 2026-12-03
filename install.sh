#!/usr/bin/env bash
# Install copilot-credit-kit into a target repository.
#
#   ./install.sh /path/to/repo            copy files (never overwrite)
#   ./install.sh /path/to/repo --dry-run  show what would happen
#   ./install.sh /path/to/repo --force    overwrite files that differ
#
# Copies kit/.github/{skills,agents,hooks} into <repo>/.github/, adds the kit's
# rules to <repo>/.github/copilot-instructions.md between markers (re-runnable),
# and adds .copilot-credit/ to <repo>/.gitignore.
set -euo pipefail

KIT="$(cd "$(dirname "$0")" && pwd)/kit/.github"
TARGET="${1:-}"
MODE="copy"
for a in "${@:2}"; do
  case "$a" in
    --dry-run) MODE="dry" ;;
    --force) MODE="force" ;;
    *) echo "unknown option: $a" >&2; exit 2 ;;
  esac
done
if [[ -z "$TARGET" || ! -d "$TARGET" ]]; then
  echo "usage: $0 /path/to/repo [--dry-run|--force]" >&2; exit 2
fi
TARGET="$(cd "$TARGET" && pwd)"
[[ -d "$TARGET/.git" ]] || echo "note: $TARGET is not a git repository root" >&2

added=0; same=0; skipped=0; replaced=0
while IFS= read -r -d '' src; do
  rel="${src#"$KIT"/}"
  dst="$TARGET/.github/$rel"
  if [[ ! -e "$dst" ]]; then
    echo "add      .github/$rel"; added=$((added+1))
    [[ "$MODE" == "dry" ]] || { mkdir -p "$(dirname "$dst")"; cp "$src" "$dst"; }
  elif cmp -s "$src" "$dst"; then
    same=$((same+1))
  elif [[ "$MODE" == "force" ]]; then
    echo "replace  .github/$rel"; replaced=$((replaced+1)); cp "$src" "$dst"
  else
    echo "SKIP     .github/$rel (exists and differs; use --force to replace)"; skipped=$((skipped+1))
  fi
done < <(find "$KIT/skills" "$KIT/agents" "$KIT/hooks" -type f ! -name '.DS_Store' -print0)

# copilot-instructions.md: keep the user's text, replace only our block.
INS="$TARGET/.github/copilot-instructions.md"
BEGIN="<!-- copilot-credit-kit:begin -->"; END="<!-- copilot-credit-kit:end -->"
BLOCK="$(printf '%s\n%s\n%s' "$BEGIN" "$(cat "$KIT/copilot-instructions.md")" "$END")"
if [[ "$MODE" != "dry" ]]; then
  mkdir -p "$TARGET/.github"
  if [[ -f "$INS" ]] && grep -qF "$BEGIN" "$INS"; then
    python3 - "$INS" "$BEGIN" "$END" "$BLOCK" <<'PY'
import sys, re
path, b, e, block = sys.argv[1:5]
s = open(path, encoding="utf-8").read()
s = re.sub(re.escape(b) + r".*?" + re.escape(e), lambda m: block, s, flags=re.S)
open(path, "w", encoding="utf-8").write(s)
PY
    echo "update   .github/copilot-instructions.md (kit block)"
  else
    { [[ -s "$INS" ]] && printf '\n'; printf '%s\n' "$BLOCK"; } >> "$INS"
    echo "append   .github/copilot-instructions.md (kit block)"
  fi
  GI="$TARGET/.gitignore"
  if ! { [[ -f "$GI" ]] && grep -qxF ".copilot-credit/" "$GI"; }; then
    printf '%s\n' ".copilot-credit/" >> "$GI"; echo "append   .gitignore (.copilot-credit/)"
  fi
else
  echo "(dry-run) would add the kit block to .github/copilot-instructions.md and .copilot-credit/ to .gitignore"
fi

echo "done: added $added, replaced $replaced, unchanged $same, skipped $skipped"
command -v python3 >/dev/null || echo "WARNING: python3 not found; hooks fall back to no-op" >&2
python3 -c 'import yaml' 2>/dev/null || echo "note: PyYAML missing; run: python3 -m pip install pyyaml" >&2
