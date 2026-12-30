"""v0.2.0 tests for capabilities registry, jmai CLI commands, option.auth persistence, and MCP toolsets."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import logging
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from jmcomic import JmAlbumDetail, JmOption, PackerUtil
from PIL import Image
from typer.testing import CliRunner

from jmcomic_ai.capabilities import (
    CAPABILITY_SPECS,
    TOOLSET_NAMES,
    describe_capability,
    is_error_result,
    iter_service_tool_names,
    normalize_cli_result,
    parse_toolsets,
    select_capabilities,
)
from jmcomic_ai.cli import app
from jmcomic_ai.core import JmcomicService
from jmcomic_ai.ops import download_apk, get_auth_status, perform_auth_login, perform_auth_logout


class TestCapabilitiesRegistry(unittest.TestCase):
    def test_registry_matches_all_public_service_tools_exactly(self):
        service_tools = set(iter_service_tool_names())
        registry_tools = set(CAPABILITY_SPECS.keys())
        self.assertEqual(service_tools, registry_tools)
        self.assertEqual(42, len(registry_tools))

    def test_toolset_selection_and_validation(self):
        self.assertEqual(set(TOOLSET_NAMES), parse_toolsets(None))
        self.assertEqual(set(TOOLSET_NAMES), parse_toolsets("all"))
        self.assertEqual({"core", "favorites"}, parse_toolsets("core,favorites"))
        self.assertEqual(15, len(select_capabilities("core")))
        with self.assertRaises(ValueError):
            parse_toolsets("core,nonexistent")

    def test_describe_capability_hides_internal_progress_param(self):
        for name in ("download_album", "download_photo", "download_batch"):
            desc = describe_capability(name)
            props = desc["input_schema"]["properties"]
            self.assertNotIn("progress", props)
            self.assertNotIn("ctx", props)

    def test_error_predicate_and_normalization_cover_heterogeneous_returns(self):
        self.assertTrue(is_error_result("option update failed: bad yaml"))
        self.assertTrue(is_error_result("Login failed: invalid password"))
        self.assertTrue(is_error_result("Failed to download cover: 404"))
        self.assertFalse(is_error_result("option updated and saved to /tmp/option.yml"))
        self.assertTrue(is_error_result({"error": "bad page"}))
        self.assertTrue(is_error_result({"status": "failed", "error": "boom"}))
        self.assertTrue(is_error_result({"status": "error", "message": "denied"}))
        self.assertFalse(is_error_result({"status": "success", "albums": []}))
        self.assertEqual(
            {"status": "error", "message": "option update failed: bad"},
            normalize_cli_result("option update failed: bad"),
        )

    @unittest.skipUnless(importlib.util.find_spec("mcp") is not None, "Optional [mcp] extra not installed")
    def test_mcp_toolsets_and_schema_parity_with_cli(self):
        import asyncio

        from jmcomic_ai.mcp.server import create_mcp_server

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with JmcomicService(
                option_path=str(root / "option.yml"),
                task_log_dir=str(root / "tasks"),
                log_path=str(root / "server.log"),
            ) as service:
                core_server = create_mcp_server(service, toolsets="core")
                core_tools = asyncio.run(core_server.list_tools())
                self.assertEqual(15, len(core_tools))

                full_server = create_mcp_server(service, toolsets="all")
                full_tools = asyncio.run(full_server.list_tools())
                self.assertEqual(42, len(full_tools))

                for tool in full_tools:
                    cli_desc = describe_capability(tool.name)
                    cli_props = set(cli_desc["input_schema"]["properties"].keys())
                    mcp_props = set(tool.inputSchema.get("properties", {}).keys())
                    self.assertEqual(cli_props, mcp_props, f"Parameter mismatch for {tool.name}")
                    self.assertNotIn("progress", mcp_props)
                    self.assertNotIn("ctx", mcp_props)


class TestGenericCallAndToolsCli(unittest.TestCase):
    def setUp(self):
        self.runner = CliRunner()

    def test_tools_list_and_describe_json(self):
        res = self.runner.invoke(app, ["tools", "list", "--toolset", "core", "--json"])
        self.assertEqual(0, res.exit_code, res.output)
        payload = json.loads(res.stdout)
        self.assertEqual(15, payload["count"])

        desc = self.runner.invoke(app, ["tools", "describe", "get_week_picks"])
        self.assertEqual(0, desc.exit_code, desc.output)
        desc_payload = json.loads(desc.stdout)
        self.assertEqual("get_week_picks", desc_payload["name"])
        self.assertIn("week_type", desc_payload["input_schema"]["properties"])

    def test_call_redirects_ephemeral_server_only_capabilities(self):
        for cap, expected_cmd in (
            ("start_download", "jmai download --background"),
            ("retry_download", "jmai task retry"),
            ("login", "jmai auth login"),
        ):
            with self.subTest(capability=cap):
                res = self.runner.invoke(app, ["call", cap])
                self.assertEqual(2, res.exit_code, res.output)
                payload = json.loads(res.stdout)
                self.assertEqual("use_dedicated_command", payload["error_code"])
                self.assertEqual(expected_cmd, payload["next_action"])

    def test_call_enforces_confirmation_for_destructive_and_conditional_writes(self):
        cases = (
            ("delete_favorite_folder", '{"folder_id": "9"}'),
            ("toggle_album_tracking", '{"album_id": "123"}'),
            ("post_album_comment", '{"album_id": "123", "comment": "hi"}'),
            ("update_favorite_tags", '{"tags": ["a"], "action": "remove"}'),
            ("post_process", '{"album_id": "123", "process_type": "zip", "params": {"delete_original_file": true}}'),
        )
        for cap, raw_args in cases:
            with self.subTest(capability=cap):
                res = self.runner.invoke(app, ["call", cap, "--args", raw_args])
                self.assertEqual(2, res.exit_code, res.output)
                payload = json.loads(res.stdout)
                self.assertEqual("confirmation_required", payload["error_code"])

    def test_call_supports_args_file_and_stdin_and_rejects_internal_params(self):
        with tempfile.TemporaryDirectory() as tmp:
            args_file = Path(tmp) / "args.json"
            args_file.write_text(json.dumps({"keyword": "demo", "page": 1}), encoding="utf-8")

            fake_service = Mock()
            fake_service.search_album = Mock(return_value={"albums": [{"id": "1", "title": "T"}], "total_count": 1})
            fake_service.search_album.__signature__ = JmcomicService.search_album.__dict__.get("__signature__")
            with patch("jmcomic_ai.cli.JmcomicService") as svc_cls:
                svc = MagicMock(spec=JmcomicService)
                svc.__enter__.return_value = svc
                svc.search_album.return_value = {"albums": [{"id": "1", "title": "T"}], "total_count": 1}
                svc_cls.return_value = svc

                res = self.runner.invoke(app, ["call", "search_album", "--args-file", str(args_file)])
                self.assertEqual(0, res.exit_code, res.output)
                self.assertEqual(1, json.loads(res.stdout)["total_count"])

                res_stdin = self.runner.invoke(app, ["call", "search_album", "--args", "-"], input='{"keyword":"demo"}')
                self.assertEqual(0, res_stdin.exit_code, res_stdin.output)

        bad = self.runner.invoke(app, ["call", "download_album", "--args", '{"album_id":"1","progress":null}'])
        self.assertEqual(2, bad.exit_code, bad.output)
        self.assertEqual("invalid_args", json.loads(bad.stdout)["error_code"])

    def test_mcp_command_exits_2_with_install_hint_when_mcp_missing(self):
        real_import = __import__

        def block_mcp(name, *args, **kwargs):
            if name == "jmcomic_ai.mcp.server" or name.startswith("mcp"):
                raise ImportError("No module named 'mcp'")
            return real_import(name, *args, **kwargs)

        with (
            patch("builtins.__import__", side_effect=block_mcp),
            patch("importlib.util.find_spec", return_value=None),
        ):
            res = self.runner.invoke(app, ["mcp", "stdio"])
        self.assertEqual(2, res.exit_code)
        self.assertEqual("", res.stdout)
        self.assertIn("is not installed", res.stderr)
        self.assertIn("jmcomic-ai[mcp]", res.stderr)

    def test_mcp_command_distinguishes_incompatible_mcp_version(self):
        real_import = __import__

        def block_fastmcp(name, *args, **kwargs):
            if name == "jmcomic_ai.mcp.server":
                raise ImportError("No module named 'mcp.server.fastmcp'")
            return real_import(name, *args, **kwargs)

        with (
            patch("builtins.__import__", side_effect=block_fastmcp),
            patch("importlib.util.find_spec", return_value=object()),
            patch("importlib.metadata.version", return_value="2.4.1"),
        ):
            res = self.runner.invoke(app, ["mcp", "stdio"])
        self.assertEqual(2, res.exit_code)
        self.assertEqual("", res.stdout)
        self.assertIn("2.4.1", res.stderr)
        self.assertIn("incompatible", res.stderr)
        self.assertIn("mcp>=1.10.0,<2", res.stderr)

    @unittest.skipUnless(importlib.util.find_spec("mcp") is not None, "Optional [mcp] extra not installed")
    def test_mcp_result_wrapper_sets_is_error_and_server_version(self):
        from jmcomic_ai import __version__
        from jmcomic_ai.mcp.server import _to_call_tool_result, create_mcp_server

        err_res = _to_call_tool_result("post_process", {"status": "error", "message": "img2pdf missing"})
        self.assertTrue(err_res.isError)
        self.assertEqual({"status": "error", "message": "img2pdf missing"}, err_res.structuredContent)

        str_err = _to_call_tool_result("update_option", "Option update failed: bad key")
        self.assertTrue(str_err.isError)
        self.assertIsNone(str_err.structuredContent)

        # Querying or idempotently cancelling a failed download task is not an MCP tool error.
        task_query = _to_call_tool_result("get_download_task", {"task_id": "dl-1", "status": "failed", "error": "boom"})
        self.assertFalse(task_query.isError)
        cancel_done = _to_call_tool_result("cancel_download", {"task_id": "dl-1", "status": "failed", "error": "boom"})
        self.assertFalse(cancel_done.isError)
        missing_task = _to_call_tool_result("get_download_task", {"status": "error", "error": "not found"})
        self.assertTrue(missing_task.isError)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with JmcomicService(
                option_path=str(root / "option.yml"),
                task_log_dir=str(root / "tasks"),
                log_path=str(root / "server.log"),
            ) as service:
                server = create_mcp_server(service, toolsets="core")
                self.assertEqual(__version__, server._mcp_server.version)


class TestAuthPersistenceAndOptionCli(unittest.TestCase):
    def setUp(self):
        self.runner = CliRunner()

    def test_auth_login_persists_full_session_and_supports_redact_and_logout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            opt_path = root / "option.yml"
            opt_path.write_text(
                'version: "2.1"\nclient:\n  impl: api\n  postman:\n    meta_data:\n      cookies:\n        AVS: old_cookie\n',
                encoding="utf-8",
            )

            fake_client = MagicMock()
            fake_client.domain_list = ["www.cdnutc.club"]
            fake_client._user_id = "9988"
            fake_client.jwt_token = "jwt_secret_value_12345"
            fake_client.get_meta_data.return_value = {"AVS": "fresh_avs_cookie_67890"}
            fake_resp = SimpleNamespace(url="https://www.cdnutc.club/login", res_data={"uid": "9988", "username": "alice"})
            fake_client.login.return_value = fake_resp

            with patch.object(JmOption, "new_jm_client", return_value=fake_client):
                res = perform_auth_login(
                    username="alice",
                    password="secret",
                    option_path=opt_path,
                    redact=False,
                )

            self.assertEqual("success", res["status"], res)
            self.assertEqual("jwt_secret_value_12345", res["jwt_token"])
            self.assertEqual({"AVS": "fresh_avs_cookie_67890"}, res["cookies"])

            # Verify option.yml persisted session fields and stripped legacy postman cookies.
            raw, _ = PackerUtil.unpack(str(opt_path))
            self.assertEqual("alice", raw["auth"]["username"])
            self.assertEqual("9988", raw["auth"]["user_id"])
            self.assertEqual("jwt_secret_value_12345", raw["auth"]["jwt_token"])
            self.assertEqual({"AVS": "fresh_avs_cookie_67890"}, raw["auth"]["cookies"])
            self.assertNotIn("cookies", raw["client"]["postman"]["meta_data"])

            # Verify auth status raw vs --redact
            st_raw = get_auth_status(option_path=opt_path, redact=False)
            self.assertTrue(st_raw["authenticated"])
            self.assertTrue(st_raw["has_session"])
            self.assertEqual("jwt_secret_value_12345", st_raw["auth"]["jwt_token"])

            st_redacted = get_auth_status(option_path=opt_path, redact=True)
            self.assertNotEqual("jwt_secret_value_12345", st_redacted["auth"]["jwt_token"])
            self.assertIn("***", st_redacted["auth"]["jwt_token"])

            # --save-auth env persists both env placeholders and fresh session fields.
            with patch.object(JmOption, "new_jm_client", return_value=fake_client):
                res_env = perform_auth_login(
                    username="alice",
                    password="secret",
                    save_auth="env",
                    option_path=opt_path,
                )
            self.assertEqual("success", res_env["status"])
            raw_env, _ = PackerUtil.unpack(str(opt_path))
            self.assertEqual("${JM_USERNAME}", raw_env["auth"]["username"])
            self.assertEqual("${JM_PASSWORD}", raw_env["auth"]["password"])
            self.assertEqual({"AVS": "fresh_avs_cookie_67890"}, raw_env["auth"]["cookies"])
            self.assertEqual("jwt_secret_value_12345", raw_env["auth"]["jwt_token"])

            # Subsequent default session login preserves existing ${JM_*} credentials while refreshing session.
            with patch.object(JmOption, "new_jm_client", return_value=fake_client):
                res_refresh = perform_auth_login(
                    username="alice",
                    password="secret",
                    option_path=opt_path,
                )
            self.assertEqual("success", res_refresh["status"])
            raw_refreshed, _ = PackerUtil.unpack(str(opt_path))
            self.assertEqual("${JM_USERNAME}", raw_refreshed["auth"]["username"])
            self.assertEqual("${JM_PASSWORD}", raw_refreshed["auth"]["password"])
            self.assertEqual({"AVS": "fresh_avs_cookie_67890"}, raw_refreshed["auth"]["cookies"])

            # HTML login without explicit --domain must not overwrite client.domain.html.
            html_opt = root / "html_option.yml"
            html_opt.write_text('version: "2.1"\nclient:\n  impl: html\n  domain:\n    html: [custom.example]\n', encoding="utf-8")
            html_client = MagicMock()
            html_client.domain_list = ["custom.example"]
            html_client._user_id = ""
            html_client.jwt_token = None
            html_client.get_meta_data.return_value = {"AVS": "html_cookie"}
            html_client.login.return_value = SimpleNamespace(url="https://redirected.example/login")
            with patch.object(JmOption, "new_jm_client", return_value=html_client) as mock_new_client:
                res_html = perform_auth_login(username="alice", password="secret", impl="html", option_path=html_opt)
            self.assertEqual("success", res_html["status"])
            mock_new_client.assert_called_once_with(impl="html", domain_list=None)
            raw_html, _ = PackerUtil.unpack(str(html_opt))
            self.assertEqual(["custom.example"], raw_html["client"]["domain"]["html"])

            # Logout clears auth cleanly
            out = perform_auth_logout(option_path=opt_path)
            self.assertEqual("success", out["status"])
            raw_after, _ = PackerUtil.unpack(str(opt_path))
            self.assertNotIn("auth", raw_after)

    def test_option_schema_and_validate(self):
        schema_res = self.runner.invoke(app, ["option", "schema", "--section", "auth"])
        self.assertEqual(0, schema_res.exit_code, schema_res.output)
        self.assertEqual("auth", json.loads(schema_res.stdout)["section"])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            opt_path = root / "option.yml"
            opt_path.write_text('version: "2.1"\nlog: true\n', encoding="utf-8")

            val_res = self.runner.invoke(app, ["option", "validate", "--option", str(opt_path), "--json"])
            self.assertEqual(0, val_res.exit_code, val_res.output)
            self.assertEqual("success", json.loads(val_res.stdout)["status"])


class TestFirstClassCliCommands(unittest.TestCase):
    def setUp(self):
        self.runner = CliRunner()

    def test_search_multipage_tag_filter_fields_and_csv_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_csv = Path(tmp) / "results.csv"
            with patch("jmcomic_ai.cli.JmcomicService") as svc_cls:
                svc = MagicMock()
                svc.__enter__.return_value = svc
                svc.search_album.side_effect = [
                    {
                        "albums": [
                            {"id": "1", "title": "Alpha", "author": "A", "tags": ["全彩", "纯爱"]},
                            {"id": "2", "title": "Beta", "author": "B", "tags": ["黑白"]},
                        ],
                        "total_count": 3,
                    },
                    {
                        "albums": [
                            {"id": "3", "title": "Gamma", "author": "C", "tags": ["全彩", "纯爱"]},
                        ],
                        "total_count": 3,
                    },
                ]
                svc_cls.return_value = svc

                res = self.runner.invoke(
                    app,
                    [
                        "search",
                        "demo",
                        "--max-pages",
                        "2",
                        "--tags",
                        "全彩,纯爱",
                        "--fields",
                        "id,title",
                        "--output",
                        str(out_csv),
                        "--json",
                    ],
                )
                self.assertEqual(0, res.exit_code, res.output)
                payload = json.loads(res.stdout)
                self.assertEqual(2, payload["count"])
                self.assertEqual([{"id": "1", "title": "Alpha"}, {"id": "3", "title": "Gamma"}], payload["albums"])
                self.assertTrue(out_csv.is_file())
                csv_text = out_csv.read_text(encoding="utf-8-sig")
                self.assertIn("Alpha", csv_text)
                self.assertNotIn("Beta", csv_text)

    def test_detail_accepts_multiple_ids_and_jm_prefix(self):
        with patch("jmcomic_ai.cli.JmcomicService") as svc_cls:
            svc = MagicMock()
            svc.__enter__.return_value = svc
            svc.get_album_detail.side_effect = lambda aid: {"id": aid, "title": f"Book {aid}", "author": "X", "page_count": 10}
            svc_cls.return_value = svc

            res = self.runner.invoke(app, ["detail", "JM123,456", "--fields", "id,title", "--json"])
            self.assertEqual(0, res.exit_code, res.output)
            payload = json.loads(res.stdout)
            self.assertEqual(2, payload["count"])
            self.assertEqual(["123", "456"], [item["id"] for item in payload["albums"]])

            single = self.runner.invoke(app, ["detail", "123", "--fields", "id,title", "--json"])
            self.assertEqual(0, single.exit_code, single.output)
            single_payload = json.loads(single.stdout)
            self.assertEqual("success", single_payload["status"])
            self.assertEqual(1, single_payload["count"])
            self.assertEqual([{"id": "123", "title": "Book 123"}], single_payload["albums"])

    def test_export_delete_requires_yes_and_pdf_alias_works(self):
        bad = self.runner.invoke(app, ["export", "123", "--type", "zip", "--delete", "--json"])
        self.assertEqual(2, bad.exit_code)
        self.assertEqual("confirmation_required", json.loads(bad.stdout)["error_code"])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            album = JmAlbumDetail("1", "0", "Demo", [("11", "1", "Ch1")], 1, "", "", "0", "0", "0", [], [], [], [])
            svc = object.__new__(JmcomicService)
            svc.logger = logging.getLogger("test.export")
            svc.client = Mock()
            svc.client.get_album_detail.return_value = album
            svc.option = JmOption.construct({"dir_rule": {"base_dir": str(root / "dl"), "rule": "Bd/Aid/Pid"}})
            ch_dir = Path(svc.option.decide_image_save_dir(album[0]))
            ch_dir.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (8, 8), "red").save(ch_dir / "1.png")

            with patch("jmcomic_ai.cli.JmcomicService", return_value=svc):
                res = self.runner.invoke(app, ["export", "1", "--type", "zip", "--outdir", str(root / "out"), "--json"])
            self.assertEqual(0, res.exit_code, res.output)
            self.assertEqual("success", json.loads(res.stdout)["status"])

    def test_doctor_and_apk_sha256_verification(self):
        from jmcomic import JmModuleConfig

        from jmcomic_ai.ops import fetch_candidate_domains

        doc_res = self.runner.invoke(app, ["doctor", "--json"])
        self.assertEqual(0, doc_res.exit_code, doc_res.output)
        doc_payload = json.loads(doc_res.stdout)
        self.assertIn("optional_dependencies", doc_payload)
        self.assertIn("mcp", doc_payload["optional_dependencies"])

        # fetch_candidate_domains must suppress upstream jm_log during get_html_domain_all() and restore it.
        seen_log_flags: list[bool] = []

        def fake_get_html_domain_all():
            seen_log_flags.append(JmModuleConfig.FLAG_ENABLE_JM_LOG)
            return ["18comic.vip"]

        prev_flag = JmModuleConfig.FLAG_ENABLE_JM_LOG
        JmModuleConfig.FLAG_ENABLE_JM_LOG = True
        try:
            with patch.object(JmModuleConfig, "get_html_domain_all", side_effect=fake_get_html_domain_all):
                candidates = fetch_candidate_domains("html")
            self.assertEqual([False], seen_log_flags)
            self.assertTrue(JmModuleConfig.FLAG_ENABLE_JM_LOG)
            self.assertIn("18comic.vip", candidates["html"])
        finally:
            JmModuleConfig.FLAG_ENABLE_JM_LOG = prev_flag

        with tempfile.TemporaryDirectory() as tmp:
            data = b"fake-apk-bytes"
            digest = "sha256:" + hashlib.sha256(data).hexdigest()
            asset = {
                "version": "v1.0.0",
                "release_url": "https://github.com/hect0x7/JMComic-APK/releases/tag/v1.0.0",
                "name": "jmcomic.apk",
                "size": len(data),
                "digest": digest,
                "download_url": "https://github.com/hect0x7/JMComic-APK/releases/download/v1.0.0/jmcomic.apk",
            }
            fake_resp = MagicMock()
            fake_resp.__enter__.return_value = fake_resp
            fake_resp.read.side_effect = [data, b""]
            with patch("urllib.request.urlopen", return_value=fake_resp):
                apk_path = download_apk(asset, Path(tmp))
            self.assertTrue(apk_path.is_file())
            self.assertEqual(data, apk_path.read_bytes())


if __name__ == "__main__":
    unittest.main()
