"""Claude Code plugins and marketplaces: skills and MCP servers, nothing else.

Marketplace: a repo or folder with .claude-plugin/marketplace.json. Plugin: a folder with
.claude-plugin/plugin.json (or a marketplace entry with strict: false). Marketplaces are cloned to
~/.tesseract/plugins/marketplaces/<name> (a local folder is read in place); installed plugins are
copied to ~/.tesseract/plugins/<marketplace>/<plugin>. Configuration uses Claude Code's keys,
enabledPlugins and extraKnownMarketplaces, in ~/.tesseract/extensions.json.
"""

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

from extensions.config import load_extensions, save_extensions, tesseract_dir, validate_server

logger = logging.getLogger(__name__)

PLUGIN_ROOT_VARIABLE = "${CLAUDE_PLUGIN_ROOT}"
GIT_TIMEOUT_SECONDS = 180
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
GITHUB_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
DESCRIPTION_LIMIT = 300
UNSUPPORTED = {"agents": "Agents", "hooks": "Hooks", "outputStyles": "Output styles", "lspServers": "LSP servers"}


class PluginError(Exception):
    """Something the owner should read: a bad source, a missing manifest, git failing."""


def plugins_dir() -> Path:
    return Path(tesseract_dir(), "plugins")


def _marketplace_clone(name: str) -> Path:
    return plugins_dir() / "marketplaces" / name


def _installed_dir(plugin_id: str) -> Path:
    plugin, marketplace = _split_id(plugin_id)
    return plugins_dir() / marketplace / plugin


def _split_id(plugin_id: str) -> tuple[str, str]:
    plugin, _, marketplace = plugin_id.partition("@")
    if not (NAME.match(plugin) and NAME.match(marketplace)) or ".." in plugin_id:
        raise PluginError(f"{plugin_id!r} is not a plugin name of the form plugin@marketplace.")
    return plugin, marketplace


def _inside(base: Path, target: Path) -> bool:
    try:
        target.resolve().relative_to(base.resolve())
        return True
    except ValueError:
        return False


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise PluginError(f"{path.name} is missing.") from None
    except (OSError, ValueError) as error:
        raise PluginError(f"{path.name} could not be read: {error}") from None
    if not isinstance(data, dict):
        raise PluginError(f"{path.name} is not a JSON object.")
    return data


# --- Git ----------------------------------------------------------------------

def _git(*args: str, cwd: Optional[Path] = None) -> None:
    try:
        completed = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=GIT_TIMEOUT_SECONDS,
                                   env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except FileNotFoundError:
        raise PluginError("Git is not installed. Install Git from git-scm.com to add marketplaces from GitHub or a git URL.") from None
    except subprocess.TimeoutExpired:
        raise PluginError("Git took too long. Check your connection and try again.") from None
    if completed.returncode != 0:
        raise PluginError(f"Git failed: {(completed.stderr or completed.stdout).strip()[-400:]}")


def _clone(url: str, destination: Path) -> None:
    if url.startswith("-"):
        raise PluginError("That doesn't look like a git URL.")
    _git("clone", "--depth", "1", "--", url, str(destination))


def _source_url(source: dict) -> str:
    if source.get("source") == "github":
        repo = source.get("repo", "")
        if not GITHUB_REPO.match(repo):
            raise PluginError(f"{repo!r} is not a GitHub owner/repo.")
        return f"https://github.com/{repo}.git"
    url = source.get("url", "")
    if not isinstance(url, str) or not re.match(r"^(https://|http://|git@|ssh://|file://)", url):
        raise PluginError(f"{url!r} is not a git URL.")
    return url


def parse_source(text: str) -> dict:
    """What the owner typed in Add marketplace: a local folder, a GitHub owner/repo, or a git URL."""
    text = text.strip()
    if not text:
        raise PluginError("Enter a GitHub owner/repo, a git URL or a folder path.")
    if os.path.isabs(text) or text.startswith(("~", ".")):
        return {"source": "directory", "path": os.path.abspath(os.path.expanduser(text) if text.startswith("~") else text)}
    if GITHUB_REPO.match(text):
        return {"source": "github", "repo": text}
    if re.match(r"^(https?://|git@|ssh://|file://)", text):
        return {"source": "git", "url": text}
    raise PluginError("Enter a GitHub owner/repo (like anthropics/claude-code), a git URL or a full folder path.")


# --- Marketplaces ---------------------------------------------------------------

def _marketplace_root(name: str, entry: dict) -> Path:
    source = entry.get("source") or {}
    if source.get("source") == "directory":
        return Path(source.get("path", ""))
    return _marketplace_clone(name)


def _read_marketplace(root: Path) -> dict:
    manifest = _read_json(root / ".claude-plugin" / "marketplace.json")
    if not isinstance(manifest.get("plugins"), list):
        raise PluginError("marketplace.json has no plugins list.")
    return manifest


def add_marketplace(text: str) -> dict:
    source = parse_source(text)
    config = load_extensions()
    if source["source"] == "directory":
        root = Path(source["path"])
        if not root.is_dir():
            raise PluginError(f"The folder {root} doesn't exist.")
        name = str(_read_marketplace(root).get("name") or root.name)
    else:
        staging = Path(tempfile.mkdtemp(dir=_ensure(plugins_dir())))
        try:
            _clone(_source_url(source), staging / "repo")
            name = str(_read_marketplace(staging / "repo").get("name") or "")
            if not NAME.match(name):
                raise PluginError(f"The marketplace name {name!r} isn't usable.")
            if name in config["extraKnownMarketplaces"]:
                raise PluginError(f"A marketplace called {name} is already added.")
            target = _marketplace_clone(name)
            shutil.rmtree(target, ignore_errors=True)
            _ensure(target.parent)
            shutil.move(str(staging / "repo"), target)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    if not NAME.match(name):
        raise PluginError(f"The marketplace name {name!r} isn't usable.")
    if name in config["extraKnownMarketplaces"]:
        raise PluginError(f"A marketplace called {name} is already added.")
    config["extraKnownMarketplaces"][name] = {"source": source}
    save_extensions(config)
    return describe_marketplace(name, config["extraKnownMarketplaces"][name], config)


def refresh_marketplace(name: str) -> dict:
    config = load_extensions()
    entry = _known(config, name)
    if (entry.get("source") or {}).get("source") != "directory":
        clone = _marketplace_clone(name)
        if (clone / ".git").is_dir():
            _git("pull", "--ff-only", cwd=clone)
        else:
            shutil.rmtree(clone, ignore_errors=True)
            _clone(_source_url(entry["source"]), clone)
    return describe_marketplace(name, entry, config)


def remove_marketplace(name: str) -> None:
    config = load_extensions()
    _known(config, name)
    for plugin_id in [pid for pid in list(config["enabledPlugins"]) if pid.endswith(f"@{name}")]:
        config["enabledPlugins"].pop(plugin_id)
    del config["extraKnownMarketplaces"][name]
    save_extensions(config)
    shutil.rmtree(plugins_dir() / name, ignore_errors=True)
    shutil.rmtree(_marketplace_clone(name), ignore_errors=True)


def _known(config: dict, name: str) -> dict:
    entry = config["extraKnownMarketplaces"].get(name)
    if not isinstance(entry, dict):
        raise PluginError(f"There is no marketplace called {name}.")
    return entry


def _ensure(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def describe_marketplace(name: str, entry: dict, config: Optional[dict] = None) -> dict:
    config = config or load_extensions()
    described = {"name": name, "source": entry.get("source"), "plugins": [], "error": ""}
    try:
        manifest = _read_marketplace(_marketplace_root(name, entry))
    except PluginError as error:
        described["error"] = str(error)
        return described
    for plugin in manifest["plugins"]:
        if not isinstance(plugin, dict) or not NAME.match(str(plugin.get("name", ""))):
            continue
        plugin_id = f"{plugin['name']}@{name}"
        described["plugins"].append({
            "id": plugin_id, "name": plugin["name"],
            "description": str(plugin.get("description") or "")[:DESCRIPTION_LIMIT],
            "version": plugin.get("version"),
            "installed": _installed_dir(plugin_id).is_dir(),
            "enabled": bool(config["enabledPlugins"].get(plugin_id)),
        })
    return described


def list_marketplaces() -> list[dict]:
    config = load_extensions()
    return [describe_marketplace(name, entry, config) for name, entry in config["extraKnownMarketplaces"].items()
            if isinstance(entry, dict)]


# --- Plugins ----------------------------------------------------------------------

def _entry(plugin_id: str) -> tuple[dict, Path]:
    plugin, marketplace = _split_id(plugin_id)
    config = load_extensions()
    root = _marketplace_root(marketplace, _known(config, marketplace))
    for entry in _read_marketplace(root)["plugins"]:
        if isinstance(entry, dict) and entry.get("name") == plugin:
            return entry, root
    raise PluginError(f"{marketplace} has no plugin called {plugin}.")


def _fetch(plugin_id: str, destination: Path) -> None:
    """Put the plugin's files at `destination`, wherever the marketplace says they live."""
    entry, root = _entry(plugin_id)
    source = entry.get("source", "")
    if isinstance(source, str):
        folder = (root / source).resolve()
        if not _inside(root, folder) or not folder.is_dir():
            raise PluginError(f"The plugin folder {source!r} isn't inside the marketplace.")
        shutil.copytree(folder, destination, ignore=shutil.ignore_patterns(".git"), symlinks=True)
    elif isinstance(source, dict) and source.get("source") in ("github", "url", "git"):
        _clone(_source_url(source), destination)
        shutil.rmtree(destination / ".git", ignore_errors=True)
    else:
        raise PluginError(f"This plugin's source type isn't supported: {source!r}")
    # A link could point anywhere (~/.ssh); skills.load would then hand that file to the model.
    links = [str(item.relative_to(destination)) for item in destination.rglob("*") if item.is_symlink()]
    if links:
        raise PluginError(f"The plugin contains symbolic links, which Tesseract doesn't install: {', '.join(links[:5])}")
    plugin_json = destination / ".claude-plugin" / "plugin.json"
    if not plugin_json.exists():
        if entry.get("strict", True) is not False:
            raise PluginError("The plugin has no .claude-plugin/plugin.json.")
        # strict: false means the marketplace entry is the manifest.
        _ensure(plugin_json.parent)
        manifest = {key: value for key, value in entry.items() if key != "source"}
        plugin_json.write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def _manifest(folder: Path) -> dict:
    manifest = _read_json(folder / ".claude-plugin" / "plugin.json")
    if not NAME.match(str(manifest.get("name", ""))):
        manifest["name"] = folder.name
    return manifest


def _substitute(value, root: Path):
    if isinstance(value, str):
        return value.replace(PLUGIN_ROOT_VARIABLE, str(root))
    if isinstance(value, list):
        return [_substitute(item, root) for item in value]
    if isinstance(value, dict):
        return {key: _substitute(item, root) for key, item in value.items()}
    return value


def _servers(folder: Path, manifest: dict) -> dict[str, dict]:
    """The plugin's MCP servers: plugin.json mcpServers (inline or a path), else .mcp.json."""
    declared = manifest.get("mcpServers")
    if isinstance(declared, dict):
        servers = declared.get("mcpServers", declared)
    else:
        path = folder / (declared if isinstance(declared, str) else ".mcp.json")
        if not _inside(folder, path) or not path.exists():
            return {}
        try:
            data = _read_json(path)
        except PluginError:
            return {}
        servers = data.get("mcpServers", data)
    return {name: _substitute(config, folder) for name, config in servers.items()
            if isinstance(config, dict) and validate_server(config) is None}


def _front_matter(text: str) -> dict:
    match = re.match(r"^---\s*\n(.*?)\n---\s*(\n|$)", text, re.S)
    fields = {}
    for line in (match.group(1).splitlines() if match else []):
        key, _, value = line.partition(":")
        if key.strip() and value.strip():
            fields[key.strip()] = value.strip().strip("\"'")
    return fields


def _skills(folder: Path, manifest: dict) -> list[dict]:
    roots = manifest.get("skills")
    roots = [roots] if isinstance(roots, str) else roots if isinstance(roots, list) else []
    found = []
    for relative in ["skills", *roots]:
        base = folder / relative
        if not _inside(folder, base) or not base.is_dir():
            continue
        for skill_file in sorted(base.glob("*/SKILL.md")):
            fields = _front_matter(skill_file.read_text(encoding="utf-8", errors="replace"))
            name = fields.get("name") or skill_file.parent.name
            if any(skill["name"] == name for skill in found):
                continue
            found.append({"name": name, "description": fields.get("description", "")[:DESCRIPTION_LIMIT], "path": str(skill_file)})
    return found


def _commands(folder: Path, manifest: dict) -> list[dict]:
    """Slash commands: commands/*.md (and any extra folders the manifest lists), named after the file."""
    roots = manifest.get("commands")
    roots = [roots] if isinstance(roots, str) else roots if isinstance(roots, list) else []
    found = []
    for relative in ["commands", *roots]:
        base = folder / relative
        if not _inside(folder, base) or not base.is_dir():
            continue
        for command_file in sorted(base.glob("*.md")):
            if command_file.is_symlink() or any(c["name"] == command_file.stem for c in found):
                continue
            fields = _front_matter(command_file.read_text(encoding="utf-8", errors="replace"))
            found.append({"name": command_file.stem, "description": fields.get("description", "")[:DESCRIPTION_LIMIT],
                          "argument_hint": fields.get("argument-hint", ""), "path": str(command_file)})
    return found


def _unsupported(folder: Path, manifest: dict) -> list[str]:
    present = []
    for key, label in UNSUPPORTED.items():
        if manifest.get(key) or (folder / key).is_dir() or (key == "hooks" and (folder / "hooks" / "hooks.json").exists()):
            present.append(label)
    return present


def inspect_folder(folder: Path) -> dict:
    manifest = _manifest(folder)
    servers = _servers(folder, manifest)
    return {
        "name": manifest["name"],
        "description": str(manifest.get("description") or "")[:DESCRIPTION_LIMIT],
        "version": manifest.get("version"),
        "skills": [{"name": s["name"], "description": s["description"]} for s in _skills(folder, manifest)],
        "commands": [{"name": c["name"], "description": c["description"]} for c in _commands(folder, manifest)],
        "mcp_servers": [{"name": name, **_command(config)} for name, config in servers.items()],
        "unsupported": _unsupported(folder, manifest),
    }


def _command(config: dict) -> dict:
    if "command" in config:
        return {"type": "stdio", "command": " ".join([config["command"], *config.get("args", [])])}
    return {"type": config.get("type", "http"), "url": config.get("url")}


def _programs(details: dict, folder: Path) -> set[str]:
    """The stdio commands a plugin runs, with its own folder written as ${CLAUDE_PLUGIN_ROOT} so copies compare equal."""
    return {server["command"].replace(str(folder), PLUGIN_ROOT_VARIABLE)
            for server in details["mcp_servers"] if server["type"] == "stdio"}


def install(plugin_id: str, confirmed: bool, approved: frozenset[str] = frozenset()) -> dict:
    """Install and enable a plugin. Without `confirmed`, a plugin that would run programs not in
    `approved` (what the owner already allowed for this plugin) is only previewed."""
    _split_id(plugin_id)
    target = _installed_dir(plugin_id)
    staging = Path(tempfile.mkdtemp(dir=_ensure(plugins_dir())))
    try:
        _fetch(plugin_id, staging / "plugin")
        details = inspect_folder(staging / "plugin")
        if not confirmed and _programs(details, staging / "plugin") - approved:
            return {"installed": False, "needs_confirmation": True, "plugin": details}
        shutil.rmtree(target, ignore_errors=True)
        _ensure(target.parent)
        shutil.move(str(staging / "plugin"), target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    config = load_extensions()
    config["enabledPlugins"][plugin_id] = True
    save_extensions(config)
    return {"installed": True, "needs_confirmation": False, "plugin": details}


def update(plugin_id: str, confirmed: bool = False) -> dict:
    """Pull the marketplace again and reinstall, keeping the plugin on or off as it was."""
    _, marketplace = _split_id(plugin_id)
    enabled = bool(load_extensions()["enabledPlugins"].get(plugin_id))
    refresh_marketplace(marketplace)
    target = _installed_dir(plugin_id)
    approved = frozenset(_programs(inspect_folder(target), target)) if target.is_dir() else frozenset()
    # An update that adds or changes a program to run asks again, like a first install.
    result = install(plugin_id, confirmed, approved)
    if not result["installed"]:
        return result
    set_enabled(plugin_id, enabled)
    return result


def uninstall(plugin_id: str) -> None:
    target = _installed_dir(plugin_id)
    if not target.is_dir():
        raise PluginError(f"{plugin_id} isn't installed.")
    shutil.rmtree(target)
    config = load_extensions()
    config["enabledPlugins"].pop(plugin_id, None)
    save_extensions(config)


def set_enabled(plugin_id: str, enabled: bool) -> None:
    if not _installed_dir(plugin_id).is_dir():
        raise PluginError(f"{plugin_id} isn't installed.")
    config = load_extensions()
    config["enabledPlugins"][plugin_id] = enabled
    save_extensions(config)


def installed() -> list[dict]:
    config = load_extensions()
    plugins = []
    for marketplace_dir in sorted(plugins_dir().glob("*")) if plugins_dir().is_dir() else []:
        if marketplace_dir.name == "marketplaces" or not marketplace_dir.is_dir() or not NAME.match(marketplace_dir.name):
            continue
        for folder in sorted(marketplace_dir.iterdir()):
            if not folder.is_dir() or not NAME.match(folder.name):
                continue
            plugin_id = f"{folder.name}@{marketplace_dir.name}"
            entry = {"id": plugin_id, "marketplace": marketplace_dir.name, "enabled": bool(config["enabledPlugins"].get(plugin_id))}
            try:
                entry.update(inspect_folder(folder))
                entry["error"] = ""
            except PluginError as error:
                entry.update({"name": folder.name, "description": "", "version": None, "skills": [], "mcp_servers": [],
                              "unsupported": [], "error": str(error)})
            plugins.append(entry)
    return plugins


def _enabled_folders() -> list[tuple[str, Path]]:
    config = load_extensions()
    folders = []
    for plugin_id, enabled in config["enabledPlugins"].items():
        try:
            folder = _installed_dir(plugin_id)
        except PluginError:
            continue
        if enabled and folder.is_dir():
            folders.append((plugin_id, folder))
    return folders


def plugin_servers() -> dict[str, tuple[dict, str]]:
    """MCP servers of enabled plugins, named <plugin>_<server>."""
    servers = {}
    for plugin_id, folder in _enabled_folders():
        try:
            manifest = _manifest(folder)
        except PluginError:
            continue
        for name, config in _servers(folder, manifest).items():
            servers[re.sub(r"[^A-Za-z0-9_-]", "_", f"{folder.name}_{name}")[:40]] = (config, f"plugin:{plugin_id}")
    return servers


def plugin_skills() -> list[dict]:
    """Skills of enabled plugins, named <plugin>:<skill>, with the path of their SKILL.md."""
    skills = []
    for plugin_id, folder in _enabled_folders():
        try:
            manifest = _manifest(folder)
        except PluginError:
            continue
        for skill in _skills(folder, manifest):
            skills.append({**skill, "name": f"{folder.name}:{skill['name']}", "plugin": plugin_id})
    return skills


def plugin_commands() -> list[dict]:
    """Slash commands of enabled plugins, named <plugin>:<command>, with the path of their file."""
    commands = []
    for plugin_id, folder in _enabled_folders():
        try:
            manifest = _manifest(folder)
        except PluginError:
            continue
        for command in _commands(folder, manifest):
            commands.append({**command, "name": f"{folder.name}:{command['name']}", "plugin": plugin_id})
    return commands
