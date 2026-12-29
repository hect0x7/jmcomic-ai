# JMComic Option Configuration Examples

This file contains various configuration examples for JMComic-Crawler-Python.

## Discover and organize albums

```python
results = search_album(keyword="example", order_by="oldest", year=2026, month=3)
weekly = get_week_picks(include_catalog=True)
series = browse_serialization(weekday="2", category="manga")
category_page = browse_albums(category="doujin", sub_category="CG")
```

After login, use `get_favorite_folders()` to find the destination ID. Use
`add_favorite_album(album_id, folder_id)` for a new favorite and `move_favorite_album(album_id, folder_id)`
for an existing one. Use `daily_checkin(date="2026-12-01")` for a requested API make-up date.
After login (`jmai auth login`), session state (`cookies`, `user_id`, `jwt_token`) is persisted directly in `option.yml`'s top-level `auth` and reused across `jmai`, `jmcomic`, and `jmv`. Pass `--save-auth env` to also persist `${JM_USERNAME}`/`${JM_PASSWORD}` placeholders alongside the session, or configure `auth` manually below.

## Minimal Configuration

```yaml
# Minimal config - uses all defaults
log: true
```

## Basic Download Configuration

```yaml
version: "2.1"
log: true

# Set download directory
dir_rule:
  base_dir: D:/downloads/jmcomic/
  rule: Bd / Ptitle

# Basic download settings
download:
  cache: true
  image:
    decode: true
  threading:
    image: 20
    photo: 5
```

## Configuration with Proxy

```yaml
version: "2.1"
log: true

dir_rule:
  base_dir: D:/downloads/jmcomic/

# Use system proxy
client:
  postman:
    meta_data:
      proxies: system

# Or use custom proxy
# client:
#   postman:
#     meta_data:
#       proxies:
#         http: 127.0.0.1:7890
#         https: 127.0.0.1:7890
```

## Configuration with Login (`option v2.1`)

```yaml
version: "2.1"
log: true

dir_rule:
  base_dir: D:/downloads/jmcomic/

client:
  postman:
    meta_data:
      proxies: system

# Recommended: lazy auto-login via top-level auth + environment variables
auth:
  username: ${JM_USERNAME}
  password: ${JM_PASSWORD}

# Or authenticate by session cookie (takes priority over postman cookies):
# auth:
#   cookies:
#     AVS: ${JM_COOKIE_AVS}
```

## Advanced Directory Rules

```yaml
version: "2.1"

dir_rule:
  base_dir: ${JM_DOWNLOAD_DIR}/
  # Save as: BaseDir / Author / (JM123-1)-ChapterName
  rule: Bd / Aauthor / (JM{Aid}-{Pindex})-{Pname}
  normalize_zh: zh-cn  # Convert to simplified Chinese
  replace:
    kyockcho: きょくちょ

download:
  threading:
    image: 20
    photo: 16
```

## Metadata, Cover & Suffix Filter

```yaml
version: "2.1"

dir_rule:
  base_dir: ${JM_DOWNLOAD_DIR}/
  rule: Bd / Atitle / Ptitle

download:
  # Generate meta_jm.yml (for jm-view-server), ComicInfo.xml, and metadata.opf
  metadata: [jms, comicinfo, calibre]
  # Save cover.jpg in the album root directory (or '_3x4' / {size, dir_rule})
  cover: true
  image:
    decode: true
    # Optional: download only specific original suffixes (e.g., ['.gif'])
    allowed_suffix: null
```

## Configuration with Plugins

```yaml
version: "2.1"
log: true

dir_rule:
  base_dir: D:/downloads/jmcomic/

download:
  cache: true
  threading:
    image: 20
    photo: 5

plugins:
  # Monitor hardware usage
  after_init:
    - plugin: usage_log
      kwargs:
        interval: 0.5
        enable_warning: true

  # Download album covers
  before_album:
    - plugin: download_cover
      kwargs:
        dir_rule:
          base_dir: D:/covers/
          rule: 'Bd/{Atitle}/{Aid}_cover.jpg'

  # Advanced metadata customization (prefer download.metadata for standard usage)
  after_photo:
    - plugin: metadata
      kwargs:
        targets: [jms, comicinfo]
        jms_format: json

    # Compress each chapter after chapter download
    - plugin: zip
      kwargs:
        suffix: zip
        delete_original_file: true
        encrypt:
          type: random

  # Custom Calibre OPF path & send email after album download (built-in OPF, no jmcomic-calibre needed)
  after_album:
    - plugin: calibre_metadata
      kwargs:
        dir_rule:
          base_dir: D:/downloads/jmcomic/
          rule: 'Bd/{Aid}/metadata.opf'
        include_cover: true
        fields:
          language: zh

    - plugin: send_qq_email
      kwargs:
        msg_from: ${EMAIL}
        msg_to: recipient@qq.com
        password: ${EMAIL_PASSWORD}
        title: Download Complete
        content: Album downloaded successfully!
```

## PDF Generation Configuration

```yaml
version: "2.1"

dir_rule:
  base_dir: D:/downloads/jmcomic/

plugins:
  # Merge each chapter into a PDF
  after_photo:
    - plugin: img2pdf
      kwargs:
        pdf_dir: D:/pdf/
        filename_rule: Pid
        write_metadata: true  # Default true; set false to omit PDF document metadata
        encrypt:
          password: "123456"

  # Or merge entire album into one PDF
  # after_album:
  #   - plugin: img2pdf
  #     kwargs:
  #       pdf_dir: D:/pdf/
  #       filename_rule: Aname
  #       write_metadata: true
  #       encrypt:
  #         password: "123456"
```

## Multi-Domain Configuration

```yaml
version: "2.1"

client:
  impl: html
  async_impl: null  # Automatically follows impl -> async_html
  cache: level_option
  # Try multiple domains in order
  domain:
    html:
      - 18comic.vip
      - 18comic.org
      - 18comic.biz
    api:
      - www.jmapiproxyxxx.vip
  retry_times: 5
  postman:
    meta_data:
      proxies: system
```

## Skip Low-Quality Chapters

```yaml
version: "2.1"

dir_rule:
  base_dir: D:/downloads/jmcomic/

plugins:
  # Skip chapters with less than 3 images (usually announcements)
  before_photo:
    - plugin: skip_photo_with_few_images
      kwargs:
        at_least_image_count: 3
```

## Auto-Update Subscription

```yaml
version: "2.1"

dir_rule:
  base_dir: D:/downloads/jmcomic/

plugins:
  after_init:
    # Only download new chapters
    - plugin: find_update
      kwargs:
        145504: 290266  # Album 145504, last downloaded chapter 290266
        234567: 345678  # Album 234567, last downloaded chapter 345678

    # Subscribe to updates and send email
    - plugin: subscribe_album_update
      kwargs:
        download_if_has_update: true
        email_notify:
          msg_from: ${EMAIL}
          msg_to: ${EMAIL}
          password: ${EMAIL_PASSWORD}
          title: New Chapter Available!
          content: Your subscribed album has new chapters!
        album_photo_dict:
          324930: 424507
```

## Complete Production Configuration

```yaml
version: "2.1"
log: true

# Directory configuration
dir_rule:
  base_dir: ${JM_DOWNLOAD_DIR}/
  rule: Bd / Aauthor / (JM{Aid}-{Pindex})-{Pname}
  normalize_zh: zh-cn
  replace:
    kyockcho: きょくちょ

# Download settings
download:
  cache: true
  image:
    decode: true
    suffix: .jpg
  threading:
    image: 20
    photo: 16
  metadata: [jms, comicinfo]
  cover: true

# Client configuration
client:
  impl: html
  async_impl: null  # Follows impl -> async_html
  cache: level_option
  domain:
    html:
      - 18comic.vip
      - 18comic.org
  retry_times: 5
  postman:
    meta_data:
      proxies: system

# Account authentication
auth:
  username: ${JM_USERNAME}
  password: ${JM_PASSWORD}

# Plugins
plugins:
  after_init:
    # Monitor system resources
    - plugin: usage_log
      kwargs:
        interval: 0.5
        enable_warning: true

    # Only download new chapters
    - plugin: find_update
      kwargs:
        145504: 290266

  before_photo:
    # Skip announcement chapters
    - plugin: skip_photo_with_few_images
      kwargs:
        at_least_image_count: 3

  after_photo:
    # Merge into PDF
    - plugin: img2pdf
      kwargs:
        pdf_dir: ${JM_DOWNLOAD_DIR}/pdf/
        filename_rule: Pid
        encrypt:
          password: ${PDF_PASSWORD}

    # Compress each chapter with encryption
    - plugin: zip
      kwargs:
        suffix: 7z
        dir_rule:
          base_dir: ${JM_DOWNLOAD_DIR}/archives/
          rule: 'Bd / {Atitle} / [{Pid}]-{Ptitle}.7z'
        delete_original_file: true
        encrypt:
          impl: 7z
          type: random

  after_album:
    # Send completion email
    - plugin: send_qq_email
      kwargs:
        msg_from: ${EMAIL}
        msg_to: ${EMAIL}
        password: ${EMAIL_PASSWORD}
        title: JMComic Download Complete
        content: Album downloaded, compressed, and archived successfully!
```

## Notes

1. **Environment Variables**: Use `${VAR_NAME}` syntax to reference environment variables (`auth`, `dir_rule.base_dir`, and plugin `kwargs`)
2. **Directory Rules**:
   - `Bd` = Base Directory
   - `Axxx` = Album properties (e.g., `Aid`, `Atitle`, `Aauthor`)
   - `Pxxx` = Photo/Chapter properties (e.g., `Pid`, `Ptitle`, `Pindex`)
3. **Proxy Settings**: Must be under `client.postman.meta_data.proxies`
4. **Authentication**: Configure top-level `auth` (`username` + `password` or `auth.cookies`) in `v2.1`; `auth.cookies` takes priority over legacy `client.postman.meta_data.cookies`
5. **Plugin Lifecycle**: Choose the right stage for each plugin (`after_photo` vs `after_album` automatically controls `zip` granularity)
6. **Compression**: Use `7z` with `impl: 7z` for maximum privacy (encrypts file headers)
