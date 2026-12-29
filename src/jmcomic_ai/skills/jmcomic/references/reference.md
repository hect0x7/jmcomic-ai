# JmOption Reference

Complete reference for configuring `jmcomic` behavior.

## Top Level Fields

- **`version`**: Configuration version string (`"2.1"` recommended; backward-compatible with `"2.0"`)
- **`log`**: Boolean or `"pretty"` (default: `true`). JMComic AI enforces file-only logging even when `"pretty"` is set so MCP `stdio` JSON-RPC never receives stdout/stderr log pollution.
- **`dir_rule`**: Directory and file naming rules
- **`download`**: Download behavior configuration
- **`client`**: Network client configuration (domains, retry, proxies, async client)
- **`auth`**: Account credentials and session cookies (recommended in `v2.1`)
- **`plugins`**: Plugin configurations

---

## dir_rule

Controls where and how files are saved.

### Fields

- **`base_dir`**: Root directory for downloads
  - Supports environment variables: `${JM_DIR}/downloads/`
  - Example: `D:/downloads/jmcomic/`

- **`rule`**: Directory structure DSL
  - Start with `Bd` (base directory)
  - Use `/` to separate levels
  - Use `Pxxx` for photo properties, `Axxx` for album properties
  - Supports f-string syntax: `Bd / Aauthor / (JM{Aid}-{Pindex})-{Pname}`
  - Default: `Bd / Ptitle`
  - Examples:
    - `Bd / Ptitle` - Root / Chapter Title
    - `Bd / Aid / Pindex` - Root / Album ID / Chapter Index
    - `Bd / Aauthor / (JM{Aid}-{Pindex})-{Pname}` - Root / Author / (JM123-1)-ChapterName

- **`normalize_zh`**: Chinese character normalization (optional)
  - `null` (default): No conversion
  - `zh-cn`: Convert to simplified Chinese
  - `zh-tw`: Convert to traditional Chinese
  - Requires `zhconv` library

- **`replace`**: Substring replacement mapping for resolved directory names (optional, default: `null`)
  - Format: `{ "old_text": "new_text" }`
  - Example: `{ "kyockcho": "きょくちょ" }`

### Example

```yaml
dir_rule:
  base_dir: D:/downloads/jmcomic/
  rule: Bd / Aauthor / Ptitle
  normalize_zh: zh-cn
  replace:
    kyockcho: きょくちょ
```

---

## download

Download behavior settings.

### Fields

- **`cache`**: Boolean, skip downloading existing files (default: true)

- **`image`**: Image download settings
  - **`decode`**: Boolean, decode scrambled images (default: true)
  - **`suffix`**: String or null, force image format (e.g., `.jpg`, `.png`)
  - **`allowed_suffix`**: Array of strings or null, download only images whose original extension matches this whitelist (e.g., `[".gif"]`; default `null` downloads all)

- **`threading`**: Concurrency settings
  - **`image`**: Integer, max concurrent image downloads (positive integer, default: 20)
  - **`photo`**: Integer, max concurrent chapter downloads (default: CPU thread count)

- **`metadata`**: Generate chapter metadata files alongside downloaded images (default: `null`, disabled). Excludes personal account state (favorites/likes).
  - `true`: Emit `meta_jm.yml` for `jm-view-server` (`jms`)
  - Target name or list of targets from `jms` (`meta_jm.yml`), `comicinfo` (`ComicInfo.xml` for Komga/Kavita/Mihon), and `calibre` (`metadata.opf` for Calibre, built-in with no extra dependency)
  - Example: `metadata: [jms, comicinfo, calibre]`

- **`cover`**: Save the album cover (`cover.jpg`) alongside downloads (default: `null`, disabled)
  - `true`: Save the detail-page cover in the album root directory
  - String size suffix such as `'_3x4'` (search-page size)
  - Object `{ size, dir_rule }` to customize cover size or output path

- **`progress`**: Enable terminal download progress bars (default: `null`, disabled; requires `rich`)
  - `true`: Enable with default progress and log settings
  - Object `{ log_file, log_dir, enable_log_file, terminal_log_lines }` to customize log behavior
  - JMComic AI automatically suppresses terminal progress in MCP, CLI `--json`, and background tasks to keep structured output and task logs isolated, while preserving this setting on disk so the same `option.yml` can be shared with the interactive `jmcomic` CLI.

### Example

```yaml
download:
  cache: true
  image:
    decode: true
    suffix: .jpg
    allowed_suffix: null
  threading:
    image: 20
    photo: 16
  metadata: true
  cover: true
  progress: null
```

---

## client

Network client configuration.

### Fields

- **`impl`**: Client implementation type
  - `html`: Web client (IP restricted but efficient)
  - `api`: APP client (no IP restriction, better compatibility)

- **`async_impl`**: Native async client implementation
  - `null` (default): Automatically follows `impl` (`api` → `async_api`, `html` → `async_html`)
  - `async_api` (or `api`): Force async APP API client
  - `async_html` (or `html`): Force async Web HTML client
  - Used by upstream `_async` APIs such as `download_album_async`

- **`cache`**: Metadata cache scope for album details, searches, and other client requests
  - `null` or `false`: Disable client metadata caching (default)
  - `true` or `level_option`: Share one cache across clients created from the same option
  - `level_client`: Keep an independent cache for each client

- **`domain`**: Domain configuration for different implementations
  - **`html`**: Array of domains for HTML client
    - Example: `["18comic.vip", "18comic.org"]`
  - **`api`**: Array of domains for API client
    - Example: `["www.jmapiproxyxxx.vip"]`

- **`retry_times`**: Integer, retries after the initial request (default: 5). Requests prefer domains with fewer failures; image requests can switch image hosts. The legacy `advanced_retry` plugin is no longer needed.

- **`postman`**: Request configuration
  - **`type`**: `curl_cffi` (default, alias `cffi`) or `curl_cffi_session` for session reuse.
    Upstream removed the requests backends in 2.7.15 and maps `requests` and `requests-session`
    to the corresponding curl backends. JMComic AI also normalizes `requests_session` when loading options.
  - **`meta_data`**: Metadata for requests
    - **`impersonate`**: Browser TLS fingerprint (default: `chrome`)
    - **`proxies`**: Proxy configuration
      - `null`: No proxy
      - `system`: Use system proxy (default)
      - `clash`: Use Clash proxy
      - `v2ray`: Use V2Ray proxy
      - `127.0.0.1:7890`: Custom proxy address
      - Object with `http` and `https` keys for detailed config
    - **`cookies`**: Legacy login cookies (optional; top-level `auth.cookies` is preferred in `v2.1` and takes precedence when both are set)
      - **`AVS`**: AVS cookie value from browser
      - **Important**: Cookies must match the domain being accessed

### Example

```yaml
client:
  impl: html
  async_impl: null  # Auto-follows impl -> async_html
  cache: null
  domain:
    html:
      - 18comic.vip
      - 18comic.org
    api:
      - www.jmapiproxyxxx.vip
  retry_times: 5
  postman:
    meta_data:
      proxies: system
      # Or custom proxy:
      # proxies:
      #   http: 127.0.0.1:7890
      #   https: 127.0.0.1:7890
```

---

## auth

Top-level account authentication uses `option v2.1`. `jmai auth login` persists `auth.username`,
`auth.cookies`, `auth.user_id`, and `auth.jwt_token` directly into `option.yml`, so `jmai`,
`jmcomic`, and `jmv` share one login state without re-authenticating on every CLI command.
`update_option` preserves persisted `auth` fields and `${ENV_VAR}` placeholders when updating
unrelated settings, and clears stale session fields automatically when switching accounts or credentials.
In-memory MCP `login()` sessions are not implicitly written to disk on unrelated `update_option` calls.
On `AuthExpiredException`, run `jmai auth login` again or refresh configured cookies before retrying.

### Fields

- **`username`**: JMComic account username (`string` or `null`)
  - Supports `${ENV_VAR}` placeholders (e.g., `${JM_USERNAME}`). Unset environment variables resolve to `null` at runtime rather than a literal `"${...}"` string.
- **`password`**: JMComic account password (`string` or `null`)
  - Supports `${ENV_VAR}` placeholders (e.g., `${JM_PASSWORD}`). `update_option` preserves `${ENV_VAR}` placeholders on disk without writing expanded plaintext secrets.
  - When both `username` and `password` are present, JMComic AI lazily authenticates on the first client request or download (never eagerly during server startup or offline `plan_download`).
- **`cookies`**: Session cookies mapping (optional, e.g., `AVS`)
  - Takes priority over legacy `client.postman.meta_data.cookies` when both are configured.
  - Choose **either** `username`/`password` (recommended, works for both `api` and `html`) **or** `cookies` (browser `AVS` cookies apply to `html`). Do not configure both simultaneously: on `impl: html`, existing `cookies` + `username` marks the session as already logged in and skips re-login if the cookie expires.

### Example

```yaml
auth:
  username: "${JM_USERNAME}"
  password: "${JM_PASSWORD}"
  # Or cookie-only authentication:
  # cookies:
  #   AVS: "${JM_COOKIE_AVS}"
```

---

## plugins

Plugin configurations. Plugins execute at different lifecycle stages.

### Policy Settings

- **`valid`**: Parameter validation failure strategy (`log` default, `ignore`, or `raise`)
- **`dependencies_strategy`**: Optional third-party dependency check strategy (`failed-fast` default, `auto-install`, or `ignore-only-log`)

### Lifecycle Stages

- **`after_init`**: After initialization
- **`before_album`**: Before downloading an album
- **`after_album`**: After downloading an album
- **`before_photo`**: Before downloading a chapter
- **`after_photo`**: After downloading a chapter
- **`before_image`**: Before downloading an image
- **`after_image`**: After downloading an image
- **`main`**: Main execution

### Common Plugins

#### `usage_log` (after_init)
Monitor hardware usage.
```yaml
- plugin: usage_log
  kwargs:
    interval: 0.5
    enable_warning: true
```

#### `download_progress` (after_init, interactive terminal only)
Prefer shorthand `download.progress` for standard usage (this plugin overrides `download.progress` when both are configured).
Show the upstream Rich album/chapter progress UI and write complete logs to a file.
```yaml
- plugin: download_progress
  kwargs:
    log_file: jmcomic-download.log
    log_dir: ./logs
    enable_log_file: true
    terminal_log_lines: 6
```

`log_dir` applies only to relative `log_file` paths. Set `enable_log_file: false` to disable the
plugin file while keeping terminal progress. JMComic AI task logs are configured independently.

Use this only for direct interactive-terminal workflows. JMComic AI automatically suppresses
terminal progress during `jmai` MCP, CLI `--json`, and background tasks without modifying `option.yml`
on disk; MCP clients already receive progress via MCP Context and an isolated task log.

#### `login` (after_init, legacy / force re-login)
Force an immediate login and write cookies back to `option.auth`. Prefer top-level `auth` (`username` / `password`) for lazy on-demand login in `v2.1`. When `auth` is already configured, `username` and `password` in `kwargs` may be omitted.
```yaml
- plugin: login
  kwargs:
    username: ${JM_USERNAME}
    password: ${JM_PASSWORD}
```

#### `download_cover` (before_album or after_album)
Prefer shorthand `download.cover` for standard usage (this plugin overrides `download.cover` when both are configured).
Download album covers. Omit `dir_rule` to save `cover.jpg` in the album root directory automatically.
```yaml
- plugin: download_cover
  kwargs:
    size: '_3x4'  # Optional, for search page size
    dir_rule:     # Optional; defaults to <album_root>/cover.jpg
      base_dir: D:/covers/
      rule: 'Bd/{Atitle}/{Aid}_cover.jpg'
```

#### `metadata` (after_photo or after_album)
Prefer shorthand `download.metadata` for standard usage (this plugin overrides `download.metadata` when both are configured).
Use this plugin when switching `jms_format` to `json` or customizing Calibre OPF options.
```yaml
- plugin: metadata
  kwargs:
    targets: [jms, comicinfo]  # Optional: jms / comicinfo / calibre (default: jms)
    jms_format: yaml           # yaml (meta_jm.yml, default) or json (meta_jm.json)
    calibre_include_cover: false
    calibre_fields:
      language: zh
```

#### `zip` (after_album or after_photo)
Compress downloaded files (automatically includes and cleans up generated metadata files when applicable). Archive granularity is inferred automatically from the lifecycle stage (`after_album` packs the whole album; `after_photo` packs each chapter); explicit `level` in `option.yml` is deprecated.
```yaml
- plugin: zip
  kwargs:
    suffix: zip   # or '7z'
    delete_original_file: true
    encrypt:
      type: random  # or specify password
```

#### `calibre_metadata` (after_album)
Prefer shorthand `download.metadata: [calibre]` for standard usage; use this plugin for custom `dir_rule`, `include_cover`, or Dublin Core `fields`.
Generate a Calibre `metadata.opf` sidecar file (and optional `cover.jpg`) for the downloaded album. OPF generation works out of the box with a built-in zero-dependency implementation (delegates to `jmcomic-calibre` automatically when installed).
```yaml
- plugin: calibre_metadata
  kwargs:
    dir_rule:
      base_dir: D:/downloads/jmcomic/
      rule: 'Bd/{Aid}/metadata.opf'
    include_cover: true
    fields:
      language: zh
```

#### `img2pdf` (after_photo or after_album)
Merge images into PDF. Requires `img2pdf`; encryption additionally requires `pikepdf`.
`pdf_dir` and `filename_rule` are optional. ZIP, PDF, and long-image exports default to
`[JM{Aid}]{Atitle}` for albums and `[JM{Pid}]{Ptitle}` for chapters. `filename_rule` uses
the same single-segment DSL as `dir_rule`; a full `dir_rule` includes the filename and extension
and takes precedence over separate directory and filename settings.

By default (`write_metadata: true`), `img2pdf` writes title, author, description, and tags into
PDF document properties; set `write_metadata: false` to disable. Cleanup (`delete_original_file: true`)
automatically handles metadata files generated during the download; when all images are filtered out by
`download.image.allowed_suffix`, PDF and long-image exports do not scan or delete historical files.

For ZIP/PDF encryption, provide `password` or `type: random` (random takes precedence).
An empty mapping or a missing/null fixed password is invalid. ZIP encryption requires
`pyzipper`, or `py7zr` with `impl: 7z`. Missing dependencies and invalid settings raise errors.
Random PDF passwords are recorded in the task log; retain it to open the output.
```yaml
- plugin: img2pdf
  kwargs:
    pdf_dir: D:/pdf/
    filename_rule: Pid  # Use Axxx for after_album
    write_metadata: true
    encrypt:
      password: "123456"
```

#### `send_qq_email` (after_album)
Send email notification.
```yaml
- plugin: send_qq_email
  kwargs:
    msg_from: sender@qq.com
    msg_to: recipient@qq.com
    password: authorization_code
    title: Download Complete
    content: Your download has finished!
```

### Example

```yaml
plugins:
  after_init:
    - plugin: usage_log
      kwargs:
        interval: 0.5
        enable_warning: true

  before_album:
    - plugin: download_cover
      kwargs:
        dir_rule:
          base_dir: D:/covers/
          rule: 'Bd/{Atitle}/{Aid}_cover.jpg'

  after_photo:
    - plugin: zip
      kwargs:
        suffix: zip
        delete_original_file: true

  after_album:
    - plugin: send_qq_email
      kwargs:
        msg_from: ${EMAIL}
        msg_to: recipient@qq.com
        password: ${EMAIL_PASSWORD}
        title: Download Complete
        content: Album downloaded successfully!
```

---

## Environment Variables

Top-level `auth`, `dir_rule.base_dir`, and plugin `kwargs` parameters support environment variable references using `${VAR_NAME}` syntax.

Example:
```yaml
dir_rule:
  base_dir: ${JM_DOWNLOAD_DIR}/

auth:
  username: ${JM_USERNAME}
  password: ${JM_PASSWORD}
  # Or cookie-based auth:
  # cookies:
  #   AVS: ${JM_COOKIE_AVS}

plugins:
  after_album:
    - plugin: send_qq_email
      kwargs:
        msg_from: ${EMAIL}
        password: ${EMAIL_PASSWORD}
```

---

## Complete Example

```yaml
version: "2.1"
log: true

dir_rule:
  base_dir: D:/downloads/jmcomic/
  rule: Bd / Aauthor / Ptitle
  normalize_zh: zh-cn

download:
  cache: true
  image:
    decode: true
    suffix: .jpg
  threading:
    image: 20
    photo: 16
  metadata: true
  cover: true

client:
  impl: html
  async_impl: null
  cache: level_option
  domain:
    html:
      - 18comic.vip
      - 18comic.org
  retry_times: 5
  postman:
    meta_data:
      proxies: system

auth:
  username: ${JM_USERNAME}
  password: ${JM_PASSWORD}

plugins:
  after_init:
    - plugin: usage_log
      kwargs:
        interval: 0.5
        enable_warning: true

  after_photo:
    - plugin: zip
      kwargs:
        suffix: zip
        delete_original_file: true
        encrypt:
          type: random
```

---

For the complete list of plugins and their parameters, see `assets/option_schema.json`.
