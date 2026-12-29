"""Single-source-of-truth capability registry for JmcomicService.

Used by both the CLI generic projection (`jmai tools` / `jmai call`) and the optional
MCP server adapter (`jmai mcp --toolsets ...`). Pure standard library: zero dependency
on `mcp` or `pydantic`.
"""

from __future__ import annotations

import inspect
import types
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal, Union, get_args, get_origin, get_type_hints

from jmcomic_ai.core import JmcomicService

TOOLSET_NAMES = ("core", "discovery", "favorites", "comments", "account")


@dataclass(frozen=True)
class CapabilitySpec:
    name: str
    toolset: str
    read_only: bool = True
    destructive: bool = False
    cli_mode: str = "direct"  # "direct" or "redirect:<command>"
    confirm_if: Callable[[dict[str, Any]], str | None] | None = None


def _confirm_post_process(args: dict[str, Any]) -> str | None:
    params = args.get("params")
    if isinstance(params, dict) and params.get("delete_original_file") is True:
        return "post_process with delete_original_file=true deletes original downloaded images"
    return None


def _confirm_favorite_tags(args: dict[str, Any]) -> str | None:
    if str(args.get("action", "add")).lower() == "remove":
        return "update_favorite_tags(action='remove') removes saved favorite tags from your account"
    return None


def _confirm_toggle_tracking(_: dict[str, Any]) -> str | None:
    return "toggle_album_tracking is non-idempotent and flips tracking state on each call"


def _confirm_post_comment(_: dict[str, Any]) -> str | None:
    return "post_album_comment publishes a public comment to the album"


def _spec(
    toolset: str,
    *,
    write: bool = False,
    destructive: bool = False,
    cli_mode: str = "direct",
    confirm_if: Callable[[dict[str, Any]], str | None] | None = None,
) -> dict[str, Any]:
    return {
        "toolset": toolset,
        "read_only": not write,
        "destructive": destructive,
        "cli_mode": cli_mode,
        "confirm_if": confirm_if,
    }


_RAW_CAPABILITY_SPECS: dict[str, dict[str, Any]] = {
    # core (15)
    "search_album": _spec("core"),
    "browse_albums": _spec("core"),
    "get_album_detail": _spec("core"),
    "download_album": _spec("core", write=True),
    "download_photo": _spec("core", write=True),
    "download_cover": _spec("core", write=True),
    "plan_download": _spec("core"),
    "download_batch": _spec("core", write=True),
    "start_download": _spec("core", write=True, cli_mode="redirect:jmai download --background"),
    "get_download_task": _spec("core"),
    "cancel_download": _spec("core", write=True),
    "retry_download": _spec("core", write=True, cli_mode="redirect:jmai task retry"),
    "post_process": _spec("core", write=True, confirm_if=_confirm_post_process),
    "update_option": _spec("core", write=True),
    "login": _spec("core", write=True, cli_mode="redirect:jmai auth login"),
    # discovery (5)
    "get_week_picks": _spec("discovery"),
    "browse_serialization": _spec("discovery"),
    "get_hot_tags": _spec("discovery"),
    "browse_latest_albums": _spec("discovery"),
    "get_random_recommendations": _spec("discovery"),
    # favorites (8)
    "get_favorite_folders": _spec("favorites"),
    "browse_favorite_albums": _spec("favorites"),
    "add_favorite_album": _spec("favorites", write=True),
    "delete_favorite_album": _spec("favorites", write=True, destructive=True),
    "create_favorite_folder": _spec("favorites", write=True),
    "rename_favorite_folder": _spec("favorites", write=True),
    "delete_favorite_folder": _spec("favorites", write=True, destructive=True),
    "move_favorite_album": _spec("favorites", write=True),
    # comments (4)
    "get_album_comments": _spec("comments"),
    "get_forum_comments": _spec("comments"),
    "post_album_comment": _spec("comments", write=True, confirm_if=_confirm_post_comment),
    "delete_album_comment": _spec("comments", write=True, destructive=True),
    # account (10)
    "daily_checkin": _spec("account", write=True),
    "like_album": _spec("account", write=True),
    "browse_watch_list": _spec("account"),
    "delete_watch_list": _spec("account", write=True, destructive=True),
    "browse_album_tracking": _spec("account"),
    "check_album_tracking": _spec("account"),
    "toggle_album_tracking": _spec("account", write=True, confirm_if=_confirm_toggle_tracking),
    "get_favorite_tags": _spec("account"),
    "update_favorite_tags": _spec("account", write=True, confirm_if=_confirm_favorite_tags),
    "get_user_profile": _spec("account"),
}

CAPABILITY_SPECS: dict[str, CapabilitySpec] = {
    name: CapabilitySpec(name=name, **cfg) for name, cfg in _RAW_CAPABILITY_SPECS.items()
}

# Parameters injected internally by transport adapters (never exposed in public schemas).
INTERNAL_PARAMS = frozenset({"self", "progress", "ctx"})


def is_public_service_tool(name: str, method: Any) -> bool:
    """Return True if a JmcomicService member should be exposed as a capability/tool."""
    if name.startswith("_"):
        return False
    if not callable(method):
        return False
    doc = getattr(method, "__doc__", None)
    if doc and "[not a tool]" in doc:
        return False
    return True


def iter_service_tool_names() -> list[str]:
    """Return all public capability method names on JmcomicService in stable sorted order."""
    names: list[str] = []
    for name, func in inspect.getmembers(JmcomicService, predicate=inspect.isfunction):
        if is_public_service_tool(name, func):
            names.append(name)
    return sorted(names)


def parse_toolsets(raw: str | list[str] | None) -> set[str]:
    """Parse comma-separated or list toolset names ('all' expands to all toolsets)."""
    if raw is None:
        return set(TOOLSET_NAMES)
    if isinstance(raw, str):
        items = [part.strip().lower() for part in raw.split(",") if part.strip()]
    else:
        items = [str(part).strip().lower() for part in raw if str(part).strip()]
    if not items or "all" in items:
        return set(TOOLSET_NAMES)
    unknown = sorted(set(items) - set(TOOLSET_NAMES))
    if unknown:
        raise ValueError(
            f"Unknown toolset(s): {', '.join(unknown)}. Valid toolsets: all, {', '.join(TOOLSET_NAMES)}."
        )
    return set(items)


def select_capabilities(toolsets: str | list[str] | None = None) -> list[CapabilitySpec]:
    """Return capability specs belonging to the selected toolsets in stable order."""
    allowed = parse_toolsets(toolsets)
    return [spec for spec in CAPABILITY_SPECS.values() if spec.toolset in allowed]


def _annotation_to_json_schema(annotation: Any) -> dict[str, Any]:
    """Convert Python typing annotations to JSON Schema without pydantic."""
    if annotation is inspect.Parameter.empty or annotation is Any:
        return {}
    if annotation is str:
        return {"type": "string"}
    if annotation is int:
        return {"type": "integer"}
    if annotation is float:
        return {"type": "number"}
    if annotation is bool:
        return {"type": "boolean"}
    if annotation is type(None):
        return {"type": "null"}
    if annotation is list:
        return {"type": "array"}
    if annotation is dict:
        return {"type": "object"}

    origin = get_origin(annotation)
    args = get_args(annotation)

    if origin is Literal:
        return {"enum": list(args)}

    if origin in (Union, types.UnionType):
        schemas = [_annotation_to_json_schema(arg) for arg in args]
        non_null = [s for s in schemas if s != {"type": "null"}]
        has_null = len(non_null) != len(schemas)
        if len(non_null) == 1 and has_null:
            return {"anyOf": [non_null[0], {"type": "null"}]}
        return {"anyOf": schemas}

    if origin in (list, tuple, set, frozenset):
        schema: dict[str, Any] = {"type": "array"}
        if args:
            item_schema = _annotation_to_json_schema(args[0])
            if item_schema:
                schema["items"] = item_schema
        return schema

    if origin is dict:
        schema = {"type": "object"}
        if len(args) == 2:
            val_schema = _annotation_to_json_schema(args[1])
            if val_schema:
                schema["additionalProperties"] = val_schema
        return schema

    return {}


def describe_capability(name: str) -> dict[str, Any]:
    """Build a self-describing JSON metadata & input_schema dict for one capability."""
    spec = CAPABILITY_SPECS.get(name)
    if spec is None:
        raise KeyError(f"Unknown capability '{name}'. Run `jmai tools list --json` to see available capabilities.")

    func = getattr(JmcomicService, name)
    sig = inspect.signature(func)
    try:
        hints = get_type_hints(func)
    except Exception:
        hints = {}

    properties: dict[str, Any] = {}
    required: list[str] = []

    for param_name, param in sig.parameters.items():
        if param_name in INTERNAL_PARAMS:
            continue
        ann = hints.get(param_name, param.annotation)
        prop_schema = _annotation_to_json_schema(ann)
        if param.default is inspect.Parameter.empty:
            required.append(param_name)
        else:
            prop_schema["default"] = param.default
        properties[param_name] = prop_schema

    doc = inspect.getdoc(func) or ""
    summary = doc.splitlines()[0].strip() if doc else ""

    return {
        "name": spec.name,
        "toolset": spec.toolset,
        "summary": summary,
        "description": doc,
        "read_only": spec.read_only,
        "destructive": spec.destructive,
        "requires_confirmation": spec.destructive or spec.confirm_if is not None,
        "cli_mode": spec.cli_mode,
        "is_async": inspect.iscoroutinefunction(func),
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        },
    }


def list_capabilities(toolsets: str | list[str] | None = None) -> list[dict[str, Any]]:
    """Return compact capability summaries for `jmai tools list`."""
    specs = select_capabilities(toolsets)
    results: list[dict[str, Any]] = []
    for spec in specs:
        func = getattr(JmcomicService, spec.name)
        doc = inspect.getdoc(func) or ""
        summary = doc.splitlines()[0].strip() if doc else ""
        results.append(
            {
                "name": spec.name,
                "toolset": spec.toolset,
                "summary": summary,
                "read_only": spec.read_only,
                "destructive": spec.destructive,
                "cli_mode": spec.cli_mode,
            }
        )
    return results


def confirmation_reason(name: str, args: dict[str, Any]) -> str | None:
    """Return a human-readable confirmation reason if the invocation requires --yes."""
    spec = CAPABILITY_SPECS.get(name)
    if spec is None:
        return None
    if spec.destructive:
        return f"Capability '{name}' is destructive and modifies/deletes remote or local state"
    if spec.confirm_if is not None:
        return spec.confirm_if(args)
    return None


_STR_ERROR_PREFIXES = (
    "option update failed:",
    "login failed:",
    "failed to download cover:",
    "error:",
)


def is_error_result(result: Any) -> bool:
    """Unified predicate to decide whether any JmcomicService return value indicates failure."""
    if isinstance(result, str):
        lowered = result.strip().lower()
        return any(lowered.startswith(prefix) for prefix in _STR_ERROR_PREFIXES)
    if isinstance(result, dict):
        if result.get("error"):
            return True
        status = str(result.get("status", "")).lower()
        if status in ("error", "failed"):
            return True
    return False


def normalize_cli_result(result: Any) -> dict[str, Any]:
    """Normalize dict or str JmcomicService outputs into a consistent JSON object for CLI."""
    if isinstance(result, dict):
        return result
    if isinstance(result, str):
        return {
            "status": "error" if is_error_result(result) else "success",
            "message": result,
        }
    return {"status": "success", "result": result}
