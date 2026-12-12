"""Skills that come with installed plugins (SKILL.md files), loaded when the model asks for one."""

from pathlib import Path
from typing import Any

from extensions.plugins import plugin_skills
from skills.skill_base import BlockingSkill, SkillResult

SKILL_LIMIT = 40000  # characters of SKILL.md handed to the model
FILE_LIST_LIMIT = 50


class LoadSkillSkill(BlockingSkill):
    kind = "read"

    @property
    def name(self) -> str:
        return "skills.load"

    @property
    def description(self) -> str:
        return ("Load the full instructions of a plugin skill by its name (plugin:skill), as listed in your "
                "instructions. Load one before doing a task it covers, then follow it. To read one of the other files "
                "the skill mentions, pass its path relative to the skill folder as file.")

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "The skill's name, like docs:release-notes"},
                "file": {"type": "string", "description": "Optional: another file in the skill's folder to read"},
            },
            "required": ["name"],
        }

    def run(self, **kwargs: Any) -> SkillResult:
        wanted = str(kwargs.get("name") or "").strip()
        skills = plugin_skills()
        match = next((skill for skill in skills if skill["name"] == wanted), None)
        if match is None:
            names = ", ".join(skill["name"] for skill in skills) or "none are installed"
            return SkillResult.failure(f"No plugin skill is called {wanted!r}. Available: {names}.")
        path = Path(match["path"])
        folder = path.parent
        # Plugins are installed without symbolic links; refuse anything that resolves outside the skill anyway.
        if path.is_symlink() or not path.resolve().is_relative_to(folder.resolve()):
            return SkillResult.failure("This skill's files point outside its plugin, so they weren't read.")
        if kwargs.get("file"):
            other = (folder / str(kwargs["file"])).resolve()
            if not other.is_relative_to(folder.resolve()) or not other.is_file():
                return SkillResult.failure(f"{kwargs['file']!r} is not a file in this skill's folder.")
            return SkillResult.success({"name": match["name"], "file": str(kwargs["file"]),
                                        "content": other.read_text(encoding="utf-8", errors="replace")[:SKILL_LIMIT]})
        text = path.read_text(encoding="utf-8", errors="replace")
        files = sorted(str(item.relative_to(folder)) for item in folder.rglob("*") if item.is_file() and item != path)
        return SkillResult.success({
            "name": match["name"],
            "folder": str(folder),
            "instructions": text[:SKILL_LIMIT],
            "other_files": files[:FILE_LIST_LIMIT],
        })
