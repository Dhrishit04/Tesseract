"""WhatsApp Desktop: list chats and read one, through the app's accessibility tree (Windows)."""

from typing import Any

from automation.policy import load_automation_policy
from automation.whatsapp import WhatsAppError, list_chats, read_chat
from skills.skill_base import BlockingSkill, SkillResult

DISABLED = "Automation is disabled in settings. Turn it on in Settings > Automation to let Tesseract read WhatsApp."


def _guarded(work) -> SkillResult:
    if not load_automation_policy()["automation_enabled"]:
        return SkillResult.failure(DISABLED)
    try:
        return SkillResult.success(work())
    except WhatsAppError as error:
        return SkillResult.failure(str(error))
    except Exception as error:  # pywinauto raises many kinds; the model only needs to know it failed
        return SkillResult.failure(f"Couldn't read WhatsApp: {error}")


class WhatsAppListChatsSkill(BlockingSkill):
    kind = "read"

    @property
    def name(self) -> str:
        return "whatsapp.list_chats"

    @property
    def description(self) -> str:
        return ("List the chats in WhatsApp Desktop, newest first, each as WhatsApp reads it aloud: the name, the last "
                "message and its time, and whether it's unread. Opens WhatsApp if needed; doesn't mark anything read.")

    @property
    def parameters(self) -> dict[str, Any]:
        return {"type": "object", "properties": {"limit": {"type": "integer", "description": "At most this many chats (default 30)"}}}

    def run(self, **kwargs: Any) -> SkillResult:
        return _guarded(lambda: {"chats": list_chats(int(kwargs.get("limit") or 30))})


class WhatsAppReadChatSkill(BlockingSkill):
    """A change only in that WhatsApp marks the chat read, which the sender can see; so it asks first."""

    approval_title = "Open a WhatsApp chat"

    def approval_summary(self, arguments: dict) -> str:
        return f"Open the WhatsApp chat “{arguments.get('chat', '')}” and read its latest messages. WhatsApp will mark it as read."

    @property
    def name(self) -> str:
        return "whatsapp.read_chat"

    @property
    def description(self) -> str:
        return ("Open one WhatsApp Desktop chat and read its latest messages, oldest first, each with who sent it and "
                "when. Opening it marks it read, as if the person opened it. Use whatsapp.list_chats first to get the name.")

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {"chat": {"type": "string", "description": "The chat's name, or part of it"}},
            "required": ["chat"],
        }

    def run(self, **kwargs: Any) -> SkillResult:
        return _guarded(lambda: read_chat(str(kwargs.get("chat") or "")))
