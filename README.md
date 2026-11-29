# CLEC Wiki

一个独立、公开、可验证的 CLEC 投资教育主题 Wiki。它把本地 `clec` 离线语料中的跨年观点整理成可读页面，并用逐条证据索引保留回查路径。

公共只读资料与个人可写笔记物理隔离；公共贡献走 Fork/PR，避免多人直接写同一份公共文件。

> 非官方学习资料，不构成投资建议。所有投资决策请自行判断，并在需要时咨询合格专业人士。

## 两种入口

### 1. 直接在 GitHub 阅读

- [Wiki 首页](wiki/index.md) — 按主题浏览。
- [维护日志](wiki/log.md) — 公开版本、语料包、覆盖范围、暂缓主题。
- [4% 提领法则的演变与边界（2018–2026）](wiki/topics/4-percent-rule.md) — 首个跨年主题页。

### 2. 给 Agent 的一句话安装

> 安装本仓库的 `skills/clec-wiki` 技能，并把公共 Wiki 只读克隆到 `~/.local/share/clec/wiki`；个人笔记放在 `~/.local/share/clec/notes`。

手动安装（把 `<public-wiki-repo-url>` 换成实际公开仓库地址）：

```sh
git clone <public-wiki-repo-url> "$HOME/.local/share/clec/wiki"
mkdir -p "$HOME/.local/share/clec/notes"
```

公共 Wiki 是只读副本。不要在 `wiki` 目录里直接写个人笔记；个人内容写入 notes 目录，或通过 Fork/PR 贡献到公共 Wiki。

## 路径布局

### 普通读者默认

| 用途 | 默认路径 | 权限 |
|---|---|---|
| 公共 Wiki | `~/.local/share/clec/wiki` | 只读 |
| 个人笔记 | `~/.local/share/clec/notes` | 可写 |

### Obsidian 并排布局

推荐在一个 Vault 中并排：

```text
<Vault>/
└── CLEC/
    ├── 公共资料/   ← 本仓库的只读克隆
    └── 个人笔记/   ← 个人可写笔记
```

这样公共资料与个人笔记在同一 Vault 中可见、可搜索，但写入边界清楚。若外层 Vault 本身使用 Git，把 `CLEC/公共资料/` 加入外层 `.gitignore`，避免把公共 Wiki 当作个人仓库内容提交。

### 环境变量覆盖

```sh
export CLEC_WIKI_DIR="$HOME/.local/share/clec/wiki"
export CLEC_NOTES_DIR="$HOME/.local/share/clec/notes"
```

初始化时用 `realpath` 解析两个目录。`wiki_dir == notes_dir`，或任一目录位于另一目录内部，都会被拒绝：

```sh
python3 scripts/validate_wiki.py --check-paths "$CLEC_WIKI_DIR" "$CLEC_NOTES_DIR"
```

这条检查同时覆盖符号链接：两个路径都会先 `Path.resolve()`，再比较包含关系。

## 页面标准

- 只用标准 Markdown 相对链接；GitHub 网页与 Obsidian 均可读；不使用 `[[wikilinks]]`。
- 主题页顶部 YAML frontmatter：`id`、`last_verified_pack`、`coverage`、`updated_at`。
- 正文用 `[E1]`、`[E2]` 等稳定页面内 ID 标注证据。
- 页底固定 `## 证据与核验索引`，内含 `yaml` 代码块，`evidence:` 列表每项含 `id`、`work_id`、`doc_id`、`quote`。
- `quote` 是能定位原文的最短逐字摘录；不改写、不补写。
- 公开页面只放原创综合与最短引用，不复制完整逐字稿。

## 本地校验

```sh
python3 scripts/validate_wiki.py
python3 scripts/validate_wiki.py --verify-clec --clec-bin /Users/century/.local/bin/clec
python3 -m pytest
```

若系统 Python 没有 pytest：

```sh
uv run --with pytest pytest
```

`--verify-clec` 会对每条证据调用 `clec read <doc_id> --json`，检查退出码、`work_id` 与 `quote`（空白规范化后）是否为 `body` 的子串。

## 贡献流程

1. Fork 本仓库，新建分支。
2. 用 `clec search`、`clec outline`、`clec read` 找到跨年证据；只引用真实返回的日期、标题、`origin_url`、`work_id`、`doc_id`、`quote`。
3. 编辑 `wiki/topics/` 页面，更新 `wiki/index.md` 与 `wiki/log.md`。
4. 运行 `python3 scripts/validate_wiki.py --verify-clec` 和 `pytest`。
5. 提交 PR，说明新增/修改的主题、证据数量、覆盖年份与仍存缺口。

公开贡献不得包含：个人提问原文、持仓、资产规模、税务身份、联系方式或其他可识别个人信息。观点演变必须给出两端可排序日期与逐字摘录，并区分「条件差异」与「真实口径变化」。

## 免责声明

本 Wiki 是非官方学习整理，不构成投资、税务、法律或会计建议。`clec` 语料中的自动逐字稿与摘要未经逐字人工校对，关键数字与观点请回查原始出处。市场有风险，投资需谨慎。
