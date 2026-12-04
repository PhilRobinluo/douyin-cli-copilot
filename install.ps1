[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path $env:USERPROFILE ".agents\skills\douyin-cli-copilot"),
    [string]$RepoUrl = "https://github.com/PhilRobinluo/douyin-cli-copilot.git",
    [switch]$SkipClaudeLink
)

$ErrorActionPreference = "Stop"

function Write-Info($msg) { Write-Host "[info] $msg" -ForegroundColor Cyan }
function Write-Ok($msg)   { Write-Host "[ok]   $msg" -ForegroundColor Green }
function Write-Warn($msg) { Write-Host "[warn] $msg" -ForegroundColor Yellow }

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    throw "Missing required dependency: git. Please install Git for Windows first."
}

$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonCmd) {
    $pythonCmd = Get-Command py -ErrorAction SilentlyContinue
}
if (-not $pythonCmd) {
    throw "Missing required dependency: python (Python 3.9+)."
}

$parentDir = Split-Path -Parent $InstallDir
if (-not (Test-Path $parentDir)) {
    New-Item -ItemType Directory -Path $parentDir -Force | Out-Null
}

Write-Info "Target skill directory: $InstallDir"
if (Test-Path (Join-Path $InstallDir ".git")) {
    Write-Info "Existing repository found. Pulling latest changes..."
    git -C $InstallDir pull --ff-only
    Write-Ok "Updated douyin-cli-copilot"
} elseif (Test-Path $InstallDir) {
    throw "Directory already exists and is not a git repository: $InstallDir"
} else {
    Write-Info "Cloning $RepoUrl ..."
    git clone --depth 1 $RepoUrl $InstallDir
    Write-Ok "Cloned douyin-cli-copilot"
}

if (-not $SkipClaudeLink) {
    $claudeRoot = Join-Path $env:USERPROFILE ".claude"
    if (Test-Path $claudeRoot) {
        $claudeSkills = Join-Path $claudeRoot "skills"
        if (-not (Test-Path $claudeSkills)) {
            New-Item -ItemType Directory -Path $claudeSkills -Force | Out-Null
        }
        $linkPath = Join-Path $claudeSkills "douyin-cli-copilot"
        if (-not (Test-Path $linkPath)) {
            try {
                New-Item -ItemType Junction -Path $linkPath -Target $InstallDir | Out-Null
                Write-Ok "Linked for Claude Code (Junction): $linkPath -> $InstallDir"
            } catch {
                Write-Warn "Could not create Junction at $linkPath. You can reference $InstallDir directly."
            }
        } else {
            Write-Info "Claude skill entry already exists: $linkPath"
        }
    }
}

$cliCmd = Get-Command douyin-open-cli -ErrorAction SilentlyContinue
$defaultWinCli = Join-Path $env:LOCALAPPDATA "douyin-open-cli\bin\douyin-open-cli.exe"
if ($cliCmd) {
    $ver = (& $cliCmd.Source --version 2>$null | Select-Object -First 1)
    Write-Ok "Detected official CLI: $ver"
} elseif (Test-Path $defaultWinCli) {
    $ver = (& $defaultWinCli --version 2>$null | Select-Object -First 1)
    Write-Ok "Detected official CLI at $defaultWinCli : $ver"
} else {
    Write-Warn "douyin-open-cli not found in PATH or %LOCALAPPDATA%\douyin-open-cli\bin."
    Write-Info "You can still try every workflow offline with --demo."
}

Write-Host ""
Write-Host "Installation complete." -ForegroundColor White
Write-Host "Quick try (offline demo):"
Write-Host "  python `"$InstallDir\scripts\viral_radar.py`" --demo"
Write-Host "  python `"$InstallDir\scripts\video_autopsy.py`" --demo"
Write-Host "  python `"$InstallDir\scripts\favorites_rescue.py`" --demo"
Write-Host "  python `"$InstallDir\scripts\comment_guard.py`" --demo"
Write-Host "  python `"$InstallDir\scripts\mirror_digest.py`" --demo"
Write-Host "  python `"$InstallDir\scripts\works_review.py`" review --demo"
Write-Host ""
Write-Host "Skill guide: $InstallDir\SKILL.md"
