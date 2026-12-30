"""CLI operational workflows: auth persistence (option.auth), option validation/schema, doctor, and APK download."""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
import platform
import socket
import tempfile
import time
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from jmcomic import (
    AuthExpiredException,
    JmHtmlClient,
    JmModuleConfig,
    JmOption,
    PackerUtil,
    jm_task_context,
)

from jmcomic_ai import __version__
from jmcomic_ai.core import AUTH_EXPIRED_MESSAGE, _atomic_pack_option, _load_option_file_safely, resolve_option_path

COMMON_LOCAL_PROXY_PORTS = (7890, 7897, 10808, 10809, 1080, 8080)

FALLBACK_HTML_DOMAINS = (
    "18comic.vip",
    "18comic.ink",
    "18comic.org",
    "jmcomic-zzz.one",
    "jmcomic-zzz.org",
    "comic18j-jjeg.cc",
    "comic18j-hbd.online",
    "comic18j-jjeg.club",
)

LATEST_APK_RELEASE_API = "https://api.github.com/repos/hect0x7/JMComic-APK/releases/latest"
PYPI_JSON_API = "https://pypi.org/pypi/jmcomic-ai/json"
USER_AGENT = "jmcomic-ai"


def detect_local_proxy() -> str | None:
    """Detect if a common local proxy port is listening on 127.0.0.1."""
    for port in COMMON_LOCAL_PROXY_PORTS:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(0.15)
            connected = sock.connect_ex(("127.0.0.1", port))
            sock.close()
            if connected == 0:
                return f"http://127.0.0.1:{port}"
        except Exception:
            pass
    return None


def _mask_secret(value: Any) -> Any:
    if value is None or value == "":
        return value
    if isinstance(value, dict):
        return {k: _mask_secret(v) for k, v in value.items()}
    text = str(value)
    if text.startswith("${") and text.endswith("}"):
        return text
    if len(text) <= 8:
        return "***"
    return f"{text[:4]}***{text[-4:]}"


def _domain_from_login_url(url: str) -> str | None:
    parsed = urlsplit(url)
    if not parsed.netloc:
        return None
    prefix = parsed.path.removesuffix("/login").rstrip("/")
    return f"{parsed.netloc}{prefix}"


@contextmanager
def _suppress_jm_log() -> Iterator[None]:
    prev = JmModuleConfig.FLAG_ENABLE_JM_LOG
    JmModuleConfig.FLAG_ENABLE_JM_LOG = False
    try:
        yield
    finally:
        JmModuleConfig.FLAG_ENABLE_JM_LOG = prev


def _load_option_for_ops(option_path: Path) -> JmOption:
    if option_path.exists():
        return _load_option_file_safely(str(option_path))
    with jm_task_context(cli_json_mode=True):
        default_opt: JmOption = JmModuleConfig.option_class().default()
        return default_opt


def _read_raw_option(option_path: Path) -> dict[str, Any]:
    if not option_path.exists():
        with jm_task_context(cli_json_mode=True):
            default_opt = JmModuleConfig.option_class().default()
        return copy.deepcopy(default_opt.deconstruct())
    raw, _ = PackerUtil.unpack(str(option_path))
    if not isinstance(raw, dict):
        raise ValueError(f"Invalid option file structure: {option_path}")
    return copy.deepcopy(raw)


def _strip_legacy_postman_cookies(raw: dict[str, Any]) -> None:
    client_cfg = raw.get("client")
    if not isinstance(client_cfg, dict):
        return
    postman_cfg = client_cfg.get("postman")
    if not isinstance(postman_cfg, dict):
        return
    meta = postman_cfg.get("meta_data")
    if isinstance(meta, dict):
        meta.pop("cookies", None)


def _set_domain_for_impl(raw: dict[str, Any], impl: str, domain: str) -> None:
    if not domain:
        return
    client_cfg = raw.setdefault("client", {})
    if not isinstance(client_cfg, dict):
        return
    domain_cfg = client_cfg.get("domain")
    if isinstance(domain_cfg, dict):
        existing = list(domain_cfg.get(impl) or [])
        domain_cfg[impl] = [domain, *[d for d in existing if d != domain]]
    elif isinstance(domain_cfg, list):
        if client_cfg.get("impl", "api") == impl:
            client_cfg["domain"] = [domain, *[d for d in domain_cfg if d != domain]]
    else:
        client_cfg["domain"] = {impl: [domain]}


def perform_auth_login(
    *,
    username: str,
    password: str,
    impl: str | None = None,
    domain: str | None = None,
    proxy: str | None = None,
    save: bool = True,
    save_auth: str | None = None,
    redact: bool = False,
    option_path: str | Path | None = None,
) -> dict[str, Any]:
    """Authenticate against JMComic (api or html) and optionally persist into option.yml auth."""
    if not username or not password:
        return {
            "status": "error",
            "error_code": "invalid_args",
            "message": "Username and password are required (pass -u/-p, --password-stdin, or set JM_USERNAME/JM_PASSWORD).",
        }
    if save_auth is not None and save_auth not in ("env", "password"):
        return {
            "status": "error",
            "error_code": "invalid_args",
            "message": f"Unsupported save_auth '{save_auth}'. Choose 'env' or 'password'.",
        }

    resolved_path = resolve_option_path(str(option_path) if option_path else None)
    option_obj = _load_option_for_ops(resolved_path)
    target_impl = (impl or str(option_obj.client.get("impl", "api"))).lower()
    if target_impl not in ("api", "html"):
        return {
            "status": "error",
            "error_code": "invalid_args",
            "message": f"Unsupported impl '{target_impl}'. Choose 'api' or 'html'.",
        }

    if proxy:
        meta = option_obj.client.get("postman", {}).get("meta_data", {})
        if isinstance(meta, dict):
            if proxy.lower() == "none":
                meta["proxies"] = None
            else:
                meta["proxies"] = {"http": proxy, "https": proxy}

    domain_list = [domain] if domain else None

    try:
        with _suppress_jm_log():
            client = option_obj.new_jm_client(impl=target_impl, domain_list=domain_list)
            client_domain = client.domain_list[0] if getattr(client, "domain_list", None) else (domain or "")
            resp = client.login(username, password)
            if hasattr(resp, "url") and resp.url:
                client_domain = _domain_from_login_url(str(resp.url)) or client_domain

            cookies = dict(client.get_meta_data("cookies") or {})
            if target_impl == "html" and not cookies and isinstance(client, JmHtmlClient):
                raise RuntimeError("HTML login did not return session cookies")

            res_data = getattr(resp, "res_data", None) if target_impl == "api" else None
            user_id = str(getattr(client, "_user_id", "") or (res_data.get("uid", "") if isinstance(res_data, dict) else ""))
            jwt_token = getattr(client, "jwt_token", None) or ""
            resolved_username = (
                str(res_data.get("username", username)) if isinstance(res_data, dict) and res_data.get("username") else username
            )
    except Exception as exc:
        return {
            "status": "error",
            "error_code": "auth_failed",
            "impl": target_impl,
            "message": AUTH_EXPIRED_MESSAGE if isinstance(exc, AuthExpiredException) else str(exc),
        }

    saved = False
    save_mode = "none"
    if save or save_auth in ("env", "password"):
        raw = _read_raw_option(resolved_path)
        _strip_legacy_postman_cookies(raw)
        raw_auth = raw.get("auth")
        auth_cfg: dict[str, Any] = copy.deepcopy(raw_auth) if isinstance(raw_auth, dict) else {}
        old_user = auth_cfg.get("username")
        if old_user and old_user != resolved_username and not (isinstance(old_user, str) and "${" in old_user):
            auth_cfg = {}

        if save_auth == "env":
            auth_cfg["username"] = "${JM_USERNAME}"
            auth_cfg["password"] = "${JM_PASSWORD}"
            save_mode = "session+credentials:env"
        elif save_auth == "password":
            auth_cfg["username"] = username
            auth_cfg["password"] = password
            save_mode = "session+credentials:password"
        else:
            if not (isinstance(auth_cfg.get("username"), str) and "${" in auth_cfg["username"]):
                auth_cfg["username"] = resolved_username
            save_mode = "session"

        auth_cfg["cookies"] = cookies
        if user_id:
            auth_cfg["user_id"] = user_id
        else:
            auth_cfg.pop("user_id", None)
        if jwt_token:
            auth_cfg["jwt_token"] = jwt_token
        else:
            auth_cfg.pop("jwt_token", None)

        raw["auth"] = auth_cfg
        if target_impl == "html" and domain and client_domain:
            _set_domain_for_impl(raw, "html", client_domain)
        _atomic_pack_option(raw, resolved_path)
        saved = True

    result: dict[str, Any] = {
        "status": "success",
        "impl": target_impl,
        "username": resolved_username,
        "user_id": user_id or None,
        "cookies": _mask_secret(cookies) if redact else cookies,
        "jwt_token": _mask_secret(jwt_token) if redact else (jwt_token or None),
        "has_jwt_token": bool(jwt_token),
        "client_domain": client_domain,
        "option_path": str(resolved_path),
        "saved": saved,
        "save_mode": save_mode,
        "redacted": redact,
        "message": (
            f"Logged in as {resolved_username} ({target_impl}) and saved to {resolved_path} ({save_mode})."
            if saved
            else f"Logged in as {resolved_username} ({target_impl}) without modifying {resolved_path}."
        ),
    }
    return result


def get_auth_status(*, option_path: str | Path | None = None, redact: bool = False) -> dict[str, Any]:
    """Inspect persisted option.auth state in option.yml."""
    resolved_path = resolve_option_path(str(option_path) if option_path else None)
    if not resolved_path.exists():
        return {
            "status": "success",
            "authenticated": False,
            "option_path": str(resolved_path),
            "option_exists": False,
            "impl": "api",
            "auth": {},
            "message": f"Option file does not exist yet: {resolved_path}",
            "next_action": "Run `jmai auth login -u <username> -p <password>` to sign in.",
        }

    is_valid, option, error = validate_option_file(resolved_path)
    if not is_valid or option is None:
        return {
            "status": "error",
            "error_code": "invalid_option",
            "option_path": str(resolved_path),
            "message": error,
        }

    raw = _read_raw_option(resolved_path)
    raw_auth = copy.deepcopy(raw.get("auth")) if isinstance(raw.get("auth"), dict) else {}
    impl = str(option.client.get("impl", "api")).lower()
    is_api = impl == "api"
    has_session = bool(option._is_auth_logged_in(is_api))
    has_creds = bool(option.auth.get("username") and option.auth.get("password"))
    authenticated = has_session or has_creds

    auth_view: dict[str, Any] = copy.deepcopy(raw_auth) if isinstance(raw_auth, dict) else {}
    if redact:
        for secret_key in ("password", "cookies", "jwt_token"):
            if secret_key in auth_view:
                auth_view[secret_key] = _mask_secret(auth_view[secret_key])

    payload: dict[str, Any] = {
        "status": "success",
        "authenticated": authenticated,
        "has_session": has_session,
        "has_credentials": has_creds,
        "impl": impl,
        "option_path": str(resolved_path),
        "option_exists": True,
        "redacted": redact,
        "auth": auth_view,
        "message": (
            f"Authenticated via option.auth ({'session' if has_session else 'credentials'}) in {resolved_path}."
            if authenticated
            else f"No active authentication configured in {resolved_path}."
        ),
    }
    if not authenticated:
        payload["next_action"] = "Run `jmai auth login -u <username> -p <password>` to sign in."
    return payload


def perform_auth_logout(
    *, keep_credentials: bool = False, option_path: str | Path | None = None
) -> dict[str, Any]:
    """Remove saved session (and optionally credentials) from option.yml."""
    resolved_path = resolve_option_path(str(option_path) if option_path else None)
    if not resolved_path.exists():
        return {
            "status": "success",
            "option_path": str(resolved_path),
            "cleared_keys": [],
            "message": f"Option file does not exist; nothing to clear ({resolved_path}).",
        }

    raw = _read_raw_option(resolved_path)
    _strip_legacy_postman_cookies(raw)
    cleared: list[str] = []
    auth_cfg = raw.get("auth")
    if isinstance(auth_cfg, dict):
        if keep_credentials:
            for key in ("cookies", "user_id", "jwt_token"):
                if key in auth_cfg:
                    auth_cfg.pop(key, None)
                    cleared.append(key)
            if not auth_cfg:
                raw.pop("auth", None)
        else:
            cleared = sorted(auth_cfg.keys())
            raw.pop("auth", None)
    _atomic_pack_option(raw, resolved_path)
    return {
        "status": "success",
        "option_path": str(resolved_path),
        "keep_credentials": keep_credentials,
        "cleared_keys": cleared,
        "message": f"Cleared auth keys ({', '.join(cleared) if cleared else 'none'}) from {resolved_path}.",
    }


def validate_option_file(config_path: Path) -> tuple[bool, JmOption | None, str]:
    """Validate an option.yml file without letting log: pretty pollute stdout."""
    if not config_path.exists():
        return False, None, f"File not found: {config_path}"

    prev_log_flag = JmModuleConfig.FLAG_ENABLE_JM_LOG
    try:
        raw_option, _ = PackerUtil.unpack(str(config_path))
        if not isinstance(raw_option, dict):
            return False, None, "Could not load configuration (ValueError). Check its format and settings."
        raw_log = raw_option.get("log")
        sanitized = copy.deepcopy(raw_option)
        sanitized.setdefault("filepath", str(config_path))
        sanitized["log"] = False
        with jm_task_context(cli_json_mode=True):
            option = JmOption.construct(sanitized)
        if raw_log == "pretty":
            JmModuleConfig.FLAG_ENABLE_JM_LOG = True
        elif raw_log is None:
            JmModuleConfig.FLAG_ENABLE_JM_LOG = prev_log_flag
        else:
            JmModuleConfig.FLAG_ENABLE_JM_LOG = bool(raw_log)
        return True, option, ""
    except AuthExpiredException:
        JmModuleConfig.FLAG_ENABLE_JM_LOG = prev_log_flag
        return False, None, "Login expired. Sign in again with `jmai auth login`."
    except Exception as exc:
        JmModuleConfig.FLAG_ENABLE_JM_LOG = prev_log_flag
        return False, None, f"Could not load configuration ({type(exc).__name__}). Check its format and settings."


def summarize_option(option: JmOption, *, redact: bool = False) -> dict[str, Any]:
    """Produce a concise structured summary of a validated JmOption."""
    auth_dict = dict(option.auth.src_dict) if hasattr(option.auth, "src_dict") else dict(option.auth)
    if redact:
        for secret_key in ("password", "cookies", "jwt_token"):
            if secret_key in auth_dict:
                auth_dict[secret_key] = _mask_secret(auth_dict[secret_key])
    image_cfg = option.download.get("image", {})
    threading_cfg = option.download.get("threading", {})
    postman_meta = option.client.get("postman", {}).get("meta_data", {})
    return {
        "client": {
            "impl": option.client.get("impl", "api"),
            "async_impl": option.client.get("async_impl"),
            "domain": option.client.get("domain"),
            "proxies": postman_meta.get("proxies") if isinstance(postman_meta, dict) else None,
        },
        "auth": auth_dict,
        "download": {
            "threading": threading_cfg,
            "allowed_suffix": image_cfg.get("allowed_suffix") if isinstance(image_cfg, dict) else None,
            "metadata": option.download.get("metadata"),
            "cover": option.download.get("cover"),
            "progress": option.download.get("progress"),
        },
        "dir_rule": {
            "base_dir": option.dir_rule.base_dir,
            "rule": option.dir_rule.rule_dsl,
            "replace": option.dir_rule.replace,
        },
        "plugins": dict(option.plugins) if option.plugins else {},
    }


def read_option_schema(section: str | None = None) -> dict[str, Any]:
    """Load bundled option_schema.json, optionally narrowed to a top-level section."""
    schema_path = Path(__file__).parent / "skills" / "jmcomic" / "assets" / "option_schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    if not section:
        return dict(schema)
    props = schema.get("properties", {})
    if section not in props:
        available = ", ".join(sorted(props.keys()))
        raise ValueError(f"Unknown schema section '{section}'. Available sections: {available}")
    return {
        "$schema": schema.get("$schema"),
        "section": section,
        "schema": props[section],
    }


def is_telegram_link(value: str) -> bool:
    parsed = urlsplit(value if "://" in value else f"//{value}")
    return parsed.hostname == "t.me"


def fetch_candidate_domains(domain_type: str = "all") -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    if domain_type in ("all", "html"):
        html_domains = set(FALLBACK_HTML_DOMAINS)
        try:
            with _suppress_jm_log():
                raw_html_domains = JmModuleConfig.get_html_domain_all()
            for item in raw_html_domains:
                clean = str(item).strip()
                if clean and not is_telegram_link(clean):
                    html_domains.add(clean.rstrip("/"))
        except Exception:
            pass
        result["html"] = sorted(html_domains)

    if domain_type in ("all", "api"):
        api_domains: set[str] = set()
        try:
            api_list = getattr(JmModuleConfig, "DOMAIN_API_LIST", None)
            if api_list:
                api_domains.update(api_list)
            api_updated = getattr(JmModuleConfig, "DOMAIN_API_UPDATED_LIST", None)
            if api_updated:
                api_domains.update(api_updated)
        except Exception:
            pass
        result["api"] = sorted(api_domains)
    return result


def test_single_domain(domain: str, domain_type: str, option: JmOption, timeout: int = 5) -> dict[str, Any]:
    url_path = "/setting" if domain_type == "api" else "/"
    t0 = time.perf_counter()
    latency_ms: float | None = None
    status_code: int | None = None
    verdict = "error"
    error_detail: str | None = None

    try:
        with _suppress_jm_log():
            client = option.new_jm_client(impl=domain_type, domain_list=[domain])
            resp = client.get(url_path, allow_redirects=False, timeout=timeout)
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        status_code = resp.status_code
        if status_code == 200:
            text = resp.text or ""
            if "Just a moment..." in text or "challenge-platform" in text or "cf-browser-verification" in text:
                verdict = "blocked"
                error_detail = "Cloudflare Challenge"
            else:
                verdict = "available"
        elif status_code in (301, 302, 307, 308):
            verdict = "redirect"
            error_detail = str(resp.headers.get("Location") or resp.headers.get("location") or "")
        else:
            verdict = "http_error"
            error_detail = f"HTTP {status_code}"
    except Exception as exc:
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        error_detail = str(exc)

    return {
        "domain": domain,
        "type": domain_type,
        "verdict": verdict,
        "status_code": status_code,
        "latency_ms": latency_ms,
        "error": error_detail,
    }


def check_domains(
    *,
    domain_type: str = "all",
    option_path: str | Path | None = None,
    timeout: int = 5,
) -> dict[str, Any]:
    option_obj = _load_option_for_ops(resolve_option_path(str(option_path) if option_path else None))
    candidates = fetch_candidate_domains(domain_type)
    results: dict[str, list[dict[str, Any]]] = {}
    working: dict[str, list[str]] = {}
    for kind, domains in candidates.items():
        tested = [test_single_domain(d, kind, option_obj, timeout=timeout) for d in domains]
        tested.sort(key=lambda item: (item["verdict"] != "available", item["latency_ms"] or 999999))
        results[kind] = tested
        working[kind] = [item["domain"] for item in tested if item["verdict"] == "available"]
    return {
        "status": "success",
        "results": results,
        "working": working,
    }


def run_doctor(
    *,
    option_path: str | Path | None = None,
    check_network: bool = False,
    check_updates: bool = False,
) -> dict[str, Any]:
    """Run non-interactive environment, dependency, option, and optional network diagnostics."""
    import jmcomic

    resolved_path = resolve_option_path(str(option_path) if option_path else None)
    option_valid = False
    option_error = ""
    if resolved_path.exists():
        option_valid, _, option_error = validate_option_file(resolved_path)

    optional_deps = {
        "mcp": importlib.util.find_spec("mcp") is not None,
        "watchdog": importlib.util.find_spec("watchdog") is not None,
        "img2pdf": importlib.util.find_spec("img2pdf") is not None,
        "pikepdf": importlib.util.find_spec("pikepdf") is not None,
        "pyzipper": importlib.util.find_spec("pyzipper") is not None,
    }

    report: dict[str, Any] = {
        "status": "success" if (not resolved_path.exists() or option_valid) else "error",
        "python": platform.python_version(),
        "platform": platform.platform(),
        "jmcomic_ai_version": __version__,
        "jmcomic_version": getattr(jmcomic, "__version__", "unknown"),
        "optional_dependencies": optional_deps,
        "option": {
            "path": str(resolved_path),
            "exists": resolved_path.exists(),
            "valid": option_valid if resolved_path.exists() else None,
            "error": option_error or None,
        },
        "detected_local_proxy": detect_local_proxy(),
    }

    if check_updates:
        try:
            req = urllib.request.Request(PYPI_JSON_API, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=5) as resp:
                latest = str(json.load(resp).get("info", {}).get("version") or "")
            report["update_check"] = {
                "current": __version__,
                "latest": latest,
                "update_available": bool(latest and latest != __version__),
            }
        except Exception as exc:
            report["update_check"] = {"error": str(exc)}

    if check_network:
        report["domains"] = check_domains(domain_type="all", option_path=resolved_path)

    return report


def _apk_request(url: str) -> urllib.request.Request:
    return urllib.request.Request(
        url,
        headers={"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT},
    )


def _sha256(path: Path) -> str:
    checksum = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(1024 * 1024):
            checksum.update(chunk)
    return checksum.hexdigest()


def fetch_latest_apk(timeout: float = 30) -> dict[str, Any]:
    """Return metadata for the APK asset in the latest hect0x7/JMComic-APK release."""
    with urllib.request.urlopen(_apk_request(LATEST_APK_RELEASE_API), timeout=timeout) as response:
        release = json.load(response)

    assets = release.get("assets") or []
    apk_assets = [asset for asset in assets if str(asset.get("name", "")).lower().endswith(".apk")]
    if not apk_assets:
        raise RuntimeError("The latest JMComic-APK release does not contain an APK asset")
    if len(apk_assets) > 1:
        raise RuntimeError("The latest JMComic-APK release contains multiple APK assets")

    asset = apk_assets[0]
    name = str(asset["name"])
    download_url = str(asset["browser_download_url"])
    parsed_url = urlsplit(download_url)
    if Path(name).name != name or "\\" in name:
        raise RuntimeError("The latest JMComic-APK release contains an unsafe asset name")
    if parsed_url.scheme != "https" or parsed_url.hostname != "github.com":
        raise RuntimeError("The latest JMComic-APK release contains an unexpected download URL")

    return {
        "version": str(release.get("tag_name") or release.get("name") or "unknown"),
        "release_url": str(release.get("html_url") or ""),
        "name": name,
        "size": int(asset.get("size") or 0),
        "digest": str(asset.get("digest") or ""),
        "download_url": download_url,
    }


def download_apk(asset: dict[str, Any], output_dir: Path, force: bool = False, timeout: float = 60) -> Path:
    """Download one APK asset atomically with size and SHA-256 verification."""
    output_dir = output_dir.expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / str(asset["name"])
    expected_size = int(asset.get("size") or 0)
    digest = str(asset.get("digest") or "")
    expected_sha256 = digest.removeprefix("sha256:") if digest.startswith("sha256:") else ""

    if target.exists() and not force:
        size_matches = expected_size == 0 or target.stat().st_size == expected_size
        digest_matches = not expected_sha256 or _sha256(target) == expected_sha256
        if size_matches and digest_matches:
            return target
        raise FileExistsError(f"Existing file has an unexpected size or digest: {target}. Use --force to replace it")

    temp_path: Path | None = None
    try:
        with urllib.request.urlopen(_apk_request(str(asset["download_url"])), timeout=timeout) as response:
            with tempfile.NamedTemporaryFile(
                dir=output_dir, prefix=f".{target.name}.", suffix=".part", delete=False
            ) as tmp:
                temp_path = Path(tmp.name)
                while chunk := response.read(1024 * 1024):
                    tmp.write(chunk)

        actual_size = temp_path.stat().st_size
        if expected_size and actual_size != expected_size:
            raise RuntimeError(f"APK size mismatch: expected {expected_size} bytes, downloaded {actual_size} bytes")
        if expected_sha256:
            actual_sha256 = _sha256(temp_path)
            if actual_sha256 != expected_sha256:
                raise RuntimeError(f"APK SHA-256 mismatch: expected {expected_sha256}, downloaded {actual_sha256}")
        os.replace(temp_path, target)
        return target
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()
