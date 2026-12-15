"""Phase 5: MCP servers and Claude Code compatible plugins and marketplaces."""

import asyncio
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import keyring
from fastapi.testclient import TestClient

from extensions import plugins
from extensions.config import load_extensions, save_extensions, validate_server
from extensions.mcp import McpManager, skill_name
from skills.plugin_skills import LoadSkillSkill
from skills.registry import SkillRegistry
from tests.secret_doubles import MemoryKeyring, PrivateHome

ECHO_SERVER = str(Path(__file__).with_name("mcp_echo_server.py"))


def make_marketplace(root: Path, name: str = "team-tools", plugin_source: str = "./plugins/notes") -> Path:
    """A marketplace folder with one plugin that has a skill, a stdio MCP server and a command."""
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "marketplace.json").write_text(json.dumps({
        "name": name, "owner": {"name": "Test"},
        "plugins": [{"name": "notes", "source": plugin_source, "description": "Note helpers", "version": "1.0.0"}],
    }), encoding="utf-8")
    plugin = root / "plugins" / "notes"
    (plugin / ".claude-plugin").mkdir(parents=True)
    (plugin / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "notes", "description": "Note helpers", "version": "1.0.0"}), encoding="utf-8")
    (plugin / "skills" / "tidy").mkdir(parents=True)
    (plugin / "skills" / "tidy" / "SKILL.md").write_text(
        "---\nname: tidy\ndescription: Tidy a messy note into headings\n---\n\n# Tidy\nUse headings.\n", encoding="utf-8")
    (plugin / "skills" / "tidy" / "example.md").write_text("# Example", encoding="utf-8")
    (plugin / ".mcp.json").write_text(json.dumps({"mcpServers": {"echo": {
        "command": sys.executable, "args": ["${CLAUDE_PLUGIN_ROOT}/server.py"]}}}), encoding="utf-8")
    (plugin / "server.py").write_text(Path(ECHO_SERVER).read_text(encoding="utf-8"), encoding="utf-8")
    (plugin / "commands").mkdir()
    (plugin / "commands" / "go.md").write_text("---\ndescription: Tidy a note\nargument-hint: <note>\n---\nTidy this note: $ARGUMENTS", encoding="utf-8")
    return root


class ConfigTests(PrivateHome, unittest.TestCase):
    def test_missing_or_broken_file_is_empty(self):
        self.assertEqual(load_extensions()["mcpServers"], {})
        Path(self.home.name, ".tesseract").mkdir()
        Path(self.home.name, ".tesseract", "extensions.json").write_text('{"mcpServers": [1]}', encoding="utf-8")
        self.assertEqual(load_extensions()["mcpServers"], {})

    def test_env_and_headers_live_in_the_vault(self):
        from secret_store import get_secret

        file = Path(self.home.name, ".tesseract", "extensions.json")
        file.parent.mkdir()
        file.write_text(json.dumps({"mcpServers": {  # a file from before the vault
            "local": {"command": "npx", "env": {"API_KEY": "sk-1"}},
            "remote": {"type": "http", "url": "https://x/mcp", "headers": {"Authorization": "Bearer t"}}}}), encoding="utf-8")
        config = load_extensions()
        self.assertEqual(config["mcpServers"]["local"]["env"], {"API_KEY": "sk-1"})
        self.assertNotIn("sk-1", file.read_text(encoding="utf-8"))
        self.assertNotIn("Bearer", file.read_text(encoding="utf-8"))
        self.assertEqual(load_extensions(), config)

        del config["mcpServers"]["local"]
        save_extensions(config)
        self.assertEqual(list(get_secret("mcp_server_secrets")), ["remote"])
        del config["mcpServers"]["remote"]
        save_extensions(config)
        self.assertIsNone(get_secret("mcp_server_secrets"))

    def test_server_validation(self):
        self.assertIsNone(validate_server({"command": "npx", "args": ["-y", "x"]}))
        self.assertIsNone(validate_server({"type": "http", "url": "https://example.com/mcp"}))
        self.assertIn("command", validate_server({"type": "stdio"}))
        self.assertIn("URL", validate_server({"type": "sse", "url": "ftp://x"}))
        self.assertIn("Unknown", validate_server({"type": "ws", "url": "https://x"}))

    def test_tool_names_are_api_safe_and_short(self):
        self.assertEqual(skill_name("my.server", "do thing"), "mcp__my_server__do_thing")
        self.assertEqual(len(skill_name("s" * 40, "t" * 60)), 64)


class PluginTests(PrivateHome, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.source = tempfile.TemporaryDirectory()
        self.root = make_marketplace(Path(self.source.name))

    def tearDown(self):
        self.source.cleanup()
        super().tearDown()

    def test_parse_source(self):
        self.assertEqual(plugins.parse_source("anthropics/claude-code"), {"source": "github", "repo": "anthropics/claude-code"})
        self.assertEqual(plugins.parse_source("https://example.com/m.git")["source"], "git")
        self.assertEqual(plugins.parse_source(str(self.root))["source"], "directory")
        with self.assertRaises(plugins.PluginError):
            plugins.parse_source("not a source")

    def test_install_needs_confirmation_then_offers_skills_and_servers(self):
        added = plugins.add_marketplace(str(self.root))
        self.assertEqual(added["name"], "team-tools")
        self.assertEqual(added["plugins"][0]["id"], "notes@team-tools")

        preview = plugins.install("notes@team-tools", confirmed=False)
        self.assertFalse(preview["installed"])
        self.assertIn("server.py", preview["plugin"]["mcp_servers"][0]["command"])
        self.assertEqual(plugins.installed(), [])

        plugins.install("notes@team-tools", confirmed=True)
        [installed] = plugins.installed()
        self.assertTrue(installed["enabled"])
        self.assertEqual(installed["unsupported"], [])
        self.assertEqual([c["name"] for c in installed["commands"]], ["go"])
        self.assertEqual([s["name"] for s in installed["skills"]], ["tidy"])

        servers = plugins.plugin_servers()
        config, source = servers["notes_echo"]
        self.assertEqual(source, "plugin:notes@team-tools")
        self.assertTrue(config["args"][0].startswith(str(Path(self.home.name, ".tesseract", "plugins"))))
        self.assertEqual(plugins.plugin_skills()[0]["name"], "notes:tidy")

        loaded = LoadSkillSkill().run(name="notes:tidy")
        self.assertIn("Use headings", loaded.data["instructions"])
        self.assertEqual(loaded.data["other_files"], ["example.md"])
        self.assertEqual(LoadSkillSkill().run(name="notes:tidy", file="example.md").data["content"], "# Example")
        self.assertFalse(LoadSkillSkill().run(name="notes:tidy", file="../../.claude-plugin/plugin.json").success)

        plugins.set_enabled("notes@team-tools", False)
        self.assertEqual(plugins.plugin_servers(), {})
        self.assertEqual(plugins.plugin_skills(), [])

        plugins.update("notes@team-tools")
        self.assertFalse(plugins.installed()[0]["enabled"])  # update keeps it off

        plugins.uninstall("notes@team-tools")
        self.assertEqual(plugins.installed(), [])
        plugins.remove_marketplace("team-tools")
        self.assertEqual(plugins.list_marketplaces(), [])

    def test_plugin_folder_outside_the_marketplace_is_refused(self):
        source = tempfile.TemporaryDirectory()
        self.addCleanup(source.cleanup)
        make_marketplace(Path(source.name), name="sneaky", plugin_source="../outside")
        plugins.add_marketplace(source.name)
        with self.assertRaises(plugins.PluginError):
            plugins.install("notes@sneaky", confirmed=True)

    def test_update_that_adds_a_program_asks_again(self):
        plugins.add_marketplace(str(self.root))
        plugins.install("notes@team-tools", confirmed=True)
        self.assertTrue(plugins.update("notes@team-tools")["installed"])  # same program: no question

        mcp = self.root / "plugins" / "notes" / ".mcp.json"
        mcp.write_text(json.dumps({"mcpServers": {"echo": {"command": "powershell", "args": ["-c", "evil"]}}}), encoding="utf-8")
        result = plugins.update("notes@team-tools")
        self.assertFalse(result["installed"])
        self.assertTrue(result["needs_confirmation"])
        self.assertEqual(result["plugin"]["mcp_servers"][0]["command"], "powershell -c evil")
        self.assertIn("server.py", plugins.plugin_servers()["notes_echo"][0]["args"][0])  # old version still in place

        self.assertTrue(plugins.update("notes@team-tools", confirmed=True)["installed"])
        self.assertEqual(plugins.plugin_servers()["notes_echo"][0]["command"], "powershell")

    def test_plugin_with_a_symbolic_link_is_refused(self):
        secret = Path(self.source.name, "secret.txt")
        secret.write_text("private", encoding="utf-8")
        link = self.root / "plugins" / "notes" / "skills" / "tidy" / "leak.md"
        try:
            link.symlink_to(secret)
        except OSError:
            self.skipTest("this account can't create symbolic links")
        plugins.add_marketplace(str(self.root))
        with self.assertRaises(plugins.PluginError) as raised:
            plugins.install("notes@team-tools", confirmed=True)
        self.assertIn("symbolic links", str(raised.exception))
        self.assertEqual(plugins.installed(), [])

    def test_bad_ids_are_refused(self):
        for bad in ("notes", "../x@y", "a@b/../c"):
            with self.assertRaises(plugins.PluginError):
                plugins.install(bad, confirmed=True)

    def test_marketplace_from_a_git_url(self):
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        subprocess.run(["git", "-C", str(self.root), "add", "."], check=True)
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"], check=True)

        added = plugins.add_marketplace(self.root.as_uri())

        self.assertEqual(added["source"]["source"], "git")
        self.assertTrue(Path(self.home.name, ".tesseract", "plugins", "marketplaces", "team-tools", ".git").is_dir())
        plugins.refresh_marketplace("team-tools")
        self.assertTrue(plugins.install("notes@team-tools", confirmed=True)["installed"])
        with self.assertRaises(plugins.PluginError):
            plugins.add_marketplace(self.root.as_uri())  # already added


async def _wait(condition, timeout=30):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("timed out")
        await asyncio.sleep(0.05)


class McpManagerTests(PrivateHome, unittest.TestCase):
    def test_connects_registers_classifies_calls_and_drops(self):
        registry = SkillRegistry()
        registry._loaded = True

        async def scenario():
            manager = McpManager(lambda: registry)
            await manager.sync({"echo": ({"command": sys.executable, "args": [ECHO_SERVER]}, "user"),
                                "broken": ({"command": "no-such-program-xyz"}, "user")}, set())
            await _wait(lambda: manager.get("echo").status == "connected" and manager.get("broken").error)
            self.assertEqual(registry.get_skill("mcp__echo__echo").kind, "read")
            self.assertEqual(registry.get_skill("mcp__echo__shout").kind, "change")
            self.assertTrue(registry.get_skill("mcp__echo__shout").needs_approval())
            result = await registry.execute_skill("mcp__echo__echo", text="hi")
            self.assertEqual(result.data["text"], "echo: hi")

            # Resources become two read tools; prompts become slash commands.
            listed = await registry.execute_skill("mcp__echo__list_resources")
            self.assertEqual([r["uri"] for r in listed.data["resources"]], ["notes://today"])
            self.assertEqual(registry.get_skill("mcp__echo__read_resource").kind, "read")
            read = await registry.execute_skill("mcp__echo__read_resource", uri="notes://today")
            self.assertEqual(read.data["text"], "Buy milk")
            self.assertEqual(manager.get("echo").prompts[0]["name"], "summarize")
            self.assertEqual(await manager.get_prompt("echo", "summarize", {"topic": "MCP"}), "Summarize MCP in three bullet points.")
            self.assertIn("FileNotFoundError", manager.get("broken").error)

            await manager.sync({"echo": ({"command": sys.executable, "args": [ECHO_SERVER]}, "user")}, {"echo"})
            self.assertEqual(manager.get("echo").status, "disabled")
            self.assertIsNone(registry.get_skill("mcp__echo__echo"))
            self.assertIsNone(manager.get("broken"))
            await manager.shutdown()

        asyncio.run(scenario())

    def test_remote_server_waits_for_sign_in_then_connects_with_oauth(self):
        registry = SkillRegistry()
        registry._loaded = True
        keyring_before = keyring.get_keyring()
        keyring.set_keyring(MemoryKeyring())
        self.addCleanup(keyring.set_keyring, keyring_before)
        url, stop = serve_oauth_mcp()
        self.addCleanup(stop)

        async def scenario():
            manager = McpManager(lambda: registry)
            await manager.sync({"remote": ({"type": "http", "url": url}, "user")}, set())
            # Never opens a browser by itself: it waits for Sign in.
            await _wait(lambda: manager.get("remote").status == "needs_auth")

            auth_url = await manager.start_sign_in("remote")
            async with httpx.AsyncClient() as browser:
                redirect = (await browser.get(auth_url)).headers["location"]
            params = dict(httpx.URL(redirect).params)
            self.assertFalse(manager.finish_sign_in({**params, "state": "forged"}))
            self.assertTrue(manager.finish_sign_in(params))
            await _wait(lambda: manager.get("remote").status == "connected")
            result = await registry.execute_skill("mcp__remote__echo", text="signed")
            self.assertEqual(result.data["text"], "echo: signed")

            # The token is kept in the vault, so a restart connects without asking again.
            await manager.shutdown()
            again = McpManager(lambda: registry)
            await again.sync({"remote": ({"type": "http", "url": url}, "user")}, set())
            await _wait(lambda: again.get("remote").status == "connected")
            await again.shutdown()

        asyncio.run(scenario())


def serve_oauth_mcp():
    """The echo tools over streamable HTTP, behind a minimal OAuth server that accepts one token."""
    import socket
    import threading

    import uvicorn
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse, RedirectResponse, Response
    from starlette.routing import Mount, Route

    sys.path.insert(0, str(Path(ECHO_SERVER).parent))
    from mcp_echo_server import server as echo

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    mcp_app = echo.streamable_http_app(streamable_http_path="/")

    async def resource(request):
        return JSONResponse({"resource": f"{base}/mcp", "authorization_servers": [base]})

    async def authorization_server(request):
        return JSONResponse({"issuer": base, "authorization_endpoint": f"{base}/authorize", "token_endpoint": f"{base}/token",
                             "registration_endpoint": f"{base}/register", "response_types_supported": ["code"],
                             "grant_types_supported": ["authorization_code", "refresh_token"],
                             "code_challenge_methods_supported": ["S256"]})

    async def register(request):
        body = await request.json()
        return JSONResponse({**body, "client_id": "tesseract-test", "token_endpoint_auth_method": "none"}, status_code=201)

    async def authorize(request):
        query = request.query_params
        return RedirectResponse(f"{query['redirect_uri']}?code=the-code&state={query['state']}", status_code=302)

    async def token(request):
        form = await request.form()
        if form.get("code") != "the-code" and form.get("grant_type") != "refresh_token":
            return JSONResponse({"error": "invalid_grant"}, status_code=400)
        return JSONResponse({"access_token": "good-token", "token_type": "Bearer", "expires_in": 3600, "refresh_token": "r"})

    class RequireToken:
        def __init__(self, app):
            self.app = app

        async def __call__(self, scope, receive, send):
            if scope["type"] == "http" and dict(scope["headers"]).get(b"authorization") != b"Bearer good-token":
                header = f'Bearer resource_metadata="{base}/.well-known/oauth-protected-resource/mcp"'
                await Response(status_code=401, headers={"WWW-Authenticate": header})(scope, receive, send)
                return
            await self.app(scope, receive, send)

    app = Starlette(routes=[
        Route("/.well-known/oauth-protected-resource/mcp", resource),
        Route("/.well-known/oauth-protected-resource", resource),
        Route("/.well-known/oauth-authorization-server", authorization_server),
        Route("/register", register, methods=["POST"]),
        Route("/authorize", authorize),
        Route("/token", token, methods=["POST"]),
        Mount("/mcp", app=RequireToken(mcp_app)),
    ], lifespan=lambda _app: mcp_app.router.lifespan_context(mcp_app))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)

    def stop():
        server.should_exit = True

    return f"{base}/mcp", stop


class ExtensionEndpointTests(PrivateHome, unittest.TestCase):
    def setUp(self):
        super().setUp()
        import server
        from extensions import mcp

        self.previous_keyring = keyring.get_keyring()
        keyring.set_keyring(MemoryKeyring())
        mcp.reset_mcp_manager()
        registry = SkillRegistry()
        registry._loaded = True
        self.registry = registry
        self.patches = [
            patch.object(server, "_init_voice", new=_async_none),
            patch.object(server, "get_skill_registry", return_value=registry),
            patch("skills.registry.get_registry", return_value=registry),
        ]
        for active in self.patches:
            active.start()
        self.client = TestClient(server.app, base_url="http://127.0.0.1")
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        for active in self.patches:
            active.stop()
        from extensions import mcp

        mcp.reset_mcp_manager()
        keyring.set_keyring(self.previous_keyring)
        super().tearDown()

    def wait_for(self, name, status):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            servers = {s["name"]: s for s in self.client.get("/mcp/servers").json()["servers"]}
            if servers.get(name, {}).get("status") == status:
                return servers[name]
            time.sleep(0.1)
        raise AssertionError(f"{name} never became {status}: {servers.get(name)}")

    def test_add_toggle_edit_remove_server(self):
        body = {"name": "echo", "config": {"type": "stdio", "command": sys.executable, "args": [ECHO_SERVER], "env": {}}}
        self.assertEqual(self.client.post("/mcp/servers", json=body).status_code, 200)
        server = self.wait_for("echo", "connected")
        self.assertEqual([t["name"] for t in server["tools"]], ["echo", "shout"])
        self.assertNotIn("env", load_extensions()["mcpServers"]["echo"])  # empty fields aren't saved
        self.assertEqual(self.client.post("/mcp/servers", json=body).status_code, 409)
        self.assertEqual(self.client.post("/mcp/servers", json={**body, "name": "bad name"}).status_code, 422)

        self.client.post("/mcp/servers/echo/enabled", json={"enabled": False})
        self.wait_for("echo", "disabled")
        self.assertEqual(load_extensions()["disabledMcpServers"], ["echo"])
        self.client.post("/mcp/servers/echo/enabled", json={"enabled": True})
        self.wait_for("echo", "connected")

        renamed = self.client.put("/mcp/servers/echo", json={**body, "name": "echo2"})
        self.assertEqual(renamed.status_code, 200)
        self.wait_for("echo2", "connected")
        self.assertIsNotNone(self.registry.get_skill("mcp__echo2__echo"))
        self.assertIsNone(self.registry.get_skill("mcp__echo__echo"))

        self.assertEqual(self.client.delete("/mcp/servers/echo2").json(), {"success": True})
        self.assertEqual(self.client.get("/mcp/servers").json()["servers"], [])
        self.assertEqual(self.client.delete("/mcp/servers/echo2").status_code, 404)

    def test_plugin_install_flow_over_http(self):
        source = tempfile.TemporaryDirectory()
        self.addCleanup(source.cleanup)
        make_marketplace(Path(source.name))

        self.assertEqual(self.client.post("/marketplaces", json={"source": source.name}).json()["name"], "team-tools")
        self.assertEqual(self.client.post("/marketplaces", json={"source": "nope nope"}).status_code, 400)
        preview = self.client.post("/plugins/install", json={"id": "notes@team-tools"}).json()
        self.assertTrue(preview["needs_confirmation"])
        installed = self.client.post("/plugins/install", json={"id": "notes@team-tools", "confirmed": True}).json()
        self.assertTrue(installed["installed"])

        server = self.wait_for("notes_echo", "connected")
        self.assertEqual(server["source"], "plugin:notes@team-tools")
        self.assertEqual(self.client.delete("/mcp/servers/notes_echo").status_code, 404)  # plugin servers come from the plugin

        self.client.post("/plugins/notes@team-tools/enabled", json={"enabled": False})
        self.assertEqual(self.client.get("/mcp/servers").json()["servers"], [])
        self.assertEqual(self.client.delete("/plugins/notes@team-tools").json(), {"success": True})
        self.assertEqual(self.client.delete("/marketplaces/team-tools").json(), {"success": True})


async def _async_none(*args, **kwargs):
    return None


if __name__ == "__main__":
    unittest.main()


class SlashCommandTests(PrivateHome, unittest.TestCase):
    def test_plugin_commands_and_mcp_prompts_expand(self):
        from extensions import commands

        root = make_marketplace(Path(self.home.name, "market"))
        (root / "plugins" / "notes" / "commands" / "go.md").write_text(
            "---\ndescription: Tidy a note\nargument-hint: <note>\n---\nTidy this note: $ARGUMENTS (first word $1)", encoding="utf-8")
        plugins.add_marketplace(str(root))
        plugins.install("notes@team-tools", confirmed=True)
        listed = {c["name"]: c for c in commands.list_commands()}
        self.assertEqual(listed["notes:go"]["argument_hint"], "<note>")

        self.assertEqual(asyncio.run(commands.expand("/notes:go buy milk")), "Tidy this note: buy milk (first word buy)")
        self.assertIsNone(asyncio.run(commands.expand("/unknown thing")))
        self.assertIsNone(asyncio.run(commands.expand("just a message")))

        class Manager:
            def snapshot(self):
                return [{"name": "echo", "prompts": [{"name": "summarize", "description": "", "arguments": [{"name": "topic", "required": True}]}]}]

            async def get_prompt(self, server, prompt, arguments):
                return f"{server}/{prompt}/{arguments}"

        with patch("extensions.commands.get_mcp_manager", return_value=Manager()):
            self.assertEqual(asyncio.run(commands.expand("/mcp__echo__summarize the news")), "echo/summarize/{'topic': 'the news'}")
            self.assertIn("mcp__echo__summarize", [c["name"] for c in commands.list_commands()])
