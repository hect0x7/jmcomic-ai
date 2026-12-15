"""Shared helpers for JMComic Skill command-line scripts."""

import json
import sys


def import_error_message(exc: ImportError, target_package: str, install_hint: str) -> str:
    """Describe whether the requested package or one of its dependencies failed."""
    missing_module = getattr(exc, "name", None)
    if isinstance(exc, ModuleNotFoundError) and missing_module == target_package:
        return f"Error: {target_package} not found. {install_hint}"
    if isinstance(exc, ModuleNotFoundError) and missing_module:
        return f"Error: failed to load {target_package} because dependency '{missing_module}' is unavailable."
    return f"Error: failed to import {target_package}: {exc}"


def exit_for_import_error(exc: ImportError, target_package: str, install_hint: str) -> None:
    """Print an actionable import error and terminate the script."""
    print(import_error_message(exc, target_package, install_hint), file=sys.stderr)
    raise SystemExit(1)


def run_json_command(parser):
    """Invoke only the service method selected by a declared subcommand."""
    args = vars(parser.parse_args())
    method = args.pop("method")
    option_path = args.pop("option")
    try:
        from jmcomic_ai.core import JmcomicService
    except ImportError as exc:
        exit_for_import_error(exc, "jmcomic_ai", "Please ensure the package is installed.")

    try:
        service = JmcomicService(option_path=option_path)
        result = getattr(service, method)(**args)
    except Exception as exc:
        result = {"status": "error", "message": str(exc)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result.get("error") or result.get("status") == "error":
        raise SystemExit(1)
