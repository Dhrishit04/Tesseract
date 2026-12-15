"""WhatsApp reading: the parts that don't need the real app."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from automation import whatsapp
from skills.whatsapp import WhatsAppListChatsSkill, WhatsAppReadChatSkill


def part(control_type, name):
    return SimpleNamespace(element_info=SimpleNamespace(control_type=control_type, name=name))


class WhatsAppTests(unittest.TestCase):
    def test_a_message_reads_as_sender_text_and_time_without_status_icons(self):
        row = SimpleNamespace(descendants=lambda: [
            part("Group", "Priya:"), part("Text", "See you at  7"), part("Text", "See you at 7"),
            part("Button", "10:32"), part("Image", "wds-ic-delivered"), part("Image", ""), part("Image", "Photo")])
        self.assertEqual(whatsapp._message_text(row), "Priya: See you at 7 10:32 Photo")

    def test_skills_respect_the_automation_switch(self):
        with patch("skills.whatsapp.load_automation_policy", return_value={"automation_enabled": False}):
            result = WhatsAppListChatsSkill().run()
        self.assertFalse(result.success)
        self.assertIn("Settings > Automation", result.error)

    def test_reading_a_chat_asks_first_and_says_it_marks_it_read(self):
        skill = WhatsAppReadChatSkill()
        self.assertTrue(skill.needs_approval())
        self.assertIn("mark it as read", skill.approval_summary({"chat": "Priya"}))
        self.assertFalse(WhatsAppListChatsSkill().needs_approval())

    def test_errors_become_plain_failures(self):
        with patch("skills.whatsapp.load_automation_policy", return_value={"automation_enabled": True}), \
             patch("skills.whatsapp.read_chat", side_effect=whatsapp.WhatsAppError("No WhatsApp chat matches 'x'.")):
            result = WhatsAppReadChatSkill().run(chat="x")
        self.assertEqual(result.error, "No WhatsApp chat matches 'x'.")
