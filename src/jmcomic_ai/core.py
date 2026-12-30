import asyncio
import copy
import functools
import json
import logging
import os
import re
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import date as calendar_date
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Protocol, cast
from uuid import uuid4

from jmcomic import (
    AbstractJmClient,
    AuthExpiredException,
    BaseDownloader,
    DownloadCancelledException,
    JmAlbumComment,
    JmAlbumCommentPage,
    JmAlbumDetail,
    JmApiClient,
    JmApiResp,
    JmCategoryPage,
    JmcomicText,
    JmDailyCheckinResp,
    JmDownloader,
    JmMagicConstants,
    JmModuleConfig,
    JmOption,
    JmPageContent,
    JmSearchPage,
    PackerUtil,
    find_metadata_files,
    get_jm_task_context,
    jm_logger,
    jm_task_context,
)

from jmcomic_ai.downloads import DownloadStartError

ENV_OPTION_PATH = "JM_OPTION_PATH"
ENV_LOG_PATH = "JM_LOG_PATH"
ENV_TASK_LOG_DIR = "JM_TASK_LOG_DIR"
DEFAULT_OPTION_PATH = Path.home() / ".jmcomic" / "option.yml"
DEFAULT_LOG_PATH = Path.home() / ".jmcomic-ai" / "jmcomic_ai.log"
DEFAULT_TASK_LOG_DIR = Path.home() / ".jmcomic-ai" / "logs"
GLOBAL_LOG_HANDLER_NAME = "jmcomic-ai-global-file"

# Shared friendly-vocabulary mappings for search and browsing.
ORDER_BY_MAP: dict[str, str] = {
    "latest": JmMagicConstants.ORDER_BY_LATEST,  # mr
    "likes": JmMagicConstants.ORDER_BY_LIKE,  # tf
    "views": JmMagicConstants.ORDER_BY_VIEW,  # mv
    "pictures": JmMagicConstants.ORDER_BY_PICTURE,  # mp
    "score": JmMagicConstants.ORDER_BY_SCORE,  # tr
    "comments": JmMagicConstants.ORDER_BY_COMMENT,  # md
}

SEARCH_ORDER_BY_MAP = {**ORDER_BY_MAP, "oldest": JmMagicConstants.ORDER_BY_OLD}

TIME_RANGE_MAP: dict[str, str] = {
    "all": JmMagicConstants.TIME_ALL,
    "day": JmMagicConstants.TIME_TODAY,
    "today": JmMagicConstants.TIME_TODAY,
    "week": JmMagicConstants.TIME_WEEK,
    "month": JmMagicConstants.TIME_MONTH,
}

# The favorites list has its own sort vocabulary upstream.
FAVORITE_ORDER_BY_MAP: dict[str, str] = {
    "favorite_time": JmMagicConstants.ORDER_FF_FAVORITE_TIME,  # mr
    "update_time": JmMagicConstants.ORDER_FF_UPDATE_TIME,  # mp
}


AUTH_EXPIRED_MESSAGE = "登录已失效，请重新登录或更新 auth.cookies 后再试。"


def _error_message(error: Exception) -> str:
    return AUTH_EXPIRED_MESSAGE if isinstance(error, AuthExpiredException) else str(error)


def _positive_id(value: str, name: str) -> str:
    if not value.isascii() or not value.isdecimal() or not value.strip("0"):
        raise ValueError(f"{name} must be a positive numeric ID")
    return value


def _album_id(value: str) -> str:
    return _positive_id(JmcomicText.parse_to_jm_id(value), "album_id")


def _require_page(page: int) -> None:
    if page < 1:
        raise ValueError("page must be greater than or equal to 1")


def _tool_result(method):
    """Keep MCP signatures intact and report upstream failures without returning raw responses."""
    @functools.wraps(method)
    def wrapped(self, *args, **kwargs):
        try:
            result = method(self, *args, **kwargs)
            self.logger.info("%s succeeded", method.__name__)
            return result
        except Exception as error:
            message = _error_message(error)
            self.logger.error("%s failed: %s", method.__name__, message)
            return {"status": "error", "message": message, "error": message}

    return wrapped


def _serialize_download_result(result: Any) -> dict[str, Any]:
    """Convert jmcomic 2.7.4 download metadata into MCP-safe values."""
    manifest = result.manifest

    def serialize_path(path: str | Path) -> str:
        return str(Path(path).expanduser().resolve())

    return {
        "download_path": serialize_path(result.detail.save_path),
        "duration": result.duration,
        "image_paths": [serialize_path(path) for path in manifest.image_filepath_list],
        "export_files": {
            str(suffix): [serialize_path(path) for path in paths]
            for suffix, paths in manifest.export_filepath_dict.items()
        },
    }


def _get_record_task_context(record: logging.LogRecord) -> Mapping[str, Any]:
    """Read JM task context from a record, falling back to the current context."""
    context = getattr(record, "jm_task_context", None)
    if isinstance(context, Mapping):
        return context
    return dict(get_jm_task_context())


def _managed_loggers() -> tuple[logging.Logger, ...]:
    """Return the process-wide loggers routed to the global service log file."""
    return (logging.getLogger(), logging.getLogger("jmcomic_ai"), jm_logger)


def _configure_logger_file_only(
    logger: logging.Logger,
    global_handler: logging.FileHandler,
) -> None:
    """Route a logger to files only while preserving per-task file handlers."""
    for handler in list(logger.handlers):
        if handler is global_handler:
            continue
        if not isinstance(handler, logging.FileHandler) or handler.get_name() == GLOBAL_LOG_HANDLER_NAME:
            logger.removeHandler(handler)
            if handler.get_name() == GLOBAL_LOG_HANDLER_NAME:
                handler.close()

    if global_handler not in logger.handlers:
        logger.addHandler(global_handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


def _find_global_file_handler(log_path: Path) -> logging.FileHandler | None:
    """Return an existing global file handler for log_path across managed loggers."""
    for logger in _managed_loggers():
        for handler in logger.handlers:
            if (
                isinstance(handler, logging.FileHandler)
                and handler.get_name() == GLOBAL_LOG_HANDLER_NAME
                and Path(handler.baseFilename).resolve() == log_path
            ):
                return handler
    return None


def _get_global_file_handler(log_path: Path) -> logging.FileHandler:
    """Reuse one process-wide file handler across all managed logger namespaces."""
    existing = _find_global_file_handler(log_path)
    if existing is not None:
        return existing

    log_path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(log_path, encoding="utf-8")
    handler.set_name(GLOBAL_LOG_HANDLER_NAME)
    handler.setFormatter(logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s"))
    return handler


class _TaskLogFilter(logging.Filter):
    """Keep only records emitted by one MCP download task."""

    def __init__(self, task_id: str) -> None:
        super().__init__()
        self.task_id = task_id

    def filter(self, record: logging.LogRecord) -> bool:
        context = _get_record_task_context(record)
        if context.get("task_id") != self.task_id:
            return False

        fields = [f"task_id={self.task_id}"]
        mcp_tool = context.get("mcp_tool")
        download_type = context.get("download_type")
        jm_id = context.get("jm_id")
        if mcp_tool is not None:
            fields.append(f"mcp_tool={mcp_tool}")
        if download_type is not None and jm_id is not None:
            fields.append(f"{download_type}={jm_id}")
        elif download_type is not None:
            fields.append(f"download_type={download_type}")
        elif jm_id is not None:
            fields.append(f"jm_id={jm_id}")
        record.jm_task_context_text = "; ".join(fields)
        return True


class ProgressSink(Protocol):
    """Transport-agnostic synchronous progress receiver for download operations."""

    def info(self, message: str) -> None: ...

    def report_progress(self, progress: int, total: int) -> None: ...


def _atomic_pack_option(data: dict[str, Any], path: Path) -> None:
    """Atomically persist YAML option dict via sibling temp file + os.replace."""
    import threading

    path.parent.mkdir(parents=True, exist_ok=True)
    suffix = path.suffix if path.suffix.lower() in (".yml", ".yaml", ".json") else ".yml"
    tmp_path = path.parent / f".{path.stem}.{os.getpid()}.{threading.get_ident()}.tmp{suffix}"
    try:
        PackerUtil.pack(data, str(tmp_path))
        if os.name != "nt":
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


class _ProgressDownloaderBase(JmDownloader):  # type: ignore[misc, valid-type]
    """Shared base downloader forwarding progress events to a synchronous ProgressSink."""

    def __init__(
        self,
        option: Any,
        progress: ProgressSink | None,
        service_logger: logging.Logger,
        threading_mod: Any,
    ) -> None:
        super().__init__(option)
        self.progress_sink = progress
        self.service_logger = service_logger
        self.threading_mod = threading_mod

    def _emit_info(self, msg: str, error_msg_prefix: str) -> None:
        if self.progress_sink is not None:
            try:
                self.progress_sink.info(msg)
            except Exception as e:
                self.service_logger.warning(f"{error_msg_prefix}: {e}")

    def _emit_progress(self, current: int, total: int, error_msg_prefix: str) -> None:
        if self.progress_sink is not None and total > 0:
            try:
                self.progress_sink.report_progress(current, total)
            except Exception as e:
                self.service_logger.warning(f"{error_msg_prefix}: {e}")


class AlbumProgressDownloader(_ProgressDownloaderBase):
    def __init__(
        self,
        option: Any,
        progress: ProgressSink | None,
        service_logger: logging.Logger,
        threading_mod: Any,
    ) -> None:
        super().__init__(option, progress, service_logger, threading_mod)
        self.photo_progress: dict[Any, dict[str, int]] = {}  # {photo_id: {"current": 0, "total": 0}}
        self.lock = self.threading_mod.Lock()

    def before_album(self, album: Any) -> None:
        super().before_album(album)
        album_dict = {
            "id": str(album.album_id),
            "title": str(album.name),
            "author": str(album.author),
            "chapter_count": len(album),
            "tags": album.tags,
        }
        msg = f"📚 Album Info: {json.dumps(album_dict, ensure_ascii=False)}"
        self.service_logger.info(msg)
        self._emit_info(msg, "Failed to report album info")

    def after_album(self, album: Any) -> None:
        super().after_album(album)
        msg = f"✅ Album download completed: {album.name}"
        self.service_logger.info(msg)
        self._emit_info(msg, "Failed to report album completion")

    def before_photo(self, photo: Any) -> None:
        super().before_photo(photo)
        with self.lock:
            self.photo_progress[photo.photo_id] = {"current": 0, "total": len(photo)}
        msg = f"📖 Starting chapter: {photo.photo_id} - {photo.name} ({len(photo)} pages)"
        self.service_logger.info(msg)
        self._emit_info(msg, "Failed to report chapter start")

    def after_image(self, image: Any, img_save_path: str) -> None:
        super().after_image(image, img_save_path)
        photo_id = image.from_photo.photo_id
        current = 0
        total = 0

        with self.lock:
            if photo_id in self.photo_progress:
                self.photo_progress[photo_id]["current"] += 1
                current = self.photo_progress[photo_id]["current"]
                total = self.photo_progress[photo_id]["total"]

        if total > 0:
            msg = f"Chapter {photo_id}: {current}/{total}"
            self.service_logger.info(msg)
            self._emit_info(msg, "Failed to report image progress")


class PhotoProgressDownloader(_ProgressDownloaderBase):
    def __init__(
        self,
        option: Any,
        progress: ProgressSink | None,
        service_logger: logging.Logger,
        threading_mod: Any,
    ) -> None:
        super().__init__(option, progress, service_logger, threading_mod)
        self.current = 0
        self.total = 0
        self.lock = self.threading_mod.Lock()

    def before_photo(self, photo: Any) -> None:
        super().before_photo(photo)
        self.total = len(photo)

        photo_dict = {
            "id": str(photo.photo_id),
            "name": str(photo.name),
            "total_pages": self.total,
        }
        msg = f"📖 Photo Info: {json.dumps(photo_dict, ensure_ascii=False)}"
        self.service_logger.info(msg)
        self._emit_info(msg, "Failed to report photo info")

    def after_photo(self, photo: Any) -> None:
        super().after_photo(photo)
        msg = f"✅ Photo download completed: {photo.name} ({self.current} images)"
        self.service_logger.info(msg)
        self._emit_info(msg, "Failed to report photo completion")

    def after_image(self, image: Any, img_save_path: str) -> None:
        super().after_image(image, img_save_path)
        with self.lock:
            self.current += 1
            current = self.current
            total = self.total

        if total > 0:
            percentage = int((current / total) * 100)
            msg = f"Downloading: {percentage}% ({current}/{total})"
        else:
            msg = f"Downloading: {current} images downloaded"

        self.service_logger.info(msg)
        self._emit_info(msg, "Failed to report download progress")
        self._emit_progress(current, total, "Failed to report numeric progress")


def _build_progress_downloaders(
    progress: ProgressSink | None,
    service_logger: logging.Logger,
    threading_mod: Any,
) -> tuple[Any, Any]:
    """
    构建 album 级与 photo 级两个带进度上报的 JmDownloader 工厂（通过 functools.partial 预绑定参数）。

    [not a tool]
    """
    return (
        functools.partial(
            AlbumProgressDownloader, progress=progress, service_logger=service_logger, threading_mod=threading_mod
        ),
        functools.partial(
            PhotoProgressDownloader, progress=progress, service_logger=service_logger, threading_mod=threading_mod
        ),
    )


def resolve_option_path(cli_path: str | None = None, logger: logging.Logger | None = None) -> Path:
    """
    Resolve jmcomic option path with priority: CLI > Environment Variable > Default.

    This function determines the configuration file path using a three-tier resolution strategy:
    1. CLI argument (highest priority)
    2. Environment variable (JM_OPTION_PATH)
    3. Default path (~/.jmcomic/option.yml)

    Args:
        cli_path: Optional path provided via CLI argument. If specified, this takes highest priority.
        logger: Optional logger instance for logging resolution steps. If None, uses default logger.

    Returns:
        Resolved absolute Path to the option file.

    Examples:
        >>> # Use default path
        >>> path = resolve_option_path()
        >>> # Use CLI-provided path
        >>> path = resolve_option_path("/custom/path/option.yml")
        >>> # Use with custom logger
        >>> path = resolve_option_path(logger=my_logger)
    """
    if logger is None:
        logger = logging.getLogger("jmcomic_ai")

    # 1. CLI Argument
    if cli_path:
        path = Path(cli_path).resolve()
        logger.info(f"Found via [CLI argument] -> {path}")
        return path

    # 2. Environment Variable
    env_path = os.getenv(ENV_OPTION_PATH)
    if env_path:
        path = Path(env_path).resolve()
        logger.info(f"Found via [Environment variable: {ENV_OPTION_PATH}] -> {path}")
        return path

    # 3. Default Path
    logger.info(f"Using [Default path] -> {DEFAULT_OPTION_PATH}")
    return DEFAULT_OPTION_PATH


def _construct_option_safely(
    option_dict: dict[str, Any],
    *,
    option_cls: type[JmOption] | None = None,
) -> JmOption:
    """Construct JmOption without pretty-log stdout takeover or download_progress side effects."""
    sanitized = copy.deepcopy(option_dict)
    raw_log = sanitized.get("log")
    prev_log_flag = JmModuleConfig.FLAG_ENABLE_JM_LOG
    target_cls = option_cls or JmModuleConfig.option_class()
    try:
        if raw_log == "pretty":
            sanitized["log"] = True
            JmModuleConfig.FLAG_ENABLE_JM_LOG = True
        elif raw_log is True:
            JmModuleConfig.FLAG_ENABLE_JM_LOG = True
        elif raw_log is False:
            JmModuleConfig.FLAG_ENABLE_JM_LOG = False
        with jm_task_context(cli_json_mode=True):
            return target_cls.construct(sanitized)
    except BaseException:
        JmModuleConfig.FLAG_ENABLE_JM_LOG = prev_log_flag
        raise


def _load_option_file_safely(filepath: str) -> JmOption:
    """Load option file without invoking enable_pretty_log() or download_progress."""
    raw_option, _ = PackerUtil.unpack(filepath)
    if not isinstance(raw_option, dict):
        raise ValueError("Option file must contain a mapping")
    raw_option.setdefault("filepath", filepath)
    return _construct_option_safely(raw_option)


class JmcomicService:
    def __init__(
        self,
        option_path: str | None = None,
        task_log_dir: str | None = None,
        log_path: str | None = None,
    ):
        self._owns_log_handler = self._setup_logging(log_path)
        try:
            self.option_path = resolve_option_path(option_path, self.logger)
            self.task_log_dir = (
                Path(task_log_dir or os.getenv(ENV_TASK_LOG_DIR) or DEFAULT_TASK_LOG_DIR).expanduser().resolve()
            )
            self._session_auth: dict[str, Any] | None = None
            self.option = self._load_option()
            self._client: AbstractJmClient | None = None
            self._ensure_init()
            from jmcomic_ai.downloads import DownloadTasks

            self._downloads = DownloadTasks(self)
        except BaseException:
            self.close()
            raise

    def _enforce_file_only_logging(self) -> None:
        log_path = getattr(self, "log_path", None)
        if log_path is not None:
            global_handler = _get_global_file_handler(log_path)
            _configure_logger_file_only(jm_logger, global_handler)

    def _load_option(self) -> JmOption:
        self.logger.info(f"Loading jmcomic option from: {self.option_path}")
        if not self.option_path.exists():
            self.logger.warning(f"Option file NOT found. Generating default at: {self.option_path}")
            # Generate default if not exists
            self.option_path.parent.mkdir(parents=True, exist_ok=True)
            with jm_task_context(cli_json_mode=True):
                default_option: JmOption = JmModuleConfig.option_class().default()
            default_option.to_file(str(self.option_path))
            self._enforce_file_only_logging()
            self.logger.info("Default option generated and loaded.")
            return default_option

        try:
            option: JmOption = _load_option_file_safely(str(self.option_path))
        except DownloadCancelledException:
            self._enforce_file_only_logging()
            raise
        except Exception as error:
            self._enforce_file_only_logging()
            # Configuration parsing and initialization are separate from download
            # execution. Expose a stable CLI/MCP error without copying YAML
            # snippets (which can contain credentials) into results or logs.
            error_type = type(error).__name__
            self.logger.warning("Could not load option (%s)", error_type)
            raise ValueError(f"Could not load option file ({error_type}); check its format and settings") from error
        # Normalize legacy transports before client creation (including the old underscore spelling).
        postman = option.client.postman
        legacy_types = {"requests": "curl_cffi", "requests-session": "curl_cffi_session", "requests_session": "curl_cffi_session"}
        if postman.type in legacy_types:
            postman.type = legacy_types[postman.type]
        self._enforce_file_only_logging()
        self.logger.info("Option loaded successfully.")
        return option

    def _ensure_init(self):
        """Ensure necessary initialization"""
        pass

    def _ensure_option_auth_login(self) -> None:
        """Lazily authenticate via top-level option.auth when username and password are set."""
        if getattr(self, "_session_auth", None):
            return
        option = getattr(self, "option", None)
        if option is None:
            return
        auth = getattr(option, "auth", None)
        if auth is not None and auth.get("username") and auth.get("password"):
            option.login_with_option_auth()

    @property
    def client(self) -> AbstractJmClient:
        """Build the network client on first use, avoiding eager client setup (initialization plugins retain their own behavior)."""
        if self._client is None:
            self._ensure_option_auth_login()
            self._client = self.option.build_jm_client()
            session_auth = getattr(self, "_session_auth", None)
            if session_auth:
                self._client._username = session_auth["username"]
        return self._client

    @client.setter
    def client(self, value: AbstractJmClient | None) -> None:
        self._client = value

    def _setup_logging(self, log_path: str | None = None) -> bool:
        """Route jmcomic and jmcomic_ai logs to one global file only."""
        self.log_path = Path(log_path or os.getenv(ENV_LOG_PATH) or DEFAULT_LOG_PATH).expanduser().resolve()
        self.logger = logging.getLogger("jmcomic_ai")
        created_new = _find_global_file_handler(self.log_path) is None
        global_handler = _get_global_file_handler(self.log_path)
        for logger in _managed_loggers():
            _configure_logger_file_only(logger, global_handler)
        self.logger.info(f"Logging initialized: path={self.log_path}")
        return created_new

    def close(self) -> None:
        """Detach and close the global log file handler owned by this service.

        [not a tool]
        """
        if not getattr(self, "_owns_log_handler", False):
            return
        log_path = getattr(self, "log_path", None)
        if log_path is None:
            return
        resolved = Path(log_path).resolve()
        closed: set[int] = set()
        for logger in _managed_loggers():
            for handler in list(logger.handlers):
                if (
                    isinstance(handler, logging.FileHandler)
                    and handler.get_name() == GLOBAL_LOG_HANDLER_NAME
                    and Path(handler.baseFilename).resolve() == resolved
                ):
                    logger.removeHandler(handler)
                    if id(handler) not in closed:
                        handler.close()
                        closed.add(id(handler))
        self._owns_log_handler = False

    def __enter__(self) -> "JmcomicService":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    @contextmanager
    def _download_task_log(self, tool_name: str, jm_id: str, task_id: str | None = None) -> Iterator[tuple[str, Path]]:
        """Create and route logs for one MCP download tool invocation."""
        safe_jm_id = "".join(char for char in str(jm_id) if char.isalnum() or char in "-_")[:48] or "unknown"
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        filename = f"{task_id}.log" if task_id else None
        task_id = task_id or f"{tool_name}-{safe_jm_id}-{uuid4().hex[:8]}"

        self.task_log_dir.mkdir(parents=True, exist_ok=True)
        log_path = self.task_log_dir / (filename or f"{timestamp}-{task_id}.log")
        handler = logging.FileHandler(log_path, encoding="utf-8")
        handler.addFilter(_TaskLogFilter(task_id))
        handler.setFormatter(
            logging.Formatter(
                "[%(asctime)s] [%(threadName)s] [%(levelname)s] [%(jm_task_context_text)s] %(name)s: %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )

        self.logger.addHandler(handler)
        jm_logger.addHandler(handler)
        try:
            with jm_task_context(task_id=task_id, mcp_tool=tool_name):
                self.logger.info(f"Task started: tool={tool_name}, jm_id={jm_id}")
                try:
                    yield task_id, log_path
                finally:
                    self.logger.info(f"Task finished: tool={tool_name}, jm_id={jm_id}")
        finally:
            self.logger.removeHandler(handler)
            jm_logger.removeHandler(handler)
            handler.close()

    def reload_option(self):
        """
        [not a tool]
        """
        self.option = self._load_option()
        self.client = None
        if self._session_auth:
            self._apply_session_auth(self._session_auth)

    def _apply_session_auth(self, session: dict[str, Any]) -> None:
        self.option.update_auth(
            cookies=session["cookies"], user_id=session["user_id"], jwt_token=session["jwt_token"]
        )

    def update_option(self, option_updates: dict[str, Any]) -> str:
        """
        更新 JMComic 配置并保存到文件。

        重要提示：此工具仅执行有限的验证。
        在调用此工具之前，建议先查看以下资源了解 JmOption 语法：
        - `jmcomic://option/schema`: 参数类型和结构约束。
        - `jmcomic://option/reference`: 字段详细说明和示例。

        参数:
            option_updates: 要合并的配置更新字典。
                           支持对 auth、client、download、dir_rule、plugins 等进行嵌套更新。

        返回:
            包含文件路径的成功消息，或错误消息。

        示例:
            option_updates = {
                "client": {"impl": "api"},
                "download": {"threading": {"image": 50}}
            }
        """
        try:
            # 1. 获取当前配置（对已持久化的 auth 字段保留原始 ${ENV} 占位符与已保存登录态）
            current_option = copy.deepcopy(self.option.deconstruct())
            persisted_auth: dict[str, Any] | None = None
            if self.option_path.exists():
                try:
                    persisted_raw, _ = PackerUtil.unpack(str(self.option_path))
                except Exception:
                    persisted_raw = None
                if isinstance(persisted_raw, dict):
                    if isinstance(persisted_raw.get("auth"), dict):
                        persisted_auth = copy.deepcopy(persisted_raw["auth"])
                        current_option["auth"] = copy.deepcopy(persisted_auth)
                    if persisted_raw.get("log") == "pretty":
                        current_option["log"] = "pretty"

            # 2. 合并配置（支持通过 None 显式删键；切账号或改凭据时清掉旧会话态防串号/短路）
            auth_update = option_updates.get("auth") if isinstance(option_updates.get("auth"), dict) else None
            merged_option = JmOption.merge_default_dict(copy.deepcopy(option_updates), current_option)
            if isinstance(merged_option.get("auth"), dict):
                merged_auth = {k: v for k, v in merged_option["auth"].items() if v is not None}
                if auth_update is not None:
                    creds_changed = (
                        ("username" in auth_update and auth_update["username"] != (persisted_auth or {}).get("username"))
                        or ("password" in auth_update and auth_update["password"] != (persisted_auth or {}).get("password"))
                    )
                    if creds_changed:
                        for session_key in ("cookies", "user_id", "jwt_token"):
                            if session_key not in auth_update:
                                merged_auth.pop(session_key, None)
                merged_option["auth"] = merged_auth

            # 3. 验证配置（使用副本避免 construct 提前将 ${ENV} 展开为明文或置空，并屏蔽 pretty/progress 副作用）
            new_option = _construct_option_safely(merged_option, option_cls=JmOption)

            # 4. 原子保存到文件（完整保留磁盘或显式写入的 auth 字段；纯内存 _session_auth 仍不会误落盘）
            to_save = new_option.deconstruct()
            if isinstance(merged_option.get("auth"), dict):
                to_save["auth"] = copy.deepcopy(merged_option["auth"])
            if merged_option.get("log") == "pretty":
                to_save["log"] = "pretty"
            _atomic_pack_option(to_save, self.option_path)

            # 5. 更新内存中的 option（显式修改 auth 时清理旧 MCP 临时登录态，否则保留）
            if "auth" in option_updates:
                self._session_auth = None
            self.reload_option()

            self.logger.info("option updated successfully")
            return f"option updated and saved to {self.option_path}"

        except Exception as e:
            self._enforce_file_only_logging()
            self.logger.error(f"option update failed: {str(e)}")
            return f"option update failed: {str(e)}"

    def get_client(self) -> AbstractJmClient:
        """
        [not a tool]
        """
        return self.client

    # --- Data Conversion Helper Methods ---

    def _parse_search_page(self, page: JmPageContent) -> dict[str, Any]:
        """Parse JmSearchPage/JmCategoryPage content to dictionary"""
        albums = []

        # 使用 jmcomic 提供的原始 content 获取完整信息
        for album_id, ainfo in page.content:
            album_id = str(album_id)
            album_dict = {
                "id": album_id,
                "title": str(ainfo.get("name", "")),
                "tags": ainfo.get("tags", []),
                "cover_url": JmcomicText.get_album_cover_url(album_id),
            }
            # 如果有 likes 信息,也添加进去
            if "likes" in ainfo:
                album_dict["likes"] = ainfo["likes"]

            albums.append(album_dict)

        result: dict[str, Any] = {
            "albums": albums,
            "total_count": int(page.total),
            "page": page.page_number,
        }
        if page.has_next_page is not None:
            result["has_next_page"] = page.has_next_page
        return result

    def _parse_album_detail(self, album: JmAlbumDetail) -> dict[str, Any]:
        """Convert JmAlbumDetail object to dictionary"""
        # Strictly use object attributes as defined in JmAlbumDetail source
        return {
            "id": str(album.album_id),
            "title": str(album.name),
            "author": str(album.author),
            "likes": album.likes,
            "is_favorite": album.is_favorite,
            "liked": album.liked,
            "views": album.views,
            "tags": album.tags,
            "actors": album.actors,
            "description": str(album.description),
            "chapter_count": len(album),
            "page_count": album.page_count,
            "publish_time": str(album.pub_date),
            "chapters": [
                {"id": str(pid), "index": int(index), "title": str(title)} for pid, index, title in album.episode_list
            ],
            "related_albums": [
                {"id": str(item["id"]), "title": str(item["name"]), "author": str(item.get("author", ""))}
                for item in album.related_list or []
            ],
            "update_time": str(album.update_date),
            "cover_url": JmcomicText.get_album_cover_url(album.album_id),
        }

    def _parse_album_comment(self, comment: JmAlbumComment) -> dict[str, Any]:
        """Convert one album comment and its nested replies to a dictionary."""
        return {
            "comment_id": str(comment.comment_id) if comment.comment_id is not None else None,
            "album_id": str(comment.album_id) if comment.album_id is not None else None,
            "user_id": str(comment.user_id) if comment.user_id is not None else None,
            "parent_comment_id": (str(comment.parent_comment_id) if comment.parent_comment_id is not None else None),
            "content": str(comment.content or ""),
            "username": str(comment.username or ""),
            "nickname": str(comment.nickname or ""),
            "is_spoiler": bool(comment.is_spoiler),
            "created_at": comment.created_at,
            "likes": comment.likes,
            "replies": [self._parse_album_comment(reply) for reply in comment.replies],
        }

    def _parse_album_comment_page(
        self,
        album_id: str,
        page_number: int,
        comment_page: JmAlbumCommentPage,
    ) -> dict[str, Any]:
        """Convert an album comment page to the stable MCP response shape."""
        return {
            "album_id": str(album_id),
            "page": comment_page.page_number if comment_page.page_number is not None else page_number,
            "page_size": comment_page.page_size,
            "total": comment_page.total,
            "page_count": comment_page.page_count,
            "comment_count": comment_page.comment_count,
            "comments": [self._parse_album_comment(comment) for comment in comment_page],
        }

    # --- Business Methods ---

    def search_album(
        self,
        keyword: str,
        page: int = 1,
        main_tag: int = 0,
        order_by: str = "latest",
        time_range: str = "all",
        category: str = "all",
        year: int | None = None,
        month: int | None = None,
    ) -> dict[str, Any]:
        """
        搜索本子，支持高级过滤选项。

        参数:
            keyword: 搜索关键词（支持本子ID、标题、作者、标签等）。
            page: 页码，从1开始（默认值：1）。
            main_tag: 搜索范围 - 0 (站内), 1 (作品), 2 (作者), 3 (标签), 4 (角色)（默认值：0）。
            order_by: 排序方式。可选值：
                - "oldest": 最旧优先（仅 API 搜索生效）
                - "latest": 最新更新
                - "likes": 最多点赞
                - "views": 最多观看
                - "pictures": 最多图片
                - "score": 评分最高
                - "comments": 评论最多
                （默认值："latest"）。
            time_range: 时间过滤，与 browse_albums 词汇一致。可选值：
                - "all": 全部时间
                - "day" 或 "today": 今天
                - "week": 本周
                - "month": 本月
                （默认值："all"）。
            category: 网页端分类，默认全部。移动端忽略分类和旧 time_range。
            year: 年份，网页端指定后启用年月过滤。
            month: 月份（1–12），网页端需同时指定 year。

        返回:
            包含以下内容的字典：
                - albums: 本子信息列表。
                - total_count: 结果总数。
                - error: 如果 order_by / time_range 参数无效，则包含错误信息（可选）。
        """
        error = None
        if page < 1:
            error = "page must be greater than or equal to 1"
        elif year is not None and not 1 <= year <= 9999:
            error = "year must be between 1 and 9999"
        elif month is not None and not 1 <= month <= 12:
            error = "month must be between 1 and 12"
        if error:
            return {"albums": [], "total_count": 0, "page": page, "error": error}

        order_value = SEARCH_ORDER_BY_MAP.get(order_by.lower())
        time_value = TIME_RANGE_MAP.get(time_range.lower())

        if order_value is None:
            valid_orders = ", ".join(SEARCH_ORDER_BY_MAP)
            error_msg = f"Invalid order_by: {order_by}. Valid options: {valid_orders}"
            self.logger.error(error_msg)
            return {"albums": [], "total_count": 0, "page": page, "error": error_msg}

        if time_value is None:
            valid_times = ", ".join(TIME_RANGE_MAP.keys())
            error_msg = f"Invalid time_range: {time_range}. Valid options: {valid_times}"
            self.logger.error(error_msg)
            return {"albums": [], "total_count": 0, "page": page, "error": error_msg}

        # Call core search method
        search_page: JmSearchPage = self.get_client().search(
            keyword,
            page=page,
            main_tag=main_tag,
            order_by=order_value,
            time=time_value,
            category=JmMagicConstants.CATEGORY_ALL if category == "all" else category,
            sub_category=None,
            year=year,
            month=month,
        )

        self.logger.info(f"Search finished: keyword={keyword}, results={len(search_page)}")
        return self._parse_search_page(search_page)

    def browse_albums(
        self, category: str = "all", time_range: str = "all", order_by: str = "latest", page: int = 1,
        sub_category: str | None = None,
    ) -> dict[str, Any]:
        """
        浏览、过滤、排行本子，支持灵活的分类、时间范围和排序选项。

        该工具结合了分类浏览和排行榜功能，支持：
        - 浏览特定分类（同人、韩漫等）。
        - 按时间范围过滤（今天、本周、本月、全部）。
        - 按不同标准排序（点赞、观看、最新、图片数、评分、评论数）。

        参数:
            category: 分类过滤器。可选值：
                - "all" 或 "0": 全部分类
                - "doujin": 同人
                - "single": 单本
                - "short": 短篇
                - "hanman": 韩漫
                - "meiman": 美漫
                - "another_cosplay": Cosplay（API）
                - "doujin_cosplay": 旧分类，建议改用 another_cosplay
                - "3D": 3D
                - "another": 其他
                - "english_site": 旧分类，英文站请用 meiman
                (默认值: "all")

            sub_category: 副分类，需搭配主分类使用，如 another + cosplay、doujin + CG、single + youth。
            time_range: 时间范围过滤器。可选值：
                - "all": 全部时间
                - "day" 或 "today": 今天
                - "week": 本周
                - "month": 本月
                (默认值: "all")

            order_by: 排序方式。可选值：
                - "latest": 最新更新
                - "likes": 最多点赞
                - "views": 最多观看
                - "pictures": 最多图片
                - "score": 评分最高
                - "comments": 评论最多
                (默认值: "latest")

            page: 页码，从1开始（默认值: 1）

        返回:
            包含以下内容的字典：
                - albums: 本子简要信息列表 (id, title, tags, cover_url)
                - total_count: 结果总数
                - error: 如果参数无效，则包含错误信息（可选）

            注意：该 API 不包含详细统计数据（点赞/观看/作者）。
                  请使用 get_album_detail() 获取特定本子的完整信息。

        示例:
            # 1. 获取本月点赞排行 (月榜)
            browse_albums(time_range="month", order_by="likes")

            # 2. 浏览同人志分类 (最新)
            browse_albums(category="doujin", order_by="latest")

            # 3. 浏览本周热门韩漫 (特定分类排行榜)
            browse_albums(category="hanman", time_range="week", order_by="views")
        """
        if page < 1:
            return {"albums": [], "page": page, "total_count": 0, "error": "page must be greater than or equal to 1"}

        # Category mapping
        category_map = {
            "all": JmMagicConstants.CATEGORY_ALL,
            "0": JmMagicConstants.CATEGORY_ALL,
            "doujin": JmMagicConstants.CATEGORY_DOUJIN,
            "single": JmMagicConstants.CATEGORY_SINGLE,
            "short": JmMagicConstants.CATEGORY_SHORT,
            "hanman": JmMagicConstants.CATEGORY_HANMAN,
            "meiman": JmMagicConstants.CATEGORY_MEIMAN,
            "another_cosplay": JmMagicConstants.CATEGORY_ANOTHER_COSPLAY,
            "doujin_cosplay": JmMagicConstants.CATEGORY_DOUJIN_COSPLAY,
            "3d": JmMagicConstants.CATEGORY_3D,
            "another": JmMagicConstants.CATEGORY_ANOTHER,
            "english_site": JmMagicConstants.CATEGORY_ENGLISH_SITE,
        }

        # Validate and map parameters (time_range / order_by use shared maps)
        category_value = category_map.get(category.lower())
        time_value = TIME_RANGE_MAP.get(time_range.lower())
        order_value = ORDER_BY_MAP.get(order_by.lower())

        if category_value is None:
            valid_categories = ", ".join(category_map.keys())
            error_msg = f"Invalid category: {category}. Valid options: {valid_categories}"
            self.logger.error(error_msg)
            return {"albums": [], "total_count": 0, "page": page, "error": error_msg}

        if time_value is None:
            valid_times = ", ".join(TIME_RANGE_MAP.keys())
            error_msg = f"Invalid time_range: {time_range}. Valid options: {valid_times}"
            self.logger.error(error_msg)
            return {"albums": [], "total_count": 0, "page": page, "error": error_msg}

        if order_value is None:
            valid_orders = ", ".join(ORDER_BY_MAP.keys())
            error_msg = f"Invalid order_by: {order_by}. Valid options: {valid_orders}"
            self.logger.error(error_msg)
            return {"albums": [], "total_count": 0, "page": page, "error": error_msg}

        # Call unified categories_filter API
        search_page: JmCategoryPage = self.get_client().categories_filter(
            page=page,
            time=time_value,
            category=category_value,
            order_by=order_value,
            sub_category=sub_category,
        )

        self.logger.info(
            f"Browse albums: category={category}, time_range={time_range}, "
            f"order_by={order_by}, page={page}, results={len(search_page)}"
        )

        return self._parse_search_page(search_page)

    async def plan_download(
        self,
        ids: list[str],
        kind: str = "album",
        album_workers: int | None = None,
        photo_workers: int | None = None,
        image_workers: int | None = None,
        export_formats: list[str] | None = None,
        include_details: bool = False,
    ) -> dict[str, Any]:
        """下载前预览：规范化/去重 ID、输出根目录和全批并发上限，不下载图片。

        kind 为 album 或 photo；export_formats 可选 zip/pdf/long_img。
        album_workers 仅限制本子数（默认3）；photo_workers 限制全批章节数，image_workers 限制全批图片数，
        后两项默认沿用 download.threading.photo/image。参数沿用 jmcomic JmSyncRuntime 命名。
        默认不请求漫画元数据或图片；配置的初始化插件仍按自身行为运行。include_details=True 联网读取标题、页数及章节 ID，便于选择部分章节，
        单项失败记入 details，不中断其它项。目录仅为根目录，不估算文件大小或下载耗时。
        PDF 缺少 img2pdf 时返回可操作错误，不自动安装依赖。
        """
        try:
            plan = self._downloads.plan(ids, kind, album_workers, photo_workers, image_workers, export_formats)
            details = []
            if include_details:
                semaphore = asyncio.Semaphore(plan["album_workers"] if kind == "album" else plan["photo_workers"])

                async def fetch(jm_id):
                    async with semaphore:
                        try:
                            if kind == "album":
                                detail = await asyncio.to_thread(self.get_album_detail, jm_id)
                            else:
                                photo = await asyncio.to_thread(self.get_client().get_photo_detail, jm_id)
                                detail = {"id": jm_id, "title": str(photo.name), "page_count": len(photo)}
                            return {"status": "success", **detail}
                        except Exception as error:
                            return {"id": jm_id, "status": "failed", "error": str(error)}

                details = await asyncio.gather(*(fetch(jm_id) for jm_id in plan["ids"]))
            failed_count = sum(detail["status"] == "failed" for detail in details)
            status = "success" if not failed_count else "failed" if failed_count == len(details) else "partial"
            return {"status": status, **plan, "details": details, "network_requested": include_details}
        except (ValueError, TypeError) as error:
            return {"status": "error", "error": str(error)}

    async def start_download(
        self,
        ids: list[str],
        kind: str = "album",
        album_workers: int | None = None,
        photo_workers: int | None = None,
        image_workers: int | None = None,
        export_formats: list[str] | None = None,
    ) -> dict[str, Any]:
        """立即启动后台批量下载并返回 task_id、log_path、report_path。

        ID/链接按首次出现顺序去重，kind=album/photo。
        album_workers 限制全批同时下载的本子数，默认3，仅适用 kind=album；
        photo_workers 限制全批同时下载的章节数（也控制 kind=photo 批次）；
        image_workers 限制全批同时下载的图片数。后两项默认沿用 download.threading.photo/image，
        不修改配置、不做隐藏截断；所有参数均为正整数，命名沿用 jmcomic JmSyncRuntime。
        全批共享图片/章节线程池；每个服务最多四批。export_formats 支持 zip/pdf/long_img，
        下载时直接生成并返回真实产物路径，无需二次 post_process，不修改持久配置。
        items 的 id 是请求编号，actual_id 是上游实际编号；不同时向用户说明两者。
        随后用 get_download_task 查询，用 cancel_download 协作取消。任务由当前 MCP 服务进程持有，
        客户端断开或服务关闭时会触发协作取消（Server shutting down）；报告可跨重启读取和重试。
        需要脱离会话独立后台运行时，请在终端使用 jmai download --background。
        """
        try:
            plan = self._downloads.plan(ids, kind, album_workers, photo_workers, image_workers, export_formats)
            return self._downloads.start(plan)
        except DownloadStartError as error:
            return error.state
        except (ValueError, TypeError, OSError) as error:
            return {"status": "error", "error": str(error)}

    def get_download_task(self, task_id: str) -> dict[str, Any]:
        """查询后台下载状态、已处理图片数及最终保序清单，或读取跨重启的任务报告。

        状态 queued/running/cancel_requested/cancelling 为进行中，success/partial/failed/cancelled/interrupted 为终态。
        items 的 success 表示整项完成；unfinished_ids 可用于 retry_download。
        completed_images 包括缓存命中，不等于网络传输数。结果清单在整批收尾后确定。
        """
        try:
            return self._downloads.get(task_id)
        except (ValueError, OSError) as error:
            return {"status": "error", "error": str(error)}

    def cancel_download(self, task_id: str) -> dict[str, Any]:
        """请求协作式取消共享任务目录中的后台下载，重复取消安全。

        返回 cancel_requested/cancelling 表示已发信号，必须继续查询到终态；进行中的 HTTP 请求会先结束。
        不删除已下载文件，最终结果保留完成项及 unfinished_ids，可用 retry_download 续下。
        """
        try:
            return self._downloads.cancel(task_id)
        except (ValueError, OSError) as error:
            return {"status": "error", "error": str(error)}

    async def retry_download(self, task_id: str) -> dict[str, Any]:
        """按原顺序为终态任务的未完成项创建新后台任务，保留原报告和任务 ID。

        沿用原下载种类、并发和导出格式；采用当前配置/账户，已有图片由上游缓存复用。
        不重复下载原任务已完成的本子；无未完成项或仍运行时返回 error。
        """
        try:
            previous = self._downloads.get(task_id)
            from jmcomic_ai.downloads import TERMINAL

            if previous["status"] not in TERMINAL or not previous["unfinished_ids"]:
                raise ValueError("Only a finished task with unfinished IDs can be retried")
            from jmcomic_ai.task_store import retry_parameters

            parameters = retry_parameters(previous)
            ids = parameters.pop("ids")
            return await self.start_download(ids, **parameters)
        except (ValueError, OSError) as error:
            return {"status": "error", "error": str(error)}

    async def download_batch(
        self,
        ids: list[str],
        kind: str = "album",
        album_workers: int | None = None,
        photo_workers: int | None = None,
        image_workers: int | None = None,
        export_formats: list[str] | None = None,
        progress: ProgressSink | None = None,
    ) -> dict[str, Any]:
        """有界批量下载并等待整批结果，支持 album/photo 和 zip/pdf/long_img 导出。

        并发参数沿用 jmcomic JmSyncRuntime：album_workers=同时下载本子数（默认3，kind=album专用），
        photo_workers=全批章节数，image_workers=全批图片数；后两项默认沿用 download.threading.photo/image。
        返回与 get_download_task 相同的结构：保序去重 items、unfinished_ids、failed_ids、
        真实图片/导出路径、task_id/log_path/report_path。部分失败返回 partial，全部失败 failed。
        items 的 id 保留请求编号，actual_id 是上游实际本子/章节编号；不同时向用户说明两者。
        适合短批次；需要提前拿到 task_id、轮询及主动取消时使用 start_download。
        支持注入进度回调；调用方断开时协作取消并等待工作线程退出。
        """
        try:
            plan = self._downloads.plan(ids, kind, album_workers, photo_workers, image_workers, export_formats)
            state = self._downloads.start(plan, progress)
            return await self._downloads.wait(state["task_id"])
        except DownloadStartError as error:
            return error.state
        except (ValueError, TypeError, OSError) as error:
            return {"status": "error", "error": str(error)}

    async def download_album(self, album_id: str, progress: ProgressSink | None = None) -> dict[str, Any]:
        """
        在后台下载整个本子。

        这是一个阻塞操作，会等待下载完成后返回。
        下载进度会通过日志和进度回调（如果可用）实时报告。

        参数:
            album_id: 要下载的本子 ID (例如 "123456")

        返回:
            包含以下内容的字典：
                - status: "success" 或 "failed"
                - album_id: 本子 ID
                - title: 本子标题
                - download_path: 下载目录的绝对路径
                - duration: 下载调用总耗时（秒）
                - image_paths: 实际下载或命中缓存的图片绝对路径
                - export_files: 下载插件生成的文件路径，按扩展名分组
                - task_id: 本次下载调用的任务 ID
                - log_path: 本次调用专属日志文件的绝对路径
                - error: 如果失败则包含错误信息
        """
        import threading

        with self._download_task_log("download-album", album_id) as (task_id, log_path):
            album = None
            download_metadata: dict[str, Any] = {
                "download_path": "",
                "duration": None,
                "image_paths": [],
                "export_files": {},
            }
            try:
                album_downloader, _ = _build_progress_downloaders(progress, self.logger, threading)

                def _blocking_download():
                    self.logger.info(f"Starting blocking download for album {album_id}")
                    result = self.option.download_album(album_id, downloader=album_downloader)
                    self.logger.info(f"Download completed for album {album_id}")
                    return result

                result = await asyncio.to_thread(_blocking_download)
                album = result.detail
                download_metadata = _serialize_download_result(result)
                status = "success"
                error_msg = None
            except Exception as e:
                status = "failed"
                error_msg = str(e)
                self.logger.exception(f"Download failed for album {album_id}")

            return {
                "status": status,
                "album_id": album_id,
                "title": str(album.name) if album is not None else "",
                **download_metadata,
                "task_id": task_id,
                "log_path": str(log_path),
                "error": error_msg,
            }

    async def download_photo(self, photo_id: str, progress: ProgressSink | None = None) -> dict[str, Any]:
        """
        下载本子中的特定章节。

        参数:
            photo_id: 要下载的章节 ID (例如 "123456")

        返回:
            包含以下内容的字典：
                - status: "success" 或 "failed"
                - photo_id: 章节 ID
                - image_count: 下载的图片数量
                - download_path: 下载目录的绝对路径
                - duration: 下载调用总耗时（秒）
                - image_paths: 实际下载或命中缓存的图片绝对路径
                - export_files: 下载插件生成的文件路径，按扩展名分组
                - task_id: 本次下载调用的任务 ID
                - log_path: 本次调用专属日志文件的绝对路径
                - error: 如果失败则包含错误信息
        """
        import threading

        with self._download_task_log("download-photo", photo_id) as (task_id, log_path):
            download_metadata: dict[str, Any] = {
                "download_path": "",
                "duration": None,
                "image_paths": [],
                "export_files": {},
            }
            try:
                _, photo_downloader = _build_progress_downloaders(progress, self.logger, threading)

                def _blocking_download():
                    self.logger.info(f"Starting download for photo {photo_id}")
                    result = self.option.download_photo(photo_id, downloader=photo_downloader)
                    self.logger.info(f"Download completed for photo {photo_id}")
                    return result

                result = await asyncio.to_thread(_blocking_download)
                download_metadata = _serialize_download_result(result)
                status = "success"
                error_msg = None
            except Exception as e:
                status = "failed"
                error_msg = str(e)
                self.logger.exception(f"Download failed for photo {photo_id}")

            return {
                "status": status,
                "photo_id": photo_id,
                "image_count": len(download_metadata["image_paths"]),
                **download_metadata,
                "task_id": task_id,
                "log_path": str(log_path),
                "error": error_msg,
            }

    def login(self, username: str, password: str) -> str:
        """
        登录 JMComic 账户以访问更多功能（如收藏夹、每日签到、受限本子等）。
        登录后的会话状态仅保存在当前运行内存中（不落盘），供当前会话后续查询和下载请求共享。

        参数:
            username: 用户名
            password: 密码

        返回:
            登录成功或失败的消息。
        """
        try:
            # Explicit login must work even when configured credentials have expired.
            client = self._client if self._client is not None else self.option.build_jm_client()
            client.login(username, password)
            session = {
                "username": username,
                "cookies": dict(client.get_meta_data("cookies")),
                "user_id": client._user_id,
                "jwt_token": client.jwt_token,
            }
            self._apply_session_auth(session)
            self._session_auth = session
            client._username = username
            self.client = client
            self.logger.info("Login succeeded")
            return f"Successfully logged in as {username}"
        except Exception as error:
            self.logger.error("Login failed: %s", type(error).__name__)
            return f"Login failed: {_error_message(error)}"

    def daily_checkin(self, user_id: str = "", date: str = "") -> dict[str, Any]:
        """
        执行已登录账户的每日签到打卡，需要有效的登录会话、顶层 auth 账号配置或 Cookie。
        今日已签到时不会报错，而是返回 status="already_checked_in"。

        参数:
            user_id: 可选的用户数字 ID。API 客户端在仅配置 Cookie（未执行密码登录）时需提供；
                通过 login 工具或顶层 auth 账号密码自动登录后可省略，HTML 客户端无需此参数。
            date: 留空签到今天，API 客户端可传 YYYY-MM-DD 补签。

        返回:
            status: "checked_in"（签到成功）、"already_checked_in"（今日已签）或 "error"。
            already_checked_in: 今日是否已完成签到（布尔值）。
            code: 上游签到码（0=签到成功，1=重复签到，-1=执行失败）。
            message: 服务端奖励信息、重复签到提示或错误说明。
        """
        normalized_user_id = user_id.strip() or None
        if normalized_user_id is not None and (
            not normalized_user_id.isascii() or not normalized_user_id.isdecimal() or int(normalized_user_id) < 1
        ):
            error_msg = "user_id must be a positive numeric ID"
            self.logger.error(error_msg)
            return {"status": "error", "already_checked_in": False, "code": -1, "message": error_msg}

        try:
            if date:
                try:
                    if calendar_date.fromisoformat(date).isoformat() != date:
                        raise ValueError
                except ValueError:
                    raise ValueError("date must be a valid YYYY-MM-DD date") from None
            resp: JmDailyCheckinResp = self.get_client().daily_checkin(user_id=normalized_user_id, date=date or None)
            already = resp.code == JmDailyCheckinResp.CODE_ALREADY_CHECKED_IN
            status = "already_checked_in" if already else "checked_in"
            default_msg = "Already checked in today." if already else "Daily check-in succeeded."
            message = str(resp.msg).strip() or default_msg
            self.logger.info(f"Daily check-in finished: status={status}, code={resp.code}")
            return {
                "status": status,
                "already_checked_in": already,
                "code": int(resp.code),
                "message": message,
            }
        except Exception as e:
            self.logger.error("Daily check-in failed: %s", _error_message(e))
            return {"status": "error", "already_checked_in": False, "code": -1, "message": _error_message(e)}

    @_tool_result
    def get_favorite_folders(self, username: str = "") -> dict[str, Any]:
        """
        获取已登录账户的收藏夹目录。

        参数:
            username: HTML 客户端仅配置 Cookie（未设置 auth.username）时必须提供用户名；
                通过 login 登录或配置顶层 auth 后可省略。API 客户端忽略此参数，始终查询当前登录账户。

        返回:
            folders: 收藏夹列表，每项包含字符串 id 和 name；无收藏夹时为空列表。
                查询全部收藏时使用 folder_id="0"，该值不一定出现在目录中。
        """
        favorite_page = self.get_client().favorite_folder(username=username)
        folders = [
            {"id": str(folder_id), "name": str(folder_name)}
            for folder_id, folder_name in favorite_page.iter_folder_id_name()
        ]
        self.logger.info(f"Favorite folders fetched: count={len(folders)}")
        return {"folders": folders}

    @_tool_result
    def browse_favorite_albums(
        self,
        folder_id: str = "0",
        page: int = 1,
        order_by: str = "favorite_time",
        username: str = "",
    ) -> dict[str, Any]:
        """
        分页浏览已登录账户的收藏，返回轻量本子摘要。

        参数:
            folder_id: 收藏夹 ID，"0" 表示全部收藏（默认值："0"）。
            page: 页码，从 1 开始（默认值：1）。
            order_by: 排序方式，favorite_time 按收藏时间、update_time 按更新时间
                （默认值：favorite_time）。
            username: HTML 客户端仅配置 Cookie（未设置 auth.username）时必须提供用户名；
                通过 login 登录或配置顶层 auth 后可省略。API 客户端忽略此参数，始终查询当前登录账户。

        返回:
            albums: 本子摘要列表，包含 id、title、tags、cover_url。
            total_count: 收藏总数。
            page: 当前页码。
            folder_id: 查询的收藏夹 ID。
            error: 页码、收藏夹 ID 或排序参数无效时的错误信息（可选）。
        """
        order_value = FAVORITE_ORDER_BY_MAP.get(order_by.lower())
        error_msg = None
        if page < 1:
            error_msg = "page must be greater than or equal to 1"
        elif not folder_id.isascii() or not folder_id.isdecimal():
            error_msg = "folder_id must be a non-negative numeric ID"
        elif order_value is None:
            error_msg = f"Invalid order_by: {order_by}. Valid options: {', '.join(FAVORITE_ORDER_BY_MAP)}"

        if error_msg is not None:
            self.logger.error(error_msg)
            return {"albums": [], "total_count": 0, "page": page, "folder_id": folder_id, "error": error_msg}

        favorite_page = self.get_client().favorite_folder(
            folder_id=folder_id,
            page=page,
            order_by=order_value,
            username=username,
        )
        result = self._parse_search_page(favorite_page)
        result["folder_id"] = folder_id
        self.logger.info(f"Favorite albums fetched: folder_id={folder_id}, page={page}, count={len(result['albums'])}")
        return result

    def add_favorite_album(self, album_id: str, folder_id: str = "0") -> dict[str, Any]:
        """
        将本子加入当前登录账户的收藏夹，需要有效的登录会话或 Cookie。
        本子已在收藏中时返回 error，且不会改变收藏状态。API 分两步收藏并移动，移动失败会保留默认收藏。

        参数:
            album_id: 本子 ID，也支持 JM 前缀或本子链接。
            folder_id: 目标收藏夹数字 ID，默认 "0"。

        返回:
            status: "success" 或 "error"。
            album_id: 本子 ID，成功解析后为纯数字字符串。
            title: 本子标题，未能读取时为空字符串。
            message: 上游结果消息或错误说明。
        """
        parsed_album_id = album_id
        title = ""
        try:
            if not folder_id.isascii() or not folder_id.isdecimal():
                raise ValueError("folder_id must be a non-negative numeric ID")
            parsed_album_id = JmcomicText.parse_to_jm_id(album_id)
            if not parsed_album_id.isascii() or not parsed_album_id.isdecimal() or int(parsed_album_id) < 1:
                raise ValueError("album_id must resolve to a positive numeric ID")

            client = self.get_client()
            if client.is_given_type(JmApiClient):
                api_client = cast(JmApiClient, client)
                state = api_client.req_api(api_client.API_ALBUM, params={"id": parsed_album_id}).model_data
                title, is_favorite = str(state["name"]), bool(state["is_favorite"])
            else:
                # HTML 详情不带收藏状态，是否已收藏由上游接口自己拒绝
                title, is_favorite = str(client.get_album_detail(parsed_album_id).name), None

            if is_favorite is True:
                self.logger.info(f"Favorite add skipped: album_id={parsed_album_id} is already in favorites")
                return {
                    "status": "error",
                    "album_id": parsed_album_id,
                    "title": title,
                    "message": "Album is already in favorites, so nothing was added.",
                }

            response = client.add_favorite_album(parsed_album_id, folder_id=folder_id)

            response_data = response.model_data if isinstance(response, JmApiResp) else response.json()
            message = str(response_data.get("msg") or "Album added to favorites.")
            self.logger.info(f"Favorite add succeeded: album_id={parsed_album_id}")
            return {"status": "success", "album_id": parsed_album_id, "title": title, "message": message}
        except Exception as e:
            self.logger.error(f"Favorite add failed: album_id={parsed_album_id}: {_error_message(e)}")
            return {"status": "error", "album_id": parsed_album_id, "title": title, "message": _error_message(e)}

    def delete_favorite_album(self, album_id: str) -> dict[str, Any]:
        """
        取消当前登录账户对本子的收藏，需要有效的登录会话或 Cookie。
        本子未在收藏中时返回 error，且不会改变收藏状态。

        参数:
            album_id: 本子 ID，也支持 JM 前缀或本子链接。

        返回:
            status: "success" 或 "error"。
            album_id: 本子 ID，成功解析后为纯数字字符串。
            title: 本子标题，未能读取时为空字符串。
            message: 上游结果消息或错误说明。
        """
        parsed_album_id = album_id
        title = ""
        try:
            parsed_album_id = JmcomicText.parse_to_jm_id(album_id)
            if not parsed_album_id.isascii() or not parsed_album_id.isdecimal() or int(parsed_album_id) < 1:
                raise ValueError("album_id must resolve to a positive numeric ID")

            client = self.get_client()
            if client.is_given_type(JmApiClient):
                api_client = cast(JmApiClient, client)
                state = api_client.req_api(api_client.API_ALBUM, params={"id": parsed_album_id}).model_data
                title, is_favorite = str(state["name"]), bool(state["is_favorite"])
            else:
                # HTML 详情不带收藏状态，是否未收藏由上游接口自己拒绝
                title, is_favorite = str(client.get_album_detail(parsed_album_id).name), None

            if is_favorite is False:
                self.logger.info(f"Favorite delete skipped: album_id={parsed_album_id} is not in favorites")
                return {
                    "status": "error",
                    "album_id": parsed_album_id,
                    "title": title,
                    "message": "Album is not in favorites, so nothing was removed.",
                }

            response = client.delete_favorite_album(parsed_album_id)

            response_data = response.model_data if isinstance(response, JmApiResp) else response.json()
            message = str(response_data.get("msg") or "Album removed from favorites.")
            self.logger.info(f"Favorite delete succeeded: album_id={parsed_album_id}")
            return {"status": "success", "album_id": parsed_album_id, "title": title, "message": message}
        except Exception as e:
            self.logger.error(f"Favorite delete failed: album_id={parsed_album_id}: {_error_message(e)}")
            return {"status": "error", "album_id": parsed_album_id, "title": title, "message": _error_message(e)}

    @_tool_result
    def create_favorite_folder(self, folder_name: str, username: str = "") -> dict[str, Any]:
        """新建非空名称的收藏夹。仅用 Cookie 登录网页端时传 username。成功后用 get_favorite_folders 获取 ID。"""
        folder_name = folder_name.strip()
        if not folder_name:
            raise ValueError("folder_name must not be blank")
        self.get_client().create_favorite_folder(folder_name, username=username)
        return {"status": "success", "folder_name": folder_name, "message": "Favorite folder created."}

    @_tool_result
    def rename_favorite_folder(self, folder_id: str, folder_name: str, username: str = "") -> dict[str, Any]:
        """重命名已有收藏夹。folder_id 为正整数，folder_name 为新名称，网页端可指定 username。"""
        _positive_id(folder_id, "folder_id")
        folder_name = folder_name.strip()
        if not folder_name:
            raise ValueError("folder_name must not be blank")
        self.get_client().rename_favorite_folder(folder_id, folder_name, username=username)
        return {"status": "success", "folder_id": folder_id, "folder_name": folder_name, "message": "Favorite folder renamed."}

    @_tool_result
    def delete_favorite_folder(self, folder_id: str, username: str = "") -> dict[str, Any]:
        """删除空收藏夹。folder_id 为正整数，网页端可指定 username。非空收藏夹会返回错误。"""
        _positive_id(folder_id, "folder_id")
        self.get_client().delete_favorite_folder(folder_id, username=username)
        return {"status": "success", "folder_id": folder_id, "message": "Favorite folder deleted."}

    @_tool_result
    def move_favorite_album(self, album_id: str, folder_id: str, username: str = "") -> dict[str, Any]:
        """移动已收藏的本子到已有收藏夹。目标 folder_id 必须大于 0，网页端可指定 username。"""
        aid = _album_id(album_id)
        _positive_id(folder_id, "folder_id")
        self.get_client().move_favorite_album(aid, folder_id, username=username)
        return {"status": "success", "album_id": aid, "folder_id": folder_id, "message": "Favorite moved."}

    @_tool_result
    def post_album_comment(self, album_id: str, comment: str, reply_comment_id: str = "") -> dict[str, Any]:
        """发表本子评论，传 reply_comment_id 则回复指定评论。返回 comment_id 和服务端提示，请勿重复提交。"""
        aid = _album_id(album_id)
        if not comment.strip():
            raise ValueError("comment must not be blank")
        if reply_comment_id:
            _positive_id(reply_comment_id, "reply_comment_id")
        response = self.get_client().album_comment(aid, comment, comment_id=reply_comment_id or None)
        return {
            "status": "success", "album_id": aid,
            "comment_id": str(response.cid) if response.cid is not None else None,
            "message": response.msg,
        }

    @_tool_result
    def delete_album_comment(self, comment_id: str, album_id: str = "") -> dict[str, Any]:
        """按评论数字 ID 删除自己的评论，可附所属本子 ID。仅 API 客户端支持。"""
        _positive_id(comment_id, "comment_id")
        aid = _album_id(album_id) if album_id else None
        self.get_client().delete_comment(comment_id, album_id=aid)
        return {"status": "success", "comment_id": comment_id, "message": "Comment deleted."}

    @_tool_result
    def get_week_picks(
        self, category_id: str = "", week_type: str = "manga", page: int = 1, include_catalog: bool = False
    ) -> dict[str, Any]:
        """分页浏览每周必看。category_id 留空表示最新一期，week_type 选 manga 或 another。

        page 从 1 开始。include_catalog 为真时额外返回 catalog，含期数 categories 和分栏 type。
        """
        _require_page(page)
        if category_id:
            _positive_id(category_id, "category_id")
        if week_type not in (JmMagicConstants.WEEK_TYPE_MANGA, JmMagicConstants.WEEK_TYPE_ANOTHER):
            raise ValueError("week_type must be manga or another")
        client = self.get_client()
        result = self._parse_search_page(client.week_filter(category_id=category_id or None, week_type=week_type, page=page))
        if include_catalog:
            result["catalog"] = client.get_week()
        return result

    @_tool_result
    def browse_serialization(self, weekday: str = "0", category: str = "all", page: int = 1) -> dict[str, Any]:
        """分页浏览连载。weekday 为 0（已完结）或 1–7，category 选 all、manga 或 hanman，page 从 1 开始。"""
        _require_page(page)
        if weekday not in ("0", "1", "2", "3", "4", "5", "6", "7"):
            raise ValueError("weekday must be 0–7")
        if category not in (JmMagicConstants.SERIALIZATION_TYPE_ALL, JmMagicConstants.SERIALIZATION_TYPE_MANGA,
                             JmMagicConstants.SERIALIZATION_TYPE_HANMAN):
            raise ValueError("category must be all, manga or hanman")
        return self._parse_search_page(self.get_client().serialization(date=weekday, ser_type=category, page=page))

    @_tool_result
    def get_hot_tags(self) -> dict[str, Any]:
        """获取热门标签列表 tags，可作为 search_album 的关键词。"""
        return {"tags": self.get_client().hot_tags()}

    @_tool_result
    def browse_latest_albums(self, page: int = 1) -> dict[str, Any]:
        """分页获取最新本子，page 从 1 开始。返回 albums、total_count 和 page。"""
        _require_page(page)
        return self._parse_search_page(self.get_client().latest(page=page))

    @_tool_result
    def get_random_recommendations(self) -> dict[str, Any]:
        """获取一组随机推荐的本子摘要 albums。仅 API 客户端支持。"""
        return self._parse_search_page(self.get_client().random_recommend())

    @staticmethod
    def _extract_action_message(resp: Any, default: str) -> str:
        """Extract upstream action message from JmApiResp / JmJsonResp when available."""
        if resp is None:
            return default
        payload: Any = None
        if hasattr(resp, "res_data"):
            try:
                raw_json = resp.json() if callable(getattr(resp, "json", None)) else None
                if not isinstance(raw_json, dict) or raw_json.get("data") not in (None, "", []):
                    payload = resp.res_data
            except Exception:
                payload = None
        elif callable(getattr(resp, "json", None)):
            try:
                payload = resp.json()
            except Exception:
                payload = None
        if isinstance(payload, dict):
            msg = payload.get("msg") or payload.get("message")
            if isinstance(msg, str) and msg.strip():
                cleaned = str(JmcomicText.parse_ajax_alert_msg(msg)).strip()
                return cleaned or default
        elif isinstance(payload, str) and payload.strip():
            cleaned = str(JmcomicText.parse_ajax_alert_msg(payload)).strip()
            return cleaned or default
        return default

    @_tool_result
    def like_album(self, album_id: str) -> dict[str, Any]:
        """为指定本子点赞，支持数字 ID、JM 前缀或本子链接，并透传上游接口返回消息。"""
        aid = _album_id(album_id)
        resp = self.get_client().like_album(aid)
        msg = self._extract_action_message(resp, "Album liked.")
        return {"status": "success", "album_id": aid, "message": msg}

    @_tool_result
    def browse_watch_list(self, page: int = 1, username: str = "") -> dict[str, Any]:
        """分页获取观看历史，page 从 1 开始。仅用 Cookie 登录网页端时传 username。"""
        _require_page(page)
        return self._parse_search_page(self.get_client().watch_list(page=page, username=username))

    @_tool_result
    def delete_watch_list(self, album_id: str) -> dict[str, Any]:
        """从当前账号观看历史中删除指定本子的一条记录。"""
        aid = _album_id(album_id)
        self.get_client().delete_watch_list(aid)
        return {"status": "success", "album_id": aid, "message": "Watch history entry removed."}

    @_tool_result
    def browse_album_tracking(self, page: int = 1, username: str = "") -> dict[str, Any]:
        """分页获取追更列表，page 从 1 开始。仅用 Cookie 登录网页端时传 username。"""
        _require_page(page)
        return self._parse_search_page(self.get_client().album_tracking(page=page, username=username))

    @_tool_result
    def check_album_tracking(self, album_id: str) -> dict[str, Any]:
        """查询系列作品的追更状态 tracked（仅 API）。单本即使已追更也会返回 false。"""
        aid = _album_id(album_id)
        return {"album_id": aid, "tracked": self.get_client().is_album_tracked(aid)}

    @_tool_result
    def toggle_album_tracking(self, album_id: str) -> dict[str, Any]:
        """切换一次追更状态（仅 API）。重复操作会撤销前一次切换，结果不明时先查询状态。"""
        aid = _album_id(album_id)
        self.get_client().toggle_album_tracking(aid)
        return {"status": "success", "album_id": aid, "message": "Tracking toggled."}

    @_tool_result
    def get_favorite_tags(self) -> dict[str, Any]:
        """读取当前账号收藏的标签列表 tags（仅 API）。"""
        return {"tags": self.get_client().get_favorite_tags()}

    @_tool_result
    def update_favorite_tags(self, tags: list[str] | str, action: str = "add") -> dict[str, Any]:
        """添加（add）或移除（remove）收藏标签。tags 为字符串列表或英文逗号分隔的字符串，仅 API 支持。"""
        if action not in ("add", "remove"):
            raise ValueError("action must be add or remove")
        items = tags.split(",") if isinstance(tags, str) else tags
        names = [item.strip() for item in items if item.strip()]
        if not names:
            raise ValueError("tags must not be empty")
        self.get_client().update_favorite_tags(names, action=action)
        return {"status": "success", "tags": names, "action": action, "message": "Favorite tags updated."}

    @_tool_result
    def get_user_profile(self, user_id: str = "", username: str = "") -> dict[str, Any]:
        """读取账户资料 profile。API 默认读取登录用户，可指定 user_id；网页端使用 username。"""
        if user_id:
            _positive_id(user_id, "user_id")
        profile = self.get_client().get_user_profile(user_id=user_id or None, username=username)
        private = {"password", "password_confirm", "jwt_token", "jwttoken", "token", "cookies", "avs", "s"}
        return {"profile": {key: value for key, value in profile.items() if key.lower() not in private}}

    def get_album_detail(self, album_id: str) -> dict[str, Any]:
        """
        获取特定本子的详细信息。API 客户端传入子章节 ID 时会自动解析并返回所属父本子的详情。

        参数:
            album_id: 本子 ID (例如 "123456")

        返回:
            包含详细信息的字典：id, title, author, likes, views,
            tags, actors, description, chapter_count, related_albums, update_time, cover_url。
        """
        client = self.get_client()
        album = client.get_album_detail(album_id)
        return self._parse_album_detail(album)

    def get_album_comments(self, album_id: str, page: int = 1) -> dict[str, Any]:
        """
        获取本子的一页评论，包括递归回评和剧透标识。

        参数:
            album_id: 本子 ID (例如 "302820")。
            page: 评论页码，从 1 开始（默认值：1）。

        返回:
            包含以下内容的字典：
                - album_id: 本子 ID
                - page: 当前页码
                - page_size: 每页主评论数量
                - total: 全部分页的主评论总数；不可用时为 null
                - page_count: 总页数；不可用时为 null
                - comment_count: 当前页主评论与所有层级回评总数
                - comments: 评论列表，每条评论包含 replies 和 is_spoiler
        """
        if page < 1:
            raise ValueError("page must be greater than or equal to 1")

        self.logger.info(f"Fetching album comments: album_id={album_id}, page={page}")
        comment_page = self.get_client().album_pagination(album_id, page=page)
        result = self._parse_album_comment_page(album_id, page, comment_page)
        self.logger.info(
            f"Album comments fetched: album_id={album_id}, page={page}, comments={result['comment_count']}"
        )
        return result

    def get_forum_comments(self, page: int = 1) -> dict[str, Any]:
        """
        获取全站最新发布的一页评论，包括评论所属本子、递归回评和剧透标识。

        参数:
            page: 评论页码，从 1 开始（默认值：1）。

        返回:
            包含当前页码、分页总数、评论数量和评论列表的字典。
            HTML 客户端不提供 total 和 page_count，此时对应字段为 null。
        """
        if page < 1:
            raise ValueError("page must be greater than or equal to 1")

        self.logger.info(f"Fetching forum comments: page={page}")
        comment_page = self.get_client().forum_pagination(page=page)
        result = {
            "page": comment_page.page_number if comment_page.page_number is not None else page,
            "page_size": comment_page.page_size,
            "total": comment_page.total,
            "page_count": comment_page.page_count,
            "comment_count": comment_page.comment_count,
            "comments": [self._parse_album_comment(comment) for comment in comment_page],
        }
        self.logger.info(f"Forum comments fetched: page={result['page']}, comments={result['comment_count']}")
        return result

    def download_cover(self, album_id: str, output_dir: str | None = None) -> str:
        """
        下载特定本子的封面图片。
        默认保存到下载目录下的 'covers' 子目录，也可以指定输出目录。

        参数:
            album_id: 本子 ID (例如 "123456")
            output_dir: 可选的封面输出目录；省略时使用默认的 'covers' 子目录。

        返回:
            包含保存路径的成功消息。
        """
        client = self.get_client()
        # Verify album exists
        client.get_album_detail(album_id)

        cover_dir = Path(output_dir).expanduser() if output_dir else Path(self.option.dir_rule.base_dir) / "covers"
        cover_dir.mkdir(parents=True, exist_ok=True)
        cover_path = cover_dir / f"{album_id}.jpg"

        # 确保路径是字符串类型传递给 download_album_cover
        client.download_album_cover(album_id, str(cover_path))

        self.logger.info(f"Cover downloaded for album {album_id} to {cover_path}")
        return f"Cover downloaded to {cover_path}"

    def post_process(self, album_id: str, process_type: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """
        对已下载的本子进行后处理（生成 Zip、PDF、长图或补写漫画元数据）。

        参数:
            album_id: 要处理的本子 ID。
            process_type: 后处理类型，可选值为 "zip", "img2pdf", "long_img", "metadata"。
            params: 后处理参数字典。
                - 通用：`level`（`album` 默认整本，或 `photo` 每章单独执行）。
                - `zip` / `img2pdf` / `long_img` 支持：
                    - `dir_rule`: 输出路径规则。格式: `{"rule": "Bd/{Atitle}.zip", "base_dir": "D:/Comics"}`。
                    - `zip_dir` / `pdf_dir` / `img_dir`: 对应格式的输出目录。未传 `dir_rule` 且未传输出目录时，沿用上游插件默认行为写入当前工作目录（MCP 场景建议显式指定输出目录或 `dir_rule`）。
                    - `delete_original_file`: 布尔值，处理完成后是否删除原始文件。
                    - `filename_rule`: 同目录 DSL 的单段规则；默认使用 [JM车号]标题。
                    - `encrypt`: ZIP/PDF 加密参数，可用 password 或 type: random。
                    - `write_metadata`: 布尔值（仅 `img2pdf`，默认 True），将书名/作者/简介/标签写入 PDF 文档属性。
                - `metadata` 仅支持：
                    - `targets`: 元数据目标（默认 `"jms"`，可选 `"jms"` / `"comicinfo"` / `"calibre"` 或其列表）。
                    - `jms_format`: `"yaml"`（默认，输出 `meta_jm.yml`）或 `"json"`（输出 `meta_jm.json`）。
                    - `calibre_include_cover`: 布尔值，生成 `metadata.opf` 时是否顺带下载并关联封面。
                    - `calibre_fields`: 附加 Dublin Core 字段字典（如 `{"language": "zh"}`）。

        返回:
            包含以下内容的字典：
                - status: "success" 或 "error"
                - process_type: 后处理类型
                - album_id: 本子 ID
                - output_path: 输出文件/目录的绝对路径
                - output_paths: 插件实际生成的全部文件绝对路径
                - is_directory: 输出是否为目录
                - message: 成功或错误消息
        """
        self.logger.info(f"Starting post-process '{process_type}' for album {album_id}")

        try:
            # 1. Validate process_type and parameters before any network request
            supported_types = ("zip", "img2pdf", "long_img", "metadata")
            if process_type not in supported_types:
                return {
                    "status": "error",
                    "album_id": album_id,
                    "process_type": process_type,
                    "output_path": "",
                    "output_paths": [],
                    "is_directory": False,
                    "message": f"Unsupported process_type '{process_type}'. Supported types: {', '.join(supported_types)}.",
                }

            actual_params = params.copy() if params else {}
            level = actual_params.pop("level", "album")
            if level not in {"album", "photo"}:
                raise ValueError("level must be album or photo")

            if process_type == "metadata":
                allowed_metadata_params = {"targets", "jms_format", "calibre_include_cover", "calibre_fields"}
                unsupported = sorted(set(actual_params) - allowed_metadata_params)
                if unsupported:
                    raise ValueError(
                        f"Unsupported parameters for metadata post-process: {', '.join(unsupported)}"
                    )
            else:
                dir_rule = actual_params.get("dir_rule")
                if isinstance(dir_rule, dict) and "base_dir" in dir_rule:
                    actual_params["dir_rule"] = {
                        **dir_rule,
                        "base_dir": str(Path(dir_rule["base_dir"]).expanduser()),
                    }

                for path_param in ("zip_dir", "pdf_dir", "img_dir"):
                    if path_param in actual_params and actual_params[path_param] is not None:
                        actual_params[path_param] = str(Path(actual_params[path_param]).expanduser())

            pclass = JmModuleConfig.REGISTRY_PLUGIN.get(process_type)
            if pclass is None:
                return {
                    "status": "error",
                    "album_id": album_id,
                    "process_type": process_type,
                    "output_path": "",
                    "output_paths": [],
                    "is_directory": False,
                    "message": f"Plugin '{process_type}' not found.",
                }

            # 2. Get album metadata
            client = self.get_client()
            album: JmAlbumDetail = client.get_album_detail(album_id)

            # 3. Build a real BaseDownloader (zero I/O) matching the upstream plugin contract
            downloader = BaseDownloader(self.option)
            downloader.client = client  # type: ignore[assignment]
            downloader.begin_manifest(album)
            photo_dict: dict[Any, list[tuple[str, SimpleNamespace]]] = {}
            total_images = 0

            # Natural page order also handles unpadded names such as 1, 2, 10.
            def page_key(path: Path) -> list[tuple[int, int | str]]:
                return [
                    (0, int(part)) if part.isdigit() else (1, part.lower())
                    for part in re.split(r"(\d+)", path.name)
                ]

            for photo in album:
                photo_dir = Path(self.option.decide_image_save_dir(photo))
                if not photo_dir.exists():
                    continue

                images: list[tuple[str, SimpleNamespace]] = []
                for file in sorted(photo_dir.iterdir(), key=page_key):
                    if (
                        file.is_file()
                        and file.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".gif")
                        and not file.name.startswith(".")
                        and file.name.lower() != "cover.jpg"
                    ):
                        # Export plugins consume the current image path and page index.
                        image = SimpleNamespace(save_path=str(file), index=len(images) + 1)
                        images.append((str(file), image))

                if images:
                    # get_album_detail() leaves photo.page_arr as None; backfill from local images
                    # so MetadataPlugin writes accurate page_count instead of 0.
                    if photo.page_arr is None:
                        photo.page_arr = [Path(img_path).name for img_path, _ in images]
                    photo_dict[photo] = images
                    total_images += len(images)
                    if process_type in {"zip", "img2pdf", "long_img"}:
                        for meta_path in find_metadata_files(str(photo_dir)):
                            downloader.record_metadata_filepath(photo, meta_path)

            if not photo_dict:
                expected_path = self.option.dir_rule.decide_album_root_dir(album)
                self.logger.error(f"No downloaded images found. Expected path: {expected_path}")
                return {
                    "status": "error",
                    "album_id": album_id,
                    "process_type": process_type,
                    "output_path": "",
                    "output_paths": [],
                    "is_directory": False,
                    "message": f"Error: No downloaded images found for album {album_id}.",
                }

            downloader.download_success_dict[album] = photo_dict  # type: ignore[assignment]
            self.logger.info(f"Found {len(photo_dict)} chapters and {total_images} images.")

            actual_params["downloader"] = downloader

            # Invoke chapter exports with chapter context for all plugins.
            plugin = pclass.build(self.option)
            if level == "photo":
                for photo in photo_dict:
                    plugin.invoke(photo=photo, **actual_params)
            else:
                plugin.invoke(album=album, **actual_params)

            # 4. Return the files actually registered by jmcomic plugins.
            output_paths: list[str] = []
            if process_type == "metadata":
                raw_paths = downloader.get_metadata_filepaths(album=album)
            else:
                manifest = downloader.manifest_dict[album]
                raw_paths = [path for paths in manifest.export_filepath_dict.values() for path in paths]

            for path in raw_paths:
                resolved_path = str(Path(path).resolve())
                if resolved_path not in output_paths:
                    output_paths.append(resolved_path)

            if not output_paths:
                raise RuntimeError(f"Plugin '{process_type}' did not register any output files")

            is_directory = len(output_paths) > 1
            output_path = str(Path(output_paths[0]).parent) if is_directory else output_paths[0]

            self.logger.info(f"Post-process '{process_type}' finished. Output: {output_path}")
            return {
                "status": "success",
                "process_type": process_type,
                "album_id": album_id,
                "output_path": output_path,
                "output_paths": output_paths,
                "is_directory": is_directory,
                "message": f"Post-process '{process_type}' completed successfully.",
            }

        except Exception as e:
            self.logger.exception("Post-process failed")
            return {
                "status": "error",
                "album_id": album_id,
                "process_type": process_type,
                "output_path": "",
                "output_paths": [],
                "is_directory": False,
                "message": f"Post-process failed: {e}",
            }
