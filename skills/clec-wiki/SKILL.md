---
name: clec-wiki
description: Query, verify, write, and sync the public CLEC wiki with strict public-read-only and personal-notes isolation. 查证 CLEC 语料并维护可回查的公开主题页。
---

# CLEC Wiki Skill

## 0. 默认角色

- 默认 `role=reader`。读者角色只读公共 Wiki、只写个人笔记。
- 只有用户明确说 `role=maintainer`，并绑定官方工作区时，才进入维护者模式。
- 角色不清时，按 `role=reader` 处理，并先问清楚再写入。

## 1. 路径与隔离

### 默认路径

| 用途 | 默认路径 | 权限 |
|---|---|---|
| 公共 Wiki | `~/.local/share/clec/wiki` | 只读 |
| 个人笔记 | `~/.local/share/clec/notes` | 可写 |

### Obsidian 并排布局

```text
<Vault>/CLEC/公共资料   ← 公共 Wiki 的只读克隆
<Vault>/CLEC/个人笔记   ← 个人可写笔记
```

两个目录在同一 Vault 中并排可见。若外层 Vault 使用 Git，把 `CLEC/公共资料/` 加入外层 `.gitignore`。

### 环境变量覆盖

```sh
export CLEC_WIKI_DIR="$HOME/.local/share/clec/wiki"
export CLEC_NOTES_DIR="$HOME/.local/share/clec/notes"
```

初始化时必须先解析 `realpath`，再拒绝以下情况：

- `wiki_dir == notes_dir`
- `wiki_dir` 位于 `notes_dir` 内部
- `notes_dir` 位于 `wiki_dir` 内部

优先调用公共 Wiki 里的校验器：

```sh
python3 "$CLEC_WIKI_DIR/scripts/validate_wiki.py" \
  --check-paths "$CLEC_WIKI_DIR" "$CLEC_NOTES_DIR"
```

校验器内部使用 `Path.resolve()`，因此符号链接也会被展开后比较。检查失败时停止初始化，要求用户改路径；不要擅自创建嵌套目录或把笔记写进公共 Wiki。

## 2. 查（Query）

先确认语料包，再检索：

```sh
clec stats
clec search '提领率' '4% rule' --limit 10
clec search '提领率' --kind transcript --from 2021-01-01 --to 2026-12-31
```

- 用 1–4 个短关键词分别检索；CLI 会融合排序。繁简与同义词由数据包扩展。
- 需要看某一集的结构时，先 `clec outline <work_id>`，再 `clec read <doc_id> --context 1`。
- 核对数字或观点时，优先 `transcript` / `doc` / `qa` 原文；`summary` 只作导航，除非它本身就是待引用的公开整理页。
- 记录 `clec stats` 的 `pack_version`，写入页面 frontmatter 的 `last_verified_pack`。
- 查看 `known_gaps` 与 `disclaimer`；不要从被隔离的集数推断结论。
- 绝不编造日期、标题、`origin_url`、`work_id`、`doc_id` 或 `quote`。`origin_url` 为空时，明确标注「本地离线逐字稿，无公开链接」。

退出码：`3` 索引缺失（先 `clec sync`），`4` 未知 work/doc ID，`5` 网络或校验失败。

## 3. 核（Verify）

每条公开主张都要落成一条证据：

```yaml
evidence:
  - id: E1
    work_id: ep-00335
    doc_id: p_ep-00335_tr_f556b78a_0000
    quote: "我們用3% rule,我們用各種case"
```

规则：

- `quote` 是能定位原文的最短逐字摘录；不改写、不补标点、不翻译。
- 用 `clec read <doc_id> --json` 回查 `work_id` 与 `body`；`quote` 在空白规范化后必须是 `body` 的子串。
- 正文用 `[E1]`、`[E2]` 等页面内稳定 ID 标注；每个 ID 至少被引用一次，且不能引用未定义的 ID。
- 页底固定 `## 证据与核验索引`，内含一个 `yaml` 代码块，顶层为 `evidence:` 列表。
- 公开页只放原创综合与最短引用，绝不复制完整逐字稿。

提交前运行：

```sh
python3 scripts/validate_wiki.py --verify-clec --clec-bin /Users/century/.local/bin/clec
```

## 4. 写（Write）

### 页面标准

- 只用标准 Markdown 相对链接；GitHub 网页与 Obsidian 原生都可读；不使用 `[[wikilinks]]`。
- 顶部 YAML frontmatter 必须含：

```yaml
---
id: 4-percent-rule
last_verified_pack: "2026-11-24"
coverage: "2018-11-12 – 2026-07-04"
updated_at: 2026-11-29
---
```

- 正文保留可读的行内引用（标题、日期、`origin_url` 链接）与 `[E#]` 标记。
- 页底固定：

````markdown
## 证据与核验索引

```yaml
evidence:
  - id: E1
    work_id: <work_id>
    doc_id: <doc_id>
    quote: "<最短逐字摘录>"
```
````

### 观点演变

写「观点演变」时：

- 两端都要有可排序的说话日期（`YYYY-MM-DD`）。
- 两端都要有逐字原文摘录，不能用二手概述代替。
- 明确区分：
  - **条件差异**：同一时期因现金比例、Beta、资产倍数、质押方式、个人情境不同而并存的口径。
  - **真实口径变化**：同一问题在不同年份被重新定义，例如提领基数从「当下资产」改为「期初资产」。
- 若证据只支持某一集的条件性说法，不要把它写成全时段结论。

## 5. 同步（Sync）

公共 Wiki 对读者是只读的。同步前：

1. 验证 remote 是预期的公开仓库：

   ```sh
   git -C "$CLEC_WIKI_DIR" remote get-url origin
   ```

2. 验证工作区干净：

   ```sh
   git -C "$CLEC_WIKI_DIR" status --porcelain
   ```

3. 只有 remote 正确且工作区干净时，才运行：

   ```sh
   git -C "$CLEC_WIKI_DIR" pull --ff-only
   ```

如果本地有修改，或网络不可用：

- 保持工作区原样，不 `stash`、不 `reset`、不 `clean`、不强行覆盖。
- 降级为本地只读模式：继续用现有内容回答，并明确告诉用户「本次未同步」。
- 不要为了同步成功而删除用户的本地改动。

## 6. 双角色边界（Dual-Role Boundaries）

### `role=reader`（默认）

- 问答**绝不自动写盘**。
- 用户说「记下来」时，只写入个人笔记目录 `CLEC_NOTES_DIR`；不要写 `CLEC_WIKI_DIR`。
- 用户想把内容放进公共 Wiki 时，走 Fork/PR；读者角色不直接 commit/push 公共仓库。
- 个人笔记可以包含个人问题、持仓、资产数字；公共页面不可以。

### `role=maintainer`

进入条件（两者都要）：

1. 用户明确声明 `role=maintainer`。
2. 当前工作区绑定官方公共 Wiki 仓库。

用户说「沉淀到公共 Wiki」时：

1. 先起草页面改动与证据索引。
2. 展示**完整 diff**（至少包含 `git diff -- wiki/`）。
3. 只有用户明确复核确认后，才 commit/push。
4. 提交前剥离全部私人内容：个人提问原文、持仓、资产规模、税务身份、联系方式、可识别信息。
5. 如果 diff 中仍含私人数据，停止并请求用户确认删除。

## 7. 贡献与免责声明

- 公共贡献走 Fork → 分支 → 页面/证据 → `validate_wiki.py --verify-clec` → PR。
- PR 说明中写清：主题、证据数量、覆盖年份、仍存缺口。
- 不复制完整逐字稿；只用原创综合与最短引用。
- 本 Wiki 是非官方学习整理，不构成投资、税务、法律或会计建议。语料中的自动逐字稿与摘要未经逐字人工校对，关键数字与观点请回查原始出处。
