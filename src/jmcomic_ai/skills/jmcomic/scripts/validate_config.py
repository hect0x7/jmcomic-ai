#!/usr/bin/env python3
"""
Configuration validation and conversion tool.
Validates option.yml files and converts between formats.

Usage:
    python scripts/validate_config.py ~/.jmcomic/option.yml
    python scripts/validate_config.py --convert-to-json option.yml
"""

import argparse
import copy
import json
import sys
from pathlib import Path

try:
    from ._script_utils import exit_for_import_error
except ImportError:
    from _script_utils import exit_for_import_error  # type: ignore[no-redef]

try:
    from jmcomic import AuthExpiredException, JmModuleConfig, JmOption, PackerUtil, jm_task_context
except ImportError as exc:
    exit_for_import_error(exc, "jmcomic", "Please install: pip install jmcomic")


def parse_args():
    parser = argparse.ArgumentParser(description="Validate and convert JMComic configuration")
    parser.add_argument(
        "config_file",
        type=str,
        help="Path to option.yml file to validate"
    )
    parser.add_argument(
        "--convert-to-json",
        action="store_true",
        help="Convert YAML config to JSON format"
    )
    parser.add_argument(
        "--output",
        type=str,
        help="Output file path for conversion (default: same name with .json extension)"
    )
    return parser.parse_args()


def validate_config(config_path: Path) -> tuple[bool, JmOption | None, str]:
    """
    Validate configuration file

    Returns:
        (is_valid, option_object, error_message)
    """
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
        # Disable jm_log during validation so log: pretty and after_init plugins
        # cannot clear handlers or print ANSI/Rich banners to stdout.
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
        return False, None, "Login expired. Sign in again or update auth.cookies."
    except Exception as e:
        JmModuleConfig.FLAG_ENABLE_JM_LOG = prev_log_flag
        return False, None, f"Could not load configuration ({type(e).__name__}). Check its format and settings."


def convert_to_json(option: JmOption, output_path: Path):
    """Convert JmOption to JSON format"""
    try:
        option_dict = option.deconstruct()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(option_dict, f, indent=2, ensure_ascii=False)
        return True, ""
    except Exception as e:
        return False, str(e)


def print_config_summary(option: JmOption):
    """Print a summary of the configuration"""
    print("\n📋 Configuration Summary:")
    print(f"{'='*50}")

    # Client settings
    print("🌐 Client:")
    print(f"  - Implementation: {option.client.get('impl', 'html')}")
    print(f"  - Async implementation: {option.client.get('async_impl') or 'auto (follows impl)'}")
    if 'domain' in option.client:
        print(f"  - Domain: {option.client['domain']}")

    # Auth settings (never print secrets or raw cookies)
    auth = option.auth
    postman_meta = option.client.get('postman', {}).get('meta_data', {})
    has_auth_user = bool(auth.get("username"))
    has_auth_pwd = bool(auth.get("password"))
    has_cookies = bool(auth.get("cookies") or postman_meta.get("cookies"))
    if has_auth_user or has_auth_pwd or has_cookies or auth.get("jwt_token"):
        print("\n🔐 Auth:")
        if has_auth_user:
            print(f"  - Username: {auth.get('username')}")
        if has_auth_pwd:
            print("  - Password: configured (redacted)")
        if auth.get("jwt_token"):
            print("  - JWT: present (runtime only)")
        if has_cookies:
            source = "auth.cookies" if auth.get("cookies") else "client.postman.meta_data.cookies"
            print(f"  - Cookies: configured ({source})")

    # Download settings
    print("\n📥 Download:")
    threading = option.download.get('threading', {})
    print(f"  - Image threads: {threading.get('image', 20)}")
    print(f"  - Photo threads: {threading.get('photo', 5)}")
    image_cfg = option.download.get('image', {})
    allowed_suffix = image_cfg.get('allowed_suffix') if isinstance(image_cfg, dict) else None
    if allowed_suffix:
        print(f"  - Allowed suffixes: {allowed_suffix}")
    metadata_cfg = option.download.get('metadata')
    if metadata_cfg:
        print(f"  - Metadata: {metadata_cfg}")
    cover_cfg = option.download.get('cover')
    if cover_cfg:
        print(f"  - Cover: {cover_cfg}")
    progress_cfg = option.download.get('progress')
    if progress_cfg:
        print(f"  - Progress: {progress_cfg}")

    # Directory settings
    print("\n📂 Directory:")
    print(f"  - Base dir: {option.dir_rule.base_dir}")
    print(f"  - Rule: {option.dir_rule.rule_dsl}")
    if option.dir_rule.replace:
        print(f"  - Replace rules: {option.dir_rule.replace}")

    # Proxy settings
    postman_meta = option.client.get('postman', {}).get('meta_data', {})
    if 'proxies' in postman_meta:
        print("\n🔒 Proxy:")
        proxies = postman_meta['proxies']
        if isinstance(proxies, dict):
            for key, value in proxies.items():
                print(f"  - {key}: {value}")
        else:
            print(f"  - {proxies}")

    print(f"{'='*50}")


def main():
    args = parse_args()
    config_path = Path(args.config_file).resolve()

    print(f"🔍 Validating configuration file: {config_path}")

    # Validate
    is_valid, option, error_msg = validate_config(config_path)

    if not is_valid:
        print("\n❌ Validation Failed:")
        print(f"   {error_msg}")
        sys.exit(1)

    print("✅ Configuration is valid!")

    # Print summary
    print_config_summary(option)

    # Convert to JSON if requested
    if args.convert_to_json:
        output_path = Path(args.output) if args.output else config_path.with_suffix('.json')
        print(f"\n🔄 Converting to JSON: {output_path}")

        success, error = convert_to_json(option, output_path)
        if success:
            print(f"✅ Successfully converted to {output_path}")
        else:
            print(f"❌ Conversion failed: {error}")
            sys.exit(1)


if __name__ == "__main__":
    main()
