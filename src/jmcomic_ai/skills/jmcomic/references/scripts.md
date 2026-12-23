# Command-Line Tools Reference

Full usage details for the utility scripts in the `scripts/` directory. The SKILL.md "Available
Command-Line Tools" section summarizes these; this file carries the complete examples and feature
lists. All tools support the `--help` flag for detailed usage information.

> **Prerequisite**: Most scripts import `jmcomic_ai`, so they must run in an environment where the
> `jmcomic-ai` package is installed (e.g. `pip install jmcomic-ai`, or `uv run python scripts/<name>.py`
> from a synced checkout). If `jmai` was installed into an isolated venv via `uv tool`/`pipx`, invoke
> the scripts with that same interpreter. Download workflows can also use the installed `jmai download` command.

The APK helper remains a `jmcomic-ai` script. Local reading is different: run upstream `jms --help`
first, then invoke `jms` directly as described in `references/ecosystem.md`; there is no
`jmcomic-ai` reader wrapper.

Output file paths follow the current working directory. Export scripts automatically create missing
parent directories before writing. Commands that finish with any failed item return a non-zero process
exit code, so shell scripts and agents can reliably distinguish complete success from partial failure.

## Downloads

For downloads, start with `jmai download --help`. Read
[download_workflows.md](download_workflows.md) for batch input, export options, worker limits and
background task control. `batch_download.py` and `download_photo.py` provide album/chapter script
entrypoints to the same download engine; their examples below cover the script-specific invocation.

## 📱 `download_latest_apk.py` - Latest Android APK

Download the single `.apk` asset from the latest public `hect0x7/JMComic-APK` GitHub Release:

```bash
# Download to the current directory
python scripts/download_latest_apk.py

# Select an output directory and return machine-readable JSON
python scripts/download_latest_apk.py /path/to/output --json

# Replace an existing APK with the same filename
python scripts/download_latest_apk.py /path/to/output --force
```

**Parameters**:

| Parameter | Description |
| :--- | :--- |
| `output_dir` | Optional download directory; defaults to the current directory. |
| `--force` | Replace an existing APK with the same filename. |
| `--json` | Print a machine-readable JSON result. |

The script creates the output directory when needed, downloads atomically, validates the published
size and SHA-256 digest when available, and reports the release metadata plus absolute local path.
Run `python scripts/download_latest_apk.py --help` for the current parameters.

## 🏥 `doctor.py` - Environment Diagnostics

Comprehensive diagnostic tool that checks your entire setup:

```bash
python scripts/doctor.py
```

**What it checks**:
- ✅ Python version compatibility
- ✅ Required dependencies and installed versions (`jmcomic_ai`, `jmcomic`)
- ✅ Non-blocking PyPI update check for `jmcomic-ai` and `jmcomic` (timeouts or offline errors print a notice and skip without affecting the exit code)
- ✅ Configuration file status
- ✅ Network connectivity (discovers and tests available JMComic domains)

If `jmcomic-ai` is behind PyPI, preview with `jmai update --dry-run`, upgrade with `jmai update`,
confirm the new version is active via `jmai --version` (on Windows, `jmai update` completes in the
background after exit), and then sync installed local Skill copies non-interactively with
`jmai skills install --force -y` (defaults to Claude, Codex, and Gemini CLI; or specify
`--platform <claude|codex|gemini>` or `<parent_dir>`). If only `jmcomic` is behind, update
`jmcomic` in the same environment (or via `jmai update`).

## 🌐 `check_domains.py` - Domain Health Diagnostic & Benchmark

Test latency, HTTP status, redirect chains (301/302), and Cloudflare WAF challenges (403) across all candidate JMComic domains:

Built-in API fallbacks for jmcomic 2.7.17 are `www.cdnutc.club`, `www.cdnutc.cc`,
`www.cdngwc.net`, `www.cdngwc.club` and `www.cdnutc.me`.

HTML candidates keep any path published by JMComic (for example `jm-88.cc/ZNPJam`); API candidates must return the expected `/setting` response envelope before they are recommended.

```bash
# Check all domains (HTML and API)
python scripts/check_domains.py

# Check only HTML domains and output the best recommended domain
python scripts/check_domains.py --type html --best

# Test using a custom local proxy with JSON output
python scripts/check_domains.py --proxy http://127.0.0.1:7890 --json
```

**Parameters**:

| Parameter | Description | Default |
| :--- | :--- | :--- |
| `--type` | Domain category to test: `all`, `html`, or `api` | `all` |
| `--proxy` | Proxy URL (e.g. `http://127.0.0.1:7890`) or `none` | Auto-detected / option |
| `--auto-proxy` / `--no-auto-proxy` | Enable or disable local proxy auto-detection (ports 7890, 7897, 10808) when no proxy is configured | `True` |
| `--best` | Print only the best working domain(s) | `False` |
| `--json` | Print structured diagnostic JSON | `False` |
| `--timeout` | Request timeout per domain in seconds | `5` |
| `--option` | Path to `option.yml` file | System default |

This tool clearly identifies:
- 🟢 **Available**: Direct 200 OK nodes (e.g. `18comic.ink`, `www.cdngwc.net`).
- 🟡 **Redirect**: Intermediate landing / bounce domains that 301/302 redirect elsewhere.
- 🔴 **Blocked**: Domains intercepted by Cloudflare Turnstile / WAF (403).
- ⚪ **Reset / Timeout / SSL**: Network-level blocking or expired TLS certificates.

**Use this when**:
- Setting up the skill for the first time
- Troubleshooting any issues
- Verifying your environment is ready

## 📦 `batch_download.py` - Batch Album Downloads

Download multiple albums from a list of IDs:

```bash
# From command line
python scripts/batch_download.py --ids 123456,789012,345678

# From file (one ID per line)
python scripts/batch_download.py --file album_ids.txt

# With custom config
python scripts/batch_download.py --ids 123456,789012 --option /path/to/option.yml
```

**Features**:
- ✅ Download multiple albums concurrently
- ✅ Progress tracking with success/failure counts
- ✅ Error handling and summary report
- ✅ Return the batch task ID, report path and log path

## 📷 `download_photo.py` - Batch Chapter Downloads

Download specific chapters/photos from albums:

```bash
# Download specific chapters
python scripts/download_photo.py --ids 123456,789012,345678

# Download chapters from file
python scripts/download_photo.py --file photo_ids.txt

# With custom config
python scripts/download_photo.py --ids 123456,789012 --option /path/to/option.yml
```

**Features**:
- ✅ Download specific chapters without downloading entire albums
- ✅ Useful for selective chapter downloads
- ✅ Progress tracking and error handling
- ✅ Return the batch task ID, report path and log path

## ✅ `validate_config.py` - Configuration Validation

Validate and convert configuration files:

```bash
# Validate configuration
python scripts/validate_config.py ~/.jmcomic/option.yml

# Convert YAML to JSON
python scripts/validate_config.py option.yml --convert-to-json

# Specify output path
python scripts/validate_config.py option.yml --convert-to-json --output config.json
```

**Features**:
- ✅ Validate option.yml syntax and structure (safely suppresses `download.progress` terminal output during validation)
- ✅ Display configuration summary (client, async implementation, download, directory, proxy, redacted `auth`, plus active `metadata` / `cover` / `progress` / `allowed_suffix` / `replace` settings)
- ✅ Convert between YAML and JSON formats

## 🔍 `search_export.py` - Search and Export

Search albums and export results to CSV or JSON:

```bash
# Search by keyword
python scripts/search_export.py --keyword "搜索词" --output results.csv
python scripts/search_export.py --keyword "搜索词" --year 2026 --month 3 --order-by oldest --output march.json
python scripts/search_export.py --category another --sub-category cosplay --output cosplay.csv

# Get daily ranking
python scripts/search_export.py --ranking day --output ranking.json

# Browse category
python scripts/search_export.py --category doujin --output doujin.csv --max-pages 3
```

**Features**:
- ✅ Search by keyword, ranking, or category
- ✅ Multi-page support with `--max-pages`
- ✅ Export to CSV or JSON format (JSON uses the documented `{albums, total_count}` shape)
- ✅ Cross-page de-duplication by album id, with `total_count` propagated to the export
- ✅ `--tags` keeps only albums carrying every given tag (exact, case-insensitive match)
- ✅ `--enrich` fills per-album stats (likes/views/chapter_count/author) via `get_album_detail`
- ✅ CSV columns include every field returned across the fetched result set
- ✅ Create missing parent directories for output files
- ✅ Useful for building album catalogs and collections

```bash
# Keep only albums that carry every given tag (exact match)
python scripts/search_export.py --keyword "搜索词" --tags "tag-a,tag-b" --output filtered.csv

# Enrich each album with likes / views / chapter_count / author (one extra request per album)
python scripts/search_export.py --keyword "搜索词" --enrich --output enriched.json
```

`oldest` is specific to API search. HTML month filters require a year.

## Discovery and account commands

These four scripts accept `--option PATH` after the subcommand. They print one JSON result.
Service errors exit 1. Use authenticated sessions for writes and personal data.
For HTML with cookies alone, add `--username YOUR_USERNAME` to folder, history, tracking list and profile queries.

### `discovery.py`

```bash
python scripts/discovery.py week --include-catalog
python scripts/discovery.py week --category-id 5 --week-type another --page 1
python scripts/discovery.py serialization --weekday 2 --category manga --page 1
python scripts/discovery.py hot-tags
python scripts/discovery.py latest --page 2
python scripts/discovery.py random
```

Use `catalog.categories` for issue IDs. `week` defaults to the latest manga issue.
Serialization accepts `0` for completed series or `1`–`7` for updates, with `all`, `manga` or `hanman`.
`random` requires the API. Latest and random API totals count only the returned page.

### `manage_favorite_folder.py`

```bash
python scripts/manage_favorite_folder.py create --folder-name Reading
python scripts/favorite_folders.py
python scripts/manage_favorite_folder.py rename --folder-id 4 --folder-name Archive
python scripts/manage_favorite_folder.py move --album-id 123456 --folder-id 4
python scripts/manage_favorite_folder.py delete --folder-id 5
```

Look up IDs after creation. Move requires an existing favorite and a positive folder ID. Delete only empty folders.

### `comment_action.py`

```bash
python scripts/comment_action.py post --album-id 123456 --comment "Example"
python scripts/comment_action.py post --album-id 123456 --reply-comment-id 7 --comment "Reply"
python scripts/comment_action.py delete --comment-id 7 --album-id 123456
```

Delete requires the API and accepts an optional album ID. Check existing comments before retrying a timed-out post.

### `account_activity.py`

```bash
python scripts/account_activity.py like --album-id 123456
python scripts/account_activity.py watch-list --page 1
python scripts/account_activity.py delete-watch --album-id 123456
python scripts/account_activity.py tracking --page 1
python scripts/account_activity.py is-tracked --album-id 123456
python scripts/account_activity.py toggle-tracking --album-id 123456
python scripts/account_activity.py favorite-tags
python scripts/account_activity.py update-tags --tags "tag-a,tag-b" --action remove
python scripts/account_activity.py profile --user-id 42
```

`is-tracked`, `toggle-tracking`, `favorite-tags` and `update-tags` require the API. Each toggle
reverses the previous state. For single albums check the tracking list. Tag updates default to `add`.
Omit `--user-id` after API login to use the current profile.

## 📖 `album_info.py` - Album Information Query

Fetch detailed information for one or multiple albums:

```bash
# Single album (print to console)
python scripts/album_info.py --id 123456

# Multiple albums (export to JSON)
python scripts/album_info.py --ids 123456,789012,345678 --output details.json

# From file
python scripts/album_info.py --file album_ids.txt --output album_details.json --verbose
```

**Features**:
- ✅ Query single or multiple albums (API client automatically resolves sub-chapter IDs to their parent album)
- ✅ Display detailed metadata (title, author, likes, views, chapters, tags, description)
- ✅ Export to JSON or print formatted summary to console
- ✅ Create missing parent directories for JSON output
- ✅ Error tracking for failed queries

## 💬 `album_comments.py` - Album Comments Query

Fetch one page of album comments as structured JSON:

```bash
# First comment page (print JSON to console)
python scripts/album_comments.py --id 302820

# Select another page
python scripts/album_comments.py --id 302820 --page 2

# Export the MCP-compatible response to a JSON file
python scripts/album_comments.py --id 302820 --output comments.json
```

**Features**:
- ✅ Includes recursive nested replies
- ✅ Preserves `is_spoiler` for content filtering
- ✅ Includes `total`, `page_count`, `page_size`, and current-page `comment_count`
- ✅ Read-only; does not post comments or replies

## 🌐 `forum_comments.py` - Site-Wide Comments Query

Fetch one page of the latest site-wide comments as structured JSON:

```bash
# First page (print JSON to console)
python scripts/forum_comments.py

# Select another page and export it
python scripts/forum_comments.py --page 2 --output forum-comments.json
```

Each comment includes its source `album_id`. The HTML client does not expose global `total` or
`page_count`, so those fields may be `null`; the API client provides them when available. This tool
is read-only and does not post comments or replies.

## 🔐 Authentication & Session Management

### `login.py` - User Login and Credential Persistence

Authenticate against the JMComic API and/or HTML endpoints, display account statistics (level, EXP, coin balance, favorite counts), and optionally save either the authenticated `AVS` session cookie (`--save`) or top-level `option v2.1` `auth` credentials (`--save-auth`) to `option.yml`:

```bash
# Verify both API and HTML login
python scripts/login.py -u YOUR_USERNAME -p YOUR_PASSWORD

# Verify API login only and save the session cookie to option.yml
python scripts/login.py -u YOUR_USERNAME -p YOUR_PASSWORD --impl api --save

# Verify login and persist ${JM_USERNAME}/${JM_PASSWORD} under top-level auth in option.yml
python scripts/login.py -u YOUR_USERNAME -p YOUR_PASSWORD --save-auth env

# Verify HTML login with a specific domain and save credentials
python scripts/login.py -u YOUR_USERNAME -p YOUR_PASSWORD --impl html --domain 18comic.ink --save

# Return machine-readable JSON
python scripts/login.py -u YOUR_USERNAME -p YOUR_PASSWORD --json
```

**Parameters**:

| Parameter | Description | Default |
| :--- | :--- | :--- |
| `-u`, `--username` | Account username | `JM_USERNAME` env var or interactive prompt |
| `-p`, `--password` | Account password | `JM_PASSWORD` env var or interactive prompt |
| `--impl` | Implementation to test: `both`, `api`, or `html` | `both` |
| `--domain` | Custom domain override | Auto-recommended (`18comic.ink` for HTML) |
| `--proxy` | Custom proxy URL (e.g. `http://127.0.0.1:7890`) or `none` | Auto-detected / option |
| `--save` | Write valid session cookie (`AVS`) and verified domain to `option.yml` | `False` |
| `--save-auth` | Write top-level `auth` credentials (`env` for `${JM_USERNAME}`/`${JM_PASSWORD}` or `password` for explicit credentials) to `option.yml` | `None` |
| `--option` | Path to `option.yml` file | System default |
| `--json` | Output structured JSON result | `False` |

The login JSON reports `has_avs_cookie` and, on API login, `has_jwt_token`. The validator reports
JWT presence only. For expired sessions, sign in again or replace the saved cookie.

The script delegates HTML login validation to `jmcomic>=2.7.17`, which rejects the HTTP 200 error response returned for an invalid password. A failed implementation or failed save update exits non-zero.

Saving with `--save` writes `AVS` to `auth.cookies.AVS` (plus `auth.username` when known) alongside `client.postman.meta_data.cookies.AVS` for backward compatibility, ensuring subsequent CLI scripts (`favorite_albums.py`, `daily_checkin.py`, etc.) run with an authenticated session. `--save-auth env` is recommended when keeping secrets in environment variables rather than `option.yml`.

### `daily_checkin.py` - Daily Account Check-in

Perform daily JMComic check-in (supporting both API and HTML clients) and print structured JSON:

```bash
# Check in using credentials or cookies configured in option.yml
python scripts/daily_checkin.py
python scripts/daily_checkin.py --date 2026-12-01  # API make-up check-in

# API Cookie-only configuration without recorded user_id: pass explicit numeric user ID
python scripts/daily_checkin.py --user-id 123456 --output checkin.json

# Specify custom option.yml
python scripts/daily_checkin.py --option /path/to/option.yml
```

**Parameters**:

| Parameter | Tool argument | Default |
| :--- | :--- | :--- |
| `--date` | `date` | Today if omitted, otherwise YYYY-MM-DD (API only) |
| `--user-id` | `user_id` | Empty; auto-resolved after login / top-level `auth` login (ignored by HTML client) |
| `--output` | N/A | Optional JSON export file path |
| `--option` | N/A | System default `option.yml` |

Prints `{"status": "checked_in" | "already_checked_in" | "error", "already_checked_in": bool, "code": int, "message": str}`. Both `"checked_in"` (`code=0`) and `"already_checked_in"` (`code=1`) exit with code `0`; `"error"` (`code=-1`) exits with code `1`.

## Favorites

These scripts require valid authentication in `option.yml` (top-level `auth` credentials/cookies, legacy postman cookies, or a login plugin).
They do not inherit login state from a separate MCP session. All four support `--option` and print
JSON results. The folder and album browsing scripts also accept `--output` to export their query
results, creating missing parent directories. Service or export failures exit non-zero, as do
structured error results.

### `favorite_folders.py` - Favorite Folder Directory

```bash
python scripts/favorite_folders.py
python scripts/favorite_folders.py --username YOUR_USERNAME --output folders.json
```

Returns `{"folders": [{"id": "123", "name": "My folder"}]}`. For HTML clients authenticated only
by Cookie, `--username` is required; API clients ignore it and query the logged-in account.
The folder directory may be empty, and the special all-favorites ID `"0"` may be absent.

### `favorite_albums.py` - Browse Favorites

```bash
# Browse all favorites
python scripts/favorite_albums.py

# Browse one folder with a Cookie-authenticated HTML client
python scripts/favorite_albums.py --folder-id 123 --page 2 --order-by favorite_time --username YOUR_USERNAME --output favorites.json
```

| Parameter | Tool argument | Default |
| :--- | :--- | :--- |
| `--folder-id` | `folder_id` | `"0"` (all favorites) |
| `--page` | `page` | `1` |
| `--order-by` | `order_by` | `favorite_time` |
| `--username` | `username` | Empty; required for HTML Cookie-only queries |

Returns `albums`, `total_count`, `page`, and `folder_id`, preserving the MCP response. Sorting accepts
`favorite_time` and `update_time`. Invalid page, folder, or sort parameters produce an
`error` field and exit code 1. An empty collection is a successful result.

### `add_favorite_album.py` - Add a Favorite

```bash
python scripts/add_favorite_album.py --id 123456
python scripts/add_favorite_album.py --id JM123456 --folder-id 4 --option /path/to/option.yml
```

`--id` maps to `album_id` and accepts a numeric ID, JM-prefixed ID, or album URL. The script saves the
album to `--folder-id` (default `0`). The API adds then moves it. A failed move leaves the
album in default favorites. The script prints `status`, `album_id`, `title`, and
`message` as JSON to stdout. An album that is already saved returns `status="error"` and stays unchanged;
`status="error"` exits with code 1.

### `delete_favorite_album.py` - Delete a Favorite

```bash
python scripts/delete_favorite_album.py --id 123456
python scripts/delete_favorite_album.py --id JM123456 --option /path/to/option.yml
```

`--id` maps to `album_id` and accepts a numeric ID, JM-prefixed ID, or album URL. The script removes
the album from the account's favorites and prints `status`, `album_id`, `title`, and `message` as JSON
to stdout. An album that is not saved returns `status="error"` and stays unchanged; `status="error"` exits
with code 1.

## 🖼️ `download_covers.py` - Batch Cover Downloads

Download cover images for multiple albums:

```bash
# Download covers for specific albums
python scripts/download_covers.py --ids 123456,789012,345678

# Download covers from file
python scripts/download_covers.py --file album_ids.txt --output ./my_covers
```

**Features**:
- ✅ Batch download album covers
- ✅ Custom output directory
- ✅ Fast preview without downloading full albums
- ✅ Useful for creating cover galleries

## 📊 `ranking_tracker.py` - Ranking Tracker

Track and export ranking changes over time:

```bash
# Get current daily ranking
python scripts/ranking_tracker.py --period day --output daily_ranking.json
python scripts/ranking_tracker.py --period week --category single --sub-category youth --output youth.csv

# Get multiple pages of weekly ranking
python scripts/ranking_tracker.py --period week --max-pages 3 --output weekly_top.csv

# Track all periods (day, week, month)
python scripts/ranking_tracker.py --all --output rankings/

# Add timestamp to filename
python scripts/ranking_tracker.py --period day --output ranking.json --add-timestamp
```

**Features**:
- ✅ Track daily, weekly, or monthly rankings
- ✅ Multi-page support
- ✅ Export to CSV or JSON with timestamps
- ✅ CSV columns include every field returned across the fetched result set
- ✅ Create missing parent directories for output files
- ✅ Track all periods at once with `--all`
- ✅ Useful for trend analysis and discovering popular content

## 🛠️ `post_process.py` - Post-Processing (Zip, PDF, LongImg, Metadata)

Transform downloaded images into ZIP, PDF, or Long Images, or backfill chapter metadata:

```bash
# Convert album to PDF (embeds PDF document metadata by default)
python scripts/post_process.py --id 123456 --type img2pdf

# Pack album into encrypted ZIP and delete original images
python scripts/post_process.py --id 123456 --type zip --password "my_secret" --delete

# Merge images into a long scroll image
python scripts/post_process.py --id 123456 --type long_img --outdir ./long_images

# Use native dir_rule DSL (recommended for precise output paths)
python scripts/post_process.py --id 123456 --type zip --dir-rule "Bd/{Atitle}/{Pindex}.zip" --base-dir "D:/Comics/Exports"

# Backfill chapter metadata for an already-downloaded album
python scripts/post_process.py --id 123456 --type metadata --targets jms,comicinfo
```

**Features**:
- ✅ Supports ZIP, PDF, Long Image, and Metadata (`--type metadata --targets jms,comicinfo,calibre`)
- ✅ Option to encrypt output (Zip/PDF); PDF embeds document metadata by default
- ✅ Automatic cleanup of original files (including generated metadata files when applicable)
- ✅ `--outdir` writes into the given directory using a type-aware filename rule (`Bd/[JM{Pid}]{Ptitle}.{ext}` for chapters or `Bd/[JM{Aid}]{Atitle}.{ext}` for albums) instead of resolving to the directory itself
- ✅ `metadata` mode writes directly into each chapter directory and rejects inapplicable flags (`--outdir`, `--dir-rule`, `--base-dir`, `--delete`, `--password`)
- ✅ Custom output directories
- ✅ Missing optional dependencies (img2pdf / Pillow) are pre-checked and auto-installed; `--no-install-deps` opts out
