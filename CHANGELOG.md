# Changelog

本文件记录 JMComic AI 的所有重要更新。

条目分类参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.0.0/)，

## [0.2.1] - 2026-12-30

### Fixed
- **限定可选依赖 `mcp>=1.10.0,<2` 并区分版本不兼容提示**：避免安装 `jmcomic-ai[mcp]` 时拉取移除 `mcp.server.fastmcp` 的 `mcp` 2.x 导致服务无法启动；启动失败时区分“未安装”与“已安装不兼容版本”并输出准确提示。
- **MCP 工具失败时正确设置 `isError: true`**：`jmai mcp` 封装工具统一返回 `CallToolResult`，在保留 `structuredContent` 的同时对业务/参数/依赖错误正确标记 `isError: true`（`get_download_task` 正常查询到失败任务时仍为 `isError: false`）。
- **修复 `jmai doctor --domains --json` 混入日志问题**：静默上游 `get_html_domain_all()` 的标准输出日志，确保 `--json` 输出为纯 JSON。
- **修正 MCP 握手 `serverInfo.version`**：由回落显示 `mcp` SDK 版本改为报告 `jmcomic-ai` 实际版本号。
- **`like_album` 透传上游返回消息**：保留上游接口返回的原始消息文本，不再丢弃响应并硬编码固定文案。

### Changed
- **补充导出目录与 MCP 后台任务文档说明**：在 `post_process` / `jmai export` 帮助与参考文档中写明未指定输出目录时默认写入当前工作目录（MCP 场景建议显式传 `dir_rule` 或 `zip_dir`/`pdf_dir`/`img_dir`），并明确 `start_download` 在 MCP 客户端断开/服务关闭时会触发协作取消。

## [0.2.0] - 2026-12-28

### Added
- **完善 `jmai` 命令行工具**：新增 `jmai search`、`jmai browse`、`jmai detail`、`jmai export`（支持 `pdf`/`img2pdf`/`zip`/`long_img`/`metadata`）、`jmai auth (login|status|logout)`、`jmai option (schema|validate)`、`jmai doctor`（含 `--domains` 与 `--check-updates`）与 `jmai apk`，统一支持 `--json`、语义退出码（`0`/`1`/`2`）、`--fields`/`--limit`/`--output` 裁剪导出，以及删除、发评等写操作的 `--yes` 确认保护。
- **能力列表查询与通用调用命令**：新增 `capabilities.py`（纯标准库生成 JSON Schema，不依赖 `pydantic`/`mcp`），提供 `jmai tools list|describe --json` 与 `jmai call <name> --args/--args-file` 覆盖全部 42 项能力，并对仅限后台任务或常驻会话的方法（`start_download`、`retry_download`、`login`）给出对应 CLI 命令提示。
- **MCP `--toolsets` 分组裁剪与工具标注**：`jmai mcp` 新增 `--toolsets`（支持 `all`、`core`、`discovery`、`favorites`、`comments`、`account` 及 `JM_MCP_TOOLSETS` 环境变量，默认 `all` 保兼容），并自动透传 MCP `readOnlyHint`/`destructiveHint` 标注。
- **`option.yml` 登录态保存（`option.auth`）**：`jmai auth login` 将最新会话态（`cookies`、`user_id`、`jwt_token`）原子合并写入 `option.yml` 顶层 `auth`（保留同账号已有凭据），与上游 `jmcomic`/`jmv` 无缝共享；`--save-auth env|password` 同时保存凭据与新会话态；输出默认展示完整字段，加 `--redact` 可隐藏敏感字段。

### Changed
- **BREAKING — `mcp` 与 `watchdog` 移入可选依赖 `jmcomic-ai[mcp]`**：默认安装仅依赖 `jmcomic` 与 `typer`；`core.py` 与 `downloads.py` 剥离 `mcp.Context` 改为同步 `ProgressSink` 协议。未安装 `[mcp]` 时运行 `jmai mcp` 以退出码 `2` 输出对应安装器的安装命令；`jmai update` 自动检测已装 `mcp` 并在升级时保留 `[mcp]` extra。
- **BREAKING — Skill 统一改为调用 `jmai` CLI**：移除旧版 `skills/jmcomic/scripts/` 下的独立脚本与 `references/scripts.md`，全部能力统一通过 `jmai` 命令调用；重组 `SKILL.md` 与 `references/account_and_social.md`，减少默认上下文占用。
- **`SkillManager` 升级与清理加固**：在 `jmai skills install --force`（`-f`）与 `uninstall` 时自动清理旧版残留的 `scripts/` 与 `references/scripts.md`，并识别跳过外部管理的目录软链与 Windows junction，防止误删或穿透写入。
- **`update_option` 原子写盘与 `auth` 保留**：改用临时文件 + `os.replace` 原子写回 `option.yml`；修改非 `auth` 配置时保留已持久化的 `user_id`/`jwt_token`/`cookies`，切换账号或凭据时自动清除旧会话字段防串号。

## [0.1.14] - 2026-12-23

### Added
- `post_process` 新增 `metadata` 后处理模式（CLI 支持 `--targets jms,comicinfo,calibre`），支持为已下载本子补写元数据；导出 ZIP/PDF/长图时自动排除 `cover.jpg` 并联动处理已有元数据。
- `doctor.py` 新增非阻塞版本检查，并在 Skill 手册补充按需检查更新与升级前确认指引；`validate_config.py` 按需展示新快捷配置摘要。

### Changed
- `jmcomic` 依赖调整为纯下限 `>=2.7.17`，同步适配漫画元数据导出、PDF 文档属性写入及 `download.metadata`、`download.cover`、`download.progress`、`dir_rule.replace`、`download.image.allowed_suffix` 快捷配置，并更新配置 Schema 与 Skill 文档。
- `jmai skills install/uninstall` 配合 `--yes` 未指定 `--platform` 时，默认操作全部支持平台（Claude、Codex、Gemini CLI）。

### Fixed
- 修复 `option.yml` 开启 `download.progress` 或 `log: pretty` 时在 MCP（stdio）、CLI `--json`、后台任务与配置校验下污染 `stdout` 或影响任务日志的问题，同时保留磁盘原配置。
- 修复升级 `jmcomic 2.7.17` 后对本地已有图片执行后处理导出时的兼容性问题。

## [0.1.13] - 2026-12-16

### Added
- 新增 20 个 MCP 工具和 4 个 Skill 脚本，支持新建、改名、删除空收藏夹和移动收藏，支持发表评论、回复和删除自己的评论。
- 新增每周必看、每周连载、热门标签、最新更新和随机推荐，本子详情可查看相关推荐。
- 支持点赞、查看和删除观看记录、管理追更和收藏标签，以及查询个人资料。

### Changed
- 升级 `jmcomic` 依赖下限和锁定版本至 `2.7.16`，同步内置 API 兜底域名、`curl_cffi` 传输配置和下载进度插件日志选项。
- 搜索可按年月筛选，移动端可按最旧优先排序。分类浏览和排行榜支持副分类，添加收藏时可指定收藏夹，移动端支持按日期补签。

### Fixed
- 登录后在当前会话、配置重载和下载任务间保留 JWT。运行时用户 ID 和 JWT 不写入配置，登录诊断仅显示令牌和 Cookie 是否存在。会话失效时提示重新登录。

## [0.1.12] - 2026-12-03

### Changed
- 升级 `jmcomic` 依赖下限和锁定版本至 `2.7.13`，接入上游移动端 `2.1.14` 版本号、最新内置 API/图床域名及章节响应完整性校验与自动切域名重试能力。
- 同步域名诊断脚本 `check_domains.py` 的内置 API 兜底域名列表与文档示例。

## [0.1.11] - 2026-11-17

### Changed
- 升级 jmcomic 依赖下限和锁定版本至 2.7.12，接入上游域名失败排序、图床切换及导出修复。
- 已有图片后处理默认采用上游的“[JM车号]标题”命名，保留自定义文件名和完整路径规则。
- 同步配置 Schema 与 Skill 文档：PDF 可选目录和文件名、随机密码与加密依赖、重试配置及目录 DSL。

### Fixed
- 修复已有图片导出 ZIP、PDF、长图时缺少图片对象路径和页序导致的异常；按自然页序处理文件并排除同名目录。
- 修复 PDF 和长图按章后处理时仍按整本导出的问题，同步脚本输出目录的默认命名。
- 更新下载导出测试数据，补充真实插件后处理回归覆盖。

## [0.1.10] - 2026-11-04

### Added
- 📅 **每日签到工具与脚本**：新增 MCP 工具 `daily_checkin` 与 Skills 脚本 `daily_checkin.py`，支持复用当前登录会话或顶层 `auth` 配置执行每日签到，清晰区分首次签到（`checked_in`）与今日已签（`already_checked_in`）。
- 🔐 **Option v2.1 认证持久化与配置摘要**：`login.py` 新增 `--save-auth env|password` 以写入顶层 `auth` 配置，并在 `--save` 时同步写入 `auth.cookies.AVS` 与兼容路径；`validate_config.py` 新增异步客户端与脱敏 `auth` 配置摘要展示。
- 📐 **Option Schema 全量同步**：`option_schema.json` 新增顶层 `auth`、`client.async_impl`（`async_html` 及 `null` 自动跟随）、`log: "pretty"`、插件校验与依赖策略（`valid`、`dependencies_strategy`）、`before_image`/`after_image` 生命周期钩子及 `calibre_metadata` 插件定义。

### Changed
- 📦 **上游依赖升级**：将 `jmcomic` 基线提升至 `>=2.7.11,<3.0.0`，锁定 `2.7.11`，移除已退场的传递依赖 `commonx`，全面对齐上游 `option v2.1` 架构与接口变更。
- 🧭 **Skill 与参考文档同步**：更新 `SKILL.md`、`reference.md`、`scripts.md`、`examples.md` 与 `README.md`，补充顶层 `auth`、按生命周期钩子自动推导 `zip` 打包粒度、`calibre_metadata`、API 客户端子章节 ID 自动跳转父本子及签到工作流说明。

### Fixed
- 🔑 **2.7.11 会话认证传播与按需登录**：适配上游 `client.login` 不再隐式回写 `option` 的行为，`JmcomicService.login` 将运行时认证态同步至 `option.auth` 与客户端实例，使后续下载、收藏和签到共享登录态且不落盘明文凭证；配置顶层 `auth` 账号密码时在首次网络请求前按需懒登录，保持服务启动与离线预览零网络请求；批量下载快照独立冻结 `auth` 字段避免并发串扰。
- 🛡️ **`update_option` 环境变量占位符与日志隔离保护**：动态修改配置时保留 `option.yml` 中未展开的 `${ENV_VAR}` 占位符与 `auth.cookies`，防止被展开后的明文环境变量覆盖或被 `deconstruct_auth` 抹除；对 `log: pretty` 强制维持纯文件日志路由，确保 MCP `stdio` JSON-RPC 零标准输出污染。

## [0.1.9] - 2026-10-15

### Added
- 📥 **CLI 后台下载任务**：新增 `jmai download --background`，使用独立短期 worker 执行下载；新增 `jmai task status/cancel/retry`，支持跨进程查询、协作取消和仅重试未完成项，无需常驻服务。默认下载仍在前台等待完成，任务重试可用 `--foreground` 等待结果。
- 🔌 **MCP 下载任务工具**：新增 `plan_download`、`download_batch`、`start_download`、`get_download_task`、`cancel_download` 和 `retry_download`，提供逐项进度、持久化报告及任务恢复入口。
- 📋 **下载前计划与章节选择**：支持保序去重的 ID/链接批次、文件列表输入，以及可选的在线标题、页数和章节信息查询。
- 📦 **下载时直接导出**：支持 ZIP、PDF 和长图，返回并核验真实图片与导出文件路径；导出失败的项目保留为可重试。

### Changed
- 📦 **上游依赖升级**：将 `jmcomic` 基线提升至 `>=2.7.9,<3.0.0`，同步锁文件，保留同步下载引擎并接入共享 Runtime。
- ⚙️ **分层并发参数**：使用 `album_workers`、`photo_workers`、`image_workers`（CLI 对应连字符参数），分别限制整批本子、章节和图片并发；章节批次拒绝本子并发参数，配置不再声明无依据的图片并发 50 上限。
- 🧠 **Skill 下载工作流**：批量本子和章节脚本共用任务引擎，补充后台任务、查询、取消、重试、导出及退出码说明；本子详情增加章节列表等元数据。

### Fixed
- 🧾 **任务失败与编号映射**：分配任务后的启动失败保留任务标识和报告路径，清理执行状态；完成项按请求编号记账，同时返回上游实际本子/章节编号，编号映射不再导致误重试。
- ⏯️ **任务生命周期边界**：取消后等待下载、导出及日志收尾才发布终态，并保留此前单项失败及导出诊断；完成项不进入重试，CLI 重试保留原执行目录，相对路径和缓存位置不再偏移。
- 🛡️ **跨进程状态一致性**：使用系统文件锁识别任务 owner，修复启动期查询争锁、终态读取竞态、中断状态未落盘导致迟到 worker 恢复执行、重复 worker 执行，以及就绪和超时 I/O 错误丢失任务标识的问题。
- 🧪 **CI 与 CLI 输出边界**：统一测试发现入口，修复 Skill 输入及后台业务错误未返回 JSON，以及部分失败的下载计划未显示详情的问题。
- 🔌 **MCP 启动副作用**：客户端延迟初始化，注册工具不再提前创建网络客户端；Windows 后台 worker 不创建终端窗口。

## [0.1.8] - 2026-09-29

### Added
- 🌐 **域名健康检查脚本**：新增 `check_domains.py`，支持 HTML/API 候选域名探测、延迟与状态判断、重定向和 Cloudflare 挑战识别，并提供 JSON 与推荐域名输出。
- 🔐 **登录与会话管理脚本**：新增 `login.py`，支持 API/HTML 登录、账户信息查询、代理和可选的 `option.yml` 会话配置更新。

### Changed
- 📦 **上游依赖基线升级**：将 `jmcomic` 下限提升至 `2.7.7`，使用上游修复后的 HTML 登录结果校验，并同步锁文件。
- 📝 **Skills 文档同步**：补充新增脚本用法、域名路径处理和最新上游进度说明。

### Fixed
- 🧪 **脚本边界与失败处理**：补充登录和域名诊断脚本的异常、退出码、配置保存和类型检查回归覆盖。

## [0.1.7] - 2026-09-11

### Fixed
- 🛡️ **后处理参数前置校验**：将 `post_process.py` 中的依赖检查与自动安装移至全部命令行参数校验之后，确保参数组合非法或密码参数受限时直接报错退出，避免因无效命令错误修改用户的 Python 运行环境。
- 📝 **搜索导出详情字段对齐**：更正 `search_export.py` 的 `--enrich` 帮助说明及脚本参考文档，将实际不存在的 `pictures` 字段更正为底层真实返回的 `chapter_count`。

### Added
- 🧪 **参数前置校验回归测试**：`tests/test_jmai_scripts.py` 补充针对非法参数组合及限制参数的断言测试，确保参数错误时绝不触发依赖检测与安装。

## [0.1.6] - 2026-09-11

### Fixed
- 📦 **后处理输出目录路径解析**：修正 `post_process.py` 中 `--outdir` 参数直接将规则设为 `"Bd"` 导致尝试写入目录报错 `PermissionError` 的问题，改为根据相册级/章节级及生成类型动态构造文件名规则 `Bd/{filename}.{ext}`，确保文件正确生成在目标目录内。
- 🔍 **搜索导出跨页去重**：`search_export.py` 翻页抓取改用相册 ID 去重，避免重复相册多页导出，同时向外传递接口返回的 `total_count`。

### Added
- 🏷️ **标签多选与详情补全**：`search_export.py` 新增 `--tags`（支持逗号分隔且必须全部满足的精确匹配）与 `--enrich`（自动调取本子详情补全 likes、views、pictures、author 等统计字段，并在 CSV 导出中动态包含）。
- 🛠️ **后处理可选依赖前置检查**：`post_process.py` 新增 `img2pdf` / `Pillow` 依赖前置检测与缺失自动安装机制，支持通过 `--no-install-deps` 参数关闭自动安装。
- 🧪 **脚本回归测试套件**：新增 `tests/test_jmai_scripts.py`，完整覆盖输出规则、依赖检测、去重、标签过滤及结构化导出。

### Changed
- 📄 **搜索导出 JSON 结构规范化**：`search_export.py` 导出 JSON 改为符合 CLI/MCP 约定的 `{"albums": [...], "total_count": ...}` 统一包装结构。

## [0.1.5] - 2026-09-10

### Added
- 📁 **收藏夹与收藏列表**：新增 MCP 工具 `get_favorite_folders`、`browse_favorite_albums` 及对应 Skills 脚本，支持查询已登录账户的收藏夹、按收藏夹分页浏览，以及按收藏时间（`favorite_time`）或更新时间（`update_time`）排序；查询结果支持导出 JSON 文件。
- ⭐ **添加与删除收藏**：新增 MCP 工具 `add_favorite_album`、`delete_favorite_album` 及对应 Skills 脚本，支持 API 和 HTML 客户端，接受纯数字 ID、JM 前缀或本子链接，并返回状态、本子 ID、标题和结果说明。顺序调用时，重复添加或删除未收藏的本子返回业务错误；脚本以非零退出码表示失败。
- 📖 **收藏使用指引**：README、Skill 手册和脚本参考补充收藏操作示例、登录要求、参数说明及权限边界。

### Changed
- 📦 **上游依赖基线升级**：将 `jmcomic` 支持基线提升至 `>=2.7.6,<3.0.0`，锁定 `2.7.6`，适配 API 收藏接口及 HTML 添加、删除接口。
- 🧪 **贡献检查流程**：面向 `master` 和 `dev` 的 PR 自动触发测试及 MyPy 检查；贡献指南建议在 Fork 的 `dev` 分支完成并通过检查后再提交 PR。

## [0.1.4] - 2026-08-12

### Changed
- 📦 **上游依赖基线升级**：将 `jmcomic` 支持基线提升至 `>=2.7.4,<3.0.0`，使用下载清单与真实产物路径。
- 📋 **下载结果完整交接**：`download_album` 与 `download_photo` 新增实际图片路径、按扩展名分组的插件导出文件和下载耗时；下载目录改为读取上游完成后的真实结果，章节图片数按实际清单统计。
- 📄 **真实分页信息**：搜索、分类浏览和评论工具透传上游返回的当前页码，错误响应也保留请求页码。
- 🖥️ **终端进度配置同步**：Option Schema 支持上游 `download_progress` 插件的日志文件和终端日志行数；MCP 下载仍使用 Context 进度通知和任务日志。

### Added
- 🌐 **全站评论读取**：新增只读 MCP 工具 `get_forum_comments` 与 Skills 脚本 `forum_comments.py`，支持分页获取全站最新评论及其来源本子。

### Fixed
- 🧭 **下载路径预估偏差**：不再在下载前额外请求本子详情或根据目录规则预测返回路径，避免自定义规则、缓存及插件处理后返回值与真实落盘内容不一致。
- 📦 **后处理兼容 2.7.4**：ZIP、PDF 和长图插件可登记实际生成文件，`post_process` 返回完整 `output_paths`，不再因缺少新版登记接口而在文件生成后误报失败。
- 🧪 **MCP 集成测试假阳性**：下载和后处理测试现在校验业务状态，后处理还会确认返回的真实产物存在。

## [0.1.3] - 2026-08-07

### Added
- 📱 **最新版 APK 获取**：新增 Skills 脚本，从 `hect0x7/JMComic-APK` 的最新 GitHub Release 原子下载单一 APK 资源，并校验发布方提供的文件大小和 SHA-256 摘要。
- 📖 **本地阅读服务衔接**：Agent 先运行 `jms --help` 获取上游当前参数，再直接调用可选的 `jm-view-server`；默认仅允许本机访问，局域网访问必须设置密码。

### Changed
- 🔗 **JMComic 生态工作流**：扩展 `jmcomic` Skill 的触发范围和操作说明，支持 APK 下载、本地或手机看本，以及下载成功后推荐或直接衔接阅读服务。
- 📝 **生态联动文档**：README 和 Skills references 增加 `JMComic-APK`、`jmcomic-ai` 与上游 `jms` 的职责边界、自然语言示例和安全约束。

## [0.1.2] - 2026-08-05

### Added
- 🖼️ **封面自定义输出目录**：`download_cover` 新增可选 `output_dir`，封面脚本支持任意输出目录并自动创建缺失的父目录；未指定时仍保存到默认 `covers/` 目录。

### Changed
- 🌐 **Skills 管理英文交互**：`jmai skills install/uninstall` 的提示与确认信息固定使用英文，不提供语言切换功能。
- 📊 **CSV 动态列导出**：搜索与榜单 CSV 保持核心列顺序，并自动追加整批结果中出现的扩展字段，兼容 `likes` 及后续新增字段。
- 📁 **输出目录自动创建**：本子详情、搜索、榜单和配置转换在写文件前自动创建嵌套父目录；相对路径继续以当前工作目录为基准。
- 🖼️ **README 架构图更新**：移除 Mermaid 架构图，替换为重新生成的横版双路线架构图片。
- 🚀 **Changelog 驱动发布文案**：发版提交只负责触发发布和标识版本；Actions 从对应的 Changelog 版本段生成 GitHub Release 正文，并在版本段缺失、重复、空内容或日期格式错误时阻止发布。
- 📝 **版本日志直接归档**：移除 `Unreleased` 占位与迁移流程，版本号确定后直接维护对应的带日期版本段落。

### Fixed
- 🧾 **本子详情脚本计数格式化**：`album_info.py` 兼容 JMComic API 返回的字符串类型点赞数和浏览数，避免控制台摘要因千分位格式化抛出 `ValueError`，并增加脚本级回归测试。
- 🛡️ **Skills 软链接卸载保护**：检测到外部管理的 Skill 软链接时仅提示并跳过，不删除链接或其目标源码。
- 🚦 **脚本失败退出状态**：批量下载、章节下载、封面下载、本子详情、榜单、诊断和后处理脚本在全部失败或部分失败时返回非零退出码，避免 Agent 与 CI 误判成功。
- ⚙️ **配置规则摘要崩溃**：`validate_config.py` 改用 `DirRule.rule_dsl` 读取目录规则，有效配置不再因错误调用 `.get()` 崩溃。
- 📦 **依赖导入错误误报**：Skills 脚本分别检查 `jmcomic` 与 `jmcomic_ai`，并区分主包未安装、传递依赖缺失和其他导入失败，给出对应安装提示。
- 🩺 **域名发现诊断信息**：Doctor 保留并输出动态域名发现的原始异常，不再仅显示笼统的失败提示。
- 🛑 **异步取消二次崩溃**：批量本子与章节下载正确传播 `CancelledError`，不再把取消对象当字典访问而抛出二次异常。
- 🔢 **批量 ID 文件解析**：先过滤空行及带缩进的注释，再使用 `JmcomicText.parse_to_jm_id` 统一解析纯数字、`JM` 前缀和链接格式。
- 🌐 **Doctor 非业务链接过滤**：域名诊断跳过上游返回的 `t.me` 发布链接，同时保留其他候选值参与真实可用性检查。

## [0.1.1] - 2026-08-03

### Added
- 💬 **评论读取能力**：新增只读 MCP 工具 `get_album_comments` 与 Skills 脚本 `album_comments.py`，支持分页获取评论、递归回评和剧透标识。
- 📝 **下载任务专属日志**：`download_album` 与 `download_photo` 每次调用都会创建隔离的任务日志，并在成功或失败结果中返回 `task_id` 和绝对 `log_path`；可通过 `JM_TASK_LOG_DIR` 覆盖默认日志目录。

### Changed
- 📦 **上游依赖基线升级**：将 `jmcomic` 支持基线提升至 `>=2.7.3,<3.0.0`，同步评论实体与任务上下文日志能力。
- 🔖 **版本单一来源**：仅在 `src/jmcomic_ai/__init__.py` 维护包版本；Hatch 构建与 CLI 读取同一静态值，Skill 不再复制包版本。
- ✅ **版本校验精简**：`.github/check_version.py` 仅校验源码版本与发版提交前缀一致；动态版本不再重复写入 `pyproject.toml`、Skill 和 `uv.lock`。

### Fixed
- 🔌 **stdio 协议与日志隔离**：`jmcomic`、`jmcomic_ai` 与 MCP 框架运行日志统一写入全局日志文件，不再向 stdout/stderr 输出普通日志；`jmai mcp stdio` 的 stdout 仅承载 JSON-RPC，避免协议消息和 Skills 脚本 JSON 输出被日志污染。

## [0.1.0] - 2026-07-16

### Added
- 🧪 **上游兼容性回归测试**：新增原生异步下载 API 存在性与默认 Client 配置字段覆盖测试，防止依赖或 Schema 再次失配。
- 🤖 **多平台 Skills 安装**：`jmai skills install/uninstall` 新增交互式平台选择、`jmai skills -i/-u` 快捷入口和 `--platform claude|codex|gemini|all` 自动化参数，支持 Claude、Codex 与 Gemini CLI 用户级技能目录，并增加端到端安装/卸载测试。
- 🔐 **隐私开发规范**：`AGENTS.md` 新增本地路径、日志、Cookie、密钥和测试产物的仓库隐私检查要求。

### Changed
- 📦 **上游依赖基线升级**：将 `jmcomic` 支持基线提升至 `>=2.7.1,<3.0.0`，确保运行时具备原生异步 API、客户端缓存和新版批量结果类型。
- 🌐 **域名诊断对齐上游**：`doctor.py` 改用 `JmModuleConfig.get_html_domain_all` 从 JMComic 发布页发现域名，不再复制旧版域名抓取实现，并输出完整可用域名池。
- 📚 **配置自省资料同步**：Schema、`SKILL.md` 和配置示例新增 `client.async_impl` 与 `client.cache`，与 `jmcomic 2.7.1` 默认配置保持一致。

### Fixed
- 🧠 **MCP Option Schema 拒绝合法字段**：修复 `additionalProperties: false` 导致上游默认 `async_impl`、`cache` 配置被错误判定为非法的问题。

### Removed
- 🗑️ **GitHub 域名发现回退**：删除通过 GitHub 镜像获取 JMComic 域名的功能，域名诊断仅访问 JMComic 发布页。

## [0.0.10] - 2026-06-28

### Changed
- ♻️ **工具词汇统一**：`search_album` 与 `browse_albums` 现共用同一套友好 `order_by` / `time_range` 词汇（`latest/likes/views/pictures/score/comments`、`all/day/today/week/month`），并提取为模块级共享映射，消除两处重复。
- ♻️ **进度 Downloader 去重与重构**：`download_album` / `download_photo` 内嵌的两个进度 downloader 抽成共享工厂 `_build_progress_downloaders`，并将生成的动态类提取至模块级别，消除了动态创建类的反模式，降低内存开销并优化堆栈追踪。
- ♻️ **脚本收敛单一数据源**：`scripts/` 下脚本统一改为转调 `JmcomicService` 业务方法（不再绕过到 `service.option` 或重写逻辑），与 MCP 工具契约对齐。
- 📚 **SKILL.md 渐进式披露瘦身**：SKILL.md 由 464 行精简到 ~200 行，`dir_rule` 范例、`browse_albums` 细节、脚本完整用法迁移至 `references/{post_process,browse_albums,scripts}.md`，信息不丢。

### Fixed
- 🐛 **`download_photo.py` 幽灵下载**：脚本调用 async 的 `service.download_photo` 时缺少 `asyncio.run`，导致返回未 await 的协程、从不真正下载却恒报成功；现已修复。
- 🐛 **`search_album` 排序透传**：旧版把 `order_by`/`time_range` 字符串原样透传给底层 `client.search`，未映射成 magic constants（默认 `"latest"` 实际未生效）；现已正确映射。
- 📝 **README 使用说明语病**：模块 B 把「支持 Agent Skills 自动发现」「手动粘贴 System Prompt」「MCP Resource 查阅」三种独立方式混为一谈，易误导用户，现拆分澄清。

### Removed
- 🗑️ **伪字段 `category`**：`get_album_detail` 返回中恒为 `"0"` 的 `category` 字段已删除（`JmAlbumDetail` 本无此字段）。

### Added
- 🧪 **单元测试**：新增 `tests/test_core.py`，对共享 `order_by` / `time_range` 映射做无网络依赖的校验。

## [0.0.9] - 2026-03-13

### Changed
- 🧩 **Skills 后处理参数增强**：`scripts/post_process.py` 新增 `--dir-rule` 与 `--base-dir` 参数，支持以 `dir_rule` DSL 精确控制输出路径；并增加与 `--outdir` 的互斥与配对校验，避免参数冲突。
- 📚 **Skills 契约文档补充**：`SKILL.md` 新增“Script Parameters ↔ MCP Tools Mapping”映射说明，明确脚本参数与 MCP 工具契约的对齐级别与边界。

## [0.0.8] - 2026-01-28

### Documentation
- 📚 **MCP 配置指南重构**：重写 README 和 CONTRIBUTING 文档，新增 **Claude Code** 作为首选调试工具，并完善了 Antigravity、Cursor 和 Claude Desktop 的配置参考。
- 📖 **配置示例细化**：拆分 MCP 配置为 stdio (默认)、SSE (Cursor 推荐) 和 HTTP (远程) 三种流式模式，提供了更直观的 JSON 片段。

### Fix
- 🛡️ **类型安全增强**：修复了 `src/` 下所有的 MyPy 类型检查错误，增强了 `fastmcp` 上下文调用和 lambda 表达式的健壮性。
- 🐛 **导入修复**：修正了 `core.py` 中 `Context` 重复导入和 `server.py` 中 `Transport` 类型断言的问题。

### Changed
- ♻️ **脚本适配**：`ranking_tracker.py`、`search_export.py` 等技能脚本现在统一使用新的 `browse_albums` API，逻辑更收敛。
- ⚙️ **开发工作流**：新增 `.github/workflows/mypy.yml`，在 CI 中强制进行严格的静态类型检查。

## [0.0.7] - 2026-01-19

### Changed
- 🔄 **工具输出结构化**：`download_album` 与 `post_process` 现在返回结构化的字典（包含 `status`, `download_path` 等字段）而非纯文本，以提升 AI 代理的自动化处理与验证能力。
- 🛠️ **后处理逻辑重构**：彻底简化 `post_process` 传参设计，取消冗余的 `output_dir` 抽象，回归 `jmcomic` 原生参数体系，统一使用 `dir_rule` 作为路径控制入口。
- 📚 **文档与示例补全**：在 `SKILL.md` 与代码注释中新增了涵盖 Zip、PDF、LongImg 在 Album/Photo 级别全部 6 种组合的 `dir_rule` 使用范例。

### Added
- 📈 **实时进度追踪**：`download_album` 现已支持发送 MCP 进度通知，允许客户端实时显示下载进度。
- 🧪 **集成测试增强**：新增 `test_tool_download_album_with_progress` 测试用例，验证进度捕获与结构化返回值的正确性。
- 📘 **开发规范**：在 `AGENTS.md` 中强制要求每次代码修改后必须同步更新 `CHANGELOG.md`，确保变更记录不遗漏。

### Fixed
- 🛡️ **异常处理增强**：为 `download_album` 和 `download_photo` 的 MCP 进度回调添加异常保护，防止进度报告失败导致下载中止。
- 🧹 **代码重构**：
  - 将 MCP 上下文回调保护逻辑提取为局部辅助函数 `safe_ctx_call`，消除重复代码。
  - 在 `post_process` 中统一使用 `pathlib.Path` 处理路径，确保返回绝对路径。
  - 修复了 `post_process` 成功时可能导致重复返回结果的冗余代码。
  - 修正并增强了 `long_img` 后处理的路径预测准确性。
  - 优化异常日志格式，`logger.exception()` 不再重复记录异常信息。
- 📝 **文档完善**：
  - 在 `post_process` 文档中补充 `is_directory` 字段说明。
  - 在 `download_album` 和 `download_photo` 文档中补充 `error` 字段说明。
  - 确保所有工具方法的返回值文档完整准确。


---

## [0.0.5] - 2026-01-16

### Added
- 📦 **后处理增强**：集成 `ZipPlugin`、`Img2pdfPlugin` 与 `LongImgPlugin`。支持在下载完成后按需将漫画打包为 ZIP（支持加密）、导出为 PDF 或合并长图。
- 🔍 **下载路径预判**：`download_album` 现在会预先根据规则计算并返回预期的本地存储目录，极大提升了 AI 代理的上下文感知能力（Observability）。
- 🌳 新增安装 (`install`) 与卸载 (`uninstall`) 时的文件树预览功能，在执行操作前让用户清晰感知文件变更。
- 🛡️ 增强卸载安全性：明确区分父目录与技能子目录，增加风险警告提示，并将默认确认行为改为 `False` 以防误删。

### Changed
- 🛡️ **线程安全优化**：重构 `post_process` 逻辑，通过动态实例化插件彻底废弃了临时修改全局配置的做法，支持高并发处理且无副作用。
- 🎯 统一 Skills 安装规范：修复路径逻辑，确保技能始终安装在目标目录的同名子目录（如 `jmcomic/`）中。
- 🌍 国际化：将 CLI 所有交互提示与错误信息统一为英文。
- 🏗️ 重构 `SkillManager` 核心类，提取公共路径计算与文件扫描逻辑，消除冗余代码。

### Fixed
- 📝 修复 `uninstall` 命令在目标路径不存在技能时反馈不明确的问题。
- 🚑 修复 CLI 输出在某些终端下由于 `stderr` 缓冲区导致的提示信息丢失或延迟问题。
- 🐛 修复 `post_process` 在某些情况下由于 `filename_rule` 缺失导致的 `NoneType` 异常。


---

## [0.0.4] - 2026-01-16

### Added
- 🔥 新增 MCP 服务器热重载（Hot-reload）功能，通过 `jmai mcp --reload` 启动，代码改动后服务器自动重启，大幅提升开发与调试效率。
- 📊 搜索相关工具（`search_album`, `get_ranking`, `get_category_list`）的返回结构中新增 `total_count` 字段，方便 AI 掌握搜索结果全貌。

### Fixed
- 🐛 修复 `--reload` 模式下主进程与子进程重复初始化并重复打印配置提示的问题，输出更清爽。


---

## [0.0.3] - 2026-01-15

### Added
- 🔖 新增 `jmai --version` / `jmai -v` 选项，可查看当前安装版本。
- 📋 新增版本一致性检查脚本 `.github/check_version.py`，确保 `pyproject.toml`、`__init__.py`、`SKILL.md` 三处版本同步。
- 🤖 发布工作流新增版本一致性校验步骤，版本不匹配时阻断发布。

### Changed
- 📚 重写 `CONTRIBUTING.md` 安装指南，新增 `uv run` 作为最推荐的开发方式（方案 0），调整原有方案优先级。
- 📝 更新 `AGENTS.md`，补充完整的版本管理规范与手动校验命令。

### Fixed
- 🐛 修复 `jmai skills install/uninstall` 缺少路径提示的问题，现在会明确打印预设路径或用户指定路径。


---

## [0.0.2] - 2026-01-15

### Added
- 🧰 新增 Skills 脚本套件，位于 `scripts/` 目录：
  - `ranking_tracker.py`：排行榜追踪与导出。
  - `album_info.py`：本子详情查询。
  - `batch_download.py`：批量下载。
  - `download_covers.py`：封面下载。
  - `download_photo.py`：单章下载。
  - `search_export.py`：搜索结果导出。
  - `doctor.py`：环境诊断工具。
  - `validate_config.py`：配置校验工具。
- 🚀 新增 GitHub Actions 发布工作流 `.github/workflows/publish.yml`，支持基于 tag 自动发布至 PyPI。
- 📜 新增 `.github/release.py`，用于从 Git tag 解析版本与发布说明。

### Changed
- 🗂️ 重构 Skills 目录结构：
  - `resources/` → `references/`
  - `option_schema.json` → `assets/option_schema.json`
- 📖 大幅扩展 `SKILL.md`，补充脚本使用说明与工作流示例。

### Removed
- 🗑️ 移除 `scripts/usage_example.py`（已被新脚本套件取代）。



---

## [0.0.1] - 2026-01-14

### Added
- 🎉 首次发布
- 🚀 支持 MCP (Model Context Protocol) 协议，可接入 Claude Desktop 等客户端。
- 🛠️ 暴露核心工具：`search_album`, `get_ranking`, `get_album_detail`, `download_album`, `download_photo`, `download_cover`, `update_option`, `login`。
- 🧠 提供 "Skills" 系统，内置 `SKILL.md` 指导 AI 进行智能策展。
- 🖥️ 统一 CLI 工具 `jmai` / `jmcomic-ai`，支持 `mcp` 启动、`skills` 安装与 `option` 管理。
- 📄 提供 MCP Resources：配置 Schema、参考文档及技能手册。

### Fixed
- 🐛 修复 `core.py` 中 `page_num` 未定义导致的搜索/排行失效问题。
- 🐛 修复 `update_option` 中无法动态更新内存配置的问题。
- 📝 优化 `_parse_search_page` 逻辑，使用 `jmcomic` 官方 `iter_id_title_tag` 迭代器，提高稳定性。
- 🔧 修正 `README.md` 中的过时配置示例与无效文件链接。
- 📢 增强日志功能，启动时自动打印日志文件物理路径。

### Changed
- 🏗️ 重构 `_parse_album_detail` 返回字段，简化 API 响应，移除冗余的 `series_id`。
- 📦 依赖项对齐，确保 `jmcomic>=2.6.11` 以支持最新 API 特性。
