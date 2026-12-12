"""A long page can be read to its end, a piece at a time."""

import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock

from automation.browser import PAGE_CHARACTERS, WebAutomation


def engine_with_text(text: str) -> WebAutomation:
    engine = WebAutomation()
    engine._page = MagicMock(url="https://example.com", evaluate=AsyncMock(return_value=text), title=AsyncMock(return_value="Page"))
    return engine


class PagingTests(unittest.TestCase):
    def test_a_short_page_comes_whole(self):
        result = asyncio.run(engine_with_text("short").get_page_content())
        self.assertEqual(result["content"], "short")
        self.assertIsNone(result["next_offset"])

    def test_a_long_page_says_where_to_go_on(self):
        text = "x" * (PAGE_CHARACTERS + 5)
        result = asyncio.run(engine_with_text(text).get_page_content())
        self.assertEqual(len(result["content"]), PAGE_CHARACTERS)
        self.assertEqual(result["next_offset"], PAGE_CHARACTERS)
        self.assertEqual(result["total_characters"], len(text))

    def test_the_rest_comes_from_the_offset(self):
        text = "x" * PAGE_CHARACTERS + "tail"
        result = asyncio.run(engine_with_text(text).get_page_content(offset=PAGE_CHARACTERS))
        self.assertEqual(result["content"], "tail")
        self.assertIsNone(result["next_offset"])


if __name__ == "__main__":
    unittest.main()
