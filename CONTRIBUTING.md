# Contributing to Douyin CLI Copilot

欢迎任何形式的贡献（不需要写代码也能帮忙）：

## 1. 铁律约束（提交 PR 前必读）
1. **零第三方依赖**：`scripts/` 与 `tests/` 仅允许使用 Python 3.9+ 标准库，严禁引入 `pip` 依赖。
2. **安全红线不可碰**：
   - 严禁添加批量评论他人视频、自动抢热评、跨号引流或无水印抓取功能；
   - 所有写操作必须保持 `--dry-run` 预检或非公开可见（`private`/`friends`），严禁静默公开发布；
   - 所有外部抓回的文本必须经过零宽剥离与随机 `nonce` 数据围栏。
3. **零隐私入库**：严禁提交 `.env*`、真实用户导出 JSON/CSV、`open_id`、`sec_uid`、Cookie 或本机绝对路径；所有演示数据只能放在 100% 虚构的 `data/demo-sample.json`。

## 2. 本地验证
```bash
python3 -m py_compile scripts/*.py tests/*.py
python3 -m unittest discover -s tests -v
python3 scripts/dy.py doctor --demo
```

## 3. 非代码贡献同样受欢迎
- 遇到官方 `douyin-open-cli` 新坑或字段变化，直接运行 `python3 scripts/dy.py issue --type bug ...` 一键脱敏提 Issue；
- 分享 Windows / Linux 实测兼容性与新的合规组合玩法思路。
