#!/usr/bin/env bash
set -euo pipefail

REPO_URL="${DOUYIN_COPILOT_REPO_URL:-https://github.com/PhilRobinluo/douyin-cli-copilot.git}"
INSTALL_DIR="${DOUYIN_COPILOT_DIR:-$HOME/.agents/skills/douyin-cli-copilot}"
CLAUDE_SKILLS_DIR="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"
CLAUDE_LINK_PATH="$CLAUDE_SKILLS_DIR/douyin-cli-copilot"

if [ -t 1 ]; then
  CYAN='\033[0;36m'
  GREEN='\033[0;32m'
  YELLOW='\033[1;33m'
  RED='\033[0;31m'
  BOLD='\033[1m'
  NC='\033[0m'
else
  CYAN=''
  GREEN=''
  YELLOW=''
  RED=''
  BOLD=''
  NC=''
fi

info() { printf "%b[info]%b %s\n" "$CYAN" "$NC" "$1"; }
ok()   { printf "%b[ok]%b   %s\n" "$GREEN" "$NC" "$1"; }
warn() { printf "%b[warn]%b %s\n" "$YELLOW" "$NC" "$1"; }
fail() { printf "%b[err]%b  %s\n" "$RED" "$NC" "$1" >&2; exit 1; }

command -v git >/dev/null 2>&1 || fail "Missing required dependency: git"
command -v python3 >/dev/null 2>&1 || fail "Missing required dependency: python3 (Python 3.9+)"

info "Target skill directory: $INSTALL_DIR"
mkdir -p "$(dirname "$INSTALL_DIR")"

if [ -d "$INSTALL_DIR/.git" ]; then
  info "Existing repository found. Pulling latest changes..."
  git -C "$INSTALL_DIR" pull --ff-only
  ok "Updated douyin-cli-copilot"
elif [ -d "$INSTALL_DIR" ]; then
  fail "Directory already exists and is not a git repo: $INSTALL_DIR (remove or set DOUYIN_COPILOT_DIR)"
else
  info "Cloning $REPO_URL ..."
  git clone --depth 1 "$REPO_URL" "$INSTALL_DIR"
  ok "Cloned douyin-cli-copilot"
fi

chmod +x "$INSTALL_DIR"/scripts/*.py "$INSTALL_DIR/install.sh" 2>/dev/null || true

# Optionally link into ~/.claude/skills when ~/.claude exists or CLAUDE_SKILLS_DIR is set
if [ -d "$HOME/.claude" ] || [ -d "$CLAUDE_SKILLS_DIR" ]; then
  mkdir -p "$CLAUDE_SKILLS_DIR"
  if [ -L "$CLAUDE_LINK_PATH" ]; then
    ln -sfn "$INSTALL_DIR" "$CLAUDE_LINK_PATH"
    ok "Updated symlink: $CLAUDE_LINK_PATH -> $INSTALL_DIR"
  elif [ -e "$CLAUDE_LINK_PATH" ]; then
    warn "Skipped symlink because $CLAUDE_LINK_PATH already exists and is not a symlink."
  else
    ln -s "$INSTALL_DIR" "$CLAUDE_LINK_PATH"
    ok "Linked for Claude Code: $CLAUDE_LINK_PATH -> $INSTALL_DIR"
  fi
fi

# Check douyin-open-cli availability
if command -v douyin-open-cli >/dev/null 2>&1; then
  CLI_VER="$(douyin-open-cli --version 2>/dev/null | head -n 1 || true)"
  ok "Detected official CLI: ${CLI_VER:-douyin-open-cli}"
elif [ -x "$HOME/.local/bin/douyin-open-cli" ]; then
  CLI_VER="$("$HOME/.local/bin/douyin-open-cli" --version 2>/dev/null | head -n 1 || true)"
  ok "Detected official CLI at ~/.local/bin/douyin-open-cli: ${CLI_VER:-ready}"
else
  warn "douyin-open-cli not found in PATH or ~/.local/bin."
  info "You can still test every workflow immediately in offline --demo mode."
  info "Install official Douyin Open CLI first when ready for live account calls."
fi

printf "\n%bInstallation complete.%b\n" "$BOLD" "$NC"
cat <<EOF

Quick try (zero login, offline demo):
  python3 "$INSTALL_DIR/scripts/viral_radar.py" --demo
  python3 "$INSTALL_DIR/scripts/video_autopsy.py" --demo
  python3 "$INSTALL_DIR/scripts/favorites_rescue.py" --demo
  python3 "$INSTALL_DIR/scripts/comment_guard.py" --demo
  python3 "$INSTALL_DIR/scripts/mirror_digest.py" --demo
  python3 "$INSTALL_DIR/scripts/works_review.py" review --demo

Read the Agent skill guide:
  $INSTALL_DIR/SKILL.md
EOF
