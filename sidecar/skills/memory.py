"""Long-term memory of the owner: facts and events Tesseract learns, kept in the local database."""

from typing import Any

from chat_store import get_chat_store
from skills.skill_base import BlockingSkill, SkillResult

SEARCH_LIMIT = 20


class MemorySearchSkill(BlockingSkill):
    kind = "read"

    @property
    def name(self) -> str:
        return "memory.search"

    @property
    def description(self) -> str:
        return ("Search what you remember about the person you talk to: facts, plans, people and past events. "
                "Leave the query empty to get the most recent memories.")

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "Words to look for; best matches come first"}},
        }

    def run(self, **kwargs: Any) -> SkillResult:
        store = get_chat_store()
        memories = store.search_memories(str(kwargs.get("query") or ""), limit=SEARCH_LIMIT)
        store.touch_memories([memory["id"] for memory in memories])
        return SkillResult.success({"memories": [{"text": m["text"], "created_at": m["created_at"]} for m in memories]})


class MemoryRememberSkill(BlockingSkill):
    """A change to Tesseract itself, not to the world, so it needs no approval; the chat shows it with an undo."""

    approval_title = "Remember something"

    def needs_approval(self) -> bool:
        return False

    @property
    def name(self) -> str:
        return "memory.remember"

    @property
    def description(self) -> str:
        return ("Remember a lasting fact or event about the person you talk to, in one short sentence written about "
                "them (\"Has a job interview at Acme on 12 March\"). Use it when they tell you something worth "
                "knowing later; never for passing small talk, and never for passwords or other secrets.")

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {"text": {"type": "string", "description": "The memory, one short sentence"}},
            "required": ["text"],
        }

    def run(self, **kwargs: Any) -> SkillResult:
        text = str(kwargs.get("text") or "").strip()
        if not text:
            return SkillResult.failure("Nothing to remember: text was empty.")
        memory = get_chat_store().add_memory(text, source="chat")
        return SkillResult.success({"remembered": {"id": memory["id"], "text": memory["text"]}})
