"""MCP servers and plugins, in Claude Code's shapes, kept in ~/.tesseract/extensions.json.

Not settings.json: the Settings form saves the whole settings object it loaded, so a Save there
would silently undo a server added in Extensions meanwhile. Only the sidecar writes this file.
"""

import json
import logging
import os
import re

from secret_store import delete_secret, get_secret, set_secret
from settings_store import write_json_atomic

logger = logging.getLogger(__name__)

NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")
EMPTY = {"mcpServers": {}, "disabledMcpServers": [], "enabledPlugins": {}, "extraKnownMarketplaces": {}}
SECRET_FIELDS = ("env", "headers")  # API keys and tokens live here, so they go in the vault, not the file
VAULT_KEY = "mcp_server_secrets"


def extensions_path() -> str:
    """Resolved per call so tests can redirect HOME."""
    return os.path.join(os.path.expanduser("~"), ".tesseract", "extensions.json")


def tesseract_dir() -> str:
    return os.path.join(os.path.expanduser("~"), ".tesseract")


def load_extensions() -> dict:
    """The saved configuration with every key present; unreadable means empty, never a crash."""
    try:
        with open(extensions_path(), "r", encoding="utf-8") as config_file:
            loaded = json.load(config_file)
    except FileNotFoundError:
        loaded = {}
    except (OSError, ValueError):
        logger.exception("Could not read the extensions file")
        loaded = {}
    if not isinstance(loaded, dict):
        loaded = {}
    config = {key: loaded.get(key) if isinstance(loaded.get(key), type(default)) else type(default)()
              for key, default in EMPTY.items()}
    servers = [server for server in config["mcpServers"].values() if isinstance(server, dict)]
    if any(field in server for server in servers for field in SECRET_FIELDS):
        try:
            save_extensions(config)  # a file from before the vault: move its secrets out now
        except Exception:  # the vault is unreadable: keep them where they are and try again next time
            logger.exception("Could not move MCP secrets into the vault")
    elif servers:
        secrets = get_secret(VAULT_KEY) or {}
        for name, server in config["mcpServers"].items():
            if isinstance(server, dict):
                server.update(secrets.get(name, {}))
    return config


def save_extensions(config: dict) -> None:
    """Writes env and headers to the vault and everything else to the file."""
    servers = config.get("mcpServers", {})
    secrets = {name: {field: server[field] for field in SECRET_FIELDS if server.get(field)}
               for name, server in servers.items() if isinstance(server, dict)}
    secrets = {name: fields for name, fields in secrets.items() if fields}
    if secrets:
        set_secret(VAULT_KEY, secrets)
    elif get_secret(VAULT_KEY):
        delete_secret(VAULT_KEY)
    plain = {name: {k: v for k, v in server.items() if k not in SECRET_FIELDS} if isinstance(server, dict) else server
             for name, server in servers.items()}
    write_json_atomic(extensions_path(), {**config, "mcpServers": plain})


def valid_name(name: str) -> bool:
    return bool(NAME_PATTERN.match(name))


def validate_server(config: dict) -> str | None:
    """Why an MCP server entry can't be used, or None when it's fine."""
    kind = config.get("type") or ("stdio" if "command" in config else "http")
    if kind == "stdio":
        if not isinstance(config.get("command"), str) or not config["command"].strip():
            return "A command is required."
        if not all(isinstance(arg, str) for arg in config.get("args", [])):
            return "Arguments must be text."
        if not all(isinstance(k, str) and isinstance(v, str) for k, v in (config.get("env") or {}).items()):
            return "Environment variables must be NAME=value text."
        return None
    if kind in ("http", "sse"):
        url = config.get("url")
        if not isinstance(url, str) or not re.match(r"^https?://", url):
            return "A URL starting with http:// or https:// is required."
        if not all(isinstance(k, str) and isinstance(v, str) for k, v in (config.get("headers") or {}).items()):
            return "Headers must be Name: value text."
        return None
    return f"Unknown server type {kind!r}; use stdio, http or sse."
