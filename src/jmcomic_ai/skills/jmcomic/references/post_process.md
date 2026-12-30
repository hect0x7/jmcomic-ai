# Post-Process `dir_rule` Reference

Detailed `dir_rule` usage and output-path examples for `post_process`. The SKILL.md summary
points here; this file carries the full set of combinations.

By default, `post_process` and `jmai export` export the whole album (`--level album`); pass `level: photo` (or `--level photo`) to export each chapter separately.
Output names default to `[JM车号]标题`; `filename_rule` overrides the name using the same
single-segment DSL described below. A full `dir_rule` overrides both the directory and name.
When neither `dir_rule` nor an explicit output directory (`--outdir` in CLI, or `zip_dir`/`pdf_dir`/`img_dir` in `post_process`) is provided, upstream plugins write exported files to the process current working directory (`./`); in MCP clients where the server working directory may not be predictable, always pass `dir_rule` or `zip_dir`/`pdf_dir`/`img_dir` explicitly.
Images are read in natural filename order (1, 2, 10), excluding hidden files, directories,
and chapter-local `cover.jpg`.

ZIP, PDF, and cleanup (`delete_original_file: true`) automatically handle existing chapter
metadata files alongside the exported images. PDF export embeds album/chapter title, author,
description, and tags into PDF document metadata by default; pass `{"write_metadata": false}`
to disable it. When all images are filtered out by suffix rules, PDF and long-image exports
do not scan or delete unrelated historical files in the directory.

## `dir_rule` Structure

The `dir_rule` parameter takes a dictionary: `{"rule": "DSL_STRING", "base_dir": "BASE_PATH"}`.

- **`Bd`**: Refers to `base_dir`.
- **`Axxx`**: Album attributes (e.g., `Aid`, `Atitle`, `Aauthor`).
- **`Pxxx`**: Photo/Chapter attributes (e.g., `Pid`, `Ptitle`, `Pindex`).
- **`{attr}`**: Python string format support for any metadata attribute.

## Examples by Process Type

### 1. ZIP Compression (`process_type="zip"`)
*   **Album Level (Single ZIP for entire manga)**:
    `{"level": "album", "dir_rule": {"rule": "Bd/{Atitle}.zip", "base_dir": "D:/Comics/Archives"}}`
*   **Photo Level (Individual ZIP for each chapter)**:
    `{"level": "photo", "dir_rule": {"rule": "Bd/Atitle/{Pindex}.zip", "base_dir": "D:/Comics/Exports"}}`

### 2. PDF Conversion (`process_type="img2pdf"`)
*   **Album Level (One PDF for all chapters combined)**:
    `{"level": "album", "dir_rule": {"rule": "Bd/{Aauthor}-{Atitle}.pdf", "base_dir": "D:/Comics/PDFs"}}`
*   **Photo Level (One PDF per chapter)**:
    `{"level": "photo", "dir_rule": {"rule": "Bd/Atitle/{Pindex}.pdf", "base_dir": "D:/Comics/Chapters"}}`
*   **Disable embedded PDF document metadata**:
    `{"level": "album", "write_metadata": false}`

### 3. Long Image Merging (`process_type="long_img"`)
*   **Album Level (All pages combined into one huge image)**:
    `{"level": "album", "dir_rule": {"rule": "Bd/{Atitle}_Full.png", "base_dir": "D:/Comics/Long"}}`
*   **Photo Level (One long image per chapter)**:
    `{"level": "photo", "dir_rule": {"rule": "Bd/Atitle/{Pindex}.png", "base_dir": "D:/Comics/Long"}}`

### 4. Metadata Export (`process_type="metadata"`)
Generate chapter metadata files in each chapter's existing image directory without re-downloading.
`output_paths` returns only the metadata files created by this call.

*   **Default (`meta_jm.yml` for `jm-view-server`)**:
    `{}` or `{"targets": ["jms"]}`
*   **Multi-target (`meta_jm.yml` + `ComicInfo.xml` + `metadata.opf`)**:
    `{"targets": ["jms", "comicinfo", "calibre"]}`
*   **JSON format or custom Calibre fields**:
    `{"targets": ["jms", "calibre"], "jms_format": "json", "calibre_include_cover": false, "calibre_fields": {"language": "zh"}}`

`metadata` mode writes directly into each chapter directory and rejects inapplicable archive/export
options (`dir_rule`, `filename_rule`, `delete_original_file`, `encrypt`, `zip_dir`, `pdf_dir`,
`img_dir`, or CLI `--outdir` / `--dir-rule` / `--base-dir` / `--delete` / `--password`).

> ⚠️ **Best Practice - Avoiding Overwrites**:
> When processing multiple different albums (e.g., in a loop) into the same `base_dir`, ALWAYS include unique identifiers like `{Aid}` or `{Atitle}` in your `rule`. Using a static rule like `"Bd/output.pdf"` will cause subsequent albums to overwrite previous ones.

**Workflow Suggestion**: Use `download_album` first to ensure source images exist, then call `post_process`. The tool returns `output_paths` from files actually registered by the upstream plugin; `output_path` remains the single-file path or the common directory for multiple outputs.
