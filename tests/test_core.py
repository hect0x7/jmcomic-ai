"""
Unit tests for core logic and upstream compatibility that do not require network access.

These tests cover the shared friendly-vocabulary mappings used by both
`search_album` and `browse_albums`, ensuring the two tools keep an identical
`order_by` / `time_range` vocabulary, plus the jmcomic API and option schema
contract required by the declared dependency baseline (see CHANGELOG 0.0.10).
"""

import asyncio
import importlib.util
import io
import json
import logging
import os
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from jmcomic import (
    JmAlbumComment,
    JmAlbumCommentPage,
    JmApiClient,
    JmApiResp,
    JmcomicClient,
    JmDailyCheckinResp,
    JmHtmlClient,
    JmModuleConfig,
    JmOption,
    jm_log,
    jm_logger,
    jm_task_context,
)

from jmcomic_ai.core import (
    FAVORITE_ORDER_BY_MAP,
    GLOBAL_LOG_HANDLER_NAME,
    ORDER_BY_MAP,
    TIME_RANGE_MAP,
    JmcomicService,
    _configure_logger_file_only,
    _get_global_file_handler,
    _serialize_download_result,
)


class TestSharedMappings(unittest.TestCase):
    def test_order_by_friendly_keys(self):
        """search_album and browse_albums share these friendly order_by values."""
        expected = {"latest", "likes", "views", "pictures", "score", "comments"}
        self.assertEqual(expected, set(ORDER_BY_MAP.keys()))
        # Every value maps to a non-empty magic constant code.
        for code in ORDER_BY_MAP.values():
            self.assertTrue(code)

    def test_time_range_friendly_keys(self):
        """'day' and 'today' are accepted aliases for the same range."""
        expected = {"all", "day", "today", "week", "month"}
        self.assertEqual(expected, set(TIME_RANGE_MAP.keys()))
        self.assertEqual(TIME_RANGE_MAP["day"], TIME_RANGE_MAP["today"])

    def test_favorite_order_by_friendly_keys(self):
        """The favorites list has its own sort vocabulary, separate from search and browse."""
        self.assertEqual({"favorite_time", "update_time"}, set(FAVORITE_ORDER_BY_MAP.keys()))
        self.assertFalse(set(FAVORITE_ORDER_BY_MAP) & set(ORDER_BY_MAP))


class TestLoggingConfiguration(unittest.TestCase):
    def test_logger_uses_shared_files_without_console_or_root_propagation(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            logger = logging.Logger("jmcomic_ai.test.file_only")
            console_handler = logging.StreamHandler()
            task_handler = logging.FileHandler(Path(temp_dir) / "task.log", encoding="utf-8")
            global_handler = logging.FileHandler(Path(temp_dir) / "global.log", encoding="utf-8")
            logger.addHandler(console_handler)
            logger.addHandler(task_handler)

            try:
                _configure_logger_file_only(logger, global_handler)

                self.assertNotIn(console_handler, logger.handlers)
                self.assertIn(task_handler, logger.handlers)
                self.assertIn(global_handler, logger.handlers)
                self.assertFalse(logger.propagate)
            finally:
                task_handler.close()
                global_handler.close()

    @unittest.skipIf(os.name == "nt", "Creating symlinks requires extra privileges on Windows")
    def test_global_handler_is_reused_for_symlinked_log_path(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            real_dir = temp_path / "real"
            real_dir.mkdir()
            linked_dir = temp_path / "linked"
            linked_dir.symlink_to(real_dir, target_is_directory=True)

            logger = logging.getLogger("jmcomic_ai")
            handler = logging.FileHandler(linked_dir / "shared.log", encoding="utf-8")
            handler.set_name(GLOBAL_LOG_HANDLER_NAME)
            logger.addHandler(handler)
            result = None
            try:
                result = _get_global_file_handler((real_dir / "shared.log").resolve())
                self.assertIs(handler, result)
            finally:
                logger.removeHandler(handler)
                handler.close()
                if result is not None and result is not handler:
                    result.close()

    def test_global_handler_is_reused_when_only_attached_to_root_logger(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = (Path(temp_dir) / "root_only.log").resolve()
            root_logger = logging.getLogger()
            handler = logging.FileHandler(log_path, encoding="utf-8")
            handler.set_name(GLOBAL_LOG_HANDLER_NAME)
            root_logger.addHandler(handler)
            result = None
            try:
                result = _get_global_file_handler(log_path)
                self.assertIs(handler, result)
            finally:
                root_logger.removeHandler(handler)
                handler.close()
                if result is not None and result is not handler:
                    result.close()

    def test_service_context_manager_detaches_and_closes_global_log_handler(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            log_path = (root / "managed.log").resolve()
            with JmcomicService(
                option_path=str(root / "option.yml"),
                task_log_dir=str(root / "tasks"),
                log_path=str(log_path),
            ) as service:
                self.assertEqual(log_path, service.log_path)
                # Nested service reusing the same log_path must not close the outer handler on exit.
                with JmcomicService(
                    option_path=str(root / "option.yml"),
                    task_log_dir=str(root / "tasks"),
                    log_path=str(log_path),
                ):
                    pass
                for logger in (logging.getLogger(), logging.getLogger("jmcomic_ai"), jm_logger):
                    self.assertTrue(
                        any(
                            isinstance(h, logging.FileHandler)
                            and h.get_name() == GLOBAL_LOG_HANDLER_NAME
                            and Path(h.baseFilename).resolve() == log_path
                            for h in logger.handlers
                        )
                    )
            for logger in (logging.getLogger(), logging.getLogger("jmcomic_ai"), jm_logger):
                self.assertFalse(
                    any(
                        isinstance(h, logging.FileHandler)
                        and h.get_name() == GLOBAL_LOG_HANDLER_NAME
                        and Path(h.baseFilename).resolve() == log_path
                        for h in logger.handlers
                    )
                )

    def test_service_init_failure_closes_newly_created_log_handler(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            bad_option = root / "bad.yml"
            bad_option.write_text("- not-a-mapping\n", encoding="utf-8")
            log_path = (root / "failed_init.log").resolve()
            with self.assertRaises(ValueError):
                JmcomicService(
                    option_path=str(bad_option),
                    task_log_dir=str(root / "tasks"),
                    log_path=str(log_path),
                )
            for logger in (logging.getLogger(), logging.getLogger("jmcomic_ai"), jm_logger):
                self.assertFalse(
                    any(
                        isinstance(h, logging.FileHandler)
                        and h.get_name() == GLOBAL_LOG_HANDLER_NAME
                        and Path(h.baseFilename).resolve() == log_path
                        for h in logger.handlers
                    )
                )


class TestJmcomicCompatibility(unittest.TestCase):
    def test_native_async_download_api_is_available(self):
        """The declared jmcomic baseline must provide the 2.7 async download APIs."""
        self.assertTrue(callable(getattr(JmOption, "download_album_async", None)))
        self.assertTrue(callable(getattr(JmOption, "download_photo_async", None)))

    def test_album_comment_api_is_available(self):
        """The declared jmcomic baseline must provide comment pagination entities and APIs."""
        self.assertTrue(callable(getattr(JmcomicClient, "album_pagination", None)))
        self.assertTrue(issubclass(JmAlbumComment, object))
        self.assertTrue(issubclass(JmAlbumCommentPage, object))

    def test_option_schema_covers_upstream_default_client_fields(self):
        """The MCP option schema must accept every client key emitted by JmOption.default()."""
        project_root = Path(__file__).resolve().parents[1]
        schema_path = project_root / "src" / "jmcomic_ai" / "skills" / "jmcomic" / "assets" / "option_schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        schema_client = schema["properties"]["client"]
        upstream_client_keys = set(JmOption.default().deconstruct()["client"])

        self.assertFalse(schema_client.get("additionalProperties", True))
        self.assertLessEqual(upstream_client_keys, set(schema_client["properties"]))

    @unittest.skipUnless(importlib.util.find_spec("jsonschema") is not None, "jsonschema not installed")
    def test_option_schema_exposes_upstream_download_progress_plugin(self):
        project_root = Path(__file__).resolve().parents[1]
        schema_path = project_root / "src" / "jmcomic_ai" / "skills" / "jmcomic" / "assets" / "option_schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))

        self.assertIn("download_progress", schema["definitions"]["plugin"]["properties"]["plugin"]["enum"])
        kwargs = schema["definitions"]["download_progress_plugin"]["allOf"][1]["properties"]["kwargs"]
        self.assertEqual(1, kwargs["properties"]["terminal_log_lines"]["minimum"])
        self.assertFalse(kwargs["additionalProperties"])

        from jsonschema import Draft7Validator

        validator = Draft7Validator(schema)
        valid_progress = {
            "plugins": {
                "after_init": [
                    {
                        "plugin": "download_progress",
                        "kwargs": {"log_file": "progress.log", "terminal_log_lines": 6},
                    }
                ]
            }
        }
        invalid_progress = {
            "plugins": {"after_init": [{"plugin": "download_progress", "kwargs": {"unknown_option": True}}]}
        }
        other_plugin = {"plugins": {"after_init": [{"plugin": "usage_log", "kwargs": {"interval": 1}}]}}

        self.assertFalse(list(validator.iter_errors(valid_progress)))
        self.assertTrue(list(validator.iter_errors(invalid_progress)))
        self.assertFalse(list(validator.iter_errors(other_plugin)))

    @unittest.skipUnless(importlib.util.find_spec("jsonschema") is not None, "jsonschema not installed")
    def test_option_schema_accepts_full_default_option_and_v2_1_fields(self):
        project_root = Path(__file__).resolve().parents[1]
        schema_path = project_root / "src" / "jmcomic_ai" / "skills" / "jmcomic" / "assets" / "option_schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))

        from jsonschema import Draft7Validator

        validator = Draft7Validator(schema)
        default_errors = list(validator.iter_errors(JmOption.default().deconstruct()))
        self.assertFalse(default_errors, default_errors)

        v21_option = {
            "version": "2.1",
            "log": "pretty",
            "auth": {
                "username": "${JM_USERNAME}",
                "password": "${JM_PASSWORD}",
                "cookies": {"AVS": "${JM_COOKIE_AVS}"},
            },
            "client": {
                "impl": "html",
                "async_impl": "async_html",
                "postman": {
                    "type": "cffi",
                    "meta_data": {
                        "impersonate": "chrome110",
                        "proxies": "http://127.0.0.1:7890",
                    },
                },
            },
            "plugins": {
                "valid": "raise",
                "dependencies_strategy": "failed-fast",
                "after_init": [
                    {"plugin": "login"},
                    {"plugin": "download_progress", "kwargs": {"log_dir": "logs", "enable_log_file": False}},
                ],
                "after_album": [
                    {
                        "plugin": "calibre_metadata",
                        "kwargs": {
                            "dir_rule": {"base_dir": "./", "rule": "Bd/Aid/metadata.opf"},
                            "include_cover": True,
                            "fields": {"language": "zh"},
                        },
                    }
                ],
            },
        }
        self.assertFalse(list(validator.iter_errors(v21_option)))
        self.assertTrue(list(validator.iter_errors({"auth": {"unexpected_field": True}})))
        self.assertTrue(
            list(
                validator.iter_errors(
                    {
                        "plugins": {
                            "after_album": [
                                {
                                    "plugin": "calibre_metadata",
                                    "kwargs": {
                                        "dir_rule": {"base_dir": "./", "rule": "Bd/Aid/metadata.opf"},
                                        "unknown_arg": 1,
                                    },
                                }
                            ]
                        }
                    }
                )
            )
        )

    @unittest.skipUnless(importlib.util.find_spec("jsonschema") is not None, "jsonschema not installed")
    def test_option_schema_accepts_2_7_17_shortcuts_and_metadata_plugin(self):
        project_root = Path(__file__).resolve().parents[1]
        schema_path = project_root / "src" / "jmcomic_ai" / "skills" / "jmcomic" / "assets" / "option_schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))

        from jsonschema import Draft7Validator

        validator = Draft7Validator(schema)
        valid_cases = [
            {
                "dir_rule": {"rule": "Bd/Atitle", "replace": {"[旧]": "[新]"}},
                "download": {
                    "image": {"allowed_suffix": [".jpg", ".webp"]},
                    "metadata": ["jms", "comicinfo", "calibre"],
                    "cover": "_3x4",
                    "progress": True,
                },
            },
            {
                "download": {
                    "metadata": [],
                    "cover": {"size": "_3x4", "dir_rule": {"rule": "Bd/Aid/cover.jpg", "replace": {"a": "b"}}},
                    "progress": {"log_file": "p.log", "log_dir": "logs", "enable_log_file": False, "terminal_log_lines": 4},
                },
                "plugins": {
                    "after_photo": [
                        {"plugin": "metadata"},
                        {
                            "plugin": "metadata",
                            "kwargs": {
                                "targets": ["jms", "calibre"],
                                "jms_format": "json",
                                "calibre_include_cover": True,
                                "calibre_fields": None,
                            },
                        },
                    ],
                    "after_album": [
                        {"plugin": "download_cover"},
                        {"plugin": "img2pdf", "kwargs": {"write_metadata": False, "delete_original_file": True}},
                    ],
                },
            },
        ]
        for case in valid_cases:
            with self.subTest(case=case):
                errors = list(validator.iter_errors(case))
                self.assertFalse(errors, errors)

        invalid_cases = [
            {"download": {"metadata": "invalid_target"}},
            {"download": {"progress": {"unknown_key": True}}},
            {"download": {"cover": {"dir_rule": {"base_dir": "./"}}}},
            {"plugins": {"after_photo": [{"plugin": "metadata", "kwargs": {"jms_format": "xml"}}]}},
            {"plugins": {"after_photo": [{"plugin": "metadata", "kwargs": {"unknown_arg": 1}}]}},
        ]
        for case in invalid_cases:
            with self.subTest(invalid_case=case):
                self.assertTrue(list(validator.iter_errors(case)))

    def test_download_result_paths_are_resolved(self):
        result = SimpleNamespace(
            detail=SimpleNamespace(save_path=Path("downloads") / "album-1"),
            duration=1.5,
            manifest=SimpleNamespace(
                image_filepath_list=[Path("downloads") / "album-1" / "1.jpg"],
                export_filepath_dict={"pdf": [Path("downloads") / "album-1.pdf"]},
            ),
        )

        serialized = _serialize_download_result(result)

        self.assertEqual(str((Path("downloads") / "album-1").resolve()), serialized["download_path"])
        self.assertEqual(
            [str((Path("downloads") / "album-1" / "1.jpg").resolve())],
            serialized["image_paths"],
        )
        self.assertEqual(
            {"pdf": [str((Path("downloads") / "album-1.pdf").resolve())]},
            serialized["export_files"],
        )


class TestAlbumComments(unittest.TestCase):
    def test_nested_comments_are_serialized_for_mcp(self):
        reply_data = {
            "CID": "reply-1",
            "AID": "302820",
            "UID": "2",
            "parent_CID": "root-1",
            "content": "reply content",
            "username": "reply-user",
            "nickname": "Reply User",
            "is_spoiler": False,
            "addtime": "2026-08-03",
            "likes": "2",
        }
        root_comment = JmAlbumComment(
            {
                "CID": "root-1",
                "AID": "302820",
                "UID": "1",
                "parent_CID": "0",
                "content": "root content",
                "username": "root-user",
                "nickname": "Root User",
                "is_spoiler": True,
                "addtime": "2026-08-02",
                "likes": "5",
                "replys": [reply_data],
            }
        )
        comment_page = JmAlbumCommentPage([root_comment], total=11, page_number=3)
        client = Mock()
        client.album_pagination.return_value = comment_page

        service = object.__new__(JmcomicService)
        service.client = client
        service.logger = logging.getLogger("jmcomic_ai.test.comments")

        result = service.get_album_comments("302820", page=2)

        client.album_pagination.assert_called_once_with("302820", page=2)
        self.assertEqual("302820", result["album_id"])
        self.assertEqual(3, result["page"])
        self.assertEqual(10, result["page_size"])
        self.assertEqual(11, result["total"])
        self.assertEqual(2, result["page_count"])
        self.assertEqual(2, result["comment_count"])
        self.assertTrue(result["comments"][0]["is_spoiler"])
        self.assertEqual("reply-1", result["comments"][0]["replies"][0]["comment_id"])
        self.assertEqual(2, result["comments"][0]["replies"][0]["likes"])

    def test_invalid_comment_page_is_rejected(self):
        service = object.__new__(JmcomicService)
        service.logger = logging.getLogger("jmcomic_ai.test.comments.invalid")
        with self.assertRaisesRegex(ValueError, "page must be"):
            service.get_album_comments("302820", page=0)

    def test_forum_comments_include_source_album_and_upstream_page(self):
        comment = JmAlbumComment(
            {
                "CID": "forum-1",
                "AID": "654321",
                "UID": "7",
                "content": "site-wide comment",
                "username": "reader",
                "nickname": "Reader",
                "is_spoiler": False,
                "likes": "4",
            }
        )
        comment_page = JmAlbumCommentPage([comment], total=21, page_number=4)
        client = Mock()
        client.forum_pagination.return_value = comment_page
        service = object.__new__(JmcomicService)
        service.client = client
        service.logger = logging.getLogger("jmcomic_ai.test.comments.forum")

        result = service.get_forum_comments(page=2)

        client.forum_pagination.assert_called_once_with(page=2)
        self.assertEqual(4, result["page"])
        self.assertEqual("654321", result["comments"][0]["album_id"])
        self.assertEqual(4, result["comments"][0]["likes"])

    def test_search_page_uses_upstream_page_number(self):
        from jmcomic import JmSearchPage

        service = object.__new__(JmcomicService)
        search_page = JmSearchPage(content=[], total=0, page_number=6)

        result = service._parse_search_page(search_page)

        self.assertEqual(6, result["page"])
        self.assertNotIn("has_next_page", result)


class TestFavorites(unittest.TestCase):
    @staticmethod
    def response(payload):
        return SimpleNamespace(
            status_code=200,
            content=b"response",
            text=json.dumps({"code": 200, "data": json.dumps(payload)}),
            json=lambda: payload,
        )

    def setUp(self):
        self.service = object.__new__(JmcomicService)
        self.service.logger = Mock()
        with patch.object(JmApiClient, "after_init"):
            self.client = JmOption.default().new_jm_client(impl="api", domain_list=["example.invalid"])
        self.service.client = self.client
        favorite_page = {
            "list": [{"id": "123", "name": "Example album"}],
            "folder_list": [{"FID": "4", "name": "Example folder"}],
            "total": "1",
            "count": 20,
        }

        self.client.get = Mock(return_value=self.response(favorite_page))
        self.client.add_favorite_album = Mock(
            return_value=self.response({"status": "ok", "msg": "漫畫添加到您最喜愛的清單！"})
        )
        self.client.delete_favorite_album = Mock(
            return_value=self.response({"status": "ok", "msg": "Favorite removed"})
        )
        decoded_data = patch.object(JmApiResp, "decoded_data", property(lambda response: response.encoded_data))
        decoded_data.start()
        self.addCleanup(decoded_data.stop)

    def set_favorite(self, is_favorite: bool):
        """模拟 API 客户端查询到的本子收藏状态。"""
        state = {"is_favorite": is_favorite, "name": "Example album"}
        self.client.req_api = Mock(return_value=SimpleNamespace(model_data=state))

    def test_favorite_directory_and_browse_responses(self):
        self.assertEqual({"folders": [{"id": "4", "name": "Example folder"}]}, self.service.get_favorite_folders())
        result = self.service.browse_favorite_albums(folder_id="4")

        self.assertEqual((1, 1, "4"), (result["total_count"], result["page"], result["folder_id"]))
        self.assertEqual(1, len(result["albums"]))
        album = result["albums"][0]
        self.assertEqual(("123", "Example album", []), (album["id"], album["title"], album["tags"]))
        self.assertTrue(album["cover_url"])

    def test_search_and_category_filters_reach_api(self):
        self.client.get.return_value = self.response({"content": [], "total": 0})
        self.service.search_album("test", order_by="oldest", year=2026, month=3)
        self.assertIn("o=old", self.client.get.call_args.args[0])
        self.assertIn("y=2026&m=3", self.client.get.call_args.args[0])
        self.service.browse_albums(category="another", sub_category="cosplay")
        self.assertIn("c=another_cosplay", self.client.get.call_args.args[0])

    def test_expired_session_returns_login_hint(self):
        self.client.get.return_value = SimpleNamespace(
            status_code=401, text=json.dumps({"code": 401, "data": [], "errorMsg": "Authentication fail."})
        )
        self.assertIn("重新登录", self.service.browse_watch_list()["error"])

    def test_add_favorite_success_response(self):
        self.set_favorite(False)

        result = self.service.add_favorite_album("456")

        self.assertEqual(
            {"status": "success", "album_id": "456", "title": "Example album", "message": "漫畫添加到您最喜愛的清單！"},
            result,
        )
        self.client.add_favorite_album.assert_called_once_with("456", folder_id="0")

    def test_add_favorite_already_saved_returns_error_without_request(self):
        self.set_favorite(True)

        result = self.service.add_favorite_album("456")

        self.assertEqual(
            {
                "status": "error",
                "album_id": "456",
                "title": "Example album",
                "message": "Album is already in favorites, so nothing was added.",
            },
            result,
        )
        self.client.add_favorite_album.assert_not_called()

    def test_add_favorite_upstream_error_returns_error(self):
        self.set_favorite(False)
        self.client.add_favorite_album.side_effect = RuntimeError("Request failed: not logged in")

        result = self.service.add_favorite_album("123")

        self.assertEqual(
            {
                "status": "error",
                "album_id": "123",
                "title": "Example album",
                "message": "Request failed: not logged in",
            },
            result,
        )

    def test_html_client_returns_the_same_add_result_shape(self):
        html_client = object.__new__(JmHtmlClient)
        html_client.get_album_detail = Mock(return_value=SimpleNamespace(name="Example album"))
        html_client.add_favorite_album = Mock(return_value=self.response({"status": 1, "msg": "已收藏"}))
        self.service.client = html_client

        result = self.service.add_favorite_album("456")

        self.assertEqual(
            {"status": "success", "album_id": "456", "title": "Example album", "message": "已收藏"}, result
        )
        html_client.add_favorite_album.assert_called_once_with("456", folder_id="0")

    def test_html_client_returns_the_same_delete_result_shape(self):
        html_client = object.__new__(JmHtmlClient)
        html_client.get_album_detail = Mock(return_value=SimpleNamespace(name="Example album"))
        html_client.delete_favorite_album = Mock(return_value=self.response({"status": 1, "msg": "已移除收藏"}))
        self.service.client = html_client

        result = self.service.delete_favorite_album("456")

        self.assertEqual(
            {"status": "success", "album_id": "456", "title": "Example album", "message": "已移除收藏"}, result
        )
        html_client.delete_favorite_album.assert_called_once_with("456")

    def test_html_client_leaves_the_state_check_to_upstream(self):
        html_client = object.__new__(JmHtmlClient)
        html_client.get_album_detail = Mock(return_value=SimpleNamespace(name="Example album"))
        html_client.delete_favorite_album = Mock(side_effect=ValueError("此圖片不在您最喜愛的清單！"))
        self.service.client = html_client

        result = self.service.delete_favorite_album("456")

        self.assertEqual(
            {
                "status": "error",
                "album_id": "456",
                "title": "Example album",
                "message": "此圖片不在您最喜愛的清單！",
            },
            result,
        )

    def test_delete_favorite_success_response(self):
        self.set_favorite(True)

        result = self.service.delete_favorite_album("JM456")

        self.assertEqual(
            {"status": "success", "album_id": "456", "title": "Example album", "message": "Favorite removed"}, result
        )
        self.client.delete_favorite_album.assert_called_once_with("456")

    def test_delete_favorite_not_saved_returns_error_without_request(self):
        self.set_favorite(False)

        result = self.service.delete_favorite_album("456")

        self.assertEqual(
            {
                "status": "error",
                "album_id": "456",
                "title": "Example album",
                "message": "Album is not in favorites, so nothing was removed.",
            },
            result,
        )
        self.client.delete_favorite_album.assert_not_called()

    def test_delete_favorite_upstream_error_returns_error(self):
        self.set_favorite(True)
        self.client.delete_favorite_album.side_effect = RuntimeError("Request failed: not logged in")

        result = self.service.delete_favorite_album("456")

        self.assertEqual(
            {
                "status": "error",
                "album_id": "456",
                "title": "Example album",
                "message": "Request failed: not logged in",
            },
            result,
        )

    def test_delete_favorite_rejects_invalid_album_id(self):
        result = self.service.delete_favorite_album("0")

        self.assertEqual(
            {
                "status": "error",
                "album_id": "0",
                "title": "",
                "message": "album_id must resolve to a positive numeric ID",
            },
            result,
        )
        self.client.delete_favorite_album.assert_not_called()


class TestPostProcessCompatibility(unittest.TestCase):
    def test_post_process_returns_registered_plugin_outputs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            album = Mock()
            album.__iter__ = Mock(return_value=iter([]))
            photo = Mock()
            album.__iter__ = Mock(return_value=iter([photo]))
            image_dir = Path(temp_dir) / "images"
            image_dir.mkdir()
            (image_dir / "1.jpg").write_bytes(b"image")
            output_path = Path(temp_dir) / "exports" / "album.pdf"

            class FakePlugin:
                @classmethod
                def build(cls, option):
                    del option
                    return cls()

                @staticmethod
                def invoke(album, downloader, **kwargs):
                    del kwargs
                    output_path.parent.mkdir()
                    output_path.write_bytes(b"pdf")
                    downloader.record_export_filepath(album, output_path)

            service = object.__new__(JmcomicService)
            service.logger = logging.getLogger("jmcomic_ai.test.post-process")
            service.client = Mock()
            service.client.get_album_detail.return_value = album
            service.option = Mock()
            service.option.decide_image_save_dir.return_value = image_dir

            with patch.dict(JmModuleConfig.REGISTRY_PLUGIN, {"img2pdf": FakePlugin}):
                result = service.post_process("123", "img2pdf")

            self.assertEqual("success", result["status"])
            self.assertEqual(str(output_path.resolve()), result["output_path"])
            self.assertEqual([str(output_path.resolve())], result["output_paths"])
            self.assertFalse(result["is_directory"])

    def test_album_zip_uses_album_filename_rule_by_default(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            album = Mock()
            photo = Mock()
            album.__iter__ = Mock(return_value=iter([photo]))
            image_dir = Path(temp_dir) / "images"
            image_dir.mkdir()
            (image_dir / "1.jpg").write_bytes(b"image")
            captured_params = {}

            class FakePlugin:
                @classmethod
                def build(cls, option):
                    del option
                    return cls()

                @staticmethod
                def invoke(album, downloader, **kwargs):
                    captured_params.update(kwargs)
                    output_path = Path(temp_dir) / "album.zip"
                    output_path.write_bytes(b"zip")
                    downloader.record_export_filepath(album, output_path)

            service = object.__new__(JmcomicService)
            service.logger = logging.getLogger("jmcomic_ai.test.post-process.zip")
            service.client = Mock()
            service.client.get_album_detail.return_value = album
            service.option = Mock()
            service.option.decide_image_save_dir.return_value = image_dir

            with patch.dict(JmModuleConfig.REGISTRY_PLUGIN, {"zip": FakePlugin}):
                result = service.post_process("123", "zip")

            self.assertEqual("success", result["status"])
            self.assertNotIn("filename_rule", captured_params)

    def test_post_process_expands_user_output_paths_before_plugin_invocation(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            album = Mock()
            photo = Mock()
            album.__iter__ = Mock(return_value=iter([photo]))
            image_dir = Path(temp_dir) / "images"
            image_dir.mkdir()
            (image_dir / "1.jpg").write_bytes(b"image")
            captured_params = {}

            class FakePlugin:
                @classmethod
                def build(cls, option):
                    del option
                    return cls()

                @staticmethod
                def invoke(album, downloader, **kwargs):
                    captured_params.update(kwargs)
                    output_path = Path(kwargs["dir_rule"]["base_dir"]) / "album.pdf"
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                    output_path.write_bytes(b"pdf")
                    downloader.record_export_filepath(album, output_path)

            service = object.__new__(JmcomicService)
            service.logger = logging.getLogger("jmcomic_ai.test.post-process.user-path")
            service.client = Mock()
            service.client.get_album_detail.return_value = album
            service.option = Mock()
            service.option.decide_image_save_dir.return_value = image_dir
            params = {
                "dir_rule": {"rule": "Bd", "base_dir": "~/jmcomic-review-output"},
                "pdf_dir": "~/jmcomic-review-pdf",
                "img_dir": "~/jmcomic-review-images",
                "zip_dir": "~/jmcomic-review-zips",
            }

            fake_home = Path(temp_dir) / "home"
            with (
                patch.dict(os.environ, {"HOME": str(fake_home)}),
                patch.dict(JmModuleConfig.REGISTRY_PLUGIN, {"img2pdf": FakePlugin}),
            ):
                result = service.post_process("123", "img2pdf", params)

                expected_base_dir = str(Path("~/jmcomic-review-output").expanduser())
                expected_pdf_dir = str(Path("~/jmcomic-review-pdf").expanduser())
                expected_img_dir = str(Path("~/jmcomic-review-images").expanduser())
                expected_zip_dir = str(Path("~/jmcomic-review-zips").expanduser())

            self.assertEqual("success", result["status"])
            self.assertEqual(expected_base_dir, captured_params["dir_rule"]["base_dir"])
            self.assertEqual(expected_pdf_dir, captured_params["pdf_dir"])
            self.assertEqual(expected_img_dir, captured_params["img_dir"])
            self.assertEqual(expected_zip_dir, captured_params["zip_dir"])
            self.assertEqual(
                str((Path(expected_base_dir) / "album.pdf").resolve()),
                result["output_path"],
            )
            self.assertEqual("~/jmcomic-review-output", params["dir_rule"]["base_dir"])


class TestDownloadTaskLogs(unittest.IsolatedAsyncioTestCase):
    async def test_concurrent_album_downloads_write_isolated_task_logs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            service = object.__new__(JmcomicService)
            service.logger = logging.getLogger("jmcomic_ai.test.downloads")
            service.logger.setLevel(logging.INFO)
            service.task_log_dir = Path(temp_dir)
            service.client = Mock()

            class FakeOption:
                @staticmethod
                def download_album(album_id, downloader):
                    del downloader
                    with jm_task_context(download_type="album", jm_id=album_id):
                        jm_log("test.download", f"jm-log-{album_id}")
                        service.logger.info(f"service-log-{album_id}")
                        time.sleep(0.01)
                    detail = SimpleNamespace(
                        name=f"Album {album_id}",
                        save_path=Path(temp_dir) / f"album-{album_id}",
                    )
                    manifest = SimpleNamespace(
                        image_filepath_list=[Path(temp_dir) / f"{album_id}-1.jpg"],
                        export_filepath_dict={"pdf": [Path(temp_dir) / f"{album_id}.pdf"]},
                    )
                    return SimpleNamespace(detail=detail, manifest=manifest, duration=0.25)

            service.option = FakeOption()

            result_101, result_202 = await asyncio.gather(
                service.download_album("101"),
                service.download_album("202"),
            )

            for result, own_id, other_id in (
                (result_101, "101", "202"),
                (result_202, "202", "101"),
            ):
                self.assertEqual("success", result["status"])
                self.assertEqual(f"Album {own_id}", result["title"])
                self.assertEqual(str((Path(temp_dir) / f"album-{own_id}").resolve()), result["download_path"])
                self.assertEqual(0.25, result["duration"])
                self.assertEqual([str((Path(temp_dir) / f"{own_id}-1.jpg").resolve())], result["image_paths"])
                self.assertEqual({"pdf": [str((Path(temp_dir) / f"{own_id}.pdf").resolve())]}, result["export_files"])
                self.assertTrue(result["task_id"].startswith(f"download-album-{own_id}-"))
                log_path = Path(result["log_path"])
                self.assertTrue(log_path.is_file())
                log_text = log_path.read_text(encoding="utf-8")
                self.assertIn(f"jm-log-{own_id}", log_text)
                self.assertIn(f"service-log-{own_id}", log_text)
                self.assertIn("mcp_tool=download-album", log_text)
                self.assertIn(f"album={own_id}", log_text)
                self.assertNotIn(f"jm-log-{other_id}", log_text)
                self.assertNotIn(f"service-log-{other_id}", log_text)
            service.client.get_album_detail.assert_not_called()

    async def test_failed_photo_download_still_returns_a_task_log(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            service = object.__new__(JmcomicService)
            service.logger = logging.getLogger("jmcomic_ai.test.download-failure")
            service.logger.setLevel(logging.INFO)
            service.task_log_dir = Path(temp_dir)
            service.client = Mock()

            class FakeOption:
                @staticmethod
                def download_photo(photo_id, downloader):
                    del photo_id, downloader
                    raise RuntimeError("expected download failure")

            service.option = FakeOption()
            result = await service.download_photo("303")

            self.assertEqual("failed", result["status"])
            self.assertEqual("expected download failure", result["error"])
            self.assertEqual("", result["download_path"])
            self.assertIsNone(result["duration"])
            self.assertEqual([], result["image_paths"])
            self.assertEqual({}, result["export_files"])
            log_path = Path(result["log_path"])
            self.assertTrue(log_path.is_file())
            self.assertIn("expected download failure", log_path.read_text(encoding="utf-8"))

    async def test_photo_download_uses_returned_detail_without_refetching(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            service = object.__new__(JmcomicService)
            service.logger = logging.getLogger("jmcomic_ai.test.download-photo-result")
            service.logger.setLevel(logging.INFO)
            service.task_log_dir = Path(temp_dir)
            service.client = Mock()
            photo = SimpleNamespace(
                save_path=Path(temp_dir) / "photo-404",
                __len__=lambda: 99,
            )
            download_dir = Path(temp_dir) / "photo-404"
            image_paths = [download_dir / "1.jpg", download_dir / "2.jpg"]
            export_path = Path(temp_dir) / "photo-404.zip"

            class FakeOption:
                @staticmethod
                def download_photo(photo_id, downloader):
                    del downloader
                    with jm_task_context(download_type="photo", jm_id=photo_id):
                        jm_log("test.download", f"jm-log-{photo_id}")
                    manifest = SimpleNamespace(
                        image_filepath_list=image_paths,
                        export_filepath_dict={"zip": [export_path]},
                    )
                    return SimpleNamespace(detail=photo, manifest=manifest, duration=1.5)

            service.option = FakeOption()
            result = await service.download_photo("404")

            self.assertEqual("success", result["status"])
            self.assertEqual(2, result["image_count"])
            self.assertEqual(str(download_dir.resolve()), result["download_path"])
            self.assertEqual(1.5, result["duration"])
            self.assertEqual([str(path.resolve()) for path in image_paths], result["image_paths"])
            self.assertEqual({"zip": [str(export_path.resolve())]}, result["export_files"])
            service.client.get_photo_detail.assert_not_called()
            log_text = Path(result["log_path"]).read_text(encoding="utf-8")
            self.assertIn("mcp_tool=download-photo", log_text)
            self.assertIn("photo=404", log_text)


class TestOptionAuthAndSessionSync(unittest.TestCase):
    def test_login_syncs_session_auth_without_persisting_credentials(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            option_path = root / "option.yml"
            with JmcomicService(
                option_path=str(option_path),
                task_log_dir=str(root / "tasks"),
                log_path=str(root / "service.log"),
            ) as service:
                client = Mock(spec=JmApiClient)
                client._user_id = None
                client._username = None

                def fake_login(username: str, password: str):
                    del username, password
                    # Upstream jmcomic 2.7.11 updates only the client, not option.auth.
                    client._user_id = "7788"
                    client.jwt_token = "runtime-marker"
                    client.get_meta_data.return_value = {"AVS": "session_avs_token"}

                client.login.side_effect = fake_login
                service.client = client

                msg = service.login("alice", "s3cr3t_pass")
                self.assertIn("Successfully logged in as alice", msg)
                self.assertEqual({"AVS": "session_avs_token"}, service.option.auth.get("cookies"))
                self.assertEqual("7788", service.option.auth.get("user_id"))
                self.assertEqual("runtime-marker", service.option.auth.get("jwt_token"))
                self.assertEqual("alice", client._username)

                update_msg = service.update_option({"download": {"threading": {"image": 32}}})
                self.assertIn("option updated and saved", update_msg)
                saved_yaml = option_path.read_text(encoding="utf-8")
                self.assertNotIn("session_avs_token", saved_yaml)
                self.assertNotIn("7788", saved_yaml)
                self.assertNotIn("runtime-marker", saved_yaml)
                self.assertNotIn("s3cr3t_pass", saved_yaml)
                # Active MCP session auth remains alive when unrelated options are updated.
                self.assertEqual({"AVS": "session_avs_token"}, service.option.auth.get("cookies"))
                self.assertEqual("7788", service.option.auth.get("user_id"))
                self.assertEqual("runtime-marker", service.option.auth.get("jwt_token"))

                # Explicit auth credential update clears stale session auth and writes env placeholders cleanly.
                service.update_option(
                    {"auth": {"username": "${JM_USERNAME}", "password": "${JM_PASSWORD}"}}
                )
                self.assertIsNone(service._session_auth)
                updated_yaml = option_path.read_text(encoding="utf-8")
                self.assertNotIn("jwt_token", updated_yaml)
                self.assertIn("${JM_USERNAME}", updated_yaml)
                self.assertIn("${JM_PASSWORD}", updated_yaml)

                # Explicitly persisted session auth (cookies + user_id + jwt_token) survives unrelated updates
                # and is cleared automatically when switching credentials.
                service.update_option(
                    {
                        "auth": {
                            "username": "alice",
                            "cookies": {"AVS": "persisted_avs"},
                            "user_id": "7788",
                            "jwt_token": "persisted-jwt",
                        }
                    }
                )
                service.update_option({"download": {"threading": {"image": 16}}})
                persisted_yaml = option_path.read_text(encoding="utf-8")
                self.assertIn("persisted_avs", persisted_yaml)
                self.assertIn("7788", persisted_yaml)
                self.assertIn("persisted-jwt", persisted_yaml)

                service.update_option({"auth": {"username": "bob", "password": "new_password"}})
                switched_yaml = option_path.read_text(encoding="utf-8")
                self.assertIn("bob", switched_yaml)
                self.assertNotIn("persisted_avs", switched_yaml)
                self.assertNotIn("persisted-jwt", switched_yaml)

    def test_top_level_auth_lazily_logs_in_and_preserves_env_placeholders_and_file_only_logs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            option_path = root / "option.yml"
            option_path.write_text(
                'version: "2.1"\n'
                "log: pretty\n"
                "auth:\n"
                '  username: "${JM_USERNAME}"\n'
                '  password: "${JM_PASSWORD}"\n',
                encoding="utf-8",
            )
            with (
                patch.dict(
                    os.environ,
                    {"JM_USERNAME": "env_user", "JM_PASSWORD": "CANARY_ENV_SECRET_42"},
                    clear=False,
                ),
                patch.object(JmOption, "login_with_option_auth", autospec=True) as mock_auto_login,
                JmcomicService(
                    option_path=str(option_path),
                    task_log_dir=str(root / "tasks"),
                    log_path=str(root / "service.log"),
                ) as service,
            ):
                # Lazy initialization: zero network login calls during __init__.
                mock_auto_login.assert_not_called()
                # File-only logging enforced even when option.yml sets log: pretty.
                self.assertTrue(all(isinstance(h, logging.FileHandler) for h in jm_logger.handlers))

                with patch.object(service.option, "build_jm_client", return_value=Mock()):
                    _ = service.get_client()
                mock_auto_login.assert_called_once_with(service.option)

                # Updating unrelated option fields must preserve ${ENV_VAR} placeholders and log: pretty.
                msg = service.update_option({"download": {"threading": {"image": 25}}})
                self.assertIn("option updated and saved", msg)
                saved_text = option_path.read_text(encoding="utf-8")
                self.assertIn("${JM_USERNAME}", saved_text)
                self.assertIn("${JM_PASSWORD}", saved_text)
                self.assertIn("log: pretty", saved_text)
                self.assertNotIn("CANARY_ENV_SECRET_42", saved_text)
                self.assertTrue(all(isinstance(h, logging.FileHandler) for h in jm_logger.handlers))

    def test_pretty_log_and_download_progress_never_pollute_stdout_or_strip_task_handlers(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            option_path = root / "option.yml"
            option_path.write_text(
                'version: "2.1"\n'
                "log: pretty\n"
                "download:\n"
                "  progress: true\n"
                "  metadata: [jms]\n"
                "  cover: _3x4\n"
                "  image:\n"
                "    allowed_suffix: [.jpg]\n"
                "dir_rule:\n"
                "  rule: Bd/Atitle\n"
                "  replace:\n"
                "    foo: bar\n",
                encoding="utf-8",
            )
            orig_cwd = os.getcwd()
            orig_downloader = JmModuleConfig.CLASS_DOWNLOADER
            orig_async_downloader = JmModuleConfig.CLASS_ASYNC_DOWNLOADER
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
                    JmcomicService(
                        option_path=str(option_path),
                        task_log_dir=str(root / "tasks"),
                        log_path=str(root / "service.log"),
                    ) as service,
                ):
                    # Simulate a concurrent download task holding a per-task file handler on jm_logger.
                    with service._download_task_log("download-album", "123", "concurrent-task") as (_, task_log):
                        task_handlers_before = [
                            h for h in jm_logger.handlers
                            if isinstance(h, logging.FileHandler) and Path(h.baseFilename).resolve() == task_log.resolve()
                        ]
                        self.assertEqual(1, len(task_handlers_before))

                        msg = service.update_option(
                            {
                                "download": {
                                    "progress": {"enable_log_file": False, "terminal_log_lines": 4},
                                    "metadata": ["jms", "comicinfo"],
                                    "cover": True,
                                    "image": {"allowed_suffix": [".jpg", ".webp"]},
                                },
                                "dir_rule": {"replace": {"baz": "qux"}},
                            }
                        )
                        self.assertIn("option updated and saved", msg)
                        service.reload_option()

                        # The active concurrent task handler must NOT have been wiped by enable_pretty_log().
                        self.assertIn(task_handlers_before[0], jm_logger.handlers)

                    # Invalid shortcut values are rejected without corrupting option.yml or global log flag.
                    self.assertTrue(JmModuleConfig.FLAG_ENABLE_JM_LOG)
                    bad_msg = service.update_option({"log": False, "download": {"metadata": "invalid_target"}})
                    self.assertIn("option update failed", bad_msg)
                    self.assertTrue(JmModuleConfig.FLAG_ENABLE_JM_LOG)

                    # Clearing shortcuts with null works cleanly.
                    clear_msg = service.update_option(
                        {
                            "download": {"metadata": None, "cover": None, "image": {"allowed_suffix": None}},
                            "dir_rule": {"replace": None},
                        }
                    )
                    self.assertIn("option updated and saved", clear_msg)
                    self.assertIsNone(service.option.download.get("metadata"))
                    self.assertIsNone(service.option.dir_rule.replace)

                    # copy_option() in DownloadTasks must also succeed without rich.
                    with jm_task_context(cli_json_mode=True):
                        copied = service.option.copy_option()
                    self.assertEqual({"enable_log_file": False, "terminal_log_lines": 4}, copied.download.get("progress"))

                self.assertEqual("", stdout.getvalue())
                self.assertFalse((root / "jmcomic-download.log").exists())
                self.assertIs(orig_downloader, JmModuleConfig.CLASS_DOWNLOADER)
                self.assertIs(orig_async_downloader, JmModuleConfig.CLASS_ASYNC_DOWNLOADER)
                self.assertTrue(all(isinstance(h, logging.FileHandler) for h in jm_logger.handlers))
                saved_yaml = option_path.read_text(encoding="utf-8")
                self.assertIn("log: pretty", saved_yaml)
                self.assertIn("progress:", saved_yaml)
            finally:
                os.chdir(orig_cwd)
                JmModuleConfig.CLASS_DOWNLOADER = orig_downloader
                JmModuleConfig.CLASS_ASYNC_DOWNLOADER = orig_async_downloader
                JmModuleConfig.FLAG_ENABLE_JM_LOG = orig_log_flag


class TestDailyCheckin(unittest.TestCase):
    def setUp(self):
        self.service = object.__new__(JmcomicService)
        self.service.logger = logging.getLogger("jmcomic_ai.test.daily_checkin")
        self.client = Mock()
        self.service.client = self.client

    def test_like_album_passes_through_upstream_message(self):
        api_resp = SimpleNamespace(
            json=lambda: {"code": 200, "data": "encrypted"},
            res_data={"status": "ok", "msg": "感謝您的支持"},
        )
        self.client.like_album.return_value = api_resp
        result = self.service.like_album("JM422866")
        self.assertEqual({"status": "success", "album_id": "422866", "message": "感謝您的支持"}, result)

        html_resp = SimpleNamespace(
            json=lambda: {
                "status": 1,
                "msg": '<div class="alert alert-success"><button>&times;</button>感謝您的支持</div>',
            }
        )
        self.client.like_album.return_value = html_resp
        html_result = self.service.like_album("422866")
        self.assertEqual({"status": "success", "album_id": "422866", "message": "感謝您的支持"}, html_result)

        empty_resp = SimpleNamespace(json=lambda: {"code": 200, "data": ""}, res_data=None)
        self.client.like_album.return_value = empty_resp
        fallback = self.service.like_album("422866")
        self.assertEqual({"status": "success", "album_id": "422866", "message": "Album liked."}, fallback)

    def test_daily_checkin_newly_checked_in(self):
        self.client.daily_checkin.return_value = JmDailyCheckinResp(
            Mock(), JmDailyCheckinResp.CODE_SUCCESS, "获得 20 JCoins", {}
        )
        result = self.service.daily_checkin()
        self.client.daily_checkin.assert_called_once_with(user_id=None, date=None)
        self.assertEqual(
            {
                "status": "checked_in",
                "already_checked_in": False,
                "code": 0,
                "message": "获得 20 JCoins",
            },
            result,
        )

    def test_daily_checkin_already_checked_in(self):
        self.client.daily_checkin.return_value = JmDailyCheckinResp(
            Mock(), JmDailyCheckinResp.CODE_ALREADY_CHECKED_IN, "", {}
        )
        result = self.service.daily_checkin(user_id="12345", date="2026-12-01")
        self.client.daily_checkin.assert_called_once_with(user_id="12345", date="2026-12-01")
        self.assertEqual(
            {
                "status": "already_checked_in",
                "already_checked_in": True,
                "code": 1,
                "message": "Already checked in today.",
            },
            result,
        )

    def test_daily_checkin_rejects_invalid_date(self):
        for value in ("2026-02-29", "20261201", "2026-2-1"):
            self.assertEqual("error", self.service.daily_checkin(date=value)["status"])
        self.client.daily_checkin.assert_not_called()

    def test_daily_checkin_rejects_invalid_user_id(self):
        for bad_uid in ("0", "-5", "abc"):
            with self.subTest(user_id=bad_uid):
                result = self.service.daily_checkin(user_id=bad_uid)
                self.assertEqual("error", result["status"])
                self.assertFalse(result["already_checked_in"])
                self.assertEqual(-1, result["code"])
        self.client.daily_checkin.assert_not_called()

    def test_daily_checkin_handles_upstream_exception(self):
        self.client.daily_checkin.side_effect = RuntimeError("missing user_id or cookie")
        result = self.service.daily_checkin()
        self.assertEqual(
            {
                "status": "error",
                "already_checked_in": False,
                "code": -1,
                "message": "missing user_id or cookie",
            },
            result,
        )

    def test_album_detail_includes_related_albums_and_page_preserves_has_next_page(self):
        from jmcomic import JmAlbumDetail, JmWatchListPage

        album = JmAlbumDetail(
            album_id="438516",
            scramble_id="220980",
            name="Sample Album",
            page_count=12,
            pub_date="2026-01-01",
            update_date="2026-01-02",
            likes="10",
            views="100",
            comment_count=0,
            works=[],
            actors=[],
            tags=["tag1"],
            authors=["AuthorA"],
            episode_list=[("438516", "1", "Ch1")],
            related_list=[{"id": "999", "name": "Related Work", "author": "AuthorB"}],
            description="desc",
        )
        self.client.get_album_detail.return_value = album
        detail = self.service.get_album_detail("438516")
        self.assertEqual(
            [{"id": "999", "title": "Related Work", "author": "AuthorB"}],
            detail["related_albums"],
        )

        self.client.watch_list.return_value = JmWatchListPage(
            content=[("438516", {"name": "Sample Album", "tags": []})],
            total=1,
            page_number=1,
            has_next_page=True,
        )
        wl = self.service.browse_watch_list(page=1)
        self.assertTrue(wl["has_next_page"])


if __name__ == "__main__":
    unittest.main()
