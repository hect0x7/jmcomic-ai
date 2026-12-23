"""Tests for the configuration validation Skill script."""

import importlib.util
import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from jmcomic import JmModuleConfig, JmOption, jm_logger

from jmcomic_ai.skills.jmcomic.scripts import validate_config


class TestValidateConfigScript(unittest.TestCase):
    def test_default_dir_rule_is_printed(self):
        option = JmOption.default()
        stdout = io.StringIO()

        with redirect_stdout(stdout):
            validate_config.print_config_summary(option)

        self.assertIn(f"Rule: {option.dir_rule.rule_dsl}", stdout.getvalue())

    def test_custom_dir_rule_is_printed(self):
        option = JmOption.default()
        option.dir_rule.rule_dsl = "Bd_Aid_Pindex"
        stdout = io.StringIO()

        with redirect_stdout(stdout):
            validate_config.print_config_summary(option)

        self.assertIn("Rule: Bd_Aid_Pindex", stdout.getvalue())

    def test_json_conversion_creates_parent_directories(self):
        option = JmOption.default()

        with tempfile.TemporaryDirectory() as temp_dir:
            output_path = Path(temp_dir) / "nested" / "option.json"
            success, error = validate_config.convert_to_json(option, output_path)

            self.assertTrue(success, error)
            self.assertTrue(output_path.is_file())

    def test_auth_and_async_impl_summary_redacts_secrets(self):
        option = JmOption.construct(
            {
                "client": {"impl": "html", "async_impl": None},
                "auth": {
                    "username": "demo_user",
                    "jwt_token": "runtime-marker",
                    "password": "CANARY_SECRET_PASSWORD_999",
                    "cookies": {"AVS": "CANARY_COOKIE_VALUE_888"},
                },
            }
        )
        stdout = io.StringIO()

        with redirect_stdout(stdout):
            validate_config.print_config_summary(option)

        output = stdout.getvalue()
        self.assertIn("Async implementation: auto (follows impl)", output)
        self.assertIn("Username: demo_user", output)
        self.assertIn("Password: configured (redacted)", output)
        self.assertIn("JWT: present", output)
        self.assertNotIn("runtime-marker", output)
        self.assertIn("Cookies: configured (auth.cookies)", output)
        self.assertNotIn("CANARY_SECRET_PASSWORD_999", output)
        self.assertNotIn("CANARY_COOKIE_VALUE_888", output)

    def test_validate_config_suppresses_pretty_and_progress_side_effects(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            cfg = root / "option.yml"
            cfg.write_text(
                'version: "2.1"\n'
                "log: pretty\n"
                "download:\n"
                "  progress: true\n"
                "  metadata: [jms, comicinfo]\n"
                "  cover: _3x4\n"
                "  image:\n"
                "    allowed_suffix: [.jpg, .webp]\n"
                "dir_rule:\n"
                "  rule: Bd/Atitle\n"
                "  replace:\n"
                "    old: new\n",
                encoding="utf-8",
            )
            orig_cwd = os.getcwd()
            orig_downloader = JmModuleConfig.CLASS_DOWNLOADER
            orig_async_downloader = JmModuleConfig.CLASS_ASYNC_DOWNLOADER
            orig_handlers = list(jm_logger.handlers)
            orig_log_flag = JmModuleConfig.FLAG_ENABLE_JM_LOG
            real_find_spec = importlib.util.find_spec

            def fake_find_spec(name, package=None):
                if name == "rich":
                    return None
                return real_find_spec(name, package)

            stdout = io.StringIO()
            try:
                os.chdir(root)
                with (
                    patch("importlib.util.find_spec", side_effect=fake_find_spec),
                    redirect_stdout(stdout),
                ):
                    is_valid, option, error = validate_config.validate_config(cfg)
            finally:
                os.chdir(orig_cwd)
                JmModuleConfig.CLASS_DOWNLOADER = orig_downloader
                JmModuleConfig.CLASS_ASYNC_DOWNLOADER = orig_async_downloader
                JmModuleConfig.FLAG_ENABLE_JM_LOG = orig_log_flag

            self.assertTrue(is_valid, error)
            self.assertIsNotNone(option)
            self.assertEqual("", stdout.getvalue())
            self.assertFalse((root / "jmcomic-download.log").exists())
            self.assertEqual(orig_handlers, list(jm_logger.handlers))
            self.assertIs(orig_downloader, JmModuleConfig.CLASS_DOWNLOADER)
            self.assertIs(orig_async_downloader, JmModuleConfig.CLASS_ASYNC_DOWNLOADER)

            summary_out = io.StringIO()
            with redirect_stdout(summary_out):
                validate_config.print_config_summary(option)
            summary = summary_out.getvalue()
            self.assertIn("Allowed suffixes: ['.jpg', '.webp']", summary)
            self.assertIn("Metadata: ['jms', 'comicinfo']", summary)
            self.assertIn("Cover: _3x4", summary)
            self.assertIn("Progress: True", summary)
            self.assertIn("Replace rules: {'old': 'new'}", summary)

    def test_default_summary_omits_unset_2_7_17_shortcuts(self):
        option = JmOption.default()
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            validate_config.print_config_summary(option)
        output = stdout.getvalue()
        for label in ("Allowed suffixes:", "Metadata:", "Cover:", "Progress:", "Replace rules:"):
            self.assertNotIn(label, output)


if __name__ == "__main__":
    unittest.main()
