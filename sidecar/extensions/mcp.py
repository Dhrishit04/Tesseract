"""MCP client: keeps each enabled server connected and offers its tools to the model.

Each server runs in its own task, which opens the connection, lists the tools, registers them in
the skill registry as mcp__<server>__<tool>, and waits. A failed connection is retried with
backoff; a remote server that needs a sign-in waits for the owner to press Sign in.
"""

import asyncio
import json
import logging
import os
import re
import secrets
from dataclasses import dataclass, field
from typing import Any, Optional

from extensions.config import tesseract_dir
from secret_store import delete_secret, get_secret, set_secret
from skills.skill_base import SkillBase, SkillResult

logger = logging.getLogger(__name__)

PREFIX = "mcp__"
MAX_TOOL_NAME = 64  # OpenAI-compatible APIs reject longer function names
CALL_TIMEOUT_SECONDS = 120
CONNECT_TIMEOUT_SECONDS = 60
MAX_BACKOFF_SECONDS = 60
SIGN_IN_TIMEOUT_SECONDS = 300
RESULT_LIMIT = 20000  # characters of tool output passed to the model


def slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", text)


def skill_name(server: str, tool: str) -> str:
    return f"{PREFIX}{slug(server)}__{slug(tool)}"[:MAX_TOOL_NAME]


class NeedsSignIn(Exception):
    """A remote server answered 401 while no sign-in was requested."""


def _find(error: BaseException, kind: type) -> Optional[BaseException]:
    """The first exception of `kind` inside a (possibly nested) exception group."""
    if isinstance(error, kind):
        return error
    for inner in getattr(error, "exceptions", ()):
        found = _find(inner, kind)
        if found:
            return found
    return None


def _describe(error: BaseException) -> str:
    leaves = []

    def walk(item: BaseException) -> None:
        if getattr(item, "exceptions", None):
            for inner in item.exceptions:
                walk(inner)
        else:
            leaves.append(f"{type(item).__name__}: {item}" if str(item) else type(item).__name__)

    walk(error)
    return "; ".join(leaves)[:500] or "Unknown error"


class McpToolSkill(SkillBase):
    """One tool of a connected MCP server. Read-only and offline (openWorldHint false) is read; anything else asks first."""

    def __init__(self, manager: "McpManager", server: str, tool):
        self._manager = manager
        self.server = server
        self.tool = tool.name
        self._name = skill_name(server, tool.name)
        self._description = (tool.description or tool.title or tool.name).strip()
        self._parameters = tool.input_schema or {"type": "object", "properties": {}}
        hints = tool.annotations
        # A read-only tool that reaches the internet (the default) could still send data out, so it asks.
        read_only = bool(hints and hints.read_only_hint and hints.open_world_hint is False)
        self.kind = "read" if read_only else "change"
        self.approval_title = f"Use {tool.title or tool.name} from {server}"

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> str:
        return f"[{self.server}] {self._description}"

    @property
    def parameters(self) -> dict[str, Any]:
        return self._parameters

    def approval_summary(self, arguments: dict) -> str:
        return f"The {self.server} MCP server's {self.tool} tool: {self._description.splitlines()[0][:200]}"

    async def execute(self, **kwargs: Any) -> SkillResult:
        return await self._manager.call_tool(self.server, self.tool, kwargs)


class McpResourceSkill(SkillBase):
    """A server's resources (files, records, pages it offers to read): list them, or read one by URI."""

    kind = "read"

    def __init__(self, manager: "McpManager", server: str, reading: bool):
        self._manager, self.server, self.reading = manager, server, reading
        self._name = skill_name(server, "read_resource" if reading else "list_resources")

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> str:
        if self.reading:
            return f"[{self.server}] Read one resource the {self.server} MCP server offers, by its URI from list_resources."
        return f"[{self.server}] List the resources (files, records, pages) the {self.server} MCP server offers to read."

    @property
    def parameters(self) -> dict[str, Any]:
        if self.reading:
            return {"type": "object", "properties": {"uri": {"type": "string", "description": "The resource's URI"}}, "required": ["uri"]}
        return {"type": "object", "properties": {}}

    async def execute(self, **kwargs: Any) -> SkillResult:
        if self.reading:
            return await self._manager.read_resource(self.server, str(kwargs.get("uri") or ""))
        return await self._manager.list_resources(self.server)


def _result(result) -> SkillResult:
    parts = []
    for block in result.content or []:
        if getattr(block, "type", "") == "text":
            parts.append(block.text)
        else:
            parts.append(f"[{getattr(block, 'type', 'content')} omitted]")
    text = "\n".join(parts)
    if result.is_error:
        return SkillResult.failure(text[:RESULT_LIMIT] or "The tool reported an error.")
    data: dict[str, Any] = {"text": text[:RESULT_LIMIT]}
    if result.structured_content is not None:
        structured = json.dumps(result.structured_content, default=str)
        if len(structured) <= RESULT_LIMIT:
            data["structured"] = result.structured_content
    return SkillResult.success(data)


# --- OAuth for remote servers ------------------------------------------------

class _VaultTokens:
    """Tokens and the dynamic client registration for one server, kept in the encrypted vault."""

    def __init__(self, server: str):
        self.key = f"mcp_oauth_{slug(server)}"

    def _load(self) -> dict:
        try:
            return json.loads(get_secret(self.key) or "{}")
        except ValueError:
            return {}

    def _save(self, key: str, value: dict) -> None:
        stored = self._load()
        stored[key] = value
        set_secret(self.key, json.dumps(stored))

    async def get_tokens(self):
        from mcp.shared.auth import OAuthToken

        tokens = self._load().get("tokens")
        return OAuthToken.model_validate(tokens) if tokens else None

    async def set_tokens(self, tokens) -> None:
        self._save("tokens", tokens.model_dump(mode="json", exclude_none=True))

    async def get_client_info(self):
        from mcp.shared.auth import OAuthClientInformationFull

        info = self._load().get("client")
        return OAuthClientInformationFull.model_validate(info) if info else None

    async def set_client_info(self, client_info) -> None:
        self._save("client", client_info.model_dump(mode="json", exclude_none=True))

    def forget(self) -> None:
        delete_secret(self.key)


@dataclass
class _SignIn:
    """A browser sign-in in progress: the URL to open, and the redirect it waits for."""

    url: asyncio.Future = field(default_factory=lambda: asyncio.get_running_loop().create_future())
    code: asyncio.Future = field(default_factory=lambda: asyncio.get_running_loop().create_future())


@dataclass
class ServerState:
    name: str
    config: dict
    source: str  # "user", or "plugin:<plugin>@<marketplace>"
    status: str = "connecting"  # connecting | connected | failed | needs_auth | disabled
    error: str = ""
    tools: list[dict] = field(default_factory=list)
    prompts: list[dict] = field(default_factory=list)
    client: Any = None
    task: Optional[asyncio.Task] = None
    lost: Optional[asyncio.Event] = None
    sign_in: Optional[_SignIn] = None

    def public(self) -> dict:
        config = self.config
        kind = config.get("type") or ("stdio" if "command" in config else "http")
        return {"name": self.name, "type": kind, "source": self.source, "status": self.status, "error": self.error,
                "tools": self.tools, "prompts": self.prompts, "config": config}


class McpManager:
    def __init__(self, registry_getter):
        self._registry = registry_getter
        self._servers: dict[str, ServerState] = {}
        self._sync_lock: Optional[asyncio.Lock] = None
        self.redirect_uri = "http://127.0.0.1:8765/mcp/oauth/callback"

    # --- Lifecycle ----------------------------------------------------------

    async def sync(self, wanted: dict[str, tuple[dict, str]], disabled: set[str]) -> None:
        """Bring connections in line with configuration: start new, restart changed, stop removed."""
        self._sync_lock = self._sync_lock or asyncio.Lock()
        async with self._sync_lock:  # two saves at once must not start a server twice
            await self._sync(wanted, disabled)

    async def _sync(self, wanted: dict[str, tuple[dict, str]], disabled: set[str]) -> None:
        for name in list(self._servers):
            state = self._servers[name]
            target = wanted.get(name)
            if target is None or target[0] != state.config or (name in disabled) != (state.status == "disabled"):
                await self._stop(name)
        for name, (config, source) in wanted.items():
            if name in self._servers:
                self._servers[name].source = source
                continue
            state = ServerState(name, config, source)
            self._servers[name] = state
            if name in disabled:
                state.status = "disabled"
            else:
                self._start(state)

    def _start(self, state: ServerState, interactive: bool = False) -> None:
        state.status, state.error = "connecting", ""
        state.lost = asyncio.Event()
        state.task = asyncio.create_task(self._run(state, interactive), name=f"mcp:{state.name}")

    async def _stop(self, name: str) -> None:
        state = self._servers.pop(name, None)
        if state is None:
            return
        if state.task:
            state.task.cancel()
            try:
                await state.task
            except BaseException:  # noqa: BLE001 - the task's own failure is already recorded
                pass
        self._unregister(state)

    async def shutdown(self) -> None:
        for name in list(self._servers):
            await self._stop(name)

    async def reconnect(self, name: str, interactive: bool = False) -> ServerState:
        state = self._servers[name]
        if state.task:
            state.task.cancel()
            try:
                await state.task
            except BaseException:  # noqa: BLE001
                pass
        self._start(state, interactive)
        return state

    def snapshot(self) -> list[dict]:
        return [state.public() for state in self._servers.values()]

    def get(self, name: str) -> Optional[ServerState]:
        return self._servers.get(name)

    # --- Connection -----------------------------------------------------------

    def _open(self, state: ServerState, interactive: bool):
        from mcp import Client

        config = state.config
        kind = config.get("type") or ("stdio" if "command" in config else "http")
        if kind == "stdio":
            from mcp.client.stdio import StdioServerParameters, stdio_client

            log_dir = os.path.join(tesseract_dir(), "logs")
            os.makedirs(log_dir, exist_ok=True)
            errlog = open(os.path.join(log_dir, f"mcp-{slug(state.name)}.log"), "w", encoding="utf-8")  # noqa: SIM115
            params = StdioServerParameters(command=config["command"], args=list(config.get("args") or []),
                                           env=dict(config.get("env") or {}) or None, cwd=config.get("cwd"))
            return Client(stdio_client(params, errlog=errlog), read_timeout_seconds=CALL_TIMEOUT_SECONDS), errlog
        auth = self._oauth(state, interactive)
        headers = dict(config.get("headers") or {})
        if kind == "sse":
            from mcp.client.sse import sse_client

            return Client(sse_client(config["url"], headers=headers, auth=auth), read_timeout_seconds=CALL_TIMEOUT_SECONDS), None
        from mcp.client.streamable_http import streamable_http_client
        from mcp.shared._httpx_utils import create_mcp_http_client as http_client

        transport = streamable_http_client(config["url"], http_client=http_client(headers=headers, auth=auth))
        return Client(transport, read_timeout_seconds=CALL_TIMEOUT_SECONDS), None

    def _oauth(self, state: ServerState, interactive: bool):
        from mcp.client.auth import OAuthClientProvider
        from mcp.shared.auth import AuthorizationCodeResult, OAuthClientMetadata

        sign_in = state.sign_in if interactive else None

        async def redirect(url: str) -> None:
            if sign_in is None:
                raise NeedsSignIn()
            if not sign_in.url.done():
                sign_in.url.set_result(url)

        async def callback() -> AuthorizationCodeResult:
            params = await asyncio.wait_for(sign_in.code, SIGN_IN_TIMEOUT_SECONDS)
            return AuthorizationCodeResult(code=params.get("code"), state=params.get("state"), iss=params.get("iss"))

        metadata = OAuthClientMetadata(client_name="Tesseract", redirect_uris=[self.redirect_uri],
                                       grant_types=["authorization_code", "refresh_token"], response_types=["code"])
        return OAuthClientProvider(state.config["url"], metadata, _VaultTokens(state.name), redirect, callback)

    async def _pages(self, fetch, field_name: str) -> list:
        items, cursor = [], None
        while True:
            page = await fetch(cursor=cursor) if cursor else await fetch()
            items += getattr(page, field_name)
            cursor = page.next_cursor
            if not cursor:
                return items

    async def _run(self, state: ServerState, interactive: bool) -> None:
        delay = 1
        while True:
            errlog = None
            try:
                client, errlog = self._open(state, interactive)
                async with asyncio.timeout(None) as deadline:
                    deadline.reschedule(asyncio.get_running_loop().time() + (SIGN_IN_TIMEOUT_SECONDS if interactive else CONNECT_TIMEOUT_SECONDS))
                    async with client:
                        tools = await self._pages(client.list_tools, "tools")
                        capabilities = client.server_capabilities
                        prompts = await self._pages(client.list_prompts, "prompts") if capabilities.prompts else []
                        deadline.reschedule(None)
                        state.client = client
                        self._register(state, tools, bool(capabilities.resources))
                        state.prompts = [{"name": p.name, "description": (p.description or p.title or "").strip(),
                                          "arguments": [{"name": a.name, "required": bool(a.required)} for a in p.arguments or []]}
                                         for p in prompts]
                        state.status, state.error, delay = "connected", "", 1
                        interactive = False
                        state.lost.clear()
                        await state.lost.wait()
                state.status, state.error = "failed", "The connection was lost. Reconnecting."
            except asyncio.CancelledError:
                raise
            except BaseException as error:  # noqa: BLE001 - anyio groups wrap the real cause
                if _find(error, NeedsSignIn):
                    state.status, state.error = "needs_auth", "Sign in to use this server."
                    return
                if _find(error, TimeoutError) and interactive:
                    state.status, state.error = "needs_auth", "The sign-in wasn't finished in time."
                    return
                state.status, state.error = "failed", self._failure(state, error)
                logger.warning("MCP server %s failed: %s", state.name, state.error)
            finally:
                state.client = None
                self._unregister(state)
                if errlog:
                    errlog.close()
            await asyncio.sleep(delay)
            delay = min(delay * 2, MAX_BACKOFF_SECONDS)
            state.status = "connecting"

    def _failure(self, state: ServerState, error: BaseException) -> str:
        message = _describe(error)
        if "command" in state.config:
            log_path = os.path.join(tesseract_dir(), "logs", f"mcp-{slug(state.name)}.log")
            try:
                with open(log_path, encoding="utf-8", errors="replace") as log:
                    tail = log.read()[-400:].strip()
            except OSError:
                tail = ""
            if tail:
                message += f" Server output: {tail}"
        return message

    def _register(self, state: ServerState, tools: list, resources: bool = False) -> None:
        registry = self._registry()
        self._unregister(state)
        skills = [McpToolSkill(self, state.name, tool) for tool in tools]
        for skill in skills:
            registry.register(skill)
        state.tools = [{"name": skill.tool, "description": skill._description, "read_only": skill.kind == "read"} for skill in skills]
        if resources:
            taken = {skill.name for skill in skills}  # a tool of the same name wins
            for reading in (False, True):
                resource_skill = McpResourceSkill(self, state.name, reading)
                if resource_skill.name not in taken:
                    registry.register(resource_skill)

    def _unregister(self, state: ServerState) -> None:
        self._registry().unregister_prefix(f"{PREFIX}{slug(state.name)}__")
        state.tools = []
        state.prompts = []

    # --- Calls and sign-in -------------------------------------------------------

    async def call_tool(self, server: str, tool: str, arguments: dict) -> SkillResult:
        state = self._servers.get(server)
        if state is None or state.client is None:
            return SkillResult.failure(f"The {server} MCP server is not connected.")
        try:
            return _result(await state.client.call_tool(tool, arguments))
        except Exception as error:  # noqa: BLE001
            logger.warning("MCP call %s.%s failed: %s", server, tool, _describe(error))
            if not isinstance(error, (ValueError, TypeError)):
                state.lost.set()  # reconnect in the background
            return SkillResult.failure(f"The {server} MCP server failed: {_describe(error)}")

    async def _with_client(self, server: str, work) -> SkillResult:
        state = self._servers.get(server)
        if state is None or state.client is None:
            return SkillResult.failure(f"The {server} MCP server is not connected.")
        try:
            return await work(state.client)
        except Exception as error:  # noqa: BLE001
            logger.warning("MCP request to %s failed: %s", server, _describe(error))
            return SkillResult.failure(f"The {server} MCP server failed: {_describe(error)}")

    async def list_resources(self, server: str) -> SkillResult:
        async def work(client):
            resources = await self._pages(client.list_resources, "resources")
            return SkillResult.success({"resources": [
                {"uri": str(r.uri), "name": r.title or r.name, "description": r.description or "", "mime_type": r.mime_type}
                for r in resources[:200]]})
        return await self._with_client(server, work)

    async def read_resource(self, server: str, uri: str) -> SkillResult:
        async def work(client):
            parts = []
            for content in (await client.read_resource(uri)).contents:
                text = getattr(content, "text", None)
                parts.append(text if text is not None else f"[{getattr(content, 'mime_type', None) or 'binary'} content omitted]")
            return SkillResult.success({"uri": uri, "text": "\n".join(parts)[:RESULT_LIMIT]})
        return await self._with_client(server, work)

    async def get_prompt(self, server: str, prompt: str, arguments: dict[str, str]) -> str:
        """The prompt's messages as one text, ready to send as the owner's message."""
        state = self._servers.get(server)
        if state is None or state.client is None:
            raise RuntimeError(f"The {server} MCP server is not connected.")
        result = await state.client.get_prompt(prompt, arguments or None)
        texts = [getattr(message.content, "text", "") for message in result.messages]
        return "\n\n".join(text for text in texts if text)

    async def start_sign_in(self, name: str) -> str:
        """Reconnect with a browser sign-in and return the URL to open, or "" when no sign-in was needed."""
        state = self._servers[name]
        state.sign_in = _SignIn()
        await self.reconnect(name, interactive=True)
        url_wait = asyncio.ensure_future(asyncio.shield(state.sign_in.url))
        done, _ = await asyncio.wait({url_wait, state.task}, timeout=CONNECT_TIMEOUT_SECONDS, return_when=asyncio.FIRST_COMPLETED)
        if url_wait in done:
            return url_wait.result()
        url_wait.cancel()
        if state.status == "connected":
            return ""
        raise RuntimeError(state.error or "The server did not start a sign-in.")

    def finish_sign_in(self, params: dict) -> bool:
        """Hand the browser redirect to the sign-in that is waiting for it (matched by state)."""
        for state in self._servers.values():
            sign_in = state.sign_in
            if sign_in and not sign_in.code.done() and sign_in.url.done() and \
                    secrets.compare_digest(_query_state(sign_in.url.result()), params.get("state") or ""):
                sign_in.code.set_result(params)
                return True
        return False

    def sign_out(self, name: str) -> None:
        _VaultTokens(name).forget()


def _query_state(url: str) -> str:
    from urllib.parse import parse_qs, urlparse

    return (parse_qs(urlparse(url).query).get("state") or [""])[0]


_manager: Optional[McpManager] = None


def get_mcp_manager() -> McpManager:
    global _manager
    if _manager is None:
        from skills.registry import get_registry

        _manager = McpManager(get_registry)
    return _manager


def reset_mcp_manager() -> None:
    global _manager
    _manager = None
