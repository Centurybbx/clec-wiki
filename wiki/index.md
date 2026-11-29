# CLEC Wiki

公开、可独立阅读的 CLEC 投资教育主题 Wiki。所有页面以本地 `clec` 语料为证据源，经 `scripts/validate_wiki.py` 校验后发布。

> 非官方学习资料，不构成投资建议。关键数字与观点请回到原始出处。

## 主题

- [4% 提领法则的演变与边界（2018–2026）](topics/4-percent-rule.md) — 从 4% 到 3%，再到按现金比例、Beta、资产倍数与质押方式分档的 2%–4%，并厘清「提领基数」在 2021–2026 年间的一次真实口径变化。

## 导航

- [维护日志](log.md) — 公开版本、语料包、覆盖范围与暂缓主题。
- [贡献与路径说明](../README.md) — 阅读入口、Obsidian 并排布局、环境变量与 Fork/PR 流程。
- [clec-wiki Skill](../skills/clec-wiki/SKILL.md) — Agent 的查、核、写、同步与双角色边界。
- [校验脚本](../scripts/validate_wiki.py) — 零第三方依赖的 Wiki 校验 CLI。

## 如何使用

1. 从上面的主题页开始；每页顶部有 `last_verified_pack` 与 `coverage`。
2. 正文中的 `[E1]`、`[E2]` 等标记对应页底的「证据与核验索引」。
3. 需要核对原话时，用 `clec read <doc_id> --json` 回查；索引中保留了 `work_id`、`doc_id` 与最短逐字 `quote`。
4. 个人问题、持仓与资产数字请写到个人笔记目录，不要写进公开 Wiki。
