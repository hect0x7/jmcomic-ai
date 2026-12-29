# AI Agent Development Guide for JMComic AI

This document provides instructions and best practices for AI Agents (like Antigravity) to develop, maintain, and extend the `jmcomic-ai` project.

## 🎯 Core Philosophy

The mission of this project is to **transform the JMComic crawler into an AI-native cognitive asset**.
- **Single Capability Registry**: Keep business logic transport-agnostic in `JmcomicService`, register every exposed capability once in `capabilities.py`, and project it consistently to `jmai` CLI and optional MCP.
- **Documentation as Code**: Documentation (like `SKILL.md`) is the "brain" of the agent. It must be kept in sync with the implementation.
- **Self-Introspection**: Expose option schemas and capability schemas at runtime (`jmai option schema`, `jmai tools describe`, and optional MCP Resources).

## 🏗️ Architecture for Agents

- **`src/jmcomic_ai/core.py`**: The "Brain". All business logic and capability implementations reside here in `JmcomicService` (transport-agnostic; zero `mcp` dependency, uses synchronous `ProgressSink`).
- **`src/jmcomic_ai/capabilities.py`**: The "Registry". Single source of truth for all 42 capabilities (`toolset`, `read_only`, `destructive`, `cli_mode`, pure-stdlib JSON Schema, and unified `is_error_result`).
- **`src/jmcomic_ai/cli.py`** & **`src/jmcomic_ai/ops.py`**: Primary `jmai` CLI commands (`jmai search/browse/detail/download/task/export/auth/option/doctor/apk/tools/call`).
- **`src/jmcomic_ai/mcp/server.py`**: Optional MCP adapter (`jmcomic-ai[mcp]`), registering selected toolsets from `capabilities.py` via `FastMCP`.
- **`src/jmcomic_ai/skills/manager.py`**: The "Distributor". Owns platform-specific Agent Skills installation paths, legacy file cleanup, and symlink/junction-safe install/uninstall behavior.
- **`reference/jmcomic_src/`**: The "Knowledge Base". Contains the source code of the underlying `jmcomic` library. **Always read this first** when implementing new tools.

> [!IMPORTANT]
> **CRITICAL SOURCE CODE RULE**
> Do **NOT** attempt to locate the `jmcomic` source code using `python -c "import jmcomic; print(jmcomic.__file__)"` or `pip show`.
> The installed version in site-packages is **IRRELEVANT** for development reference.
> You **MUST** strictly use the local copy in `reference/jmcomic_src/` for all code analysis and logic extraction.
> Ignoring this rule leads to incorrect path assumptions and wasted steps.

## 🛠️ Development Workflow (Recommended for Agents)

When asked to add a new feature or tool, follow these steps:

### 1. Research & Discovery
- **STOP & READ**: Go directly to `reference/jmcomic_src/`. Do not check installed packages.
- Search `reference/jmcomic_src/` to find the relevant logic in the base library.
- For example, if adding a "favorite" feature, search for `favorite` in the reference code to see how `JmcomicClient` handles it.

### 2. Implement in `JmcomicService`
- Add the method to `src/jmcomic_ai/core.py`.
- **CRITICAL**: Use descriptive docstrings and precise type hints. The MCP server uses these to generate the tool definition for other AIs.
- **Example**:
  ```python
  def my_new_tool(self, param: str) -> str:
      """
      Detailed description of what this tool does.
      Args:
          param: What this parameter represents.
      """
      # Implementation
  ```

### 3. Register in `CAPABILITY_SPECS` & Handle Variable Shadowing
- Register every new public capability in `src/jmcomic_ai/capabilities.py` (`CAPABILITY_SPECS`) with its `toolset`, `write`/`destructive` flags, and any `cli_mode` or `confirm_if` guardrail. Both `jmai call`/`jmai tools` and optional MCP only expose registered capabilities. Mark non-tool lifecycle methods on `JmcomicService` with `[not a tool]` in their docstring.
- **Attention**: Avoid using the same name for parameters and local variables (e.g., don't use `page = client.search(page=page)`). Use `search_page` for result objects.

### 4. Update the Agent Manual & References
- Reflect high-frequency CLI routing or guardrail changes in `src/jmcomic_ai/skills/jmcomic/SKILL.md`, and place detailed account/social/export schemas in the corresponding `src/jmcomic_ai/skills/jmcomic/references/*.md` file (e.g. `references/account_and_social.md`).

### 5. Verify CLI & Optional MCP Integration
- Run `uv run --no-extra mcp python -m unittest discover tests` and `uv run --extra mcp python -m unittest discover tests` (or `uv run --extra mcp python tests/test_mcp_integration.py` for targeted MCP checks).
- Ensure the new capability matches `CAPABILITY_SPECS`, works via `jmai tools`/`jmai call`, appears in MCP `list_tools`, and keeps stdio stdout valid JSON-RPC.

### 6. Record Versioned Changes in Changelog
- Do not create an `Unreleased` section or placeholder changelog entries before the release version is decided.
- Once the release version is agreed, document the changes directly under `## [x.y.z] - YYYY-MM-DD` before creating the release commit.
- Classify your change type: `Added`, `Changed`, `Fixed`, or `Removed`.

## 📜 Coding Standards for Agents

| Feature | Requirement |
| :--- | :--- |
| **Async** | Long-running operations (downloads) must be async or backgrounded using `asyncio.to_thread`. |
| **Logging** | Use `self.logger`. Normal `jmcomic`, `jmcomic_ai`, root, and MCP framework logs must be file-only; never write ordinary logs to stdout/stderr. |
| **Task Logs** | Download tools must return `task_id` and absolute `log_path` on success and failure. Preserve `JM_LOG_PATH` and `JM_TASK_LOG_DIR` overrides. |
| **Path Handling** | Use `pathlib.Path`. Return physical output/log paths in structured tool results instead of printing them during stdio startup. |
| **Configuration** | Support both `option.yml` updates and environment variable overrides (`${VAR}`). |

## 🔐 Privacy & Repository Hygiene

- Never commit user-specific local paths or identifiers such as `/Users/<username>/...`, `/home/<username>/...`, or `C:\Users\<username>\...`. Do not commit real log contents, cookies, credentials, tokens, or private configuration values.
- Documentation may include generic product-defined paths such as `~/.jmcomic-ai/...`. Use obvious placeholders or environment variables for machine-specific paths and sensitive values, such as `${JM_COOKIE_AVS}`.
- Before finishing a change, scan tracked files and the current diff for local paths and secrets.
- Generated test artifacts, build outputs, and caches must be removed before handoff.

## 🧪 Testing Strategy
- **Unit Tests**: Test core logic in `tests/test_core.py`.
- **Integration Tests**: Test the full MCP stack in `tests/test_mcp_integration.py`. This is the most important test for verifying "AI-readiness".

## 🚀 Key Commands
- Start DEV MCP server (requires `--extra mcp`): `uv run --extra mcp jmai mcp`
- Run Core Tests (no MCP): `uv run --no-extra mcp python -m unittest discover tests`
- Run Full Tests (with MCP): `uv run --extra mcp python -m unittest discover tests`
- Run Lint: `uv run ruff check src`
- Format: `uv run ruff format src`
- Run MyPy: `uv run --extra mcp mypy src`
- Update Dependencies: `uv sync --extra mcp`
- Check Version: `uv run python .github/check_version.py`
- Build Package: `uv build`

## 📌 Version Management

`src/jmcomic_ai/__init__.py` is the only manually maintained package version source. Hatch reads its static `__version__` through `[tool.hatch.version]`, the CLI imports the same value, and the Skill does not carry a package version. Because the project version is dynamic, uv keeps the editable root package in `uv.lock` without duplicating its version. Release commits use `v{version}: {summary}`, and that version must match `__init__.py`.

### Version Validation
The publish workflow runs `.github/check_version.py` before every release to verify that the `v{version}: ...` commit prefix matches `__init__.py`.

### Release Commit Convention
The release commit only triggers publishing and identifies the version. The GitHub Release body is extracted from the matching `CHANGELOG.md` version section by `.github/release.py`.

**Format**: `v{version}: {summary}`

- **Version**: Must match the current version in `src/jmcomic_ai/__init__.py`.
- **Summary**: May be any concise description; it is not used as the GitHub Release body.
- **Release body**: Must already exist under the matching `## [x.y.z] - YYYY-MM-DD` heading in `CHANGELOG.md`.

**Example**:
`v0.1.2: Improve Skill scripts and release workflow`

### Release Preparation Checklist
- Choose the next semantic version and update only `__version__` in `src/jmcomic_ai/__init__.py`.
- Run `uv lock` after dependency or project metadata changes.
- Add the release changes directly under `## [x.y.z] - YYYY-MM-DD` in `CHANGELOG.md`; do not use an `Unreleased` section.
- Run the full tests, Ruff, MyPy, `jmai --version`, and `uv build`.
- Use the release commit convention above. The version in the commit becomes the release tag; do not create the tag manually.

---

*Note: This guide is intended for AI-to-AI collaboration. If you are a human developer, please refer to [CONTRIBUTING.md](./.github/CONTRIBUTING.md).*
