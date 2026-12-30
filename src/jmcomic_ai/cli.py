import json
from collections.abc import Callable
from enum import Enum
from pathlib import Path
from typing import Any, NoReturn

import typer

from jmcomic_ai import __version__
from jmcomic_ai.core import JmcomicService, resolve_option_path


def _fail(err: dict[str, Any], json_output: bool, code: int = 2, *, text: str | None = None) -> NoReturn:
    from jmcomic_ai.cli_helpers import emit_json

    typer.echo(emit_json(err) if json_output else (text or str(err.get("message") or err.get("error") or err)), err=not json_output)
    raise typer.Exit(code)


def version_callback(value: bool):
    """
    Callback function to display version and exit.

    Args:
        value: If True, displays version and exits the program.
    """
    if value:
        typer.echo(f"jmai version: {__version__}")
        raise typer.Exit()


app = typer.Typer(
    name="jmcomic-ai",
    help="JMComic AI Agent Interface",
    add_completion=True,
    no_args_is_help=True,
)


@app.callback()
def main(
        version: bool | None = typer.Option(
            None,
            "--version",
            "-v",
            help="Show the version and exit.",
            callback=version_callback,
            is_eager=True,
        ),
):
    """
    JMComic AI Agent Interface
    """
    pass


class TransportType(str, Enum):
    stdio = "stdio"  # Standard I/O (recommended for local subprocess clients)
    sse = "sse"  # Legacy Server-Sent Events (default when omitted)
    http = "http"  # Streamable HTTP (for standalone / remote servers)


@app.command()
def mcp(
        transport: TransportType = typer.Argument(
            TransportType.sse, help="Transport mode: 'sse' (default), 'stdio', or 'http'"
        ),
        option: Path | None = typer.Option(None, "--option", help="Path to jmcomic option file"),
        port: int = typer.Option(8000, help="Port for server (ignored for stdio)"),
        host: str = typer.Option("127.0.0.1", help="Host for server (ignored for stdio)"),
        reload: bool = typer.Option(False, "--reload", help="Auto-reload server on file changes"),
        toolsets: str | None = typer.Option(
            None,
            "--toolsets",
            help="Comma-separated MCP toolsets: all (default), core, discovery, favorites, comments, account",
        ),
):
    """
    Start the optional MCP Server (requires `jmcomic-ai[mcp]`).

    Transport modes:
    - stdio: Standard Input/Output (recommended for local clients)
    - http: Streamable HTTP (for standalone or remote deployments)
    - sse: Legacy Server-Sent Events (default when omitted)
    """
    import os

    from jmcomic_ai.capabilities import parse_toolsets
    from jmcomic_ai.updater import format_mcp_install_hint

    selected_toolsets = toolsets if toolsets is not None else os.environ.get("JM_MCP_TOOLSETS", "all")
    try:
        parse_toolsets(selected_toolsets)
    except ValueError as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(2) from error

    try:
        from jmcomic_ai.mcp.server import run_server
    except ImportError as error:
        import importlib.metadata
        import importlib.util

        hint = format_mcp_install_hint()
        if importlib.util.find_spec("mcp") is None:
            typer.echo(
                f"MCP support is optional in jmcomic-ai >= 0.2.0 and is not installed.\nInstall it with: {hint}",
                err=True,
            )
        else:
            try:
                installed_mcp = importlib.metadata.version("mcp")
            except importlib.metadata.PackageNotFoundError:
                installed_mcp = "unknown"
            prefix = (
                f"Failed to load 'mcp' ({installed_mcp})"
                if installed_mcp.startswith("1.")
                else f"Installed 'mcp' ({installed_mcp}) is incompatible with jmcomic-ai (requires mcp>=1.10.0,<2)"
            )
            typer.echo(f"{prefix}: {error}\nReinstall a compatible version with: {hint}", err=True)
        raise typer.Exit(2) from error

    transport_value: str = transport.value

    if reload:
        try:
            from jmcomic_ai.mcp.reloader import run_with_reloader
        except ImportError as error:
            hint = format_mcp_install_hint()
            typer.echo(
                f"Auto-reload requires the optional [mcp] extra (watchdog). Install it with: {hint}",
                err=True,
            )
            raise typer.Exit(2) from error

        src_path = Path(__file__).parent.parent
        run_with_reloader(src_path)
    else:
        # Initialize service only when actually running the server (not the monitor process)
        service = JmcomicService(str(option) if option else None)
        if transport != TransportType.stdio:
            typer.echo(f"Starting MCP Server ({transport_value}) using option: {service.option_path}", err=True)

            typer.echo(
                "\n💡 Copy and paste the following configuration into your MCP client config (Cursor, Windsurf, "
                "Claude Desktop, etc.)",
                err=True,
            )

        if transport == TransportType.sse:
            config = {"mcpServers": {"jmcomic-ai": {"url": f"http://{host}:{port}/sse"}}}
            typer.echo("\n--- MCP Client Config (SSE Mode) ---", err=True)
            typer.echo(json.dumps(config, indent=2), err=True)
            typer.echo("----------------------------------------------\n", err=True)

        elif transport == TransportType.http:
            config = {"mcpServers": {"jmcomic-ai": {"url": f"http://{host}:{port}/mcp"}}}
            typer.echo("\n--- MCP Client Config (HTTP Streaming Mode) ---", err=True)
            typer.echo(json.dumps(config, indent=2), err=True)
            typer.echo("---------------------------------------------\n", err=True)

        run_server(transport_value, service, host=host, port=port, toolsets=selected_toolsets)


@app.command("update")
def update_self(
        dry_run: bool = typer.Option(False, "--dry-run", help="Show the update strategy without changing anything"),
):
    """Update jmcomic-ai using the current installation method."""
    from jmcomic_ai.updater import UpdateError, detect_update_strategy, format_update_command, run_update

    try:
        strategy = detect_update_strategy()
    except UpdateError as error:
        typer.secho(f"Cannot update jmcomic-ai: {error}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from error

    typer.echo(f"Current version: {__version__}")
    typer.echo(f"Update method: {strategy.name}")
    typer.echo(f"Command: {format_update_command(strategy)}")
    if dry_run:
        typer.echo("Dry run complete; no changes were made.")
        return

    try:
        update_result = run_update(strategy)
    except (OSError, UpdateError) as error:
        typer.secho(f"Failed to start the updater: {error}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from error

    if update_result.return_code != 0:
        typer.secho(f"Update failed with exit code {update_result.return_code}.", fg=typer.colors.RED, err=True)
        raise typer.Exit(update_result.return_code if 1 <= update_result.return_code <= 255 else 1)

    if update_result.scheduled:
        typer.secho(
            "Update scheduled. It will start after jmai exits; see ~/.jmcomic-ai/update.log for the result.",
            fg=typer.colors.GREEN,
        )
    else:
        typer.secho("Update completed. Restart jmai and run `jmai --version` to verify it.", fg=typer.colors.GREEN)


skills_app = typer.Typer(name="skills", help="Manage generic skills resources", no_args_is_help=True)
app.add_typer(skills_app, name="skills")


@skills_app.callback(invoke_without_command=True)
def skills_shortcuts(
        ctx: typer.Context,
        install_shortcut: bool = typer.Option(False, "--install", "-i", help="Interactive skill installation"),
        uninstall_shortcut: bool = typer.Option(False, "--uninstall", "-u", help="Interactive skill uninstallation"),
):
    """Use -i/-u as shortcuts for the install/uninstall subcommands."""
    if ctx.invoked_subcommand is not None:
        return
    if install_shortcut and uninstall_shortcut:
        raise typer.BadParameter("Choose either --install/-i or --uninstall/-u, not both")
    if install_shortcut:
        install_skills(target_dir=None, platform=None, force=False, yes=False)
    elif uninstall_shortcut:
        uninstall_skills(target_dir=None, platform=None, yes=False)


def _prompt_skill_platform(action: str) -> str:
    """Prompt for a supported Agent Skills platform."""
    choices = {
        "1": "claude",
        "2": "codex",
        "3": "gemini",
        "4": "all",
        "claude": "claude",
        "codex": "codex",
        "gemini": "gemini",
        "all": "all",
    }
    typer.secho(f"\nSelect platforms to {action} the jmcomic skill:", fg=typer.colors.BRIGHT_CYAN, bold=True)
    typer.echo("  1. Claude")
    typer.echo("  2. Codex")
    typer.echo("  3. Gemini CLI")
    typer.echo("  4. All platforms")

    while True:
        selection = typer.prompt("Platform", default="4").strip().lower()
        if selection in choices:
            return choices[selection]
        typer.secho(
            "Invalid selection. Enter 1-4 or claude/codex/gemini/all.",
            fg=typer.colors.RED,
        )


@skills_app.command("install")
def install_skills(
        target_dir: Path | None = typer.Argument(
            None, help="Custom parent directory to install the jmcomic skill into"
        ),
        platform: str | None = typer.Option(
            None, "--platform", "-p", help="Target platform: claude, codex, gemini, or all (defaults to all with -y/--yes)"
        ),
        force: bool = typer.Option(False, "--force", "-f", help="Force overwrite existing files"),
        yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation prompt"),
):
    """
    Install built-in skill definitions (SKILL.md, etc.) to a directory.
    """
    from jmcomic_ai.skills.manager import SkillManager

    manager = SkillManager()

    if target_dir is not None:
        target_dirs = {"custom": target_dir.resolve()}
        typer.echo(f"[*] Target parent directory: {target_dirs['custom']}")
    else:
        selected_platform = platform or ("all" if yes else _prompt_skill_platform("install"))
        try:
            target_dirs = manager.get_platform_target_dirs(selected_platform)
        except ValueError as error:
            raise typer.BadParameter(str(error), param_hint="--platform") from error
        typer.secho(f"[*] Installing for platform selection: {selected_platform}", fg=typer.colors.CYAN)
        typer.secho(
            "[*] Hint: Pass a custom PATH to override platform directories",
            fg=typer.colors.CYAN,
        )

    # 1. Preview
    typer.secho(
        "\n[ Installation Structure Preview ]",
        fg=typer.colors.BRIGHT_MAGENTA,
        bold=True,
    )
    for platform_name, platform_target_dir in target_dirs.items():
        preview = manager.get_install_preview(platform_target_dir)
        typer.echo(f"[{platform_name}] Target Directory: {preview['skill_target_dir']}")
        typer.echo("File Tree:")
        for file_path in preview["files"]:
            typer.echo(f"  - {file_path}")
    typer.echo("")

    # 2. Confirmation (unless -y is passed)
    if not yes:
        if not typer.confirm("Proceed with installation?", default=True):
            typer.echo("Installation cancelled.")
            return

    installed_platforms = []
    for platform_name, platform_target_dir in target_dirs.items():
        platform_target_dir.mkdir(parents=True, exist_ok=True)

        if force:
            manager.install(platform_target_dir, overwrite=True)
        elif manager.has_conflicts(platform_target_dir):
            typer.echo(f"Warning: Some skill files already exist for {platform_name}.")
            if yes or typer.confirm(f"Overwrite existing files for {platform_name}?"):
                manager.install(platform_target_dir, overwrite=True)
            else:
                typer.echo("Skipping existing files.")
                manager.install(platform_target_dir, overwrite=False)
        else:
            manager.install(platform_target_dir)
        installed_platforms.append(platform_name)

    platforms_text = ", ".join(installed_platforms)
    typer.echo(f"Skills installed successfully for: {platforms_text}")


@skills_app.command("uninstall")
def uninstall_skills(
        target_dir: Path | None = typer.Argument(
            None, help="Custom parent directory to uninstall the jmcomic skill from"
        ),
        platform: str | None = typer.Option(
            None, "--platform", "-p", help="Target platform: claude, codex, gemini, or all (defaults to all with -y/--yes)"
        ),
        yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation prompt"),
):
    """
    Uninstall skills from the directory.
    """
    from jmcomic_ai.skills.manager import SkillManager

    manager = SkillManager()

    if target_dir is not None:
        target_dirs = {"custom": target_dir.resolve()}
        typer.echo(f"[*] Uninstalling from: {target_dirs['custom']}")
    else:
        selected_platform = platform or ("all" if yes else _prompt_skill_platform("uninstall"))
        try:
            target_dirs = manager.get_platform_target_dirs(selected_platform)
        except ValueError as error:
            raise typer.BadParameter(str(error), param_hint="--platform") from error
        typer.secho(f"[*] Uninstalling for platform selection: {selected_platform}", fg=typer.colors.YELLOW)

    # 1. Preview
    previews = {
        platform_name: manager.get_uninstall_preview(platform_target_dir)
        for platform_name, platform_target_dir in target_dirs.items()
    }
    symlink_previews = {name: preview for name, preview in previews.items() if preview["is_symlink"]}
    for preview in symlink_previews.values():
        typer.secho(
            f"[*] Skipped externally managed skill symlink: {preview['skill_target_dir']} "
            f"-> {preview['link_target']}. Nothing was changed; remove the link manually if intended.",
            fg=typer.colors.YELLOW,
        )

    existing_previews = {
        name: preview for name, preview in previews.items() if preview["exists"] and not preview["is_symlink"]
    }
    if not existing_previews:
        typer.secho(
            "[*] Skipped: No removable jmcomic skill directory found for the selected targets",
            fg=typer.colors.YELLOW,
        )
        return

    typer.secho(
        "\n[ Uninstallation Preview ]",
        fg=typer.colors.BRIGHT_RED,
        bold=True,
    )
    typer.secho(
        "THE FOLLOWING DIRECTORY AND FILES WILL BE DELETED:",
        fg=typer.colors.RED,
    )
    for platform_name, preview in existing_previews.items():
        typer.echo(f"[{platform_name}] Path: {preview['skill_target_dir']}")
        typer.echo("File Tree:")
        for file_path in preview["files"]:
            typer.echo(f"  - {file_path}")

    typer.echo("\nOnly the specific skill folder (jmcomic) will be removed. Your other skills remain safe.")
    typer.echo("")

    # 2. Confirmation
    if yes or typer.confirm(
        "Are you sure you want to PERMANENTLY DELETE the 'jmcomic' skill folder?",
        default=False,
    ):
        uninstalled_platforms = []
        for platform_name, preview in existing_previews.items():
            if manager.uninstall(preview["target_dir"]):
                uninstalled_platforms.append(platform_name)
        platforms_text = ", ".join(uninstalled_platforms)
        typer.echo(f"Skills uninstalled successfully for: {platforms_text}")


# Option group
@app.command("download")
def download_command(
    ids: str | None = typer.Option(None, "--ids", help="Comma-separated IDs or links"),
    file: Path | None = typer.Option(None, "--file", help="IDs file, one per line"),
    kind: str = typer.Option("album", "--kind", help="album or photo (chapter)"),
    album_workers: int | None = typer.Option(None, "--album-workers", min=1, help="Concurrent albums; album mode only (default: 3)"),
    photo_workers: int | None = typer.Option(None, "--photo-workers", min=1, help="Concurrent chapters across the batch; defaults to download.threading.photo"),
    image_workers: int | None = typer.Option(None, "--image-workers", min=1, help="Concurrent images across the batch; defaults to download.threading.image"),
    export: str = typer.Option("", "--export", help="zip,pdf,long_img (comma-separated)"),
    plan: bool = typer.Option(False, "--plan", help="Preview without downloading images"),
    details: bool = typer.Option(False, "--details", help="With --plan, fetch metadata and chapter IDs"),
    retry: str | None = typer.Option(None, "--retry", help="Retry unfinished IDs of a previous task"),
    background: bool = typer.Option(False, "--background", help="Start a temporary worker; return task ID after readiness"),
    task_dir: Path | None = typer.Option(None, "--task-dir", help="Task directory (default: JM_TASK_LOG_DIR or ~/.jmcomic-ai/logs)"),
    json_output: bool = typer.Option(False, "--json", help="Emit one JSON result"),
    option: Path | None = typer.Option(None, "--option", help="Configuration file; reports use JM_TASK_LOG_DIR"),
):
    """Download a bounded batch, export in one step, or retry a previous task. Ctrl+C cooperatively stops it."""
    import asyncio
    from types import SimpleNamespace

    from jmcomic_ai.download_cli import print_result, read_ids, run_download

    if sum(bool(value) for value in (ids, file, retry)) != 1:
        raise typer.BadParameter("Choose exactly one of --ids, --file, or --retry")
    if details and not plan:
        raise typer.BadParameter("--details requires --plan")
    if background and plan:
        raise typer.BadParameter("--background cannot be combined with --plan")
    if retry and (plan or export or details or kind != "album" or any(value is not None for value in (album_workers, photo_workers, image_workers))):
        raise typer.BadParameter("--retry uses the original kind, worker limits and exports; do not combine options")
    try:
        values = read_ids(ids, str(file) if file else None)
        args = SimpleNamespace(
            export=export, album_workers=album_workers, photo_workers=photo_workers, image_workers=image_workers,
            plan=plan, details=details, retry=retry, json=json_output, background=background,
            option=str(option) if option else None, task_dir=task_dir,
        )
        if background:
            from jmcomic_ai.background import from_arguments

            result = from_arguments(args, values, kind)
        else:
            from jmcomic_ai.task_store import TaskStore, execution_directory

            selected_option = args.option
            previous = TaskStore(task_dir).read(retry) if retry else {}
            if selected_option is None:
                selected_option = previous.get("option_path") or None
            if selected_option:
                selected_option = str(Path(selected_option).expanduser().resolve())
            resolved_task_dir = str(TaskStore(task_dir).directory)
            with (
                execution_directory(previous.get("execution_cwd")),
                JmcomicService(option_path=selected_option, task_log_dir=resolved_task_dir) as service,
            ):
                result = asyncio.run(run_download(service, args, values, kind))
        print_result(result, json_output)
        if result["status"] not in ({"queued", "running", "cancel_requested", "cancelling", "success"} if background else {"success"}):
            raise typer.Exit(1)
    except (OSError, ValueError) as error:
        print_result({"status": "error", "error": str(error)}, json_output)
        raise typer.Exit(1) from error
    except KeyboardInterrupt:
        typer.echo("Download interrupted; its report is in JM_TASK_LOG_DIR (default ~/.jmcomic-ai/logs).", err=True)
        raise typer.Exit(130) from None


# Queries and cancellation deliberately do not initialize JmcomicService or read option.yml.
task_app = typer.Typer(name="task", help="Control local CLI/MCP download tasks without a running service", no_args_is_help=True)
app.add_typer(task_app, name="task")


@task_app.command("status")
def task_status(
    task_id: str = typer.Argument(..., help="Task ID returned by download"),
    task_dir: Path | None = typer.Option(None, "--task-dir"),
    json_output: bool = typer.Option(False, "--json"),
):
    """Read a live or finished task, including results from another process."""
    from jmcomic_ai.download_cli import print_result
    from jmcomic_ai.task_store import TaskStore

    try:
        print_result(TaskStore(task_dir).read(task_id), json_output)
    except (OSError, ValueError) as error:
        print_result({"status": "error", "error": str(error)}, json_output)
        raise typer.Exit(1) from error


@task_app.command("cancel")
def task_cancel(
    task_id: str = typer.Argument(...),
    task_dir: Path | None = typer.Option(None, "--task-dir"),
    json_output: bool = typer.Option(False, "--json"),
):
    """Request cooperative cancellation; poll status until terminal. Never force-kills a PID."""
    from jmcomic_ai.download_cli import print_result
    from jmcomic_ai.task_store import TaskStore

    try:
        print_result(TaskStore(task_dir).request_cancel(task_id), json_output)
    except (OSError, ValueError) as error:
        print_result({"status": "error", "error": str(error)}, json_output)
        raise typer.Exit(1) from error


@task_app.command("retry")
def task_retry(
    task_id: str = typer.Argument(...),
    task_dir: Path | None = typer.Option(None, "--task-dir"),
    option: Path | None = typer.Option(None, "--option", help="Override original option file"),
    foreground: bool = typer.Option(False, "--foreground", help="Wait in this process; default launches a background worker"),
    json_output: bool = typer.Option(False, "--json"),
):
    """Create a new task for unfinished IDs. Original report is retained."""
    # Reuse the main command's validation, configuration and result/exit contract.
    download_command(ids=None, file=None, kind="album", album_workers=None, photo_workers=None,
                     image_workers=None, export="", plan=False, details=False, retry=task_id,
                     background=not foreground, task_dir=task_dir, json_output=json_output, option=option)


option_app = typer.Typer(name="option", help="Manage jmcomic option (configuration)", no_args_is_help=True)
app.add_typer(option_app, name="option")


@option_app.command("show")
def option_show():
    """Show current option file path and content"""
    resolved_path = resolve_option_path()
    typer.echo(f"Option file: {resolved_path}")
    typer.echo("---")
    if resolved_path.exists():
        typer.echo(resolved_path.read_text(encoding="utf-8"))
    else:
        typer.echo("Option file does not exist yet.")


@option_app.command("path")
def option_path():
    """Print option file path"""
    resolved_path = resolve_option_path()
    typer.echo(resolved_path)


@option_app.command("edit")
def option_edit():
    """Open option file in default editor"""
    import platform
    import subprocess

    resolved_path = resolve_option_path()
    path = str(resolved_path)

    if not resolved_path.exists():
        typer.echo(f"Option file does not exist: {path}")
        typer.echo("It will be created when you first use the service (e.g. jmai mcp).")
        return

    try:
        if platform.system() == "Windows":
            subprocess.run(["notepad", path])
        elif platform.system() == "Darwin":
            subprocess.run(["open", "-e", path])
        else:
            subprocess.run(["xdg-open", path])
    except Exception as e:
        typer.echo(f"Failed to open editor: {e}")
        typer.echo(f"Please manually edit: {path}")


@option_app.command("schema")
def option_schema(
    section: str | None = typer.Option(None, "--section", help="Filter to a top-level section (e.g. auth, client, download, dir_rule, plugins)"),
):
    """Print the bundled JmOption JSON Schema for runtime introspection."""
    from jmcomic_ai.cli_helpers import emit_json
    from jmcomic_ai.ops import read_option_schema

    try:
        payload = read_option_schema(section=section)
    except ValueError as error:
        typer.echo(emit_json({"status": "error", "error_code": "invalid_args", "message": str(error)}), err=True)
        raise typer.Exit(2) from error
    typer.echo(emit_json(payload))


@option_app.command("validate")
def option_validate(
    option: Path | None = typer.Option(None, "--option", help="Path to option.yml (default: resolved user option)"),
    redact: bool = typer.Option(False, "--redact", help="Mask secrets in auth summary"),
    json_output: bool = typer.Option(False, "--json", help="Emit JSON output"),
):
    """Validate an option.yml file and display its parsed configuration summary."""
    from jmcomic_ai.cli_helpers import emit_json
    from jmcomic_ai.ops import summarize_option, validate_option_file

    target = resolve_option_path(str(option) if option else None)
    is_valid, opt_obj, error = validate_option_file(target)
    if not is_valid or opt_obj is None:
        _fail(
            {"status": "error", "error_code": "invalid_option", "option_path": str(target), "message": error},
            json_output,
            text=f"Invalid option ({target}): {error}",
        )

    summary = summarize_option(opt_obj, redact=redact)
    val_payload: dict[str, object] = {"status": "success", "option_path": str(target), "summary": summary}
    if json_output:
        typer.echo(emit_json(val_payload))
    else:
        typer.echo(f"Option valid: {target}")
        typer.echo(emit_json(summary))


# --- Auth command group ---
auth_app = typer.Typer(name="auth", help="Manage JMComic authentication persisted in option.yml (option.auth)", no_args_is_help=True)
app.add_typer(auth_app, name="auth")


@auth_app.command("login")
def auth_login(
    username: str = typer.Option("", "--username", "-u", envvar="JM_USERNAME", help="JMComic username (or JM_USERNAME env)"),
    password: str = typer.Option("", "--password", "-p", envvar="JM_PASSWORD", help="JMComic password (or JM_PASSWORD env)"),
    password_stdin: bool = typer.Option(False, "--password-stdin", help="Read password from stdin"),
    impl: str | None = typer.Option(None, "--impl", help="Client implementation: api or html (defaults to option.client.impl)"),
    domain: str | None = typer.Option(None, "--domain", help="Override login domain"),
    proxy: str | None = typer.Option(None, "--proxy", help="Proxy URL or 'none'"),
    no_save: bool = typer.Option(False, "--no-save", help="Verify login without writing to option.yml"),
    save_auth: str | None = typer.Option(None, "--save-auth", help="Also save credentials alongside session: env or password"),
    redact: bool = typer.Option(False, "--redact", help="Mask cookies/jwt/password in command output"),
    option: Path | None = typer.Option(None, "--option", help="Path to option.yml"),
    json_output: bool = typer.Option(False, "--json", help="Emit JSON output"),
):
    """Sign in to JMComic and persist session state directly into option.yml's top-level auth."""
    import sys

    from jmcomic_ai.cli_helpers import emit_json
    from jmcomic_ai.ops import perform_auth_login

    resolved_password = password
    if password_stdin:
        resolved_password = sys.stdin.read().rstrip("\r\n")

    if no_save and save_auth:
        _fail({"status": "error", "error_code": "invalid_args", "message": "--no-save cannot be combined with --save-auth."}, json_output)

    result = perform_auth_login(
        username=username,
        password=resolved_password,
        impl=impl,
        domain=domain,
        proxy=proxy,
        save=not no_save,
        save_auth=save_auth,
        redact=redact,
        option_path=option,
    )
    if json_output:
        typer.echo(emit_json(result))
    else:
        typer.echo(result.get("message", ""))
        if result.get("status") == "success":
            typer.echo(f"  impl: {result.get('impl')}  user_id: {result.get('user_id')}  domain: {result.get('client_domain')}")
            typer.echo(f"  cookies: {result.get('cookies')}")
            if result.get("jwt_token") is not None:
                typer.echo(f"  jwt_token: {result.get('jwt_token')}")
    if result.get("status") != "success":
        raise typer.Exit(2 if result.get("error_code") == "invalid_args" else 1)


@auth_app.command("status")
def auth_status(
    redact: bool = typer.Option(False, "--redact", help="Mask cookies/jwt/password in command output"),
    option: Path | None = typer.Option(None, "--option", help="Path to option.yml"),
    json_output: bool = typer.Option(False, "--json", help="Emit JSON output"),
):
    """Show persisted option.auth authentication status."""
    from jmcomic_ai.cli_helpers import emit_json
    from jmcomic_ai.ops import get_auth_status

    result = get_auth_status(option_path=option, redact=redact)
    if json_output:
        typer.echo(emit_json(result))
    else:
        typer.echo(result.get("message", ""))
        if result.get("auth"):
            typer.echo(emit_json(result["auth"]))
    if result.get("status") != "success":
        raise typer.Exit(2)


@auth_app.command("logout")
def auth_logout(
    keep_credentials: bool = typer.Option(False, "--keep-credentials", help="Clear session cookies/user_id/jwt_token only; keep username/password"),
    option: Path | None = typer.Option(None, "--option", help="Path to option.yml"),
    json_output: bool = typer.Option(False, "--json", help="Emit JSON output"),
):
    """Clear persisted authentication from option.yml."""
    from jmcomic_ai.cli_helpers import emit_json
    from jmcomic_ai.ops import perform_auth_logout

    result = perform_auth_logout(keep_credentials=keep_credentials, option_path=option)
    typer.echo(emit_json(result) if json_output else result.get("message", ""))


# --- High-frequency first-class query & export commands ---
def _collect_and_emit(
    fetch_page: Callable[[JmcomicService, int], dict[str, Any]],
    *,
    page: int,
    max_pages: int,
    tags: str | None,
    limit: int,
    fields: str | None,
    output: Path | None,
    option: Path | None,
    json_output: bool,
    extra_meta: dict[str, Any],
    summary_header: Callable[[int, int], str],
) -> None:
    from jmcomic_ai.cli_helpers import emit_json, filter_by_tags, project_fields, split_csv, write_records_output

    all_albums: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    total_count = 0
    pages_fetched = 0

    with JmcomicService(str(option) if option else None) as service:
        for current_page in range(page, page + max_pages):
            res = fetch_page(service, current_page)
            if res.get("error"):
                _fail(
                    {"status": "error", "error": res["error"], "page": current_page},
                    json_output,
                    code=1,
                    text=f"Error: {res['error']}",
                )
            pages_fetched += 1
            total_count = int(res.get("total_count", total_count))
            batch = res.get("albums") or []
            if not batch:
                break
            for album in batch:
                aid = str(album.get("id", ""))
                if aid and aid in seen_ids:
                    continue
                if aid:
                    seen_ids.add(aid)
                all_albums.append(album)

    filtered = filter_by_tags(all_albums, split_csv(tags))
    if limit > 0:
        filtered = filtered[:limit]
    selected_fields = split_csv(fields)
    projected = [project_fields(item, selected_fields) for item in filtered]

    output_file = str(write_records_output(projected, output)) if output else None
    payload: dict[str, Any] = {
        "status": "success",
        **extra_meta,
        "page": page,
        "pages_fetched": pages_fetched,
        "total_count": total_count,
        "count": len(projected),
        "albums": projected[:10] if output_file else projected,
    }
    if output_file:
        payload["output_path"] = output_file
        payload["truncated"] = len(projected) > 10

    if json_output:
        typer.echo(emit_json(payload))
    else:
        typer.echo(summary_header(len(projected), total_count))
        if output_file:
            typer.echo(f"Exported to: {output_file}")
        for item in payload["albums"]:
            typer.echo(f"  - [{item.get('id', '?')}] {item.get('title', '')}")


@app.command("search")
def search_command(
    keyword: str = typer.Argument(..., help="Search keyword"),
    page: int = typer.Option(1, "--page", min=1, help="Start page"),
    max_pages: int = typer.Option(1, "--max-pages", min=1, help="Maximum pages to fetch and merge"),
    main_tag: int = typer.Option(0, "--main-tag", help="0=all, 1=works, 2=author, 3=tags, 4=actors"),
    order: str = typer.Option("latest", "--order", help="latest, views, pictures, likes, score, comments, oldest"),
    time_range: str = typer.Option("all", "--time", help="all, today, week, month"),
    category: str = typer.Option("all", "--category", help="Category filter"),
    year: int | None = typer.Option(None, "--year", help="Filter by year"),
    month: int | None = typer.Option(None, "--month", help="Filter by month (1-12)"),
    tags: str | None = typer.Option(None, "--tags", help="Comma-separated tag intersection filter"),
    limit: int = typer.Option(0, "--limit", min=0, help="Max returned albums (0=all fetched)"),
    fields: str | None = typer.Option(None, "--fields", help="Comma-separated album fields to keep"),
    output: Path | None = typer.Option(None, "--output", help="Write full results to .json or .csv"),
    option: Path | None = typer.Option(None, "--option", help="Path to option.yml"),
    json_output: bool = typer.Option(False, "--json", help="Emit JSON output"),
):
    """Search JMComic albums with optional multi-page merge, tag filtering, and JSON/CSV export."""
    _collect_and_emit(
        lambda svc, p: svc.search_album(
            keyword=keyword,
            page=p,
            main_tag=main_tag,
            order_by=order,
            time_range=time_range,
            category=category,
            year=year,
            month=month,
        ),
        page=page,
        max_pages=max_pages,
        tags=tags,
        limit=limit,
        fields=fields,
        output=output,
        option=option,
        json_output=json_output,
        extra_meta={"keyword": keyword},
        summary_header=lambda count, total: f"Found {count} albums (upstream total: {total})",
    )


@app.command("browse")
def browse_command(
    category: str = typer.Option("all", "--category", help="all, doujin, single, short, another, hanman, meiman, etc."),
    sub_category: str | None = typer.Option(None, "--sub-category", help="Optional sub-category (e.g. cosplay)"),
    time_range: str = typer.Option("all", "--time", help="all, today, week, month"),
    order: str = typer.Option("latest", "--order", help="latest, views, pictures, likes, score, comments"),
    page: int = typer.Option(1, "--page", min=1, help="Start page"),
    max_pages: int = typer.Option(1, "--max-pages", min=1, help="Maximum pages to fetch"),
    tags: str | None = typer.Option(None, "--tags", help="Comma-separated tag intersection filter"),
    limit: int = typer.Option(0, "--limit", min=0, help="Max returned albums (0=all fetched)"),
    fields: str | None = typer.Option(None, "--fields", help="Comma-separated album fields to keep"),
    output: Path | None = typer.Option(None, "--output", help="Write full results to .json or .csv"),
    option: Path | None = typer.Option(None, "--option", help="Path to option.yml"),
    json_output: bool = typer.Option(False, "--json", help="Emit JSON output"),
):
    """Browse JMComic rankings and categories."""
    _collect_and_emit(
        lambda svc, p: svc.browse_albums(
            category=category,
            time_range=time_range,
            order_by=order,
            page=p,
            sub_category=sub_category,
        ),
        page=page,
        max_pages=max_pages,
        tags=tags,
        limit=limit,
        fields=fields,
        output=output,
        option=option,
        json_output=json_output,
        extra_meta={
            "category": category,
            "sub_category": sub_category,
            "time_range": time_range,
            "order_by": order,
        },
        summary_header=lambda count, _total: f"Browsed {count} albums ({category}/{time_range}/{order})",
    )


@app.command("detail")
def detail_command(
    album_ids: list[str] = typer.Argument(..., help="One or more album IDs (space or comma separated, supports JM prefix/URL)"),
    fields: str | None = typer.Option(None, "--fields", help="Comma-separated fields to keep"),
    output: Path | None = typer.Option(None, "--output", help="Write results to .json or .csv"),
    option: Path | None = typer.Option(None, "--option", help="Path to option.yml"),
    json_output: bool = typer.Option(False, "--json", help="Emit JSON output"),
):
    """Fetch detailed metadata for one or more JMComic albums."""
    from jmcomic import JmcomicText

    from jmcomic_ai.cli_helpers import emit_json, project_fields, split_csv, write_records_output

    raw_ids: list[str] = []
    for token in album_ids:
        for part in token.split(","):
            cleaned = part.strip()
            if cleaned:
                parsed = JmcomicText.parse_to_jm_id(cleaned)
                raw_ids.append(str(parsed) if parsed else cleaned)

    selected_fields = split_csv(fields)
    items: list[dict[str, Any]] = []
    failed = 0
    with JmcomicService(str(option) if option else None) as service:
        for aid in raw_ids:
            res = service.get_album_detail(aid)
            if res.get("error"):
                failed += 1
                items.append({"id": aid, "status": "error", "error": res["error"]})
            else:
                items.append(project_fields(res, selected_fields))

    output_file = str(write_records_output(items, output)) if output else None
    payload: dict[str, Any] = {
        "status": "success" if failed == 0 else ("failed" if failed == len(items) else "partial"),
        "count": len(items),
        "failed": failed,
        "albums": items[:10] if output_file else items,
    }
    if output_file:
        payload["output_path"] = output_file

    if json_output:
        typer.echo(emit_json(payload))
    else:
        for item in items:
            if item.get("error"):
                typer.echo(f"  - [{item.get('id')}] ERROR: {item['error']}", err=True)
            else:
                typer.echo(f"  - [{item.get('id')}] {item.get('title')} (author={item.get('author')}, pages={item.get('page_count')})")
        if output_file:
            typer.echo(f"Exported to: {output_file}")

    if failed > 0:
        raise typer.Exit(1)


@app.command("export")
def export_command(
    album_id: str = typer.Argument(..., help="Downloaded album ID to export"),
    export_type: str = typer.Option(..., "--type", "-t", help="Export type: zip, pdf (alias: img2pdf), long_img, metadata"),
    level: str = typer.Option("album", "--level", help="album (default) or photo"),
    outdir: Path | None = typer.Option(
        None, "--outdir", help="Output directory (defaults to current working directory when omitted)"
    ),
    dir_rule: str | None = typer.Option(None, "--dir-rule", help="Output DSL rule (requires --base-dir)"),
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Base directory for --dir-rule"),
    delete: bool = typer.Option(False, "--delete", help="Delete original image files after export (requires --yes)"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Confirm destructive --delete"),
    password: str | None = typer.Option(None, "--password", help="Encryption password (zip/pdf only)"),
    targets: str | None = typer.Option(None, "--targets", help="Metadata targets (comma-separated: jms,comicinfo,calibre)"),
    option: Path | None = typer.Option(None, "--option", help="Path to option.yml"),
    json_output: bool = typer.Option(False, "--json", help="Emit JSON output"),
):
    """Post-process downloaded album images into ZIP, PDF, LongImage, or Metadata."""
    import importlib.util

    from jmcomic_ai.cli_helpers import emit_json

    normalized_type = "img2pdf" if export_type.lower() == "pdf" else export_type.lower()
    if normalized_type not in ("zip", "img2pdf", "long_img", "metadata"):
        _fail({"status": "error", "error_code": "invalid_args", "message": f"Unsupported --type '{export_type}'. Choose zip, pdf, img2pdf, long_img, or metadata."}, json_output)
    if delete and not yes:
        _fail({"status": "error", "error_code": "confirmation_required", "message": "--delete removes original downloaded images; re-run with --yes to confirm."}, json_output)
    if outdir and (dir_rule or base_dir):
        _fail({"status": "error", "error_code": "invalid_args", "message": "--outdir cannot be combined with --dir-rule/--base-dir."}, json_output)
    if bool(dir_rule) != bool(base_dir):
        _fail({"status": "error", "error_code": "invalid_args", "message": "--dir-rule and --base-dir must be provided together."}, json_output)
    if password and normalized_type not in ("zip", "img2pdf"):
        _fail({"status": "error", "error_code": "invalid_args", "message": "--password is only supported for zip or pdf/img2pdf."}, json_output)
    if targets and normalized_type != "metadata":
        _fail({"status": "error", "error_code": "invalid_args", "message": "--targets is only supported for --type metadata."}, json_output)
    if normalized_type == "img2pdf" and importlib.util.find_spec("img2pdf") is None:
        _fail(
            {
                "status": "error",
                "error_code": "missing_dependency",
                "message": "PDF export requires the optional 'img2pdf' package.",
                "next_action": "pip install img2pdf",
            },
            json_output,
            text="PDF export requires the optional 'img2pdf' package. Install: pip install img2pdf",
        )

    params: dict[str, Any] = {"level": level}
    if normalized_type == "metadata":
        if delete or outdir or dir_rule or base_dir:
            _fail({"status": "error", "error_code": "invalid_args", "message": "--delete/--outdir/--dir-rule/--base-dir are not supported for --type metadata."}, json_output)
        if targets:
            parsed_targets = [t.strip() for t in targets.split(",") if t.strip()]
            if not parsed_targets:
                _fail({"status": "error", "error_code": "invalid_args", "message": "--targets must specify at least one target."}, json_output)
            params["targets"] = parsed_targets
    else:
        if delete:
            params["delete_original_file"] = True
        if password:
            params["encrypt"] = {"password": password}
        if dir_rule and base_dir:
            params["dir_rule"] = {"rule": dir_rule, "base_dir": str(base_dir)}
        elif outdir:
            ext = {"zip": "zip", "img2pdf": "pdf", "long_img": "png"}[normalized_type]
            filename = "[JM{Aid}]{Atitle}" if level == "album" else "[JM{Pid}]{Ptitle}"
            params["dir_rule"] = {"rule": f"Bd/{filename}.{ext}", "base_dir": str(outdir)}

    with JmcomicService(str(option) if option else None) as service:
        result = service.post_process(album_id, normalized_type, params)
    typer.echo(emit_json(result) if json_output else result.get("message", ""))
    if not json_output and result.get("output_path"):
        typer.echo(f"Output: {result['output_path']}")
    if result.get("status") != "success":
        raise typer.Exit(1)


# --- Diagnostics & APK ---
@app.command("doctor")
def doctor_command(
    domains: bool = typer.Option(False, "--domains", help="Also probe HTML and API domain connectivity"),
    check_updates: bool = typer.Option(False, "--check-updates", help="Check PyPI for newer jmcomic-ai versions"),
    option: Path | None = typer.Option(None, "--option", help="Path to option.yml"),
    json_output: bool = typer.Option(False, "--json", help="Emit JSON output"),
):
    """Inspect Python/package versions, optional extras, option.yml health, and optional domain connectivity."""
    from jmcomic_ai.cli_helpers import emit_json
    from jmcomic_ai.ops import run_doctor

    report = run_doctor(option_path=option, check_network=domains, check_updates=check_updates)
    if json_output:
        typer.echo(emit_json(report))
    else:
        typer.echo(f"jmcomic-ai {report['jmcomic_ai_version']} | jmcomic {report['jmcomic_version']} | Python {report['python']}")
        typer.echo(f"Option: {report['option']['path']} (exists={report['option']['exists']}, valid={report['option']['valid']})")
        typer.echo(f"Optional deps: {report['optional_dependencies']}")
        if report.get("detected_local_proxy"):
            typer.echo(f"Detected local proxy: {report['detected_local_proxy']}")
        if "domains" in report:
            typer.echo(f"Working domains: {report['domains']['working']}")
    if report.get("status") != "success":
        raise typer.Exit(1)


@app.command("apk")
def apk_command(
    output_dir: Path = typer.Argument(Path("."), help="Directory to save downloaded APK"),
    check_only: bool = typer.Option(False, "--check-only", help="Fetch latest release metadata without downloading"),
    force: bool = typer.Option(False, "--force", help="Replace existing file with matching name"),
    json_output: bool = typer.Option(False, "--json", help="Emit JSON output"),
):
    """Fetch or download the latest Android APK from hect0x7/JMComic-APK."""
    from jmcomic_ai.cli_helpers import emit_json
    from jmcomic_ai.ops import download_apk, fetch_latest_apk

    try:
        asset = fetch_latest_apk()
        if check_only:
            payload = {"status": "success", **asset}
        else:
            apk_path = download_apk(asset, output_dir, force=force)
            payload = {
                "status": "success",
                "version": asset["version"],
                "release_url": asset["release_url"],
                "download_url": asset["download_url"],
                "digest": asset["digest"],
                "apk_path": str(apk_path),
                "size": apk_path.stat().st_size,
            }
    except Exception as error:
        err = {"status": "failed", "error": str(error)}
        typer.echo(emit_json(err) if json_output else f"Failed to fetch/download JMComic APK: {error}", err=not json_output)
        raise typer.Exit(1) from error

    if json_output:
        typer.echo(emit_json(payload))
    else:
        typer.echo(f"JMComic APK {payload['version']} ({payload['release_url']})")
        if "apk_path" in payload:
            typer.echo(f"Saved to: {payload['apk_path']}")


# --- Generic capability discovery & invocation (`jmai tools` / `jmai call`) ---
tools_app = typer.Typer(name="tools", help="Inspect all JmcomicService capabilities and their JSON Schemas", no_args_is_help=True)
app.add_typer(tools_app, name="tools")


@tools_app.command("list")
def tools_list(
    toolset: str | None = typer.Option(None, "--toolset", help="Filter by toolset(s): all, core, discovery, favorites, comments, account"),
    json_output: bool = typer.Option(False, "--json", help="Emit JSON output"),
):
    """List available capabilities exposed through `jmai call` and optional MCP."""
    from jmcomic_ai.capabilities import list_capabilities
    from jmcomic_ai.cli_helpers import emit_json

    try:
        items = list_capabilities(toolsets=toolset)
    except ValueError as error:
        _fail({"status": "error", "error_code": "invalid_args", "message": str(error)}, json_output)

    if json_output:
        typer.echo(emit_json({"status": "success", "count": len(items), "tools": items}))
    else:
        for item in items:
            flags = []
            if item["destructive"]:
                flags.append("destructive")
            if item["cli_mode"] != "direct":
                flags.append(item["cli_mode"])
            suffix = f" [{' '.join(flags)}]" if flags else ""
            typer.echo(f"  {item['name']:<28} ({item['toolset']:<9}) {item['summary']}{suffix}")


@tools_app.command("describe")
def tools_describe(
    name: str = typer.Argument(..., help="Capability name (from `jmai tools list`)"),
    json_output: bool = typer.Option(True, "--json/--text", help="Emit JSON Schema (default: JSON)"),
):
    """Show the exact JSON Schema and metadata of a single capability."""
    from jmcomic_ai.capabilities import describe_capability
    from jmcomic_ai.cli_helpers import emit_json

    try:
        desc = describe_capability(name)
    except KeyError as error:
        _fail({"status": "error", "error_code": "unknown_capability", "message": error.args[0]}, json_output)

    if json_output:
        typer.echo(emit_json(desc))
    else:
        typer.echo(f"{desc['name']} ({desc['toolset']}): {desc['summary']}")
        typer.echo(emit_json(desc["input_schema"]))


@app.command("call")
def call_command(
    name: str = typer.Argument(..., help="Capability name (see `jmai tools list`)"),
    args: str | None = typer.Option(None, "--args", help="JSON object arguments, or '-' to read from stdin"),
    args_file: Path | None = typer.Option(None, "--args-file", help="Path to JSON file containing arguments"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Confirm destructive or non-idempotent write operations"),
    option: Path | None = typer.Option(None, "--option", help="Path to option.yml"),
    json_output: bool = typer.Option(True, "--json/--text", help="Emit JSON output (default: JSON)"),
):
    """Invoke any JmcomicService capability by name with JSON arguments."""
    import asyncio
    import inspect

    from jmcomic_ai.capabilities import (
        CAPABILITY_SPECS,
        INTERNAL_PARAMS,
        confirmation_reason,
        is_error_result,
        normalize_cli_result,
    )
    from jmcomic_ai.cli_helpers import emit_json, load_json_object

    spec = CAPABILITY_SPECS.get(name)
    if spec is None:
        _fail(
            {
                "status": "error",
                "error_code": "unknown_capability",
                "message": f"Unknown capability '{name}'.",
                "next_action": "Run `jmai tools list --json` to inspect valid capability names.",
            },
            json_output,
        )

    if spec.cli_mode.startswith("redirect:"):
        target_cmd = spec.cli_mode.removeprefix("redirect:")
        msg = f"Capability '{name}' requires persistent CLI semantics and cannot run in an ephemeral `jmai call` process."
        _fail(
            {
                "status": "error",
                "error_code": "use_dedicated_command",
                "capability": name,
                "message": msg,
                "next_action": target_cmd,
            },
            json_output,
            text=f"{msg} Use: {target_cmd}",
        )

    try:
        call_args = load_json_object(args, args_file)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        _fail({"status": "error", "error_code": "invalid_args", "message": str(error)}, json_output)

    forbidden = sorted(set(call_args) & INTERNAL_PARAMS)
    if forbidden:
        _fail(
            {
                "status": "error",
                "error_code": "invalid_args",
                "message": f"Internal parameter(s) cannot be passed via CLI: {', '.join(forbidden)}",
            },
            json_output,
        )

    reason = confirmation_reason(name, call_args)
    if reason and not yes:
        _fail(
            {
                "status": "error",
                "error_code": "confirmation_required",
                "capability": name,
                "message": f"{reason}. Re-run with --yes to confirm.",
            },
            json_output,
        )

    with JmcomicService(str(option) if option else None) as service:
        method = getattr(service, name)
        sig = inspect.signature(method)
        try:
            sig.bind(**call_args)
        except TypeError as error:
            _fail(
                {
                    "status": "error",
                    "error_code": "invalid_args",
                    "capability": name,
                    "message": str(error),
                    "next_action": f"Run `jmai tools describe {name}` to check required parameters.",
                },
                json_output,
            )

        try:
            raw_result = asyncio.run(method(**call_args)) if inspect.iscoroutinefunction(method) else method(**call_args)
        except Exception as error:
            _fail({"status": "error", "capability": name, "message": str(error)}, json_output, code=1)

    normalized = normalize_cli_result(raw_result)
    typer.echo(emit_json(normalized) if json_output else str(raw_result))
    if is_error_result(raw_result):
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
