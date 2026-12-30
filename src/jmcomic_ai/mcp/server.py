import asyncio
import inspect
import json
import logging
from collections.abc import Callable
from functools import wraps
from pathlib import Path
from typing import Any, Literal, cast

from mcp.server.fastmcp import Context, FastMCP
from mcp.types import CallToolResult, TextContent, ToolAnnotations

from jmcomic_ai import __version__
from jmcomic_ai.capabilities import is_error_result, select_capabilities
from jmcomic_ai.core import JmcomicService


class _McpProgressSink:
    """Thread-safe synchronous ProgressSink adapter forwarding events to FastMCP Context."""

    def __init__(self, ctx: Context | None, loop: asyncio.AbstractEventLoop, logger: logging.Logger) -> None:
        self._ctx = ctx
        self._loop = loop
        self._logger = logger

    def _schedule(self, coro_factory: Callable[[], Any], prefix: str) -> None:
        if self._ctx is None:
            return
        try:
            future = asyncio.run_coroutine_threadsafe(coro_factory(), self._loop)

            def _on_done(done_future: Any) -> None:
                try:
                    done_future.result()
                except Exception as exc:
                    self._logger.warning("%s: %s", prefix, exc)

            future.add_done_callback(_on_done)
        except Exception as exc:
            self._logger.warning("%s: %s", prefix, exc)

    def info(self, message: str) -> None:
        if self._ctx is not None:
            ctx = self._ctx
            self._schedule(lambda: ctx.info(message), "Failed to send info to MCP context")

    def report_progress(self, progress: int, total: int) -> None:
        if self._ctx is not None and hasattr(self._ctx, "report_progress") and total > 0:
            ctx = self._ctx
            self._schedule(lambda: ctx.report_progress(progress, total), "Failed to report progress to MCP context")


def _is_mcp_tool_error(method_name: str, result: Any) -> bool:
    """Return True when an MCP tool invocation failed and should set CallToolResult.isError=True."""
    if method_name in ("get_download_task", "cancel_download") and isinstance(result, dict):
        if result.get("task_id") and str(result.get("status", "")).lower() != "error":
            return False
    return is_error_result(result)


def _to_call_tool_result(method_name: str, result: Any) -> CallToolResult:
    """Wrap a JmcomicService result in CallToolResult with accurate isError and structuredContent."""
    if isinstance(result, CallToolResult):
        return result
    is_err = _is_mcp_tool_error(method_name, result)
    if isinstance(result, dict):
        return CallToolResult(
            content=[TextContent(type="text", text=json.dumps(result, ensure_ascii=False))],
            structuredContent=result,
            isError=is_err,
        )
    text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        isError=is_err,
    )


def _create_tool_wrapper(method_name: str, method: Callable[..., Any], logger: logging.Logger) -> Callable[..., Any]:
    """Create a FastMCP tool wrapper, translating `progress` to injected `ctx: Context | None`."""
    orig_sig = inspect.signature(method)
    has_progress = "progress" in orig_sig.parameters

    if inspect.iscoroutinefunction(method):
        if has_progress:

            @wraps(method)
            async def async_progress_wrapper(*args: Any, ctx: Context | None = None, **kwargs: Any) -> CallToolResult:
                sink = _McpProgressSink(ctx, asyncio.get_running_loop(), logger) if ctx is not None else None
                return _to_call_tool_result(method_name, await method(*args, progress=sink, **kwargs))

            wrapper: Callable[..., Any] = async_progress_wrapper
        else:

            @wraps(method)
            async def async_wrapper(*args: Any, **kwargs: Any) -> CallToolResult:
                return _to_call_tool_result(method_name, await method(*args, **kwargs))

            wrapper = async_wrapper
    else:

        @wraps(method)
        def sync_wrapper(*args: Any, **kwargs: Any) -> CallToolResult:
            return _to_call_tool_result(method_name, method(*args, **kwargs))

        wrapper = sync_wrapper

    wrapper.__name__ = method_name
    wrapper.__doc__ = method.__doc__

    annotations = dict(getattr(method, "__annotations__", {}))
    annotations["return"] = CallToolResult
    if has_progress:
        new_params = []
        for param_name, param in orig_sig.parameters.items():
            if param_name == "progress":
                new_params.append(
                    inspect.Parameter(
                        "ctx",
                        kind=inspect.Parameter.POSITIONAL_OR_KEYWORD,
                        default=None,
                        annotation=Context | None,
                    )
                )
            else:
                new_params.append(param)
        annotations.pop("progress", None)
        annotations["ctx"] = Context | None
        wrapper.__signature__ = orig_sig.replace(parameters=new_params, return_annotation=CallToolResult)  # type: ignore[attr-defined]
    else:
        wrapper.__signature__ = orig_sig.replace(return_annotation=CallToolResult)  # type: ignore[attr-defined]
    wrapper.__annotations__ = annotations
    return wrapper


def _register_service_tools(
    mcp_server: FastMCP,
    service: JmcomicService,
    toolsets: str | list[str] | None = None,
) -> None:
    """Register selected JmcomicService capabilities as MCP tools with annotations."""
    selected_specs = select_capabilities(toolsets)
    for spec in selected_specs:
        method = getattr(service, spec.name)
        tool_func = _create_tool_wrapper(spec.name, method, service.logger)
        annotations = ToolAnnotations(
            readOnlyHint=spec.read_only,
            destructiveHint=spec.destructive,
        )
        mcp_server.tool(annotations=annotations)(tool_func)
        service.logger.info("Registered tool: %s (toolset=%s)", spec.name, spec.toolset)


def _register_resources(mcp_server: FastMCP, service: JmcomicService) -> None:
    """Register MCP Resources for option schema, reference docs, and skill guide."""
    skills_dir = Path(__file__).parent.parent / "skills" / "jmcomic"

    @mcp_server.resource("jmcomic://option/schema")
    def get_option_schema() -> str:
        """Return the JSON Schema for JmOption"""
        schema_path = skills_dir / "assets" / "option_schema.json"
        if schema_path.exists():
            return schema_path.read_text(encoding="utf-8")
        return "{}"

    @mcp_server.resource("jmcomic://option/reference")
    def get_option_reference() -> str:
        """Return the option reference documentation"""
        ref_path = skills_dir / "references" / "reference.md"
        if ref_path.exists():
            return ref_path.read_text(encoding="utf-8")
        return "No reference documentation available"

    @mcp_server.resource("jmcomic://skill")
    def get_skill_doc() -> str:
        """Return the SKILL.md for AI guidance"""
        skill_path = skills_dir / "SKILL.md"
        if skill_path.exists():
            return skill_path.read_text(encoding="utf-8")
        return "No skill documentation available"

    service.logger.info("Registered 3 MCP resources")


def create_mcp_server(
    service: JmcomicService,
    *,
    toolsets: str | list[str] | None = None,
    host: str = "127.0.0.1",
    port: int = 8000,
) -> FastMCP:
    """Build and configure a FastMCP server instance without running its event loop."""
    mcp_server = FastMCP("jmcomic-ai")
    mcp_server._mcp_server.version = __version__
    _register_service_tools(mcp_server, service, toolsets=toolsets)
    _register_resources(mcp_server, service)
    mcp_server.settings.host = host
    mcp_server.settings.port = port
    return mcp_server


def run_server(
    transport: str,
    service: JmcomicService,
    host: str = "127.0.0.1",
    port: int = 8000,
    toolsets: str | list[str] | None = None,
) -> None:
    """Start the MCP server exposing selected service toolsets (default: all)."""
    transport_map = {
        "stdio": "stdio",
        "sse": "sse",
        "http": "streamable-http",
    }
    mapped_transport = transport_map.get(transport)
    if not mapped_transport:
        raise ValueError(f"Unsupported transport: {transport}. Use {list(transport_map.keys())}")

    mcp_server = create_mcp_server(service, toolsets=toolsets, host=host, port=port)
    mcp_server.run(transport=cast(Literal["stdio", "sse", "streamable-http"], mapped_transport))


__all__ = ["create_mcp_server", "run_server"]
