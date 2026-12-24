# AGENTS.md — 冻结历史

封存记录不得修改、格式化、移动或删除，不作为当前行为权威。日常审计跳过其正文与出链，但活跃页面可有意识地引用其历史理由。

一次封存仅允许移动已实施记录、在 `Status: implemented` 下一行增加 `Archived: YYYY-MM-DD`，并修复活跃入链。单语记录与归档附件分别纳入哈希清单，不自动推断其他语言或未核准文件。

先人工审阅完整封存差异（`git diff HEAD` 与 `git status --short --untracked-files=all`），再从目标仓库根目录执行（将 `<SKILL_DIR>` 替换为本技能实际路径；ADR 仓库改为 `--mode adr --notes-dir <ADR目录>`）：

```sh
python3 "<SKILL_DIR>/scripts/notes_guard.py" --root . --mode lifecycle --notes-dir .agents/notes --seal
python3 "<SKILL_DIR>/scripts/notes_guard.py" --root . --mode lifecycle --notes-dir .agents/notes --base <可信目标分支提交>
```

`--seal` 只为新增归档项原子追加 SHA-256，不移动文件、不重算旧值（禁止缩写开关）。仅查当前清单无法防范正文与清单同时被重写；CI 须为每个受保护记录目录显式指定 `--notes-dir`、`--mode` 与受保护目标分支的 `--base`，禁止取用未经核实的 PR 环境值。
