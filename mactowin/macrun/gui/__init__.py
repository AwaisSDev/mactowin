"""GUI backends for AppKit programs: native Win32 windows on Windows, offscreen images elsewhere.

Both run the same automation script when MACTOWIN_GUI_SCRIPT is set (used by tests and CI):
    wait:500; click:Click me; type:hello; menu:Quit; shot:out.png; close; quit
"""

from __future__ import annotations

import os
import sys
from typing import Callable, List, Optional, Tuple


def make_backend(R):
    choice = os.environ.get("MACTOWIN_GUI", "")
    if choice == "image" or (not choice and os.name != "nt"):
        from .image import ImageBackend

        return ImageBackend(R)
    from .win32 import Win32Backend

    return Win32Backend(R)


class Backend:
    """What appkit.py needs from a backend; subclasses fill in the drawing and the event loop."""

    def __init__(self, R):
        self.R = R
        self.script: List[str] = [s.strip() for s in os.environ.get("MACTOWIN_GUI_SCRIPT", "").split(";")
                                  if s.strip()]
        self.script_started = False
        self.error: Optional[BaseException] = None

    # ---------------------------------------------------------------- model changes (no-ops by default)
    def show_window(self, w): pass
    def hide_window(self, w): pass
    def close_window(self, w): pass
    def update_window(self, w): pass
    def rebuild(self, w): pass
    def add_view(self, w, v): pass
    def remove_view(self, w, v): pass
    def update_view(self, w, v, layout=False): pass
    def set_menu(self, menu): pass

    def layout_soon(self) -> None:
        """Constraints changed: lay the visible windows out again (once, soon)."""
        if getattr(self, "_layout_pending", False):
            return
        self._layout_pending = True

        def run():
            from .. import appkit
            from ..autolayout import layout_window

            self._layout_pending = False
            for w in self.windows():
                if w.visible and layout_window(self.R, w) and w.native is not None and w.content:
                    self.update_view(w, appkit.view(self.R, w.content), layout=True)
        self.after(0.0, run)

    def measure_text(self, text: str, font) -> Optional[Tuple[float, float]]:
        """(width, height) of text in this backend's font for (size, bold); None: estimate."""
        return None

    def read_text(self, v) -> str:
        return v.text

    def message_box(self, message: str, info: str, buttons: List[str]) -> int:
        sys.stderr.write(f"[alert] {message}\n{info}\n")
        return 0

    # ---------------------------------------------------------------- loop
    def after(self, seconds: float, fn: Callable[[], None]):
        raise NotImplementedError

    def run(self, until: Optional[float] = None) -> None:
        raise NotImplementedError

    def quit(self) -> None:
        raise NotImplementedError

    # ---------------------------------------------------------------- automation
    def start_script(self) -> None:
        if self.script_started or not self.script:
            return
        self.script_started = True
        delay = 0.3
        for step in self.script:
            cmd, _, arg = step.partition(":")
            if cmd == "wait":
                delay += float(arg) / 1000
                continue
            self.after(delay, lambda c=cmd, a=arg: self._step(c, a))
            delay += 0.2

    def _step(self, cmd: str, arg: str) -> None:
        from .. import appkit

        R = self.R
        sys.stderr.write(f"[gui] {cmd} {arg}\n")
        if cmd == "click":
            v = self.find(lambda v: v.kind in ("button", "checkbox") and v.text == arg)
            if v is None:
                raise RuntimeError(f"GUI script: no button titled {arg!r}")
            self.click(v)
        elif cmd == "select":       # select:<item title> in the pop-up button that has it
            v = self.find(lambda v: v.kind == "popup" and arg in appkit.popup_titles(R, v))
            if v is None:
                raise RuntimeError(f"GUI script: no pop-up button with an item {arg!r}")
            appkit.popup_select(R, v, appkit.popup_titles(R, v).index(arg), send_action=True)
        elif cmd == "type":
            v = self.find(lambda v: v.kind == "field" and v.editable)
            if v is None:
                raise RuntimeError("GUI script: no editable text field")
            self.type_text(v, arg)
        elif cmd == "menu":
            item = self.find_menu_item(arg)
            if item is None:
                raise RuntimeError(f"GUI script: no menu item {arg!r}")
            appkit.menu_activated(R, item)
        elif cmd == "shot":
            w = self.front_window()
            if w is not None:
                self.screenshot(w, arg)
        elif cmd == "close":
            w = self.front_window()
            if w is not None and appkit.window_should_close(R, w.obj):
                appkit.close_window(R, w.obj)
        elif cmd == "quit":
            appkit.terminate(R)
        elif cmd == "dump":
            self.dump()

    def windows(self):
        from .. import appkit

        st = appkit.app_state(self.R)
        return [appkit.window(self.R, w) for w in st.windows if not appkit.window(self.R, w).closed]

    def front_window(self):
        ws = [w for w in self.windows() if w.visible]
        return ws[-1] if ws else None

    def walk(self, root: int):
        from .. import appkit

        v = appkit.view(self.R, root)
        yield v
        for s in list(v.subviews):
            yield from self.walk(s)

    def find(self, pred):
        for w in reversed(self.windows()):
            if w.content:
                for v in self.walk(w.content):
                    if not v.hidden and pred(v):
                        return v
        return None

    def find_menu_item(self, title: str):
        from .. import appkit

        R = self.R
        st = appkit.app_state(R)

        def search(menu):
            for item in appkit._menu(R, menu).items:
                it = appkit._item(R, item)
                if it.title == title:
                    return item
                if it.submenu:
                    hit = search(it.submenu)
                    if hit:
                        return hit
            return None
        return search(st.main_menu) if st.main_menu else None

    def dump(self) -> None:
        from .. import appkit

        for w in self.windows():
            sys.stderr.write(f"window {w.title!r} visible={w.visible} frame={w.frame}\n")
            if w.content:
                for v in self.walk(w.content):
                    sys.stderr.write(f"  {v.kind:8} {appkit.window_rect(self.R, v)} {v.text!r}\n")

    # backend-specific automation primitives
    def click(self, v) -> None:
        from .. import appkit

        appkit.activate_control(self.R, v)

    def type_text(self, v, text: str) -> None:
        v.text = text

    def screenshot(self, w, path: str) -> None:
        raise NotImplementedError
