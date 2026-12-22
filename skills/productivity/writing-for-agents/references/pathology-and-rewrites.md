# P01–P12 · 从症状到可复查的改写

These anonymized examples illustrate decisions. Substitute verified local targets before using them.

| ID / symptom | Before / 原意 | After / 改写 | Check / 复核 |
| --- | --- | --- | --- |
| P01 No-op | 务必全面 | 为每个候选原因列一个可证伪预测 | Compare uncovered causes with the slogan removed |
| P02 Cached environment | 逐行复制目录树 | 查当前清单定位文件，正文只写允许的依赖方向 | Rename a fixture and repeat lookup |
| P03 Sprawl | 每次通读五份材料 | 改操作断言查实现与测试，移动页面查入链，兼有则都查 | Trace reads for each branch |
| P04 Weak pointer | 五类稿件都指向引言 | 审稿回复读“审稿回复”，混合稿按用途逐段选节 | Verify the landing section answers the question |
| P05 Indirection | 两份技能互相要求通读 | 首个入口按文件和标题合并所需小节，各读一次 | Trace both starting points for cycles |
| P06 Sediment | 上次修过，旧命令也能用 | 验证节维护现行命令，排障节只补适用例外 | Check the owner and run in isolation if permitted |
| P07 Conflict | 总则要求全测，示例允许跳过 | 保留全测，只有总则明确豁免的范围才能跳过 | Test one file inside and outside any exemption |
| P08 Negation | 勿泄密，勿误发 | 用模拟通知和隔离数据，禁止实发或复制秘密 | Confirm zero external calls and inspect sanitized output |
| P09 Brittle mandate | 无论如何调用导出工具 | 核对目标后导出，缺目标时保留草稿并列缺项 | Omit target and verify no write |
| P10 Early finish | 修好入链 | 列出旧入链，逐一核新路径和片段，报告断链与未核范围 | Reconcile counts with source list |
| P11 Prose enforcement | 手工检查缩进和引号 | 运行项目格式检查，记录退出码和未覆盖文件 | Introduce a formatting error in a fixture |
| P12 Blind acceptance | 脱敏后交付 | 扫描交付副本，复核命中并记录范围，未决项清零前停止交付 | Seed a synthetic identifier and verify the stop |

## Two controls for pointer audits / 错指与有效异指

A working link to “Introduction” fails a request for the response template if that section only describes background.
Read the landing text and require the response fields. A missing section is unchecked until located.
版本甲的“联合校订”和版本乙的“第八节”若都给出相同的限定词核查要求，应分别通过。
强行统一节号可能破坏其中一版。按版本、请求、实际落点、取得的信息记录结果。

Identical paragraphs may come from a single generator. Check provenance and standalone delivery before consolidating.
Keep the shared source authoritative and test each rendered copy for reachability.
