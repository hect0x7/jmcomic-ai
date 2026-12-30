"""
MCP Integration Tests - Real Server & Client Testing

This module tests MCP tools and resources using real SSE and stdio transports.
Favorite stdio tests use a controlled client without account or network access.

Usage:
    python tests/test_mcp_integration.py
"""

import contextlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

try:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.sse import sse_client
    from mcp.client.stdio import stdio_client

    HAS_MCP = True
except ImportError:
    ClientSession = None  # type: ignore[assignment,misc]
    StdioServerParameters = None  # type: ignore[assignment,misc]
    sse_client = None  # type: ignore[assignment]
    stdio_client = None  # type: ignore[assignment]
    HAS_MCP = False

from tests.process_policy import NO_WINDOW, hidden_windows_processes, stdio_python

# Test constants
TEST_ALBUM_ID = "123"
TEST_SEARCH_KEYWORD = "全彩"
TEST_HOST = "127.0.0.1"
TEST_PORT = 18901


def _start_favorite_stdio_server(log_path: str):
    """Exercise the real API client and stdio server with offline HTTP responses."""
    from jmcomic import JmApiClient, JmApiResp, JmOption

    from jmcomic_ai.core import JmcomicService
    from jmcomic_ai.mcp.server import run_server

    service = object.__new__(JmcomicService)
    service._setup_logging(log_path)
    albums = [{"id": "123", "name": "Example album"}]
    page = {"list": albums, "total": 1}
    responses = {
        "/favorite": {**page, "folder_list": [{"FID": "4", "name": "Example folder"}]},
        "/daily": {"daily_id": "1"},
        "/week": {"categories": [{"id": "5", "title": "Issue"}]},
        "/week/filter": page, "/serialization": page, "/watch_list": page, "/album_tracking": page,
        "/hot_tags": ["tag"], "/latest": albums, "/random_recommend": albums,
        "/album_sertracking": True, "/tags_favorite": [{"tag": "tag"}],
        "/useredit/42": {"level": 3}, "/comment": {"status": "ok", "cid": "7", "msg": "Posted"},
    }

    def respond(url, params=None, data=None, **kwargs):
        path = url.split("?")[0]
        if path == "/album":
            saved = params["id"] == "456"
            payload = {"is_favorite": saved, "name": "Example album 2" if saved else "Example album"}
        elif path == "/favorite" and data:
            add = data["aid"] == "123"
            payload = {"status": "ok", "type": "add" if add else "remove", "msg": "Favorite added" if add else "Favorite removed"}
        elif path == "/daily_chk":
            payload = {"msg": "今天已经签到过了" if data["user_id"] == "99" else "Jcoin:10 EXP:10"}
        elif path in ("/favorite_folder", "/like", "/comment_delete", "/tags_favorite_update"):
            payload = {"status": "ok"}
        else:
            payload = responses[path]
        text = json.dumps({"code": 200, "data": json.dumps(payload)})
        return SimpleNamespace(status_code=200, content=text.encode(), text=text)

    with patch.object(JmApiClient, "after_init"), patch.object(JmApiResp, "decoded_data", property(lambda r: r.encoded_data)):
        client = JmOption.default().new_jm_client(impl="api", domain_list=["example.invalid"])
        client._user_id = "42"
        client.get = client.post = respond
        service.client = client
        run_server("stdio", service)


def _start_pretty_progress_stdio_server(option_path: str, log_path: str, task_dir: str):
    """Boot a real JmcomicService over stdio with log: pretty and download.progress: true."""
    from jmcomic_ai.core import JmcomicService
    from jmcomic_ai.mcp.server import run_server

    service = JmcomicService(option_path=option_path, task_log_dir=task_dir, log_path=log_path)
    run_server("stdio", service)


@unittest.skipUnless(HAS_MCP, "Optional [mcp] extra not installed")
class TestFavoriteMCPIntegration(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        policy = hidden_windows_processes()
        policy.__enter__()
        self.addCleanup(policy.__exit__, None, None, None)

    async def test_favorite_tools_over_stdio(self):
        """Favorite tools decode arguments and return structured JSON over stdio."""
        with tempfile.TemporaryDirectory() as temp_dir:
            server = StdioServerParameters(
                command=stdio_python(),
                args=[
                    "-B",
                    "-c",
                    "import sys; from tests.test_mcp_integration import _start_favorite_stdio_server; "
                    "_start_favorite_stdio_server(sys.argv[1])",
                    str(Path(temp_dir) / "mcp.log"),
                ],
                cwd=str(Path(__file__).resolve().parents[1]),
            )
            async with stdio_client(server) as (read_stream, write_stream):
                async with ClientSession(
                    read_stream, write_stream, read_timeout_seconds=timedelta(seconds=10)
                ) as session:
                    from jmcomic_ai import __version__

                    init_res = await session.initialize()
                    self.assertEqual(__version__, init_res.serverInfo.version)
                    tools_res = await session.list_tools()
                    registered_tool_names = [t.name for t in tools_res.tools]
                    self.assertIn("daily_checkin", registered_tool_names)
                    self.assertEqual(42, len(registered_tool_names))
                    schemas = {tool.name: tool.inputSchema["properties"] for tool in tools_res.tools}
                    self.assertTrue({"year", "month"} <= schemas["search_album"].keys())
                    self.assertIn("sub_category", schemas["browse_albums"])
                    album = {"album_id": "123"}
                    folder = {"folder_id": "4"}
                    success = {"status": "success"}
                    cases = [
                        ("create_favorite_folder", {"folder_name": "New"}, success),
                        ("rename_favorite_folder", {**folder, "folder_name": "New"}, success),
                        ("delete_favorite_folder", folder, success),
                        ("move_favorite_album", {**album, **folder}, success),
                        ("post_album_comment", {**album, "comment": "Hi", "reply_comment_id": "2"}, {"comment_id": "7"}),
                        ("delete_album_comment", {"comment_id": "7"}, success),
                        ("get_week_picks", {"include_catalog": True}, {"total_count": 1, "catalog": {
                            "categories": [{"id": "5", "title": "Issue", "time": ""}], "type": []}}),
                        ("browse_serialization", {"weekday": "2"}, {"total_count": 1}),
                        ("get_hot_tags", {}, {"tags": ["tag"]}),
                        ("browse_latest_albums", {"page": 2}, {"page": 2, "total_count": 1}),
                        ("get_random_recommendations", {}, {"total_count": 1}),
                        ("like_album", album, success),
                        ("browse_watch_list", {}, {"total_count": 1}),
                        ("delete_watch_list", album, success),
                        ("browse_album_tracking", {}, {"total_count": 1}),
                        ("check_album_tracking", album, {"tracked": True}),
                        ("toggle_album_tracking", album, success),
                        ("get_favorite_tags", {}, {"tags": ["tag"]}),
                        ("update_favorite_tags", {"tags": " a,b ", "action": "remove"}, {"tags": ["a", "b"]}),
                        ("get_user_profile", {}, {"profile": {"level": 3}}),
                        (
                            "get_favorite_folders",
                            {"username": "example"},
                            {"folders": [{"id": "4", "name": "Example folder"}]},
                        ),
                        (
                            "browse_favorite_albums",
                            {"folder_id": "4", "page": 2},
                            {"total_count": 1, "page": 2, "folder_id": "4"},
                        ),
                        (
                            "add_favorite_album",
                            {"album_id": "JM123", **folder},
                            {
                                "status": "success",
                                "album_id": "123",
                                "title": "Example album",
                                "message": "Favorite added",
                            },
                        ),
                        (
                            "add_favorite_album",
                            {"album_id": "456"},
                            {
                                "status": "error",
                                "album_id": "456",
                                "title": "Example album 2",
                                "message": "Album is already in favorites, so nothing was added.",
                            },
                        ),
                        (
                            "delete_favorite_album",
                            {"album_id": "JM456"},
                            {
                                "status": "success",
                                "album_id": "456",
                                "title": "Example album 2",
                                "message": "Favorite removed",
                            },
                        ),
                        (
                            "delete_favorite_album",
                            {"album_id": "0"},
                            {
                                "status": "error",
                                "title": "",
                                "message": "album_id must resolve to a positive numeric ID",
                            },
                        ),
                        (
                            "browse_favorite_albums",
                            {"page": 0},
                            {"albums": [], "error": "page must be greater than or equal to 1"},
                        ),
                        (
                            "browse_favorite_albums",
                            {"order_by": "likes"},
                            {
                                "albums": [],
                                "error": "Invalid order_by: likes. Valid options: favorite_time, update_time",
                            },
                        ),
                        (
                            "add_favorite_album",
                            {"album_id": "0"},
                            {
                                "status": "error",
                                "title": "",
                                "message": "album_id must resolve to a positive numeric ID",
                            },
                        ),
                        (
                            "daily_checkin",
                            {},
                            {
                                "status": "checked_in",
                                "already_checked_in": False,
                                "code": 0,
                                "message": "Jcoin:10 EXP:10",
                            },
                        ),
                        (
                            "daily_checkin",
                            {"user_id": "99"},
                            {
                                "status": "already_checked_in",
                                "already_checked_in": True,
                                "code": 1,
                                "message": "今天已经签到过了",
                            },
                        ),
                        (
                            "daily_checkin",
                            {"user_id": "0"},
                            {
                                "status": "error",
                                "already_checked_in": False,
                                "code": -1,
                                "message": "user_id must be a positive numeric ID",
                            },
                        ),
                    ]
                    for name, arguments, expected in cases:
                        with self.subTest(tool=name, arguments=arguments):
                            result = await session.call_tool(name, arguments)
                            expect_error = expected.get("status") == "error" or bool(expected.get("error"))
                            self.assertEqual(expect_error, bool(result.isError), result.content)
                            self.assertIsInstance(result.structuredContent, dict)
                            self.assertEqual(result.structuredContent, json.loads(result.content[0].text))
                            for key, value in expected.items():
                                self.assertEqual(value, result.structuredContent[key])

    async def test_pretty_log_and_download_progress_option_keeps_stdio_clean(self):
        """log: pretty + download.progress: true must not corrupt MCP stdio JSON-RPC or drop CWD logs."""
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            option_path = root / "option.yml"
            option_path.write_text(
                'version: "2.1"\n'
                "log: pretty\n"
                "download:\n"
                "  progress: true\n"
                "  metadata: true\n",
                encoding="utf-8",
            )
            repo_root = str(Path(__file__).resolve().parents[1])
            env = {**os.environ, "PYTHONPATH": repo_root}
            server = StdioServerParameters(
                command=stdio_python(),
                args=[
                    "-B",
                    "-c",
                    "import sys; from tests.test_mcp_integration import _start_pretty_progress_stdio_server; "
                    "_start_pretty_progress_stdio_server(sys.argv[1], sys.argv[2], sys.argv[3])",
                    str(option_path),
                    str(root / "mcp.log"),
                    str(root / "tasks"),
                ],
                cwd=str(root),
                env=env,
            )
            async with stdio_client(server) as (read_stream, write_stream):
                async with ClientSession(
                    read_stream, write_stream, read_timeout_seconds=timedelta(seconds=10)
                ) as session:
                    from jmcomic_ai import __version__

                    init_res = await session.initialize()
                    self.assertEqual(__version__, init_res.serverInfo.version)
                    tools_res = await session.list_tools()
                    self.assertEqual(42, len(tools_res.tools))
                    self.assertFalse((root / "jmcomic-download.log").exists())


def _start_mcp_server(port: int):
    """Start MCP server in a subprocess"""
    # The live suite must never update the developer's personal option or download directory.
    from jmcomic import JmOption

    from jmcomic_ai.core import JmcomicService
    from jmcomic_ai.mcp.server import run_server

    with tempfile.TemporaryDirectory() as root:
        root_path = Path(root)
        option_path = root_path / "option.yml"
        option = JmOption.construct({"dir_rule": {"base_dir": str(root_path / "downloads")},
                                     "client": {"retry_times": 1, "postman": {"meta_data": {"timeout": 10}}}})
        option.to_file(str(option_path))
        service = JmcomicService(str(option_path), str(root_path / "tasks"), str(root_path / "server.log"))
        run_server("sse", service, host=TEST_HOST, port=port)


def wait_for_server(port: int, timeout: float = 30.0) -> bool:
    """Wait for server to be ready by checking if port is accepting connections"""
    start = time.time()
    while time.time() - start < timeout:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(1)
            result = sock.connect_ex((TEST_HOST, port))
            sock.close()
            if result == 0:
                time.sleep(1)  # Give server time to fully initialize
                return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


@unittest.skipUnless(HAS_MCP and os.getenv("JM_RUN_LIVE_TESTS") == "1", "Live network suite: set JM_RUN_LIVE_TESTS=1 explicitly")
class TestMCPIntegration(unittest.IsolatedAsyncioTestCase):
    _server_proc = None
    _server_url = None

    @classmethod
    def setUpClass(cls):
        """Start MCP SSE server"""
        cls._server_proc = subprocess.Popen(
            [sys.executable, "-B", "-c", "import sys; from tests.test_mcp_integration import _start_mcp_server; "
             "_start_mcp_server(int(sys.argv[1]))", str(TEST_PORT)],
            cwd=str(Path(__file__).resolve().parents[1]), stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW,
        )

        if not wait_for_server(TEST_PORT):
            cls._server_proc.terminate()
            raise RuntimeError("MCP server failed to start")

        cls._server_url = f"http://{TEST_HOST}:{TEST_PORT}/sse"

    @classmethod
    def tearDownClass(cls):
        """Stop MCP SSE server"""
        if cls._server_proc:
            cls._server_proc.terminate()
            cls._server_proc.wait(timeout=5)

    @contextlib.asynccontextmanager
    async def _mcp_session(self):
        """Context manager to ensure session is created and closed in the same task"""
        async with sse_client(self._server_url) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                yield session

    async def test_list_tools(self):
        """Test listing all MCP tools"""
        async with self._mcp_session() as session:
            result = await session.list_tools()
            tools = result.tools

            print(f"\n=== Available Tools ({len(tools)}) ===")
            for tool in tools:
                print(f"  - {tool.name}")

            tool_names = [t.name for t in tools]
            expected = [
                "search_album",
                "get_album_detail",
                "get_album_comments",
                "get_forum_comments",
                "browse_albums",
                "get_favorite_folders",
                "browse_favorite_albums",
                "add_favorite_album",
                "delete_favorite_album",
                "download_album",
                "download_photo",
                "download_cover",
                "login",
                "daily_checkin",
                "update_option",
                "post_process",
                "plan_download",
                "download_batch",
                "start_download",
                "get_download_task",
                "cancel_download",
                "retry_download",
            ]

            for name in expected:
                self.assertIn(name, tool_names, f"Missing tool: {name}")

            print(f"\n[OK] All {len(expected)} expected tools registered")

    async def test_list_resources(self):
        """Test listing all MCP resources"""
        async with self._mcp_session() as session:
            result = await session.list_resources()
            resources = result.resources

            print(f"\n=== Available Resources ({len(resources)}) ===")
            for res in resources:
                print(f"  - {res.uri}")

            uris = [str(r.uri) for r in resources]
            expected = ["jmcomic://option/schema", "jmcomic://option/reference", "jmcomic://skill"]

            for uri in expected:
                self.assertIn(uri, uris, f"Missing resource: {uri}")

            print(f"\n[OK] All {len(expected)} expected resources registered")

    async def test_tool_search_album(self):
        """Test search_album tool"""
        async with self._mcp_session() as session:
            print(f"\n=== Testing search_album(keyword='{TEST_SEARCH_KEYWORD}') ===")
            result = await session.call_tool("search_album", {"keyword": TEST_SEARCH_KEYWORD, "page": 1})
            print(f"  Result: {str(result)[:200]}...")
            self.assertIsNotNone(result)
            print("\n[OK] search_album executed successfully")

    async def test_tool_get_album_detail(self):
        """Test get_album_detail tool"""
        async with self._mcp_session() as session:
            print(f"\n=== Testing get_album_detail(album_id='{TEST_ALBUM_ID}') ===")
            result = await session.call_tool("get_album_detail", {"album_id": TEST_ALBUM_ID})
            print(f"  Result: {str(result)[:200]}...")
            self.assertIsNotNone(result)
            print("\n[OK] get_album_detail executed successfully")

    async def test_tool_get_album_comments(self):
        """Test structured album comment retrieval."""
        async with self._mcp_session() as session:
            print(f"\n=== Testing get_album_comments(album_id='{TEST_ALBUM_ID}') ===")
            result = await session.call_tool("get_album_comments", {"album_id": TEST_ALBUM_ID, "page": 1})
            print(f"  Result: {str(result)[:200]}...")
            self.assertIsNotNone(result)
            print("\n[OK] get_album_comments executed successfully")

    async def test_tool_get_forum_comments(self):
        """Test site-wide comment pagination."""
        async with self._mcp_session() as session:
            result = await session.call_tool("get_forum_comments", {"page": 1})
            self.assertIsInstance(result.structuredContent, dict)
            self.assertEqual(1, result.structuredContent["page"])
            self.assertIn("comments", result.structuredContent)

    async def test_tool_browse_albums(self):
        """Test browse_albums tool (replaces get_ranking and get_category_list)"""
        async with self._mcp_session() as session:
            # Test 1: Browse by time range (like ranking)
            print("\n=== Testing browse_albums(time_range='day', order_by='likes') ===")
            result = await session.call_tool("browse_albums", {"time_range": "day", "order_by": "likes", "page": 1})
            print(f"  Result: {str(result)[:200]}...")
            self.assertIsNotNone(result)
            print("\n[OK] browse_albums (ranking mode) executed successfully")

            # Test 2: Browse by category
            print("\n=== Testing browse_albums(category='doujin') ===")
            result = await session.call_tool("browse_albums", {"category": "doujin", "page": 1})
            print(f"  Result: {str(result)[:200]}...")
            self.assertIsNotNone(result)
            print("\n[OK] browse_albums (category mode) executed successfully")

    async def test_tool_download_cover(self):
        """Test download_cover tool"""
        async with self._mcp_session() as session:
            print(f"\n=== Testing download_cover(album_id='{TEST_ALBUM_ID}') ===")
            result = await session.call_tool("download_cover", {"album_id": TEST_ALBUM_ID})
            print(f"  Result: {result}")
            self.assertIsNotNone(result)
            print("\n[OK] download_cover executed successfully")

    async def test_tool_download_photo(self):
        """Test download_photo tool"""
        async with self._mcp_session() as session:
            print(f"\n=== Testing download_photo(photo_id='{TEST_ALBUM_ID}') ===")
            result = await session.call_tool("download_photo", {"photo_id": TEST_ALBUM_ID})
            print(f"  Result: {result}")
            self.assertIsNotNone(result)
            print("\n[OK] download_photo executed successfully")

    async def test_tool_download_album(self):
        """Test download_album tool with real-time progress capture"""
        # 用于收集进度事件
        progress_events = []

        # 定义日志回调函数
        async def logging_callback(params):
            """捕获服务端发送的日志通知"""
            level = params.level
            message = params.data if hasattr(params, "data") else str(params)
            progress_events.append(f"[{level}] {message}")
            print(f"  📊 Progress: [{level}] {message}")

        # 创建带有 logging_callback 的 session
        async with sse_client(self._server_url) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream, logging_callback=logging_callback) as session:
                await session.initialize()

                print(f"\n=== Testing download_album(album_id='{TEST_ALBUM_ID}') with Progress Tracking ===")

                # 调用下载工具
                result = await session.call_tool("download_album", {"album_id": TEST_ALBUM_ID})

                print(f"\n  Final Result: {result}")
                print(f"\n  Captured {len(progress_events)} progress events:")
                for event in progress_events[:10]:  # 只显示前10条
                    print(f"    - {event}")
                if len(progress_events) > 10:
                    print(f"    ... and {len(progress_events) - 10} more events")

                self.assertIsNotNone(result)
                print("\n[OK] download_album executed successfully with progress tracking")

    async def test_tool_update_option(self):
        """Test update_option tool"""
        async with self._mcp_session() as session:
            print("\n=== Testing update_option ===")
            result = await session.call_tool(
                "update_option", {"option_updates": {"download": {"threading": {"image": 30}}}}
            )
            print(f"  Result: {result}")
            self.assertIsNotNone(result)
            print("\n[OK] update_option executed successfully")

    async def test_tool_login_exists(self):
        """Test that login tool exists (don't call without credentials)"""
        async with self._mcp_session() as session:
            result = await session.list_tools()
            tool_names = [t.name for t in result.tools]
            self.assertIn("login", tool_names)
            login_tool = next(t for t in result.tools if t.name == "login")
            print("\n=== login tool ===")
            print(f"  Description: {login_tool.description[:100]}...")
            print("\n[OK] login tool registered (not called - requires credentials)")

    async def test_read_resource_schema(self):
        """Test reading config schema resource"""
        async with self._mcp_session() as session:
            print("\n=== Reading jmcomic://option/schema ===")
            result = await session.read_resource("jmcomic://option/schema")
            content = result.contents[0].text if result.contents else ""
            print(f"  Content length: {len(content)} bytes")
            print(f"  Preview: {content[:100]}...")
            print("\n[OK] option/schema resource read successfully")

    async def test_read_resource_reference(self):
        """Test reading config reference resource"""
        async with self._mcp_session() as session:
            print("\n=== Reading jmcomic://option/reference ===")
            result = await session.read_resource("jmcomic://option/reference")
            content = result.contents[0].text if result.contents else ""
            print(f"  Content length: {len(content)} bytes")
            print("\n[OK] option/reference resource read successfully")

    async def test_read_resource_skill(self):
        """Test reading skill resource"""
        async with self._mcp_session() as session:
            print("\n=== Reading jmcomic://skill ===")
            result = await session.read_resource("jmcomic://skill")
            content = result.contents[0].text if result.contents else ""
            print(f"  Content length: {len(content)} bytes")
            print("\n[OK] skill resource read successfully")

    async def test_full_integration(self):
        """
        FULL INTEGRATION TEST
        """
        async with self._mcp_session() as session:
            print("\n" + "=" * 70)
            print("  MCP FULL INTEGRATION TEST")
            print("  Testing ALL tools and resources with REAL API calls")
            print("=" * 70)

            # -------------------- TOOLS --------------------
            print("\n" + "-" * 70)
            print("  PART 1: TESTING ALL TOOLS")
            print("-" * 70)

            tools_result = await session.list_tools()
            tool_names = [t.name for t in tools_result.tools]
            print(f"\nRegistered tools: {tool_names}")

            tool_tests = [
                ("search_album", {"keyword": TEST_SEARCH_KEYWORD, "page": 1}),
                ("get_album_detail", {"album_id": TEST_ALBUM_ID}),
                ("get_album_comments", {"album_id": TEST_ALBUM_ID, "page": 1}),
                ("get_forum_comments", {"page": 1}),
                ("browse_albums", {"time_range": "day", "order_by": "likes", "page": 1}),
                ("browse_albums", {"category": "doujin", "page": 1}),
                ("download_cover", {"album_id": TEST_ALBUM_ID}),
                ("download_photo", {"photo_id": TEST_ALBUM_ID}),
                ("download_album", {"album_id": TEST_ALBUM_ID}),
                ("update_option", {"option_updates": {"log": True}}),
                ("post_process", {"album_id": TEST_ALBUM_ID, "process_type": "zip"}),
            ]

            tool_results = {}

            for tool_name, args in tool_tests:
                print(f"\n[TOOL] {tool_name}")
                print(f"  Args: {args}")

                try:
                    result = await session.call_tool(tool_name, args)
                    if tool_name in {"download_photo", "download_album", "post_process"}:
                        self.assertIsInstance(result.structuredContent, dict)
                        self.assertEqual("success", result.structuredContent.get("status"), result.structuredContent)
                    if tool_name == "post_process":
                        output_paths = result.structuredContent.get("output_paths", [])
                        self.assertTrue(output_paths, result.structuredContent)
                        for output_path in output_paths:
                            self.assertTrue(Path(output_path).exists(), output_path)
                    tool_results[tool_name] = "[OK] SUCCESS"
                    print(f"  -> Result: {str(result)[:100]}...")
                except Exception as e:
                    tool_results[tool_name] = f"[ERROR] ERROR: {e}"
                    print(f"  -> Error: {e}")

            # Login (exists but not called)
            print("\n[TOOL] login")
            print("  -> Skipped (requires real credentials)")
            tool_results["login"] = "[SKIP] SKIPPED"

            # -------------------- RESOURCES --------------------
            print("\n" + "-" * 70)
            print("  PART 2: TESTING ALL RESOURCES")
            print("-" * 70)

            resources_result = await session.list_resources()
            resource_uris = [str(r.uri) for r in resources_result.resources]
            print(f"\nRegistered resources: {resource_uris}")

            resource_results = {}

            for uri in resource_uris:
                print(f"\n[RESOURCE] {uri}")

                try:
                    result = await session.read_resource(uri)
                    content = result.contents[0].text if result.contents else ""
                    resource_results[uri] = f"[OK] SUCCESS ({len(content)} bytes)"
                    print(f"  -> Content: {len(content)} bytes")
                except Exception as e:
                    resource_results[uri] = f"[ERROR] ERROR: {e}"
                    print(f"  -> Error: {e}")

            # -------------------- SUMMARY --------------------
            print("\n" + "=" * 70)
            print("  TEST RESULTS SUMMARY")
            print("=" * 70)

            print("\nTools:")
            for name, status in tool_results.items():
                print(f"  {name}: {status}")

            print("\nResources:")
            for uri, status in resource_results.items():
                print(f"  {uri}: {status}")

            tool_errors = [k for k, v in tool_results.items() if "ERROR" in v]
            resource_errors = [k for k, v in resource_results.items() if "ERROR" in v]

            print("\n" + "=" * 70)
            if not tool_errors and not resource_errors:
                print("  [OK] ALL TESTS PASSED")
            else:
                print(f"  [ERROR] FAILURES: {len(tool_errors)} tool errors, {len(resource_errors)} resource errors")
            print("=" * 70)

            self.assertFalse(tool_errors, f"Tool errors: {tool_errors}")
            self.assertFalse(resource_errors, f"Resource errors: {resource_errors}")


if __name__ == "__main__":
    unittest.main()
