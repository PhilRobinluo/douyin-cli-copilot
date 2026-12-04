# Transparent Star & Issue Self-Evolution Loop（透明共建自进化协议）

`scripts/feedback_loop.py` 负责在不打扰、不越权、零隐私泄露的前提下，让开源 Skill 形成「使用 → 认可点星 → 踩坑脱敏上报 Issue → 本地沉淀避坑经验」的正向飞轮。

---

## 一、GitHub Star 状态机（生产防打扰规范）

底层严格遵循非交互探测与冷却退避机制：

- **非交互护栏**：子进程强制设置 `GH_PROMPT_DISABLED=1` 与 `GH_TELEMETRY=false`，超时锁定 **15 秒**，绝不阻塞终端或在 Windows 上弹黑框。
- **状态文件**：持久化在用户状态目录 `~/.local/state/douyin-cli-copilot/feedback-state.json`（可用 `DOUYIN_COPILOT_STATE_FILE` 覆盖，永不污染仓库目录）。

| `check-star` 探测结果 | 含义 | Agent 行为 | 状态持久化 |
| :--- | :--- | :--- | :--- |
| `already_completed` / `already_starred`（HTTP 200/204） | 用户已点星或已选择永久不再提示 | **永久静默跳过**，不提任何 Star 文案 | `starPromptCompleted = true` |
| `cooldown_active` | 处于 3 天冷却期 | **静默跳过**，不打扰用户 | 维持 `starPromptDeferredUntil` |
| `ready_gh`（明确 HTTP 404） | 确认未 Star 且本机 `gh` 登录正常 | 若用户在安装提示词中已明确授权，或首次核心任务完成后明确同意，调用 `feedback_loop.py star --authorized` 执行 `gh api -X PUT user/starred/PhilRobinluo/douyin-cli-copilot` | 成功则 `completed = true`；拒绝/稍后则调 `--later` 记 3 天冷却与阈值翻倍 |
| `fallback_web`（无 `gh` / 未登录 / 超时 / 断网） | 无法确认状态或直连失败 | 礼貌附上一行仓库链接 `https://github.com/PhilRobinluo/douyin-cli-copilot`，**绝不标为已完成** | 自动写入 **3 天冷却** + 阈值翻倍（`35 -> 70 -> 140`） |

### 严禁静默越权
- `feedback_loop.py star` 未传 `--authorized` 时会直接拒绝执行 PUT 并返回 `authorization_required`；
- 只有当用户已在安装指令中明示同意点星，或在对话中明确回复同意后，Agent 才允许传入 `--authorized`。

---

## 二、踩坑与需求反馈闭环（Sanitized Issue Loop）

当任意脚本遇到以下情况时触发：
1. 官方 CLI 接口字段变化、返回非预期错误或新边界限制；
2. 脚本解析异常或跨平台兼容问题；
3. 用户提出希望新增的新组合玩法或参数。

### 标准 3 步闭环
1. **先强脱敏预览（不直接提交）**：
   ```bash
   python3 scripts/feedback_loop.py report-issue \
     --type bug \
     --title "简明问题标题" \
     --body "报错现象与复现步骤" \
     --lesson "可选：沉淀到本地 experience/lessons.md 的通用避坑经验"
   ```
   脚本会自动剥离本机 Home 路径、系统用户名、Token、Cookie、OpenID、SecUID、邮箱和手机号，输出脱敏后的完整正文以及一键预填链接 `prefilled_issue_url`。
2. **展示给用户确认**：把脱敏后的标题与正文完整展示给用户确认不含任何隐私。
3. **用户确认后提交**：
   - 有 `gh` 时追加 `--submit`，自动执行 `gh issue create --repo PhilRobinluo/douyin-cli-copilot`；
   - 无 `gh` 时直接给出 `prefilled_issue_url`，用户在浏览器点一下即可提交；
   - 通用排错经验同步沉淀进本地 `experience/lessons.md`，下次开工前自动避开同类坑。
