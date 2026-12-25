# AGENTS.md — 冻结历史

封存记录不得修改、格式化、移动或删除，不作为当前行为权威。日常审计跳过其正文与出链，但活跃页面可有意识地引用其历史理由。

一次封存仅允许移动已实施记录（四态档在 `Status: implemented` 下一行增加 `Archived: YYYY-MM-DD`；ADR 档保留原有效状态并补 `Archived: YYYY-MM-DD` 或 frontmatter `archived`），并修复活跃入链。本文件与 `README.md` 属目录元文档，不纳入哈希清单。

封存前先审阅完整差异（`git diff HEAD` 与 `git status --short --untracked-files=all`），再以相同目录、模式与策略只读输出 JSON，逐路径确认 `unsealed_files` 与本次获准封存清单完全相等（出现额外文件、缺项或任何其他错误立即停手重审）。仅在获准封存后，为每个获准文件传入 `--expect-unsealed` 配 `--seal` 执行追加，随后**移除 `--seal` 及全部 `--expect-unsealed` 参数**做只读复检（`<SKILL_DIR>` 替换为本技能绝对路径；ADR 仓改 `--mode adr --notes-dir <ADR目录>`）：

```sh
python3 -I -B "${SKILL_DIR:?}/scripts/notes_guard.py" --root . --mode lifecycle --notes-dir .agents/notes --expect-unsealed "<已审路径>" --seal
python3 -I -B "${SKILL_DIR:?}/scripts/notes_guard.py" --root . --mode lifecycle --notes-dir .agents/notes --format json
```

`--seal` 只为新增归档项原子追加 SHA-256，不移动文件、不重算旧值（禁止缩写开关）。仅查当前清单无法防范正文与清单同时被重写；受保护 CI 禁止运行 `--seal`，须为每个受保护记录目录显式指定 `--notes-dir`、`--mode` 与受保护目标分支的 `--base`。
