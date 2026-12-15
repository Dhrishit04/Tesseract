"""Example filesystem skill for testing the skill system."""

import asyncio
import codecs
from pathlib import Path
from typing import Any

from file_access import denied_message, is_allowed
from skills.skill_base import SkillBase, SkillResult


def _workspace_path(path_str: str) -> tuple[Path | None, str | None]:
    """Resolve a path and reject paths the owner hasn't opened to Tesseract."""
    path = Path(path_str).expanduser().resolve()
    if not is_allowed(path):
        return None, denied_message(path)
    return path, None


# shortcut: the rest of a bigger file can't be read; add an offset parameter if the model needs more than this.
READ_LIMIT = 200_000  # bytes, about 50k tokens: more would overflow the model and stall the chat


def _head(path: Path) -> tuple[str, bool]:
    """The file's text up to READ_LIMIT bytes, and whether it was cut there."""
    with open(path, "rb") as file:
        data = file.read(READ_LIMIT + 1)
    cut = len(data) > READ_LIMIT
    # Strict UTF-8, but a character split by the cut is dropped rather than an error.
    return codecs.getincrementaldecoder("utf-8")().decode(data[:READ_LIMIT], final=not cut), cut


def _search(root_path: Path, pattern: str) -> list[str]:
    """Paths under root_path matching pattern, without the ones the owner hasn't opened to Tesseract."""
    matches = []
    # Find all matching files (limit to 100 to avoid huge responses)
    for i, p in enumerate(root_path.glob(pattern)):
        if i >= 100:
            matches.append("... (results truncated at 100)")
            break

        # Make paths relative to root_path for cleaner output
        try:
            resolved_path = p.resolve()
            validated_path, error = _workspace_path(str(resolved_path))
            if error:
                continue
            assert validated_path is not None
            rel_path = validated_path.relative_to(root_path)
            matches.append(str(rel_path))
        except ValueError:
            matches.append(str(p))
    return matches


class FilesystemReadFileSkill(SkillBase):
    """Skill to read a file from the filesystem."""

    kind = "read"

    @property
    def name(self) -> str:
        return "filesystem.read_file"

    @property
    def description(self) -> str:
        return "Read the contents of a file from the local filesystem."

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the file to read (relative to workspace or absolute)",
                },
            },
            "required": ["path"],
        }

    async def execute(self, **kwargs: Any) -> SkillResult:
        path_str = kwargs.get("path", "")
        if not path_str:
            return SkillResult.failure("Path parameter is required")

        try:
            path, error = _workspace_path(path_str)
            if error:
                return SkillResult.failure(error)
            assert path is not None

            if not path.exists():
                return SkillResult.failure(f"File not found: {path}")

            if not path.is_file():
                return SkillResult.failure(f"Path is not a file: {path}")

            content, cut = await asyncio.to_thread(_head, path)
            result = {"path": str(path), "content": content}
            if cut:
                result["note"] = f"Only the first {READ_LIMIT:,} bytes of this {path.stat().st_size:,}-byte file are shown."
            return SkillResult.success(result)
        except Exception as e:
            return SkillResult.failure(f"Error reading file: {e}")


class FilesystemListDirSkill(SkillBase):
    """Skill to list a directory's contents."""

    kind = "read"

    @property
    def name(self) -> str:
        return "filesystem.list_directory"

    @property
    def description(self) -> str:
        return "List the contents of a directory."

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the directory to list (relative to workspace or absolute)",
                },
            },
            "required": ["path"],
        }

    async def execute(self, **kwargs: Any) -> SkillResult:
        path_str = kwargs.get("path", "")
        if not path_str:
            return SkillResult.failure("Path parameter is required")

        try:
            path, error = _workspace_path(path_str)
            if error:
                return SkillResult.failure(error)
            assert path is not None

            if not path.exists():
                return SkillResult.failure(f"Directory not found: {path}")

            if not path.is_dir():
                return SkillResult.failure(f"Path is not a directory: {path}")

            entries = []
            for entry in path.iterdir():
                entries.append(
                    {
                        "name": entry.name,
                        "type": "directory" if entry.is_dir() else "file",
                        "path": str(entry),
                    }
                )

            return SkillResult.success({"path": str(path), "entries": entries})
        except Exception as e:
            return SkillResult.failure(f"Error listing directory: {e}")


class FilesystemWriteFileSkill(SkillBase):
    """Skill to write a file to the filesystem."""

    approval_title = "Write a file"

    def approval_summary(self, arguments: dict) -> str:
        return f"Write {len(str(arguments.get('content', '')))} characters to {arguments.get('path', '')}"

    @property
    def name(self) -> str:
        return "filesystem.write_file"

    @property
    def description(self) -> str:
        return "Write content to a file on the local filesystem."

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the file to write (relative to workspace or absolute)",
                },
                "content": {
                    "type": "string",
                    "description": "Content to write to the file",
                },
            },
            "required": ["path", "content"],
        }

    async def execute(self, **kwargs: Any) -> SkillResult:
        path_str = kwargs.get("path", "")
        content = kwargs.get("content", "")

        if not path_str:
            return SkillResult.failure("Path parameter is required")

        try:
            path, error = _workspace_path(path_str)
            if error:
                return SkillResult.failure(error)
            assert path is not None

            # Create parent directories if they don't exist
            path.parent.mkdir(parents=True, exist_ok=True)

            path.write_text(content, encoding="utf-8")
            return SkillResult.success({"path": str(path), "bytes_written": len(content.encode())})
        except Exception as e:
            return SkillResult.failure(f"Error writing file: {e}")


class FilesystemSearchSkill(SkillBase):
    """Skill to search for files matching a pattern."""

    kind = "read"

    @property
    def name(self) -> str:
        return "filesystem.search"

    @property
    def description(self) -> str:
        return "Search for files matching a glob pattern."

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "pattern": {
                    "type": "string",
                    "description": "Glob pattern to search for (e.g., '*.py', '**/*.txt')",
                },
                "path": {
                    "type": "string",
                    "description": "Optional root directory for search (defaults to workspace root)",
                },
            },
            "required": ["pattern"],
        }

    async def execute(self, **kwargs: Any) -> SkillResult:
        pattern = kwargs.get("pattern", "")
        if not pattern:
            return SkillResult.failure("Pattern parameter is required")

        path_str = kwargs.get("path", ".")

        try:
            root_path, error = _workspace_path(path_str)
            if error:
                return SkillResult.failure(error)
            assert root_path is not None
            
            if not root_path.exists() or not root_path.is_dir():
                return SkillResult.failure(f"Search root is not a valid directory: {root_path}")

            # A whole-drive search takes minutes, and must not freeze the sidecar meanwhile.
            matches = await asyncio.to_thread(_search, root_path, pattern)

            return SkillResult.success({"root": str(root_path), "pattern": pattern, "matches": matches})
        except Exception as e:
            return SkillResult.failure(f"Error searching files: {e}")