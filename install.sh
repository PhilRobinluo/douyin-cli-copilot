#!/usr/bin/env bash
set -euo pipefail

REPO_URL="${DOUYIN_COPILOT_REPO_URL:-https://github.com/PhilRobinluo/douyin-cli-copilot.git}"
INSTALL_DIR="${DOUYIN_COPILOT_DIR:-$HOME/.agents/skills/douyin-cli-copilot}"
CLAUDE_SKILLS_DIR="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"
CLAUDE_LINK_PATH="$CLAUDE_SKILLS_DIR/douyin-cli-copilot"
OFFICIAL_INSTALLER_URL="https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/install.sh"
WITH_OFFICIAL_CLI=0

for arg in "$@"; do
  case "$arg" in
    --with-official-cli) WITH_OFFICIAL_CLI=1 ;;
    -h|--help)
      cat <<EOF
Douyin CLI Copilot Installer (macOS / Linux)

Usage:
  bash install.sh [--with-official-cli]

Options:
  --with-official-cli   Also install/update ByteDance's official douyin-open-cli
                        from the official HTTPS release endpoint.
EOF
      exit 0
      ;;
  esac
done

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

link_skill_dir() {
  local parent_root="$1"
  local skills_dir="$2"
  local label="$3"
  local link_path="$skills_dir/douyin-cli-copilot"
  if [ -d "$parent_root" ] || [ -d "$skills_dir" ]; then
    mkdir -p "$skills_dir"
    if [ -L "$link_path" ]; then
      ln -sfn "$INSTALL_DIR" "$link_path"
      ok "Updated symlink for $label: $link_path -> $INSTALL_DIR"
    elif [ -e "$link_path" ]; then
      warn "Skipped $label link because $link_path already exists and is not a symlink."
    else
      ln -s "$INSTALL_DIR" "$link_path"
      ok "Linked for $label: $link_path -> $INSTALL_DIR"
    fi
  fi
}

link_skill_dir "$HOME/.claude" "$CLAUDE_SKILLS_DIR" "Claude Code"
link_skill_dir "$HOME/.gemini/antigravity" "$HOME/.gemini/antigravity/skills" "Antigravity"

# Optional one-shot install of official douyin-open-cli
if [ "$WITH_OFFICIAL_CLI" -eq 1 ]; then
  if command -v curl >/dev/null 2>&1; then
    info "Installing/updating official douyin-open-cli from ByteDance HTTPS release..."
    tmp_dir="$(mktemp -d)"
    trap 'rm -rf "$tmp_dir"' EXIT
    curl --fail --location --proto '=https' --proto-redir '=https' \
      "$OFFICIAL_INSTALLER_URL" --output "$tmp_dir/install.sh"
    sh "$tmp_dir/install.sh"
    ok "Official douyin-open-cli installation finished"
  else
    warn "curl not found; cannot auto-install official douyin-open-cli. See references/install-and-auth.md."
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
  info "Run again with --with-official-cli, or read $INSTALL_DIR/references/install-and-auth.md."
  info "You can still test all 9 workflows offline right now with --demo."
fi

printf "\n%bInstallation complete.%b\n" "$BOLD" "$NC"
cat <<EOF

Quick preflight & offline demo (zero login required):
  python3 "$INSTALL_DIR/scripts/dy.py" doctor
  python3 "$INSTALL_DIR/scripts/dy.py" topic-check --demo
  python3 "$INSTALL_DIR/scripts/dy.py" account --demo
  python3 "$INSTALL_DIR/scripts/dy.py" radar --demo
  python3 "$INSTALL_DIR/scripts/dy.py" autopsy --demo
  python3 "$INSTALL_DIR/scripts/dy.py" rescue --demo
  python3 "$INSTALL_DIR/scripts/dy.py" guard --demo
  python3 "$INSTALL_DIR/scripts/dy.py" mirror --demo
  python3 "$INSTALL_DIR/scripts/dy.py" review --demo
  python3 "$INSTALL_DIR/scripts/dy.py" avatar status --demo

Read the Agent skill guide:
  $INSTALL_DIR/SKILL.md
EOF
