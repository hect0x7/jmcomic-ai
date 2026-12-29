---
name: jmcomic
description: Search JMComic (18comic) by keyword, date, and category; discover weekly picks and serializations; manage favorites, comments, check-ins, and account activity; download or export manga; fetch the latest Android APK; and open local manga with jm-view-server (jms).
---

# JMComic Skill

Run `jmai` commands for local tasks (pass `--json` for clean JSON on `stdout`; runtime logs stay in files). In shell-less MCP clients, call the same capability names via registered MCP tools.

## Quick Command Routing (`jmai` CLI)

| Task | Command (prefer `--json` for machine parsing) |
|---|---|
| Search albums | `jmai search "<keyword>" --order latest --limit 20 --json` (supports `--max-pages`, `--tags`, `--year`, `--month`, `--fields`, `--output out.csv\|out.json`) |
| Browse rankings / categories | `jmai browse --category all --time week --order views --limit 20 --json` |
| Album detail (1 or many) | `jmai detail 422866 --json` |
| Download albums / chapters | `jmai download --ids 123,456 --json` (add `--kind photo`, `--export pdf,zip`, `--plan --details`, or `--background`) |
| Manage background tasks | `jmai task status\|cancel\|retry <task_id> --json` |
| Export existing images | `jmai export <album_id> --type pdf\|zip\|long_img\|metadata --json` |
| Account auth (`option.auth`) | `jmai auth login -u <user> --password-stdin --json`, `jmai auth status --json`, `jmai auth logout --json` |
| Config schema / validate / edit | `jmai option schema [--section download]`, `jmai option validate --json`, `jmai call update_option --args '{"option_updates":{...}}'` |
| Environment & domain health | `jmai doctor --json` (add `--domains` to probe HTML/API domains, `--check-updates` for PyPI) |
| Latest Android APK | `jmai apk /path/to/dir --json` (or `--check-only`) |
| Any of the 42 capabilities | `jmai tools list --json`, `jmai tools describe <name>`, `jmai call <name> --args '<json>'` (or `--args-file file.json` / `--args -`) |
| Local web reader | Run `jms --help` and invoke `jms` directly on the downloaded directory |

If `jmai` is not globally installed, run via `uvx jmcomic-ai ...` (or ask to install `uv tool install jmcomic-ai`). Optional MCP server requires `jmcomic-ai[mcp]` (`jmai mcp stdio --toolsets core`).

## Core Rules & Guardrails

1. **Always check schema before editing config**: Run `jmai option schema --section <name>` before `jmai call update_option`. Never guess `option.yml` keys.
2. **Use `--args-file` or `--args -` on Windows PowerShell**: When calling `jmai call <name>` with complex JSON payloads, pass `--args-file` or pipe via `--args -` to avoid shell quote mangling.
3. **Respect destructive & non-idempotent guardrails**: Destructive operations (`delete_favorite_album`, `delete_favorite_folder`, `delete_album_comment`, `delete_watch_list`, `jmai export --delete`) and non-idempotent writes (`post_album_comment`, `toggle_album_tracking`, `update_favorite_tags` with `remove`) require `--yes` in CLI. Confirm user intent before passing `--yes`.
4. **Downloads & task lifecycle**:
   - Use `jmai download --plan --details --json` to preview before large batches.
   - For `--background`, wait for `jmai task cancel` to reach a terminal state before retrying; retry only unfinished items via `jmai task retry`.
   - If an item's `actual_id` differs from its requested `id`, report both IDs to the user. Always hand off returned absolute file paths rather than guessing.
5. **Authentication (`option.auth`)**:
   - `jmai auth login` merges fresh session state (`cookies`, `user_id`, `jwt_token`) directly into `option.yml`'s top-level `auth` (preserving existing credentials for the same user), shared across `jmai`, `jmcomic`, and `jmv`.
   - Pass `--save-auth env|password` to persist `${JM_USERNAME}`/`${JM_PASSWORD}` or literal credentials alongside the fresh session so subsequent commands reuse the session and can re-authenticate on expiry.
   - Never expose credentials in public reports unless the user explicitly asks; pass `--redact` to `jmai auth login` / `status` when sharing diagnostics.
6. **Persistent CLI vs MCP-only capabilities**:
   - Never invoke `start_download`, `retry_download`, or `login` via `jmai call` (ephemeral process); use `jmai download --background`, `jmai task retry`, and `jmai auth login`.
   - In MCP clients without shell access, use the registered MCP tools directly (`plan_download`, `download_batch`, `start_download`, `login`, etc.).
7. **Exit codes**: `0` = success, `1` = runtime / service-side validation / upstream / network failure, `2` = CLI argument syntax error, missing optional dependency (`[mcp]` / `img2pdf`), redirect, or missing `--yes` confirmation.
8. **Updates on demand**: Only check PyPI (`jmai doctor --check-updates --json`) or run `jmai update` when the user asks; always confirm before upgrading.

## Discovery & Content Tools (`jmai call` / MCP)

- `get_week_picks(category_id="", week_type="manga", page=1, include_catalog=False)` — official weekly picks (`manga` or `another`).
- `browse_serialization(weekday="0", category="all", page=1)` — `0`=completed, `1`–`7`=Mon–Sun (`all`/`manga`/`hanman`).
- `get_hot_tags()`, `browse_latest_albums(page=1)`, `get_random_recommendations()` (API-only).
- `get_album_detail(album_id)` includes `related_albums` and chapter lists.

## Progressive Disclosure References

Read these files only when needed for the current task:
- **Downloads, concurrency, exports & MCP task tools**: [references/download_workflows.md](references/download_workflows.md)
- **Export `dir_rule`, PDF metadata/encryption & metadata backfill**: [references/post_process.md](references/post_process.md)
- **Categories, sub-categories & sort values**: [references/browse_albums.md](references/browse_albums.md)
- **Favorites, folders, comments, check-in & account schemas**: [references/account_and_social.md](references/account_and_social.md)
- **APK download, `jms` local reader & LAN safety**: [references/ecosystem.md](references/ecosystem.md)
- **Full `option.yml` reference & examples**: [references/reference.md](references/reference.md), [references/examples.md](references/examples.md)
