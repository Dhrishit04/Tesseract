"""Keyboard, scrolling, waiting and the check that input only reaches the intended window."""

import asyncio
import itertools
import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PIL import Image

from automation import desktop
from automation.desktop import DesktopAutomation, parse_keys
from skills.desktop_automation import (
    DesktopAutomationFindElementsSkill,
    DesktopAutomationOCRSkill,
    DesktopAutomationPressKeysSkill,
    DesktopAutomationScrollSkill,
    DesktopAutomationWaitForSkill,
)

if desktop.pyautogui is None:
    desktop.pyautogui = SimpleNamespace(
        KEYBOARD_KEYS=set("abcdefghijklmnopqrstuvwxyz") | {"ctrl", "shift", "alt", "esc", "pgdn", "enter"}
    )


def engine_on_window(handle=7) -> DesktopAutomation:
    engine = DesktopAutomation()
    engine._window_handle = handle
    engine._current_window = MagicMock()
    engine._current_window.rectangle.return_value = SimpleNamespace(left=0, top=0, right=100, bottom=50)
    return engine


class DpiModeTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_positions_and_screenshots_share_one_scale_on_every_screen(self):
        check = ("from automation import desktop; import ctypes; mode = ctypes.c_int(); "
                 "ctypes.windll.shcore.GetProcessDpiAwareness(None, ctypes.byref(mode)); print(mode.value)")
        output = subprocess.run([sys.executable, "-c", check], capture_output=True, text=True, cwd=Path(desktop.__file__).parent.parent)
        self.assertEqual(output.stdout.strip(), "2")


class ParseKeysTests(unittest.TestCase):
    def test_a_combination(self):
        self.assertEqual(parse_keys("Ctrl+Shift+S"), [["ctrl", "shift", "s"]])

    def test_a_sequence(self):
        self.assertEqual(parse_keys("alt h v"), [["alt"], ["h"], ["v"]])

    def test_common_names(self):
        self.assertEqual(parse_keys("control+escape pagedown return"), [["ctrl", "esc"], ["pgdn"], ["enter"]])

    def test_unknown_keys_are_refused(self):
        with self.assertRaises(ValueError):
            parse_keys("ctrl+nonsense")

    def test_empty_is_refused(self):
        with self.assertRaises(ValueError):
            parse_keys("  ")

    def test_system_combinations_are_refused(self):
        for keys in ("ctrl+alt+delete", "alt+ctrl+del", "win+l", "L+WINDOWS", "winleft+l", "winright+l"):
            with self.subTest(keys=keys), self.assertRaises(ValueError):
                parse_keys(keys)


@patch.object(desktop, "PYWINAUTO_AVAILABLE", True)
@patch.object(desktop, "PYAUTOGUI_AVAILABLE", True)
@patch.object(desktop, "window_exists", return_value=True)
class TargetWindowTests(unittest.TestCase):
    def setUp(self):
        self.gui = MagicMock(KEYBOARD_KEYS=desktop.pyautogui.KEYBOARD_KEYS)
        patcher = patch.object(desktop, "pyautogui", self.gui)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_keys_go_to_the_window_in_front(self, _exists):
        with patch.object(desktop, "is_in_front", return_value=True):
            result = engine_on_window().press_keys("ctrl+s")
        self.assertTrue(result["success"])
        self.gui.hotkey.assert_called_once_with("ctrl", "s")

    def test_focus_is_taken_back_when_it_moved(self, _exists):
        # An approval card puts Tesseract in front just before every action.
        engine = engine_on_window()
        with patch.object(desktop, "is_in_front", side_effect=[False, False, True]), patch.object(desktop.time, "sleep"):
            self.assertTrue(engine.press_keys("enter")["success"])
        engine._current_window.set_focus.assert_called_once()
        self.gui.hotkey.assert_called_once_with("enter")

    def test_nothing_is_sent_when_the_window_cant_come_back(self, _exists):
        with patch.object(desktop, "is_in_front", return_value=False), patch.object(desktop.time, "sleep"):
            result = engine_on_window().press_keys("ctrl+s")
        self.assertFalse(result["success"])
        self.assertIn("nothing was sent", result["error"])
        self.gui.hotkey.assert_not_called()

    def test_every_step_of_a_sequence_is_checked(self, _exists):
        with patch.object(desktop, "is_in_front", side_effect=itertools.chain([True], itertools.repeat(False))), patch.object(desktop.time, "sleep"):
            result = engine_on_window().press_keys("alt h")
        self.assertFalse(result["success"])
        self.gui.hotkey.assert_called_once_with("alt")

    def test_coordinates_need_a_chosen_window(self, _exists):
        engine = DesktopAutomation()
        self.assertFalse(engine.click_element(coordinates=(1, 2))["success"])
        self.assertFalse(engine.type_text("secret", coordinates=(1, 2))["success"])
        self.gui.click.assert_not_called()

    def test_a_point_over_another_window_is_refused(self, _exists):
        engine = engine_on_window()
        with patch.object(desktop, "is_in_front", return_value=True), patch.object(desktop, "owns_point", return_value=False):
            typed = engine.type_text("secret", coordinates=(1, 2))
            clicked = engine.click_element(coordinates=(1, 2))
        self.assertFalse(typed["success"])
        self.assertFalse(clicked["success"])
        self.gui.click.assert_not_called()

    def test_focus_is_checked_again_after_the_click_before_typing(self, _exists):
        engine = engine_on_window()
        answers = itertools.chain([True], itertools.repeat(False))
        with patch.object(desktop, "is_in_front", side_effect=answers), patch.object(desktop, "owns_point", return_value=True), \
                patch.object(desktop.time, "sleep"), patch.object(desktop, "send_keys", create=True) as send:
            result = engine.type_text("secret", coordinates=(1, 2))
        self.assertFalse(result["success"])
        send.assert_not_called()

    def test_typed_text_keeps_symbols_new_lines_and_accents(self, _exists):
        engine = engine_on_window()
        with patch.object(desktop, "is_in_front", return_value=True), patch.object(desktop, "owns_point", return_value=True), \
                patch.object(desktop.time, "sleep"), patch.object(desktop, "send_keys", create=True) as send:
            engine.type_text("50% (\u00e9)\nnext", coordinates=(1, 2))
        send.assert_called_once_with("50{%} {(}\u00e9{)}\nnext", pause=desktop.TYPE_PAUSE, with_spaces=True, with_tabs=True, with_newlines=True)

    def test_text_without_a_target_goes_where_the_cursor_is(self, _exists):
        with patch.object(desktop, "is_in_front", return_value=True), patch.object(desktop, "send_keys", create=True) as send:
            result = engine_on_window().type_text("hello")
        self.assertTrue(result["success"])
        send.assert_called_once()
        self.gui.click.assert_not_called()

    def test_text_without_a_target_needs_a_window(self, _exists):
        with patch.object(desktop, "send_keys", create=True) as send:
            self.assertFalse(DesktopAutomation().type_text("hello")["success"])
        send.assert_not_called()

    def test_a_point_from_a_screenshot_lands_on_the_same_spot_on_screen(self, _exists):
        # The window sits on the second screen and the model saw the picture at half size.
        engine = engine_on_window()
        engine._shot = (1920, 100, 2.0)
        with patch.object(desktop, "is_in_front", return_value=True), patch.object(desktop, "owns_point", return_value=True):
            engine.click_element(coordinates=(10, 20), from_screenshot=True)
        self.gui.click.assert_called_once_with(1940, 140)

    def test_a_point_from_a_screenshot_needs_a_screenshot(self, _exists):
        with patch.object(desktop, "is_in_front", return_value=True), patch.object(desktop, "owns_point", return_value=True):
            result = engine_on_window().click_element(coordinates=(10, 20), from_screenshot=True)
        self.assertFalse(result["success"])
        self.gui.click.assert_not_called()

    def test_screen_coordinates_are_left_alone(self, _exists):
        engine = engine_on_window()
        engine._shot = (1920, 100, 2.0)
        with patch.object(desktop, "is_in_front", return_value=True), patch.object(desktop, "owns_point", return_value=True):
            engine.click_element(coordinates=(10, 20))
        self.gui.click.assert_called_once_with(10, 20)

    def test_a_screenshot_reaches_every_screen_and_remembers_where_it_was(self, _exists):
        engine = engine_on_window()
        engine._current_window.rectangle.return_value = SimpleNamespace(left=1920, top=0, right=5056, bottom=1000)
        with patch.object(desktop, "is_in_front", return_value=True), patch.object(desktop, "ImageGrab") as grab:
            grab.grab.return_value = Image.new("RGB", (3136, 1000))
            result = engine.screenshot()
        self.assertTrue(grab.grab.call_args.kwargs["all_screens"])
        self.assertEqual(engine._shot, (1920, 0, 2.0))
        self.assertIn("from_screenshot", result["note"])

    def test_a_covered_element_is_not_clicked(self, _exists):
        engine = engine_on_window()
        element = MagicMock()
        element.rectangle.return_value = SimpleNamespace(left=0, top=0, right=10, bottom=10)
        with patch.object(desktop, "is_in_front", return_value=True), patch.object(desktop, "owns_point", return_value=False), \
                patch.object(engine, "_find_element", return_value=element):
            result = engine.click_element(name="Allow")
        self.assertFalse(result["success"])
        element.click_input.assert_not_called()

    def test_tesseract_itself_is_never_a_target(self, _exists):
        with patch.object(desktop, "is_tesseract", return_value=True), patch.object(desktop, "Desktop"), \
                patch.object(desktop, "is_in_front", return_value=True), patch.object(desktop, "owns_point", return_value=True):
            engine = DesktopAutomation()
            pressed = engine.press_keys("enter", handle=9)
            clicked = engine.click_element(coordinates=(1, 2), handle=9)
            focused = engine.focus_window(handle=9)
        for result in (pressed, clicked, focused):
            self.assertFalse(result["success"])
            self.assertIn("own window", result["error"])
        self.gui.hotkey.assert_not_called()
        self.gui.click.assert_not_called()

    def test_a_window_screenshot_shows_the_chosen_window(self, _exists):
        engine = engine_on_window()
        with patch.object(desktop, "is_in_front", return_value=False), patch.object(desktop.time, "sleep"), \
                patch.object(desktop, "ImageGrab") as grab:
            result = engine.screenshot()
        self.assertFalse(result["success"])
        grab.grab.assert_not_called()

    def test_typing_and_clicking_stop_on_the_wrong_window(self, _exists):
        engine = engine_on_window()
        with patch.object(desktop, "is_in_front", return_value=False), patch.object(desktop.time, "sleep"):
            typed = engine.type_text("secret", coordinates=(1, 2))
            clicked = engine.click_element(coordinates=(1, 2))
        self.assertFalse(typed["success"])
        self.assertFalse(clicked["success"])
        self.gui.write.assert_not_called()
        self.gui.click.assert_not_called()

    def test_a_closed_window_is_reported(self, exists):
        exists.return_value = False
        with patch.object(desktop, "is_in_front", return_value=False):
            result = engine_on_window().press_keys("enter")
        self.assertIn("closed", result["error"])
        self.gui.hotkey.assert_not_called()

    def test_keys_need_a_chosen_window(self, _exists):
        result = DesktopAutomation().press_keys("enter")
        self.assertFalse(result["success"])
        self.gui.hotkey.assert_not_called()

    def test_a_handle_selects_that_window(self, _exists):
        engine = DesktopAutomation()
        fake_desktop = MagicMock()
        with patch.object(desktop, "Desktop", return_value=fake_desktop), patch.object(desktop, "is_in_front", return_value=True):
            engine.press_keys("enter", handle=9)
        fake_desktop.window.assert_called_once_with(handle=9)
        self.assertEqual(engine._window_handle, 9)

    def test_scroll_lands_in_the_middle_of_the_window(self, _exists):
        with patch.object(desktop, "is_in_front", return_value=True), patch.object(desktop, "owns_point", return_value=True):
            engine_on_window().scroll(-3)
        # pyautogui ignores the position on Windows and passes the amount on raw, where a wheel click is 120.
        self.gui.moveTo.assert_called_once_with(50, 25)
        self.gui.scroll.assert_called_once_with(-360)


@patch.object(desktop, "PYWINAUTO_AVAILABLE", True)
class FindWindowTests(unittest.TestCase):
    def fake_window(self, handle, title):
        window = MagicMock(handle=handle)
        window.window_text.return_value = title
        window.rectangle.return_value = SimpleNamespace(left=0, top=0, right=1, bottom=1)
        return window

    def find(self, title, windows):
        fake_desktop = MagicMock()
        fake_desktop.windows.return_value = windows
        engine = DesktopAutomation()
        with patch.object(desktop, "Desktop", return_value=fake_desktop):
            return engine.find_window(title), fake_desktop

    def test_a_title_matches_anywhere_and_in_any_case(self):
        _, fake_desktop = self.find("excel", [self.fake_window(1, "Book1 - Excel")])
        self.assertEqual(fake_desktop.windows.call_args.kwargs["title_re"], "(?i).*excel.*")

    def test_text_that_isnt_a_valid_pattern_is_matched_literally(self):
        _, fake_desktop = self.find("Report (final", [self.fake_window(1, "Report (final")])
        self.assertEqual(fake_desktop.windows.call_args.kwargs["title_re"], r"(?i).*Report\ \(final.*")

    def test_the_window_comes_to_the_front(self):
        window = self.fake_window(1, "Notepad")
        self.find("Notepad", [window])
        window.set_focus.assert_called_once()

    def test_tesseract_is_left_out_of_the_matches(self):
        windows = [self.fake_window(1, "Tesseract AI Agent"), self.fake_window(2, "Tesseract - Visual Studio Code")]
        with patch.object(desktop, "is_tesseract", side_effect=lambda handle: handle == 1):
            result, _ = self.find("Tesseract", windows)
        self.assertEqual(result["window"]["handle"], 2)
        windows[0].set_focus.assert_not_called()

    def test_same_named_windows_are_all_reported(self):
        result, _ = self.find("Budget", [self.fake_window(1, "Budget - Excel"), self.fake_window(2, "Budget - Word")])
        self.assertEqual(result["window"]["handle"], 1)
        self.assertEqual(result["other_matches"], [{"handle": 2, "title": "Budget - Word"}])


@patch.object(desktop, "PYWINAUTO_AVAILABLE", True)
class ElementSearchTests(unittest.TestCase):
    def element(self, text, control_type="Button"):
        element = MagicMock()
        element.window_text.return_value = text
        element.element_info.control_type = control_type
        element.element_info.automation_id = ""
        element.class_name.return_value = ""
        element.rectangle.return_value = SimpleNamespace(left=0, top=0, right=10, bottom=10)
        return element

    def test_finds_elements_by_part_of_their_name(self):
        engine = engine_on_window()
        engine._current_window.wrapper_object.return_value.descendants.return_value = [self.element("Play Song"), self.element("Pause")]
        found = engine.find_elements(name="play")["elements"]
        self.assertEqual([element["name"] for element in found], ["Play Song"])

    def test_the_list_is_capped_and_says_so(self):
        engine = engine_on_window()
        engine._current_window.wrapper_object.return_value.descendants.return_value = [self.element("Row")] * (desktop.MAX_FOUND_ELEMENTS + 1)
        result = engine.find_elements(name="row")
        self.assertEqual(len(result["elements"]), desktop.MAX_FOUND_ELEMENTS)
        self.assertTrue(result["truncated"])

    def test_a_click_falls_back_to_part_of_the_name(self):
        engine = engine_on_window()
        exact, loose = MagicMock(), MagicMock()
        exact.exists.return_value = False
        engine._current_window.child_window.side_effect = [exact, loose]
        self.assertIs(engine._find_element({"title": "Play"}), loose)
        self.assertEqual(engine._current_window.child_window.call_args.kwargs["title_re"], "(?i).*Play.*")

    def test_several_matches_are_reported_not_guessed(self):
        engine = engine_on_window()
        engine._current_window.child_window.return_value.wrapper_object.side_effect = desktop.ElementAmbiguousError("two")
        with self.assertRaisesRegex(desktop.AmbiguousElement, "More than one"):
            engine._find_element({"title": "Play"})

    def test_waiting_counts_several_matches_as_found(self):
        engine = engine_on_window()
        with patch.object(engine, "_find_element", side_effect=desktop.AmbiguousElement("two")):
            self.assertTrue(engine.wait_check(name="Play")["found"])


class WaitCheckTests(unittest.TestCase):
    @patch.object(desktop, "PYWINAUTO_AVAILABLE", True)
    def test_finds_an_element(self):
        engine = engine_on_window()
        engine._current_window.child_window.return_value.exists.return_value = True
        self.assertTrue(engine.wait_check(name="Save")["found"])

    @patch.object(desktop, "PYWINAUTO_AVAILABLE", True)
    def test_finds_a_window_title(self):
        fake_desktop = MagicMock()
        fake_desktop.windows.return_value = []
        with patch.object(desktop, "Desktop", return_value=fake_desktop):
            self.assertFalse(DesktopAutomation().wait_check(title="Save As")["found"])


class SkillTests(unittest.TestCase):
    def setUp(self):
        self.orchestrator = MagicMock(desktop_active=True)
        self.addCleanup(patch.stopall)
        patch("skills.desktop_automation.get_automation_orchestrator", return_value=self.orchestrator).start()
        patch("skills.desktop_automation.load_automation_policy", return_value={"automation_enabled": True, "ocr_enabled": False}).start()

    def test_wait_for_gives_up_in_plain_words(self):
        self.orchestrator.execute_desktop_action.return_value = {"success": True, "found": False}
        result = asyncio.run(DesktopAutomationWaitForSkill().execute(name="Save", timeout=0))
        self.assertFalse(result.success)
        self.assertIn("didn't appear", result.error)

    def test_wait_for_returns_once_found(self):
        self.orchestrator.execute_desktop_action.side_effect = [{"success": True, "found": False}, {"success": True, "found": True}]
        with patch("skills.desktop_automation.WAIT_POLL", 0):
            result = asyncio.run(DesktopAutomationWaitForSkill().execute(title="Save As", timeout=5))
        self.assertTrue(result.success)

    def test_wait_for_needs_something_to_wait_for(self):
        self.assertFalse(asyncio.run(DesktopAutomationWaitForSkill().execute()).success)

    def test_actions_run_off_the_chat_s_thread(self):
        threads = []
        self.orchestrator.execute_desktop_action.side_effect = lambda *_a, **_k: threads.append(threading.current_thread()) or {"success": True}
        asyncio.run(DesktopAutomationPressKeysSkill().execute(keys="enter"))
        self.assertIsNot(threads[0], threading.main_thread())

    def test_a_hung_app_doesnt_hang_the_chat(self):
        self.orchestrator.execute_desktop_action.side_effect = lambda *_a, **_k: time.sleep(0.2)
        with patch("skills.desktop_automation.ACTION_TIMEOUT", 0.01):
            result = asyncio.run(DesktopAutomationPressKeysSkill().execute(keys="enter"))
        self.assertFalse(result.success)
        self.assertIn("didn't respond", result.error)

    def test_reading_the_screen_with_ocr_asks_first(self):
        self.assertTrue(DesktopAutomationOCRSkill().needs_approval())

    def test_finding_elements_only_reads(self):
        self.assertEqual(DesktopAutomationFindElementsSkill.kind, "read")

    def test_wait_for_only_reads(self):
        self.assertEqual(DesktopAutomationWaitForSkill.kind, "read")

    def test_keys_and_scrolling_ask_first(self):
        self.assertEqual(DesktopAutomationPressKeysSkill.kind, "change")
        self.assertEqual(DesktopAutomationScrollSkill.kind, "change")
        self.assertIn("ctrl+s", DesktopAutomationPressKeysSkill().approval_summary({"keys": "ctrl+s"}))

    def test_a_handle_from_launch_starts_the_session(self):
        self.orchestrator.desktop_active = False
        self.orchestrator.execute_desktop_action.return_value = {"success": True}
        asyncio.run(DesktopAutomationPressKeysSkill().execute(keys="enter", handle=4))
        self.orchestrator.start_desktop.assert_called_once()


if __name__ == "__main__":
    unittest.main()
