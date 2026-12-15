"""Read WhatsApp Desktop (Windows) through its accessibility tree, the way a screen reader does.

WhatsApp Desktop is the web app inside WebView2, so its chat list is a grid named "Chat list" and
an open conversation is a set of rows (ARIA role "row"). Chromium fills the tree in lazily, so
every read polls until the text appears.
"""

import re
import subprocess
import sys
import time

APP_ID = r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"
START_SECONDS = 30
SETTLE_SECONDS = 6
POLL = 0.25
MAX_MESSAGES = 40
STATUS_ICON = re.compile(r"^(wds-ic-|ic-|status-)", re.I)


# pywinauto reads these as keys (~ is Enter, ^ Ctrl, % Alt); braces make each one plain text.
PYWINAUTO_KEYS = re.compile(r"([{}^%+~()\[\]])")


class WhatsAppError(RuntimeError):
    pass


def _desktop():
    if sys.platform != "win32":
        raise WhatsAppError("Reading WhatsApp works on Windows for now.")
    from pywinauto import Desktop

    return Desktop(backend="uia")


def _window(start: bool):
    deadline = time.monotonic() + (START_SECONDS if start else 0)
    launched = False
    while True:
        for window in _desktop().windows():
            if "WhatsApp" in window.window_text() and window.class_name() == "WinUIDesktopWin32WindowClass":
                return window
        if not start or time.monotonic() > deadline:
            raise WhatsAppError("WhatsApp Desktop isn't open." if not start else
                                "WhatsApp Desktop didn't open. Is it installed from the Microsoft Store and signed in?")
        if not launched:
            subprocess.Popen(["explorer.exe", APP_ID])
            launched = True
        time.sleep(1)


def _until(read, seconds: float):
    """Poll `read` until it returns something truthy, or give back its last answer."""
    deadline = time.monotonic() + seconds
    while True:
        value = read()
        if value or time.monotonic() > deadline:
            return value
        time.sleep(POLL)


def _chat_grid(window):
    grids = window.descendants(control_type="DataGrid", title="Chat list")
    if not grids:
        raise WhatsAppError("WhatsApp is open but shows no chat list. It may still be loading, or need you to sign in.")
    return grids[0]


def list_chats(limit: int = 30) -> list[dict]:
    """The chats WhatsApp shows, top first, as a screen reader would say them (name, last message, time)."""
    window = _window(start=True)
    grid = _until(lambda: _chat_grid_or_none(window), START_SECONDS)
    if grid is None:
        _chat_grid(window)  # raises the explanation
    rows = _until(lambda: [r.element_info.name for r in grid.children() if r.element_info.name], SETTLE_SECONDS)
    return [{"chat": text, "unread": "unread" in text.lower()} for text in rows[:limit]]


def _chat_grid_or_none(window):
    try:
        return _chat_grid(window)
    except WhatsAppError:
        return None


def _matching(grid, wanted: str) -> list:
    """Rows of the chat list whose name contains `wanted`; none while a search shows no list."""
    return [row for row in grid.children() if wanted in row.element_info.name.lower()] if grid else []


def _message_rows(window) -> list:
    return [row for row in window.descendants(control_type="DataItem")
            if row.element_info.element.CurrentAriaRole == "row" and row.parent().element_info.control_type != "DataGrid"]


def _message_text(row) -> str:
    parts = []
    for part in row.descendants():
        name = " ".join(part.element_info.name.split())
        if not name or part.element_info.control_type == "Image" and STATUS_ICON.match(name):
            continue
        if not parts or parts[-1] != name:
            parts.append(name)
    return " ".join(parts)


def read_chat(chat: str, limit: int = MAX_MESSAGES) -> dict:
    """Open the chat whose name contains `chat` and return its latest visible messages, oldest first.

    Opening a chat marks it read in WhatsApp, like opening it yourself.
    """
    wanted = chat.strip().lower()
    if not wanted:
        raise WhatsAppError("Say which chat to read.")
    window = _window(start=True)
    window.set_focus()
    grid = _until(lambda: _chat_grid_or_none(window), START_SECONDS) or _chat_grid(window)
    rows = [row for row in grid.children() if wanted in row.element_info.name.lower()]
    searched = False
    try:
        if not rows:
            box = window.descendants(control_type="Edit", title="Search or start a new chat")
            if not box:
                raise WhatsAppError("Couldn't find WhatsApp's search box.")
            box[0].click_input()
            searched = True
            box[0].type_keys("^a{BACKSPACE}", set_foreground=False)
            box[0].type_keys(PYWINAUTO_KEYS.sub(r"{\1}", chat), with_spaces=True, set_foreground=False)
            rows = _until(lambda: _matching(_chat_grid_or_none(window), wanted), SETTLE_SECONDS)
        if not rows:
            raise WhatsAppError(f"No WhatsApp chat matches {chat!r}.")
        title = rows[0].element_info.name
        rows[0].click_input()
        messages = _until(lambda: [text for text in (_message_text(row) for row in _message_rows(window)) if text], SETTLE_SECONDS)
    finally:
        if searched:
            window.type_keys("{ESC}", set_foreground=False)  # leave the search the way it was
    return {"chat": title, "messages": messages[-limit:]}
