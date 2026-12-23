"""Regression tests for JMComic Skill script edge cases."""

import argparse
import asyncio
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from jmcomic_ai.core import JmcomicService
from jmcomic_ai.skills.jmcomic.scripts import (
    account_activity,
    add_favorite_album,
    batch_download,
    comment_action,
    daily_checkin,
    delete_favorite_album,
    discovery,
    doctor,
    download_covers,
    download_photo,
    favorite_albums,
    favorite_folders,
    manage_favorite_folder,
)
from jmcomic_ai.skills.jmcomic.scripts._script_utils import import_error_message


class TestImportErrors(unittest.TestCase):
    def test_missing_target_package_is_reported_as_not_installed(self):
        error = ModuleNotFoundError("missing", name="jmcomic_ai")

        message = import_error_message(error, "jmcomic_ai", "Install it.")

        self.assertEqual(message, "Error: jmcomic_ai not found. Install it.")

    def test_missing_transitive_dependency_is_reported_by_name(self):
        error = ModuleNotFoundError("missing", name="yaml")

        message = import_error_message(error, "jmcomic_ai", "Install it.")

        self.assertIn("dependency 'yaml' is unavailable", message)


class TestFavoriteScripts(unittest.TestCase):
    def test_json_results_and_exit_status(self):
        cases = (
            (favorite_folders, "get_favorite_folders", [], {"folders": [{"id": "4", "name": "Example folder"}]}, 0),
            (
                favorite_albums,
                "browse_favorite_albums",
                [],
                {"albums": [{"id": "123", "title": "Example album"}], "total_count": 1, "page": 1, "folder_id": "0"},
                0,
            ),
            (
                add_favorite_album,
                "add_favorite_album",
                ["--id", "123"],
                {
                    "status": "success",
                    "album_id": "123",
                    "title": "Example album",
                    "message": "漫畫添加到您最喜愛的清單！",
                },
                0,
            ),
            (
                add_favorite_album,
                "add_favorite_album",
                ["--id", "123"],
                {
                    "status": "error",
                    "album_id": "123",
                    "title": "Example album",
                    "message": "Album is already in favorites, so nothing was added.",
                },
                1,
            ),
            (
                delete_favorite_album,
                "delete_favorite_album",
                ["--id", "123"],
                {"status": "success", "album_id": "123", "title": "Example album", "message": "Favorite removed"},
                0,
            ),
            (
                delete_favorite_album,
                "delete_favorite_album",
                ["--id", "123"],
                {
                    "status": "error",
                    "album_id": "123",
                    "title": "Example album",
                    "message": "Album is not in favorites, so nothing was removed.",
                },
                1,
            ),
            (
                daily_checkin,
                "daily_checkin",
                [],
                {"status": "checked_in", "already_checked_in": False, "code": 0, "message": "Reward +20"},
                0,
            ),
            (
                daily_checkin,
                "daily_checkin",
                ["--user-id", "12345"],
                {
                    "status": "already_checked_in",
                    "already_checked_in": True,
                    "code": 1,
                    "message": "Already checked in today.",
                },
                0,
            ),
            (
                daily_checkin,
                "daily_checkin",
                [],
                {"status": "error", "already_checked_in": False, "code": -1, "message": "not logged in"},
                1,
            ),
        )
        scripts_without_export = (add_favorite_album, delete_favorite_album)
        with tempfile.TemporaryDirectory() as temp_dir:
            for module, method, argv, result, expected_exit in cases:
                for export in (False,) if module in scripts_without_export else (False, True):
                    with self.subTest(script=method, export=export, expected_exit=expected_exit):
                        output_path = Path(temp_dir) / method / "nested" / "result.json"
                        args = ["script", *argv]
                        if export:
                            args += ["--output", str(output_path)]
                        service = Mock()
                        getattr(service, method).return_value = result
                        stdout = io.StringIO()
                        exit_code = 0
                        with (
                            patch("sys.argv", args),
                            patch.object(module, "JmcomicService", return_value=service),
                            redirect_stdout(stdout),
                        ):
                            try:
                                module.main()
                            except SystemExit as exc:
                                exit_code = exc.code

                        output_text = output_path.read_text(encoding="utf-8") if export else stdout.getvalue()
                        self.assertEqual(result, json.loads(output_text))
                        self.assertEqual(expected_exit, exit_code)


    def test_action_commands_reject_invalid_inputs_before_network(self):
        service = object.__new__(JmcomicService)
        service.logger = Mock()
        with patch("jmcomic_ai.core.JmcomicService", return_value=service), patch.object(service, "get_client") as client:
            for module, command, field in (
                (account_activity, "update-tags --tags ,", "tags"),
                (comment_action, "delete --comment-id 0", "comment_id"),
                (discovery, "week --page 0", "page"),
                (manage_favorite_folder, "move --id 123 --folder-id 0", "folder_id"),
            ):
                stdout = io.StringIO()
                with self.subTest(command=command), patch("sys.argv", ["script", *command.split()]), redirect_stdout(stdout):
                    with self.assertRaises(SystemExit) as error:
                        module.main()
                    self.assertEqual(1, error.exception.code)
                    self.assertIn(field, json.loads(stdout.getvalue())["message"])
            client.assert_not_called()


class TestIdParsing(unittest.TestCase):
    def test_file_inputs_ignore_indented_comments_and_normalize_ids(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = Path(temp_dir) / "ids.txt"
            input_path.write_text(
                "  # ignored comment\nJM123\nhttps://18comic.vip/album/456\n\n",
                encoding="utf-8",
            )
            args = argparse.Namespace(ids=None, file=str(input_path))

            self.assertEqual(batch_download.load_album_ids(args), ["123", "456"])
            self.assertEqual(download_covers.load_album_ids(args), ["123", "456"])

    def test_photo_file_inputs_use_jmcomic_parser(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = Path(temp_dir) / "ids.txt"
            input_path.write_text("  # ignored comment\nJM789\nhttps://18comic.vip/photo/456\n", encoding="utf-8")
            args = argparse.Namespace(ids=None, file=str(input_path))

            self.assertEqual(download_photo.load_photo_ids(args), ["789", "456"])


class TestCancellation(unittest.TestCase):
    def test_batch_download_propagates_cancellation(self):
        args = SimpleNamespace(ids="1", file=None, option=None)
        service = Mock()
        service.download_batch = AsyncMock(side_effect=asyncio.CancelledError)

        with (
            patch.object(batch_download, "parse_args", return_value=args),
            patch.object(batch_download, "JmcomicService", return_value=service),
            self.assertRaises(asyncio.CancelledError),
        ):
            asyncio.run(batch_download.main())

    def test_photo_download_propagates_cancellation(self):
        args = SimpleNamespace(ids="1", file=None, option=None)
        service = Mock()
        service.download_batch = AsyncMock(side_effect=asyncio.CancelledError)

        with (
            patch.object(download_photo, "parse_args", return_value=args),
            patch.object(download_photo, "JmcomicService", return_value=service),
            self.assertRaises(asyncio.CancelledError),
        ):
            asyncio.run(download_photo.main())


class TestCoverOutput(unittest.TestCase):
    def test_script_passes_custom_output_directory_to_service(self):
        service = Mock()
        service.download_cover.return_value = "ok"
        output_dir = Path("custom") / "my_covers"

        success_count, failed_ids = download_covers.download_covers(service, ["123"], output_dir)

        self.assertEqual((success_count, failed_ids), (1, []))
        service.download_cover.assert_called_once_with("123", output_dir=str(output_dir))

    def test_service_creates_and_uses_custom_output_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir) / "nested" / "my_covers"
            client = Mock()
            service = JmcomicService.__new__(JmcomicService)
            service.get_client = Mock(return_value=client)
            service.logger = Mock()

            message = service.download_cover("123", output_dir=str(output_dir))

            client.download_album_cover.assert_called_once_with("123", str(output_dir / "123.jpg"))
            self.assertTrue(output_dir.is_dir())
            self.assertIn(str(output_dir / "123.jpg"), message)


class TestDoctorDomainFiltering(unittest.TestCase):
    def test_only_telegram_links_are_filtered(self):
        self.assertTrue(doctor.is_telegram_link("t.me/hcomic18"))
        self.assertTrue(doctor.is_telegram_link("https://t.me/hcomic18"))
        self.assertFalse(doctor.is_telegram_link("jm-88.cc/ZNPJam"))
        self.assertFalse(doctor.is_telegram_link("18comic.vip"))

    def test_network_check_skips_telegram_but_tests_path_candidate(self):
        import jmcomic

        tested_domains = []
        option = Mock()

        def new_client(*, impl, domain_list):
            self.assertEqual(impl, "html")
            tested_domains.extend(domain_list)
            return Mock()

        def launch(*, iter_objs, apply_each_obj_func):
            for domain in iter_objs:
                apply_each_obj_func(domain)

        option.new_jm_client.side_effect = new_client
        discovered = {"18comic.vip", "jm-88.cc/ZNPJam", "t.me/hcomic18"}

        with (
            patch.object(jmcomic.JmModuleConfig, "get_html_domain_all", return_value=discovered),
            patch.object(jmcomic.JmOption, "default", return_value=option),
            patch.object(jmcomic, "disable_jm_log"),
            patch.object(jmcomic, "multi_thread_launcher", side_effect=launch),
        ):
            self.assertTrue(doctor.check_network())

        self.assertCountEqual(tested_domains, ["18comic.vip", "jm-88.cc/ZNPJam"])

    def test_network_check_reports_domain_discovery_error(self):
        import jmcomic

        with (
            patch.object(
                jmcomic.JmModuleConfig,
                "get_html_domain_all",
                side_effect=RuntimeError("publish page unavailable"),
            ),
            patch.object(jmcomic.JmOption, "default", return_value=Mock()),
            patch.object(jmcomic, "disable_jm_log"),
            patch("builtins.print") as print_mock,
        ):
            self.assertFalse(doctor.check_network())

        output = "\n".join(" ".join(map(str, call.args)) for call in print_mock.call_args_list)
        self.assertIn("Domain discovery failed: publish page unavailable", output)


class TestDoctorUpdateCheck(unittest.TestCase):
    def test_parse_version_numeric_and_prerelease_ordering(self):
        # Numeric comparison must beat lexicographical order ("0.1.14" > "0.1.9").
        self.assertGreater(doctor.parse_version("0.1.14"), doctor.parse_version("0.1.9"))
        self.assertGreater(doctor.parse_version("2.7.17"), doctor.parse_version("2.7.9"))
        self.assertEqual(doctor.parse_version("2.7"), doctor.parse_version("2.7.0"))

        ordered = [
            "0.1.14.dev0",
            "0.1.14a1",
            "0.1.14b1",
            "0.1.14rc1",
            "0.1.14",
            "0.1.14.post1",
            "0.1.15",
        ]
        parsed = [doctor.parse_version(v) for v in ordered]
        self.assertTrue(all(item is not None for item in parsed))
        self.assertEqual(parsed, sorted(parsed))
        self.assertIsNone(doctor.parse_version("not-a-version"))

    def test_check_dependencies_prints_both_versions(self):
        import io
        from contextlib import redirect_stdout

        import jmcomic

        import jmcomic_ai

        stdout = io.StringIO()
        with redirect_stdout(stdout):
            self.assertTrue(doctor.check_dependencies())
        output = stdout.getvalue()
        self.assertIn(f"jmcomic version: {jmcomic.__version__}", output)
        self.assertIn(f"jmcomic_ai version: {jmcomic_ai.__version__}", output)

    def test_check_updates_up_to_date(self):
        import io
        from contextlib import redirect_stdout

        import jmcomic

        import jmcomic_ai

        latest_map = {
            "jmcomic-ai": jmcomic_ai.__version__,
            "jmcomic": jmcomic.__version__,
        }
        stdout = io.StringIO()
        with (
            patch.object(doctor, "fetch_pypi_latest_version", side_effect=lambda pkg, timeout=3.0: latest_map[pkg]),
            redirect_stdout(stdout),
        ):
            doctor.check_updates()
        output = stdout.getvalue()
        self.assertIn("is up to date", output)
        self.assertNotIn("jmai update", output)
        self.assertNotIn("jmai skills install", output)

    def test_check_updates_outdated_jmai_shows_update_and_skills_install_hints(self):
        import io
        from contextlib import redirect_stdout

        import jmcomic

        import jmcomic_ai

        latest_map = {"jmcomic-ai": "0.1.14", "jmcomic": "2.7.17"}
        stdout = io.StringIO()
        with (
            patch.object(jmcomic_ai, "__version__", "0.1.9"),
            patch.object(jmcomic, "__version__", "2.7.17"),
            patch.object(doctor, "fetch_pypi_latest_version", side_effect=lambda pkg, timeout=3.0: latest_map[pkg]),
            redirect_stdout(stdout),
        ):
            doctor.check_updates()
        output = stdout.getvalue()
        self.assertIn("jmcomic-ai: 0.1.9 -> 0.1.14 available", output)
        self.assertIn("jmai update --dry-run", output)
        self.assertIn("jmai update", output)
        self.assertIn("jmai skills install", output)

    def test_check_updates_only_jmcomic_outdated_shows_jmcomic_hint(self):
        import io
        from contextlib import redirect_stdout

        import jmcomic

        import jmcomic_ai

        latest_map = {"jmcomic-ai": "0.1.14", "jmcomic": "2.7.17"}
        stdout = io.StringIO()
        with (
            patch.object(jmcomic_ai, "__version__", "0.1.14"),
            patch.object(jmcomic, "__version__", "2.7.9"),
            patch.object(doctor, "fetch_pypi_latest_version", side_effect=lambda pkg, timeout=3.0: latest_map[pkg]),
            redirect_stdout(stdout),
        ):
            doctor.check_updates()
        output = stdout.getvalue()
        self.assertIn("jmcomic: 2.7.9 -> 2.7.17 available", output)
        self.assertIn("upgrade jmcomic", output)
        self.assertNotIn("jmai skills install", output)

    def test_check_updates_network_timeout_is_non_blocking_for_main_exit_code(self):
        import io
        from contextlib import redirect_stdout
        from urllib.error import URLError

        stdout = io.StringIO()
        with (
            patch.object(doctor, "check_dependencies", return_value=True),
            patch.object(doctor, "check_config"),
            patch.object(doctor, "check_network", return_value=True),
            patch.object(doctor, "urlopen", side_effect=URLError("timed out")),
            redirect_stdout(stdout),
        ):
            # Must complete normally without raising SystemExit(1) when PyPI is unreachable.
            doctor.main()
        output = stdout.getvalue()
        self.assertIn("skipped update check", output)


if __name__ == "__main__":
    unittest.main()
