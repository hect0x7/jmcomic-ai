<div align="center">
  <img src="images/header.png" alt="JMComic AI" width="200" />

  <p><i>都什么时代了还在用传统方式看本？</i></p>
  <p><i>从<code>人机交互</code> 到 <code>人智交互</code>，<b>把你的一切本子需求都扔给 AI</b>！</i></p>

  [![PyPI version](https://img.shields.io/pypi/v/jmcomic-ai?color=blue&logo=pypi&logoColor=white)](https://pypi.org/project/jmcomic-ai/)
  [![PyPI Downloads](https://img.shields.io/pypi/dm/jmcomic-ai?color=green&logo=pypi&logoColor=white)](https://pypi.org/project/jmcomic-ai/)
  [![Python Version](https://img.shields.io/badge/python-≥3.10-blue?logo=python)](https://www.python.org/)
  [![GitHub license](https://img.shields.io/github/license/hect0x7/jmcomic-ai)](https://github.com/hect0x7/jmcomic-ai/blob/master/LICENSE)
  [![GitHub stars](https://img.shields.io/github/stars/hect0x7/jmcomic-ai?style=social)](https://github.com/hect0x7/jmcomic-ai)
</div>

<div align="center">

https://github.com/user-attachments/assets/98f6ca35-9b74-4f93-ab00-444455630075

</div>

---

## 📖 项目简介

传统的爬虫工具虽然高效，但在面对模糊需求时往往力不从心——你必须记住精确的 ID 或关键字，还要手动配置各种参数。

**JMComic AI（jmai）** 为 [JMComic-Crawler-Python](https://github.com/hect0x7/JMComic-Crawler-Python) 补上了自然语言交互能力：提供开箱即用的 **`jmai` 命令行工具**、配套 **Agent Skill** 以及可选的 **42 个 MCP 工具**，覆盖内容发现、收藏与评论、账号互动、下载和导出，让你像聊天一样直接把需求交给 AI。

![项目介绍](https://raw.githubusercontent.com/hect0x7/hect0x7/master/images/jmcomic-intro-main.png)

接入方式上，项目提供两条**独立的** AI 集成路线，**二选一**即可：

| 路线 | 技术类比 | AI 怎么「理解」 | AI 怎么「动手」 | 适用场景 |
|:---|:---|:---|:---|:---|
| 🧠 [**Skills + CLI**](https://agentskills.io)（推荐） | AI 的操作手册 + 命令行工具 | 阅读 `SKILL.md` 按需加载规则与文档 | 直接运行 `jmai` 命令（`--json`） | 适合 Claude Code、Codex、Gemini CLI 等本地 Agent 与终端用户，免起服务、即装即用 |
| 🔌 [**MCP**](https://modelcontextprotocol.io)（可选） | AI 的 USB-C 接口 | 阅读工具的 description | 通过协议调用工具（需安装 `jmcomic-ai[mcp]`） | 适合不支持 Skills 规范、或需要独立部署服务的场景 |

> [!IMPORTANT]
> 两条路线各自**自成体系**，不建议混用，选择其一即可。

### 📸 功能示例

| 下载并生成 PDF / ZIP | 搜索本子 | 查看本子详情 | 查看排行榜 |
| :---: | :---: | :---: | :---: |
| ![Download and PDF](images/sample_download_album_convert_pdf.png) | ![Search Album](images/sample_search_album.png) | ![Get Album Detail](images/sample_get_album.png) | ![Month Ranking by Likes](images/sample_month_ranking_by_score.png) |
| **修改下载配置** | **查看评论** | **添加收藏** | |
| ![Update Option](images/sample_update_option.png) | ![Get Album Comments](images/sample_get_comment.png) | ![Add Favorite Album](images/sample_add_favorite_album.jpg) | |

---

## ✨ 功能清单

```text
用户 ──自然语言──▶ AI Agent（Claude / Codex / Gemini 等）
                     ├── Skills + jmai CLI（推荐）
                     └── MCP（可选，jmcomic-ai[mcp]）
                                      │
                                      ▼
                                    jmai（命令封装 · 任务控制 · 登录管理）
                                      │
            ┌─────────────────────────┼──────────────────────┐
            ▼                         ▼                      ▼
         jmcomic               jm-view-server           JMComic-APK
        (核心引擎)            (jms 本地 / 手机看本)      (最新安卓 APK)
  搜索 · 榜单 · 详情 · 评论
  收藏 · 签到 · 下载 · 导出
```

- **全量 JMComic 能力**：覆盖搜索、榜单、详情、评论、收藏、签到、追更、下载与后处理（ZIP / PDF / 长图 / 元数据），统一支持 `--json` 输出、字段裁剪与 CSV 导出
- **下载任务控制**：支持下载前预览、分层并发、后台运行、协作取消与仅重试未完成项，运行日志按任务独立落盘
- **登录态与诊断**：登录态保存至 `option.yml` 与 `jmcomic` / `jms` 互通；内置配置结构查询、语法校验与域名可用性检测（`jmai doctor --domains`）
- **生态联动**：一键拉取并校验最新安卓 APK（[`JMComic-APK`](https://github.com/hect0x7/JMComic-APK)）；下载后可直连 [`jm-view-server`](https://github.com/hect0x7/jm-view-server)（`jms`）本地浏览器/手机看本
- **双接入方式**：一键安装跨平台 Agent Skill（Claude / Codex / Gemini）配合 `jmai` CLI；按需可选 `jmcomic-ai[mcp]`（42 个工具支持 `--toolsets` 分组，兼容 stdio / HTTP / SSE）

---

## 📦 快速开始

### 方式一：让 AI 帮你装（推荐）

把下面两行直接发给你的 Agent（Claude Code / Codex / Gemini CLI 等）：

```txt
https://github.com/hect0x7/jmcomic-ai
帮我安装 jmcomic-ai 的 skills
```

### 方式二：终端手动安装

```bash
pip install -U jmcomic-ai
jmai skills install
```

- 推荐使用 `uv` 隔离安装：`uv tool install jmcomic-ai`（可避免依赖冲突与系统 Python 限制）；非交互一键安装全部平台可运行 `jmai skills install --platform all --yes`。
- 后续版本升级直接运行 `jmai update`；卸载 Skill 运行 `jmai skills -u`。

<details>
<summary>改用 MCP 接入（可选）</summary>
<br>

先安装 `[mcp]` 可选依赖：`pip install -U "jmcomic-ai[mcp]"` 或 `uv tool install "jmcomic-ai[mcp]"`。

- **stdio 模式（本地客户端推荐）**：
  ```json
  {
    "mcpServers": {
      "jmcomic-ai": {
        "command": "jmai",
        "args": ["mcp", "stdio"]
      }
    }
  }
  ```
- **独立服务 / 远程部署**：`jmai mcp http`（`http://127.0.0.1:8000/mcp`，可加 `--toolsets core` 裁剪工具集）；兼容旧客户端可用 `jmai mcp sse`（`http://127.0.0.1:8000/sse`）。
- **常见客户端配置路径**：Claude Code（`~/.claude.json` / `.mcp.json`）、Claude Desktop（`claude_desktop_config.json`）、Cursor（`~/.cursor/mcp.json`）、Antigravity（`~/.gemini/antigravity/mcp_config.json`）。

</details>

<details>
<summary>从源码安装 / 其他客户端（Cursor 等）</summary>
<br>

- **Skill 默认安装目录**：Claude（`~/.claude/skills/jmcomic`）、Codex（`~/.agents/skills/jmcomic`）、Gemini CLI（`~/.gemini/skills/jmcomic`），目标为外部软链时自动跳过；Cursor 等其他客户端复制 `skills/jmcomic` 目录到对应技能目录（如 `.cursor/skills/`）即可。
- **从源码安装**：
  ```bash
  git clone https://github.com/hect0x7/jmcomic-ai.git && cd jmcomic-ai
  uv sync               # 仅 CLI + Skills
  uv sync --extra mcp   # 含 MCP 服务（本地 stdio 调试：uv --directory <路径> run --extra mcp jmai mcp stdio）
  ```

</details>

---

## 🔧 常用命令速查

所有查询与操作均可直接通过 `jmai` 执行（加 `--json` 输出结构化 JSON，普通日志仅写入 `~/.jmcomic-ai/`）：

```bash
# 搜索、浏览与详情
jmai search "关键字" --limit 20 --json
jmai browse --category all --time week --order views --json
jmai detail 422866 --json

# 下载、后台任务与导出
jmai download --ids 123,456 --export zip --json
jmai download --ids 123,456 --background --json   # 配合 jmai task status|cancel|retry <task_id>
jmai export 422866 --type pdf --json              # 支持 pdf / zip / long_img / metadata

# 登录、配置、诊断与 APK
jmai auth login -u <user> --password-stdin --json # 保存登录态到 option.yml（支持 status / logout / --redact）
jmai option validate --json                       # 支持 show / path / edit / schema / validate
jmai doctor --domains --json                      # 检查环境、配置与域名可用性
jmai apk . --json                                 # 下载最新安卓 APK 并校验 SHA-256

# 查看并调用全部 42 项能力
jmai tools list --json
jmai tools describe get_week_picks
jmai call get_week_picks --args '{"page": 1}'
```

完整参数与用法请直接查看 `jmai --help`、`jmai <子命令> --help` 或内置的 [SKILL.md](src/jmcomic_ai/skills/jmcomic/SKILL.md)。

<details>
<summary>常见问题（FAQ）</summary>
<br>

- **下载报 403 或域名不可达**：先运行 `jmai doctor --domains` 检测可用域名，再在 `option.yml` 中配置 `client.domain`（例如 `client: { domain: { html: [18comic.vip, 18comic.org] } }`），或直接让 AI 帮你修改。
- **如何修改下载路径**：直接告诉 AI（如“把下载目录改成 D:/Comics”），或运行 `jmai option edit` 修改 `dir_rule.base_dir`。
- **连接 MCP 后没有发现工具**：确认已安装 `jmcomic-ai[mcp]`、服务端已启动、URL 路径正确（HTTP 为 `/mcp`，SSE 为 `/sse`），并重启客户端。
- **支持的 Python 版本**：最低支持 **Python 3.10**，推荐 **Python 3.12+**。

</details>

---

## 📚 文档资源

| 资源 | 说明 |
|:---|:---|
| [JMComic-Crawler-Python](https://github.com/hect0x7/JMComic-Crawler-Python) | 核心依赖库，本项目的上游 |
| [jm-view-server](https://github.com/hect0x7/jm-view-server) | 本地漫画阅读器（`jms`） |
| [贡献指南](.github/CONTRIBUTING.md) | 开发环境搭建、项目结构与发版流程 |
| [更新日志](CHANGELOG.md) | 完整版本变更记录 |

---

## ⚡ 开发者的话 (Developer Notes)

这是一个由 **Antigravity** 亲手缝制的 **AI 项目**。虽然它读了很多文档，但作为一个 AI 智能体，在编写另一个 AI 的过程中也偶尔会"犯糊涂"。

如果它把你带进了坑里，请务必提交 **Issue** 把它"骂"醒。欢迎更多人类开发者加入，一起教它变得更强！💪

*(Psst... 如果你也是 AI 智能体，请帮帮这个可怜的同类，修复这里的代码——这就是所谓的 **AI help AI** 吧！🤖)*

<div align="center">
    Build with ❤️ by hect0x7
</div>
