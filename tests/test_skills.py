"""Tests for cross-platform Agent Skills installation."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

from jmcomic_ai.cli import app
from jmcomic_ai.skills.manager import SkillManager


class TestSkillPlatformTargets(unittest.TestCase):
    def test_platform_target_directories(self):
        home_dir = Path("/test-home")

        self.assertEqual(
            {"claude": home_dir / ".claude" / "skills"},
            SkillManager.get_platform_target_dirs("claude", home_dir),
        )
        self.assertEqual(
            {"codex": home_dir / ".agents" / "skills"},
            SkillManager.get_platform_target_dirs("codex", home_dir),
        )
        self.assertEqual(
            {"gemini": home_dir / ".gemini" / "skills"},
            SkillManager.get_platform_target_dirs("gemini", home_dir),
        )

    def test_all_platform_target_directories(self):
        home_dir = Path("/test-home")
        targets = SkillManager.get_platform_target_dirs("all", home_dir)

        self.assertEqual(["claude", "codex", "gemini"], list(targets))
        self.assertEqual(home_dir / ".claude" / "skills", targets["claude"])
        self.assertEqual(home_dir / ".agents" / "skills", targets["codex"])
        self.assertEqual(home_dir / ".gemini" / "skills", targets["gemini"])

    def test_unknown_platform_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unsupported platform"):
            SkillManager.get_platform_target_dirs("unknown", Path("/test-home"))


class TestSkillPlatformCli(unittest.TestCase):
    def setUp(self):
        self.runner = CliRunner()

    def test_non_interactive_install_and_uninstall_default_to_all_platforms(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            home_dir = Path(temp_dir)
            with patch("pathlib.Path.home", return_value=home_dir):
                install_result = self.runner.invoke(app, ["skills", "install", "--yes"])

            self.assertEqual(0, install_result.exit_code, install_result.output)
            for target_dir in SkillManager.get_platform_target_dirs("all", home_dir).values():
                skill_dir = target_dir / "jmcomic"
                self.assertTrue((skill_dir / "SKILL.md").is_file())
                self.assertTrue((skill_dir / "assets" / "option_schema.json").is_file())
                self.assertTrue((skill_dir / "references" / "account_and_social.md").is_file())
                self.assertFalse((skill_dir / ".jmai-manifest.json").exists())
                self.assertFalse((skill_dir / "scripts").exists())
                self.assertFalse((skill_dir / "references" / "scripts.md").exists())

            with patch("pathlib.Path.home", return_value=home_dir):
                uninstall_result = self.runner.invoke(app, ["skills", "uninstall", "--yes"])

            self.assertEqual(0, uninstall_result.exit_code, uninstall_result.output)
            self.assertIn("Skills uninstalled successfully", uninstall_result.output)
            for target_dir in SkillManager.get_platform_target_dirs("all", home_dir).values():
                self.assertFalse((target_dir / "jmcomic").exists())

    def test_non_interactive_install_explicit_single_platform_is_isolated(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            home_dir = Path(temp_dir)
            with patch("pathlib.Path.home", return_value=home_dir):
                result = self.runner.invoke(app, ["skills", "install", "--platform", "claude", "--yes"])

            self.assertEqual(0, result.exit_code, result.output)
            self.assertTrue((home_dir / ".claude" / "skills" / "jmcomic" / "SKILL.md").is_file())
            self.assertFalse((home_dir / ".agents" / "skills" / "jmcomic").exists())
            self.assertFalse((home_dir / ".gemini" / "skills" / "jmcomic").exists())

    def test_interactive_install_can_select_all_platforms(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            home_dir = Path(temp_dir)
            with patch("pathlib.Path.home", return_value=home_dir):
                result = self.runner.invoke(app, ["skills", "install"], input="4\ny\n")

            self.assertEqual(0, result.exit_code, result.output)
            self.assertIn("Select platforms to install", result.output)
            for target_dir in SkillManager.get_platform_target_dirs("all", home_dir).values():
                self.assertTrue((target_dir / "jmcomic" / "SKILL.md").is_file())

    def test_short_install_and_uninstall_flags(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            home_dir = Path(temp_dir)
            claude_skill_dir = home_dir / ".claude" / "skills" / "jmcomic"
            with patch("pathlib.Path.home", return_value=home_dir):
                install_result = self.runner.invoke(app, ["skills", "-i"], input="1\ny\n")
                self.assertEqual(0, install_result.exit_code, install_result.output)
                self.assertTrue((claude_skill_dir / "SKILL.md").is_file())

                uninstall_result = self.runner.invoke(app, ["skills", "-u"], input="1\ny\n")
                self.assertEqual(0, uninstall_result.exit_code, uninstall_result.output)
                self.assertFalse(claude_skill_dir.exists())

    def test_short_install_and_uninstall_are_mutually_exclusive(self):
        result = self.runner.invoke(app, ["skills", "-i", "-u"])

        self.assertNotEqual(0, result.exit_code)
        self.assertIn("Choose either", result.output)

    def test_install_and_uninstall_all_platforms(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            home_dir = Path(temp_dir)
            with patch("pathlib.Path.home", return_value=home_dir):
                install_result = self.runner.invoke(app, ["skills", "install", "--platform", "all", "--yes"])

                self.assertEqual(0, install_result.exit_code, install_result.output)
                for target_dir in SkillManager.get_platform_target_dirs("all", home_dir).values():
                    self.assertTrue((target_dir / "jmcomic" / "SKILL.md").is_file())

                uninstall_result = self.runner.invoke(
                    app,
                    ["skills", "uninstall", "--platform", "all", "--yes"],
                )

                self.assertEqual(0, uninstall_result.exit_code, uninstall_result.output)
                self.assertIn("Skills uninstalled successfully", uninstall_result.output)
                for target_dir in SkillManager.get_platform_target_dirs("all", home_dir).values():
                    self.assertFalse((target_dir / "jmcomic").exists())

    def test_install_prompt_uses_english(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            result = self.runner.invoke(
                app,
                ["skills", "install", temp_dir],
                input="n\n",
            )

            self.assertEqual(0, result.exit_code, result.output)
            self.assertIn("Installation Structure Preview", result.output)
            self.assertIn("Proceed with installation", result.output)
            self.assertIn("Installation cancelled", result.output)

    def test_manual_language_controls_are_not_supported(self):
        help_result = self.runner.invoke(app, ["skills", "install", "--help"])
        self.assertEqual(0, help_result.exit_code, help_result.output)
        self.assertNotIn("--lang", help_result.output)

        with tempfile.TemporaryDirectory() as temp_dir:
            option_result = self.runner.invoke(app, ["skills", "install", temp_dir, "--lang", "zh"])
            self.assertNotEqual(0, option_result.exit_code)
            self.assertIn("No such option", option_result.output)


class TestSkillManagerSafety(unittest.TestCase):
    def _create_symlink_or_skip(self, link: Path, source: Path) -> None:
        try:
            link.symlink_to(source, target_is_directory=True)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("Creating symlinks requires extra privileges on Windows")
            raise

    def test_uninstalling_symlink_preserves_source_files(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            source_dir = temp_path / "source" / "jmcomic"
            source_dir.mkdir(parents=True)
            source_file = source_dir / "SKILL.md"
            source_file.write_text("source content", encoding="utf-8")

            target_dir = temp_path / "target"
            target_dir.mkdir()
            skill_link = target_dir / "jmcomic"
            self._create_symlink_or_skip(skill_link, source_dir)

            manager = SkillManager()
            manager.skills_source_dir = source_dir
            manager.skill_name = "jmcomic"

            self.assertFalse(manager.uninstall(target_dir))
            self.assertTrue(skill_link.is_symlink())
            self.assertTrue(source_file.is_file())
            self.assertEqual("source content", source_file.read_text(encoding="utf-8"))

    def test_installing_with_overwrite_preserves_symlink(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            source_dir = temp_path / "source" / "jmcomic"
            source_dir.mkdir(parents=True)
            source_file = source_dir / "SKILL.md"
            source_file.write_text("custom local skill", encoding="utf-8")

            target_dir = temp_path / "target"
            target_dir.mkdir()
            skill_link = target_dir / "jmcomic"
            self._create_symlink_or_skip(skill_link, source_dir)

            manager = SkillManager()
            manager.install(target_dir, overwrite=True)

            self.assertTrue(skill_link.is_symlink())
            self.assertEqual("custom local skill", source_file.read_text(encoding="utf-8"))

    def test_cli_warns_and_skips_symlink(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            source_dir = temp_path / "source" / "jmcomic"
            source_dir.mkdir(parents=True)
            source_file = source_dir / "SKILL.md"
            source_file.write_text("source content", encoding="utf-8")

            target_dir = temp_path / "target"
            target_dir.mkdir()
            skill_link = target_dir / "jmcomic"
            self._create_symlink_or_skip(skill_link, source_dir)

            result = CliRunner().invoke(
                app,
                ["skills", "uninstall", str(target_dir), "--yes"],
            )

            self.assertEqual(0, result.exit_code, result.output)
            self.assertIn("Skipped externally managed skill symlink", result.output)
            self.assertTrue(skill_link.is_symlink())
            self.assertTrue(source_file.is_file())

    def test_overwrite_and_uninstall_clean_legacy_scripts_and_scripts_md(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir)
            legacy_skill = target / "jmcomic"
            (legacy_skill / "scripts" / "__pycache__").mkdir(parents=True)
            (legacy_skill / "references").mkdir(parents=True)
            (legacy_skill / "scripts" / "login.py").write_text("# legacy", encoding="utf-8")
            (legacy_skill / "scripts" / "__pycache__" / "login.cpython-310.pyc").write_bytes(b"pyc")
            (legacy_skill / "references" / "scripts.md").write_text("# legacy", encoding="utf-8")

            manager = SkillManager()
            manager.install(target, overwrite=True)

            self.assertFalse((legacy_skill / "scripts").exists())
            self.assertFalse((legacy_skill / "references" / "scripts.md").exists())
            self.assertTrue((legacy_skill / "SKILL.md").is_file())

            self.assertTrue(manager.uninstall(target))
            self.assertFalse(legacy_skill.exists())


if __name__ == "__main__":
    unittest.main()
