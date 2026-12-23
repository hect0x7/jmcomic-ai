#!/usr/bin/env python3
"""
Diagnostic tool for the JMComic Skill.
Checks environment, dependencies, and network connectivity.

Usage:
    python scripts/doctor.py
"""

import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

try:
    from ._script_utils import import_error_message
except ImportError:
    from _script_utils import import_error_message  # type: ignore[no-redef]


PYPI_TIMEOUT_SECONDS = 3.0

_PEP440_RE = re.compile(
    r"^\s*v?"
    r"(?:(?P<epoch>\d+)!)?"
    r"(?P<release>\d+(?:\.\d+)*)"
    r"(?:[-_.]?(?P<pre_l>a|alpha|b|beta|c|rc|pre|preview)[-_.]?(?P<pre_n>\d*))?"
    r"(?:(?:-(?P<post_n1>\d+))|(?:[-_.]?(?:post|rev|r)[-_.]?(?P<post_n2>\d*)))?"
    r"(?:[-_.]?(?P<dev_l>dev)[-_.]?(?P<dev_n>\d*))?"
    r"(?:\+.*)?\s*$",
    re.IGNORECASE,
)

_PRE_ORDER = {
    "a": 0,
    "alpha": 0,
    "b": 1,
    "beta": 1,
    "c": 2,
    "rc": 2,
    "pre": 2,
    "preview": 2,
}


def parse_version(version_str: str) -> tuple[int, tuple[int, ...], int, int, int, int, int, int, int] | None:
    """Parse a PEP 440 version string into a comparable numeric tuple, or None if invalid."""
    match = _PEP440_RE.match(version_str)
    if match is None:
        return None

    epoch = int(match.group("epoch") or 0)
    release = tuple(int(part) for part in match.group("release").split("."))
    while len(release) > 1 and release[-1] == 0:
        release = release[:-1]

    pre_l = match.group("pre_l")
    post_n = match.group("post_n1") if match.group("post_n1") is not None else match.group("post_n2")
    dev_l = match.group("dev_l")

    has_post = post_n is not None
    post_flag = 1 if has_post else 0
    post_num = int(post_n or 0) if has_post else 0

    has_dev = dev_l is not None
    dev_flag = 0 if has_dev else 1
    dev_num = int(match.group("dev_n") or 0) if has_dev else 0

    if pre_l is None and not has_post and has_dev:
        stage, pre_rank, pre_num = -1, 0, 0
    elif pre_l is not None:
        stage = 0
        pre_rank = _PRE_ORDER[pre_l.lower()]
        pre_num = int(match.group("pre_n") or 0)
    else:
        stage, pre_rank, pre_num = 1, 0, 0

    return (epoch, release, stage, pre_rank, pre_num, post_flag, post_num, dev_flag, dev_num)


def fetch_pypi_latest_version(package_name: str, timeout: float = PYPI_TIMEOUT_SECONDS) -> str:
    """Fetch the latest version string for a package from PyPI JSON API."""
    req = Request(
        f"https://pypi.org/pypi/{package_name}/json",
        headers={"Accept": "application/json", "User-Agent": "jmcomic-ai-doctor"},
    )
    with urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    version = payload["info"]["version"]
    if not isinstance(version, str) or not version.strip():
        raise ValueError(f"Invalid version payload for {package_name}")
    return version.strip()


def is_telegram_link(value: str) -> bool:
    """Return whether a discovered value points to Telegram rather than JMComic."""
    parsed = urlsplit(value if "://" in value else f"//{value}")
    return parsed.hostname == "t.me"


def check_python_version():
    print(f"🐍 Python version: {sys.version.split()[0]}")


def check_dependencies():
    print("📦 Checking dependencies...")
    success = True
    try:
        import jmcomic

        print(f"✅ jmcomic version: {jmcomic.__version__}")
    except ImportError as exc:
        print(f"❌ {import_error_message(exc, 'jmcomic', 'Please install: pip install jmcomic')}")
        success = False

    try:
        import jmcomic_ai
        from jmcomic_ai.core import JmcomicService  # noqa: F401

        print(f"✅ jmcomic_ai version: {jmcomic_ai.__version__} (core is accessible)")
    except ImportError as exc:
        print(f"❌ {import_error_message(exc, 'jmcomic_ai', 'Please ensure the package is installed.')}")
        success = False

    return success


def check_updates(timeout: float = PYPI_TIMEOUT_SECONDS) -> None:
    """Non-blocking PyPI version check for jmcomic-ai and jmcomic. Never affects exit code."""
    print("🔄 Checking for package updates (PyPI)...")

    packages: list[tuple[str, str]] = []
    try:
        import jmcomic_ai

        packages.append(("jmcomic-ai", jmcomic_ai.__version__))
    except ImportError:
        pass
    try:
        import jmcomic

        packages.append(("jmcomic", jmcomic.__version__))
    except ImportError:
        pass

    if not packages:
        print("ℹ️ No installed jmcomic packages found to check.")
        return

    outdated: dict[str, tuple[str, str]] = {}
    for pkg_name, local_ver in packages:
        try:
            latest_ver = fetch_pypi_latest_version(pkg_name, timeout=timeout)
        except Exception as exc:
            print(f"⚠️ {pkg_name}: skipped update check ({exc}).")
            continue

        local_parsed = parse_version(local_ver)
        latest_parsed = parse_version(latest_ver)
        if local_parsed is None or latest_parsed is None:
            print(f"ℹ️ {pkg_name}: installed {local_ver}, PyPI latest {latest_ver}.")
            continue

        if latest_parsed > local_parsed:
            outdated[pkg_name] = (local_ver, latest_ver)
            print(f"⬆️ {pkg_name}: {local_ver} -> {latest_ver} available.")
        else:
            print(f"✅ {pkg_name}: {local_ver} is up to date (PyPI: {latest_ver}).")

    if "jmcomic-ai" in outdated:
        print("💡 To upgrade jmcomic-ai: jmai update --dry-run (preview), then jmai update")
        print("💡 After upgrading, sync local skill copies: jmai skills install")
    elif "jmcomic" in outdated:
        print("💡 To upgrade jmcomic: run 'jmai update' or upgrade jmcomic in this environment (e.g. pip install -U jmcomic)")


def check_network():
    """
    检查网络连接性，测试当前IP可以访问哪些禁漫域名
    使用 jmcomic 2.7.1+ 提供的官方域名发现 API
    """
    print("🌐 Checking network connectivity (Dynamic Domain Discovery)...")
    try:
        from jmcomic import JmModuleConfig, JmOption, disable_jm_log, multi_thread_launcher
    except ImportError as exc:
        print(f"❌ {import_error_message(exc, 'jmcomic', 'Please install: pip install jmcomic')}")
        return False

    # 禁用 jmcomic 的冗余日志输出
    disable_jm_log()

    option = JmOption.default()

    # 1. 获取所有域名
    print("📡 Fetching latest domain list from the JMComic publish page...")
    try:
        discovered_domains = set(JmModuleConfig.get_html_domain_all())
    except Exception as exc:
        print(f"❌ Domain discovery failed: {exc}")
        discovered_domains = set()

    telegram_links = {domain for domain in discovered_domains if is_telegram_link(domain)}
    domain_set = discovered_domains - telegram_links

    if telegram_links:
        print(f"ℹ️ Ignored {len(telegram_links)} Telegram publish link(s).")

    if not domain_set:
        print("❌ Failed to discover domains from the JMComic publish page. You might need to configure a proxy.")
        return False

    print(f"🔍 Discovered {len(domain_set)} domains. Testing business connectivity...")

    # 2. 测试每个域名
    domain_status_dict = {}

    def test_domain(domain: str):
        """测试单个域名的可用性"""
        client = option.new_jm_client(impl="html", domain_list=[domain])
        status = "ok"

        try:
            # 测试一个已知的通用相册ID
            client.get_album_detail("123456")
        except Exception as e:
            status = str(e.args)

        domain_status_dict[domain] = status

    multi_thread_launcher(
        iter_objs=domain_set,
        apply_each_obj_func=test_domain,
    )

    # 3. 输出测试结果
    print("\n" + "=" * 50)
    print("Domain Test Results:")
    print("=" * 50)

    ok_domains = []
    for domain, status in sorted(domain_status_dict.items()):
        if status == "ok":
            print(f"✅ {domain}: {status}")
            ok_domains.append(domain)
        else:
            # 截断过长的错误信息
            error_msg = status[:60] + "..." if len(status) > 60 else status
            print(f"❌ {domain}: {error_msg}")

    # 4. 输出总结
    print("=" * 50)
    if ok_domains:
        print(f"✨ Network summary: {len(ok_domains)}/{len(domain_set)} domains are working.")
        print("💡 Recommended HTML domain pool for config:")
        for domain in sorted(ok_domains):
            print(f"   - {domain}")
    else:
        print("❌ All discovered domains failed. You likely need to configure a proxy.")

    return bool(ok_domains)


def check_config():
    print("⚙️ Checking configuration...")
    config_path = Path.home() / ".jmcomic" / "option.yml"
    if config_path.exists():
        print(f"✅ Config found at: {config_path}")
    else:
        print("ℹ️ Config not found at default location (~/.jmcomic/option.yml). Using built-in defaults.")


def main():
    print("🏥 JMComic Skill Doctor - Diagnostic Report\n" + "=" * 45)
    check_python_version()
    print("-" * 20)
    dependencies_ok = check_dependencies()
    print("-" * 20)
    check_updates()
    print("-" * 20)
    check_config()
    print("-" * 20)
    network_ok = check_network()
    print("=" * 45 + "\n✨ Diagnostic complete.")

    if not dependencies_ok or not network_ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
