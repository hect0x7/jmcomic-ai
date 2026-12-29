# Account, Favorites, Comments & Check-in Reference

All account write/private operations require authentication in `option.yml` (`jmai auth login`) or an active MCP session (`login`).

## Authentication (`jmai auth`)

- `jmai auth login -u <user> -p <pass> [--impl api|html] [--save-auth env|password] [--no-save] [--redact] --json`
  - Default saves `username`, `cookies`, `user_id`, `jwt_token` directly into `option.yml`'s top-level `auth` (shared seamlessly with `jmcomic` / `jmv`).
  - `--save-auth env` or `--save-auth password` saves `${JM_USERNAME}`/`${JM_PASSWORD}` (or literal credentials) alongside the fresh session cookies and tokens.
  - Use `--password-stdin` or `JM_PASSWORD` to avoid passing passwords on the command line.
- `jmai auth status [--redact] --json` inspects persisted `option.auth` readiness.
- `jmai auth logout [--keep-credentials] --json` clears saved auth from `option.yml`.

## Favorites & Folders

Use `jmai call <capability> --args '<json>'` (or `--args-file`) in CLI mode, or the same tool name in MCP:

- `get_favorite_folders(username="")` -> `{"folders": [{"id": str, "name": str}]}`. Use `folder_id="0"` for all favorites even if omitted from the directory.
- `browse_favorite_albums(folder_id="0", page=1, order_by="favorite_time", username="")` -> `albums`, `total_count`, `page`, `folder_id`. `order_by` accepts `favorite_time` or `update_time`.
- `add_favorite_album(album_id, folder_id="0")` / `delete_favorite_album(album_id)` -> `status`, `album_id`, `title`, `message`. Adding an already-saved album or deleting an unsaved one returns `status="error"`.
- `create_favorite_folder(folder_name, username="")`, `rename_favorite_folder(folder_id, folder_name, username="")`, `delete_favorite_folder(folder_id, username="")` (must be empty; destructive -> requires `--yes` in CLI), `move_favorite_album(album_id, folder_id, username="")`.

Always report affected albums as `title (ID)`.

## Comments

- `get_album_comments(album_id, page=1)` and `get_forum_comments(page=1)` are read-only and return `album_id`, `page`, `page_size`, `total`, `page_count`, `comment_count`, and nested `comments` (`comment_id`, `user_id`, `parent_comment_id`, `content`, `username`, `nickname`, `is_spoiler`, `created_at`, `likes`, `replies`).
- `post_album_comment(album_id, comment, reply_comment_id="")` publishes a public comment (requires `--yes` in CLI). On ambiguous errors, check `get_album_comments` before retrying.
- `delete_album_comment(comment_id, album_id="")` deletes your own comment on the API client (destructive -> requires `--yes` in CLI).

## Check-in & Account Activity

- `daily_checkin(user_id="", date="")` -> `status` (`"checked_in"` | `"already_checked_in"` | `"error"`), `already_checked_in`, `code` (`0` / `1` / `-1`), `message`. Leave `date=""` for today, or `YYYY-MM-DD` for API make-up check-in.
- `like_album(album_id)`, `browse_watch_list(page=1, username="")`, `delete_watch_list(album_id)` (destructive -> `--yes`).
- `browse_album_tracking(page=1, username="")`, `check_album_tracking(album_id)`, `toggle_album_tracking(album_id)` (non-idempotent -> check first, requires `--yes` in CLI).
- `get_favorite_tags()`, `update_favorite_tags(tags, action="add"|"remove")` (`remove` requires `--yes` in CLI).
- `get_user_profile(user_id="", username="")`.
