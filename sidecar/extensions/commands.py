"""Slash commands in chat: plugin commands (commands/*.md) and MCP server prompts.

"/name the rest" in a message becomes the command's text before it reaches the model; the chat
keeps what the owner typed.
"""

import re
from pathlib import Path
from typing import Optional

from extensions.mcp import PREFIX, get_mcp_manager, slug
from extensions.plugins import plugin_commands

COMMAND = re.compile(r"^/([A-Za-z0-9_.:-]+)(?:\s+(.*))?$", re.S)
FRONT_MATTER = re.compile(r"^---\s*\n.*?\n---\s*(\n|$)", re.S)


def list_commands() -> list[dict]:
    commands = [{"name": c["name"], "description": c["description"], "argument_hint": c["argument_hint"], "source": c["plugin"]}
                for c in plugin_commands()]
    for server in get_mcp_manager().snapshot():
        for prompt in server.get("prompts", []):
            hint = " ".join(f"<{a['name']}>" if a["required"] else f"[{a['name']}]" for a in prompt["arguments"])
            commands.append({"name": f"{PREFIX}{slug(server['name'])}__{slug(prompt['name'])}", "description": prompt["description"],
                             "argument_hint": hint, "source": f"mcp:{server['name']}"})
    return commands


def _fill(template: str, arguments: str) -> str:
    """Claude Code's placeholders: $ARGUMENTS is everything, $1..$9 the words."""
    words = arguments.split()
    body = FRONT_MATTER.sub("", template, count=1).strip()
    body = re.sub(r"\$([1-9])", lambda m: words[int(m.group(1)) - 1] if int(m.group(1)) <= len(words) else "", body)
    if "$ARGUMENTS" in body:
        return body.replace("$ARGUMENTS", arguments)
    return f"{body}\n\n{arguments}" if arguments else body


async def expand(message: str) -> Optional[str]:
    """What a slash command message really asks, or None when it isn't one we know."""
    match = COMMAND.match(message.strip())
    if not match:
        return None
    name, arguments = match.group(1), (match.group(2) or "").strip()
    for command in plugin_commands():
        if command["name"] == name:
            return _fill(Path(command["path"]).read_text(encoding="utf-8", errors="replace"), arguments)
    for server in get_mcp_manager().snapshot():
        for prompt in server.get("prompts", []):
            if name == f"{PREFIX}{slug(server['name'])}__{slug(prompt['name'])}":
                params = prompt["arguments"]
                # shortcut: all the text goes to the first argument; upgrade to name=value parsing if prompts with several arguments turn up.
                values = {params[0]["name"]: arguments} if params and arguments else {}
                return await get_mcp_manager().get_prompt(server["name"], prompt["name"], values)
    return None
