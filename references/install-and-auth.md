# 官方 `douyin-open-cli` 跨平台安装、扫码登录与升级手册

> 按需加载：仅当 `python3 scripts/doctor.py` 报告未安装官方 CLI、登录过期/缺失或需升级时阅读本文件。
> 官方上游权威指南：[douyin-open-cli-installation-guide.md](https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/douyin-open-cli-installation-guide.md)

---

## 一、安装官方 `douyin-open-cli`

支持 macOS、Linux、Windows 的 Intel/AMD 与 ARM64 平台（注：官方 PC 设备 SDK 暂不支持 Linux arm64 扫码发码）。

### macOS / Linux

```sh
tmp_dir="$(mktemp -d)"
curl --fail --location --proto '=https' --proto-redir '=https' \
  'https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/install.sh' \
  --output "$tmp_dir/install.sh" &&
sh "$tmp_dir/install.sh"
rm -rf "$tmp_dir"
```

- 默认安装路径：二进制 `~/.local/bin/douyin-open-cli`，配套 Skill `~/.agents/skills/douyin-open-cli/`（可用 `--bin-dir` / `--skills-dir` 自定义）。
- 若终端提示找不到命令，将 `~/.local/bin` 加入 `PATH`：
  ```sh
  export PATH="$HOME/.local/bin:$PATH"
  ```
- 也可在安装本仓库时直接附加 `--with-official-cli` 一并完成安装。

### Windows (PowerShell 5.1 / 7)

无需管理员权限或 Node.js，查看并确认官方脚本来源可信后执行：

```powershell
$installer = Join-Path $env:TEMP "douyin-open-cli-install.ps1"
Invoke-WebRequest -UseBasicParsing `
  "https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/install.ps1" `
  -OutFile $installer
# Bypass 仅作用于当前进程，不修改系统执行策略
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer -AddToPath
```

- 默认安装路径：二进制 `%LOCALAPPDATA%\douyin-open-cli\bin\douyin-open-cli.exe`，Skill `%USERPROFILE%\.agents\skills\douyin-open-cli\`（可用 `-BinDir` / `-SkillsDir` 自定义）。
- `-AddToPath` 仅追加用户级 PATH，重开终端或 Agent 后生效；也可通过 `DOUYIN_CLI_BIN` 环境变量显式指定完整 `.exe` 路径。

---

## 二、Agent 非阻塞扫码登录 SOP（核心规范）

普通终端可直接运行 `douyin-open-cli auth login`；**在 AI Agent 中必须使用非阻塞两步流**，避免进程阻塞挂起：

1. **发起待确认扫码**：
   ```sh
   douyin-open-cli auth login --begin
   ```
   - 若返回已有有效票据覆盖默认 scope，直接复用，无需重新请码。
   - 若返回 `pending` 与 `data.qr_image_path`（PNG 临时路径）：
     1. 先向用户展示合规提示文案：
        > 请用抖音「扫一扫」扫描下方二维码，完成登录。在使用前请阅读[CLI使用说明](https://lf3-cdn-tos.draftstatic.com/obj/ies-hotsoon-draft/microapp/86028a46-aa98-44d8-96eb-7b6add11cbe9.html)并知悉可能风险，完成后回复「已确认」，我会核对登录结果。
     2. **直接向用户展示 `qr_image_path` 这张 PNG 图片**（本地宿主用绝对路径渲染图片；仅支持公网 URL 的对话宿主需先经宿主附件上传通道转成可访问图链，失败才退回 `verification_url` 文字链接；仅在工具内部读取图片不算展示给用户）。
2. **等待用户回复「已确认」后串行完成**：
   ```sh
   douyin-open-cli auth login --complete
   ```
   - 若仍返回 `pending`，按响应里的 `retry_after_seconds` 等待后再串行调用，**严禁并发轮询**，也不要重复 `--begin` 覆盖有效二维码。
   - 二维码属于短期个人授权凭据，仅向当前发起登录的用户展示，严禁公开发布。

---

## 三、票据过期与受限沙箱兜底

1. **勿盲目 `auth logout`**：先跑 `python3 scripts/doctor.py`（底层调 `douyin-open-cli auth status`）。
   - 如果 `credential_status == "expired"` 但当前任务所需 scope 已完整：官方 CLI 会在下次业务命令前**自动尝试用 Refresh Token 续期**，仅在明确返回 `AUTH_REQUIRED` 时再走上面的扫码流。
   - 不要因为单个接口报参数错误、空列表或无关分身权限缺失就注销重登。
2. **受限沙箱无法写 macOS Keychain / 系统缓存时**：
   - 可设置固定绝对路径环境变量 `DOUYIN_OPEN_CLI_AUTH_DIR`（如私有临时目录），并在 `begin`、`complete`、业务命令与 `logout` 中**全程保持同一个目录**。
   - 注意该目录包含未加密凭据，严禁放进 Git 仓库或共享目录。

---

## 四、版本检查与跨平台升级

- **24 小时自动检测特性**：官方 CLI 在执行普通业务命令时每 24 小时检查一次新版，macOS/Linux 发现新版后会自动下载校验并切换新版执行；升级提示输出在 `stderr`，`stdout` 仍保持合法 JSON，本工具的 `dy_common.py` 已做容错兼容。
- **macOS / Linux 手动检查与升级**：
  ```sh
  douyin-open-cli --version
  douyin-open-cli self update --check
  douyin-open-cli self update
  ```
- **Windows 升级（重要差异）**：
  - Windows **暂不支持** `douyin-open-cli self update`；请重新下载最新 `install.ps1` 并追加 `-Force -AddToPath`：
    ```powershell
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer -Force -AddToPath
    ```
  - PowerShell 传递复杂 JSON 时优先写入**无 BOM 的 UTF-8 文件**并用 `--data '@publish.json'` 传入，不要照搬 Bash 的 `\` 换行和单引号。
