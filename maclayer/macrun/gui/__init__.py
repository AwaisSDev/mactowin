"""GUI backends for AppKit programs: native Win32 windows on Windows, offscreen images elsewhere.

Both run the same automation script when MACLAYER_GUI_SCRIPT is set (used by tests and CI):
    wait:500; click:Click me; type:hello; menu:Quit; shot:out.png; close; quit
"""

from __future__ import annotations

import math
import os
import sys
import time
from typing import Callable, List, Optional, Tuple


def make_backend(R):
    choice = os.environ.get("MACLAYER_GUI", "")
    if choice == "image" or (not choice and os.name != "nt"):
        from .image import ImageBackend

        return ImageBackend(R)
    from .win32 import Win32Backend

    return Win32Backend(R)


class Backend:
    """What appkit.py needs from a backend; subclasses fill in the drawing and the event loop."""

    def __init__(self, R):
        self.R = R
        self.script: List[str] = [s.strip() for s in os.environ.get("MACLAYER_GUI_SCRIPT", "").split(";")
                                  if s.strip()]
        self.script_started = False
        self.error: Optional[BaseException] = None
        self._widths = {}
        self.answers: List[List[str]] = []    # what the script chooses in the next file dialogs
        while self.script and self.script[0].startswith("answer:"):            # (at its beginning: also for what is asked while the app starts)
            self.answers.append(self._answer(self.script.pop(0)[7:]))
        self.status_items: List[int] = []     # NSStatusItems in the menu bar (the notification area)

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
    def minimize_window(self, w): pass
    def focus(self, w, v): pass
    def show_cursor(self, shape): pass                     # appkit_cursor.NAMED's, ("image", ...), or None: hidden
    def show_tip(self, w, text): sys.stderr.write(f"[gui] tip {text!r}\n")
    def hide_tip(self): pass
    def select_text(self, v, anchor, head): pass

    def text_selection(self, v) -> Optional[Tuple[int, int]]:
        """What is selected in a native control being edited; None: nobody but us changes it."""
        return None

    def show_context_menu(self, menu, v=None) -> None:
        """Pop a menu up at the pointer (or over view v). Without a screen: list it for the script."""
        self.popped_up = menu
        self.show_status_menu(0, menu)

    def run_until(self, ready: Callable[[], bool], until: Optional[float]) -> None:
        raise NotImplementedError

    def set_status_item(self, item) -> None:
        """A status item appeared or changed (its image, title, tooltip or visibility)."""
        if item not in self.status_items:
            self.status_items.append(item)

    def remove_status_item(self, item) -> None:
        if item in self.status_items:
            self.status_items.remove(item)

    def click_status_item(self, item) -> None:
        """What a click on the status item does: its menu pops up (scripts pick from it with menu:),
        or its button sends its action."""
        from .. import appkit_extras

        appkit_extras.status_item_clicked(self.R, item, show_menu=self.show_status_menu)

    def show_status_menu(self, item, menu) -> None:
        from .. import appkit

        sys.stderr.write("[gui] status menu: " + " | ".join(
            appkit._item(self.R, i).title for i in appkit._menu(self.R, menu).items) + "\n")

    # ---------------------------------------------------------------- keys for this program whoever is in front
    def listen_for_key(self, ref: int, code: int, modifiers: int, used: Callable) -> bool:
        """used(up=False) is called for each press of a Mac key code with Carbon's modifiers, used(up=True) for the
        release. False: another program has that key. Here only a script presses them (hotkey:cmd+space)."""
        self.__dict__.setdefault("hot_keys", {})[ref] = (code, modifiers, used)
        return True

    def stop_listening(self, ref: int) -> None:
        self.__dict__.setdefault("hot_keys", {}).pop(ref, None)

    def press_hot_key(self, text: str) -> None:
        from ..appkit_events import _LETTERS, KEYS

        *mods, name = text.split("+")
        code = KEYS[name][0] if name in KEYS else _LETTERS[name]
        wanted = sum({"cmd": 0x100, "shift": 0x200, "alt": 0x800, "ctrl": 0x1000}[m] for m in mods)
        hit = next((used for c, m, used in self.__dict__.get("hot_keys", {}).values() if (c, m) == (code, wanted)), None)
        if hit is None:
            raise RuntimeError(f"GUI script: no hot key {text} (there are {[(c, hex(m)) for c, m, _u in self.__dict__.get('hot_keys', {}).values()]})")
        hit()
        hit(up=True)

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
                if w.visible and layout_window(self.R, w) and w.native is not None and w.top:
                    self.update_view(w, appkit.view(self.R, w.top), layout=True)
        self.after(0.0, run)

    def rows_soon(self) -> None:
        """Tables have rows to fill in: do it once, soon."""
        if getattr(self, "_rows_pending", False):
            return
        self._rows_pending = True

        def run():
            from .. import appkit
            from ..appkit_collection import fill_all as fill_collections
            from ..appkit_table import fill_all
            from ..appkit_textview import fit_all

            self._rows_pending = False
            fit_all(self.R)
            for w in self.windows():
                if w.visible and fill_all(self.R, w.obj) | fill_collections(self.R, w.obj) and w.native is not None:
                    self.update_view(w, appkit.view(self.R, w.top), layout=True)
        self.after(0.0, run)

    def fonts_came(self, data: bytes, fonts) -> None:
        """The program brought fonts of its own (fontfiles.FontFile), all in this file."""

    def font_families(self) -> List[str]:
        """The font families this machine has."""
        return []

    def measure_text(self, text: str, font) -> Optional[Tuple[float, float]]:
        """(width, height) of text in this backend's font for (size, bold); None: estimate."""
        return None

    def font_file(self, size: float, face):
        """What a font is drawn with: (a key for the file, a function that reads it, the size in points of the em,
        how far the baseline is below the top of a line)."""
        raise NotImplementedError

    def text_width(self, text: str, font) -> float:
        """How wide one line of text is (measured once per text and font)."""
        key = (text, font)
        width = self._widths.get(key)
        if width is None:
            size = self.measure_text(text, font) if text else (0.0, 0.0)
            width = size[0] if size is not None else len(text) * font[0] * (0.602 if getattr(font[1], "mono", False) else 0.56)
            if len(self._widths) > 20000:
                self._widths.clear()
            self._widths[key] = width
        return width

    def compose(self, w, p, skip=lambda v: False, within=None) -> None:
        """Draw a window's content with painter p (its origin at the content's top left corner): every
        view that shows, back to front, except those skip() leaves to native controls."""
        from .. import appkit

        from ..appkit_collection import fill_all as fill_collections
        from ..appkit_table import fill_all
        from ..appkit_textview import fit_all

        if not w.content:
            return
        fill_all(self.R, w.obj)
        fill_collections(self.R, w.obj)
        fit_all(self.R)
        self.compose_views([s for root in reversed(appkit.roots(w)) for s in appkit.shown_views(self.R, root)], p, skip, within)
        if "drag" in self.R.data_cells:
            from ..appkit_drag import draw_dragged

            draw_dragged(self.R, w, p)

    def compose_views(self, every, p, skip=lambda v: False, within=None) -> None:
        """Draw views (what appkit.shown_views lists) with their layers and effects."""
        from .. import appkit
        from .draw import draw_view
        from .mixing import draw_mixing

        from ..coreanimation import begin_view, clip_view, end_view, layer_of
        from ..view_effects import Group, effects

        R = self.R
        # (every view begins on a whole pixel, as on a Mac: else thin lines would be spread over two, and hardly show)
        every = [(v, (math.floor(rect[0] + 0.5), math.floor(rect[1] + 0.5), *rect[2:]),
                  (math.floor(seen[0] + 0.5), math.floor(seen[1] + 0.5), *seen[2:])) if all(map(math.isfinite, rect[:2] + seen[:2])) else (v, rect, seen)
                 for v, rect, seen in every]
        open_layers = []                                  # [(view, its layer or the group it began, its rect, whether it clips)]
        painters = [p]

        def close(until) -> None:
            """Finish the layers and the groups of views this one does not lie in."""
            while open_layers and not appkit.within(R, until, open_layers[-1][0].obj):
                over, st, (x, y, _w, _h), clips = open_layers.pop()
                if isinstance(st, Group):
                    painters.pop()
                    st.finish()
                    continue
                p = painters[-1]
                if clips:
                    p.restore()
                p.push(x, y, None)
                try:
                    end_view(R, over, st, p)
                finally:
                    p.pop()

        def around(at: int) -> tuple:
            """What the view at this place in the list and all in it take up."""
            v, box, _seen = every[at]
            x0, y0, x1, y1 = box[0], box[1], box[0] + box[2], box[1] + box[3]
            for other, (x, y, w, h), _seen in every[at + 1:]:
                if not appkit.within(R, other, v.obj):
                    break
                x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x + w), max(y1, y + h)
            return x0, y0, x1 - x0, y1 - y0
        for i, (v, rect, seen) in enumerate(every):
            close(v)
            grouped = effects(R, v)
            if grouped is not None:
                open_layers.append((v, Group(R, v, rect, around(i), painters[-1], grouped), rect, False))
                painters.append(open_layers[-1][1].painter)
            p = painters[-1]
            if skip(v) or within is not None and len(painters) == 1 and not all(appkit.overlap(seen, within)[2:]):
                continue
            whole = all(abs(a - b) < 0.5 for a, b in zip(rect, seen))
            st = layer_of(R, v)
            p.push(rect[0], rect[1], None if whole and not v.custom_draw else seen)
            try:
                if st is not None:
                    begin_view(R, v, p)
                if st is None or not R.state.get(("update-layer", v.obj)):
                    draw_mixing(R, v, p, lambda onto, v=v: draw_view(self, R, v, onto))
            finally:
                p.pop()
            if st is not None:
                open_layers.append((v, st, rect, clip_view(R, v, st, rect, p)))
        close(None)

    def read_text(self, v) -> str:
        return v.text

    def message_box(self, message: str, info: str, buttons: List[str]) -> int:
        """The number of the button chosen; a script's answer:<title> chooses, else it is the first."""
        chosen = 0
        if self.answers and len(self.answers[0]) == 1 and self.answers[0][0] in buttons:
            chosen = buttons.index(self.answers.pop(0)[0])
        sys.stderr.write(f"[alert] {message}\n{info}\n" + (f"-> {buttons[chosen]}\n   (of: {' | '.join(buttons)})\n" if len(buttons) > 1 else ""))
        return chosen

    def notify(self, title: str, text: str) -> None:
        """A notification banner."""
        sys.stderr.write(f"[notification] {title}: {text}\n")

    def waits(self) -> bool:
        """Whether after() waits as long as it says (a script's time without a display jumps ahead)."""
        return True

    def clock(self) -> float:
        """Seconds, from whatever moment."""
        return time.monotonic()

    def beep(self) -> None:
        sys.stderr.write("[beep]\n")

    def sound_output(self, sound):
        """What plays a sound (audio.Sound): with play(from), stop(), volume(0...1) and close()."""
        from ..audio import Silent

        sys.stderr.write(f"[sound] {sound.extension}, {sound.seconds:.2f} s\n")
        return Silent(sound)

    def printers(self) -> List[str]:
        """Their names, the default one first."""
        return []

    def choose_printer(self, **wanted):
        """The print dialog's answer: something with print(pdf), or None when it was cancelled. A script's
        answer:<path> prints into a file."""
        if self.script or not self.has_dialogs:
            from ..appkit_print import FileJob

            paths = self.answers.pop(0) if self.answers else []
            sys.stderr.write(f"[print panel] {wanted['title']} -> {'|'.join(paths) or 'cancelled'}\n")
            return FileJob(paths[0], **wanted) if paths else None
        return self.print_dialog(**wanted)

    def choose_paper(self, **wanted):
        """The page setup dialog's answer: ((width, height), the four margins), or None."""
        if self.script or not self.has_dialogs:
            chosen = self.answers.pop(0) if self.answers else []
            sys.stderr.write(f"[page setup] {wanted['paper']} -> {chosen[0] if chosen else 'cancelled'}\n")
            if not chosen:
                return None
            w, _, h = chosen[0].partition("x")
            return (float(w), float(h)), wanted["margins"]
        return self.paper_dialog(**wanted)

    def choose_files(self, **wanted) -> List[str]:
        """An open or save dialog's answer: host paths, none when it was cancelled. A script gives the
        answers beforehand (answer:<path>|<path>)."""
        kind = "save" if wanted["save"] else "open"
        if self.script or not self.has_dialogs:
            paths = self.answers.pop(0) if self.answers else []
            types = ",".join((wanted["extensions"] or ["*"])[:6])
            sys.stderr.write(f"[{kind} panel] {wanted['name']} ({types}) -> {'|'.join(paths) or 'cancelled'}\n")
            return paths
        return self.file_dialog(**wanted)

    def choose_color(self, rgba) -> Optional[Tuple[float, float, float]]:
        """A colour dialog's answer; None: cancelled. A script gives it beforehand (answer:#rrggbb)."""
        if self.script or not self.has_dialogs:
            given = (self.answers.pop(0) if self.answers else [""])[0].lstrip("#")
            sys.stderr.write(f"[color panel] -> {given or 'cancelled'}\n")
            return tuple(int(given[i:i + 2], 16) / 255 for i in (0, 2, 4)) if len(given) == 6 else None
        return self.color_dialog(rgba)

    def color_dialog(self, rgba) -> Optional[Tuple[float, float, float]]:
        return None

    def choose_font(self, size: float, face):
        """A font dialog's answer: (size, Face); None: cancelled. A script gives it beforehand (answer:Menlo-Bold 14)."""
        if self.script or not self.has_dialogs:
            from ..fonts import parse_name

            given = (self.answers.pop(0) if self.answers else [""])[0]
            sys.stderr.write(f"[font panel] {face.name} {size:g} -> {given or 'cancelled'}\n")
            name, _, points = given.rpartition(" ")
            return (float(points), parse_name(name)) if name else None
        return self.font_dialog(size, face)

    def font_dialog(self, size: float, face):
        return None

    has_dialogs = False

    def file_dialog(self, **wanted) -> List[str]:
        return []

    # ---------------------------------------------------------------- loop
    def after(self, seconds: float, fn: Callable[[], None]):
        raise NotImplementedError

    def run(self, until: Optional[float] = None) -> None:
        raise NotImplementedError

    def quit(self) -> None:
        raise NotImplementedError

    # ---------------------------------------------------------------- automation
    @staticmethod
    def _answer(arg: str) -> List[str]:
        return [p for p in arg.split("|") if p]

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
            if cmd == "shot":
                # draw once first: work a view starts while drawing (glyph loading, layout passes,
                # image decoding on other threads) then has time to finish before the picture
                self.after(delay, lambda: self._step("prerender", ""))
                delay += 0.5
            self.after(delay, lambda c=cmd, a=arg: self._step(c, a))
            delay += 0.2

    def _step(self, cmd: str, arg: str) -> None:
        from .. import appkit

        R = self.R
        if cmd != "prerender":
            sys.stderr.write(f"[gui] {cmd} {arg}\n")
        if cmd == "click":
            v = self.find(lambda v: v.kind in ("button", "checkbox", "radio") and v.text == arg)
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
        elif cmd == "hover":        # hover:x,y  the pointer goes there: what does it look like, and what does it say?
            from ..appkit_cursor import described
            from ..appkit_events import mouse

            x, y = (float(n) for n in arg.split(","))
            mouse(R, self.front_window(), "move", x, y)
            sys.stderr.write(f"[gui] pointer {described(R)}\n")
        elif cmd in ("clickat", "dblclickat", "rightclickat", "drag", "wheel"):    # x,y in the front window
            self.pointer(cmd, [float(n) for n in arg.split(",")])
        elif cmd == "texts":        # everything written in the front window, with its place
            for text, x, y, tw, th in self.written(self.front_window()):
                sys.stderr.write(f"  {x:.0f},{y:.0f} {tw:.0f}x{th:.0f} {text!r}\n")
        elif cmd in ("clicktext", "dblclicktext", "rightclicktext"):      # clicktext:Save  where that is written (Save#2: the second)
            want, _, number = arg.partition("#")
            places = [t for t in self.written(self.front_window()) if t[0].strip() == want] or \
                [t for t in self.written(self.front_window()) if want in t[0]]
            if len(places) < int(number or 1):
                raise RuntimeError(f"GUI script: {arg!r} is not written anywhere")
            text, x, y, tw, th = places[int(number or 1) - 1]
            middle = (text.index(want) + len(want) / 2) / len(text)            # (of the words, in a longer line)
            self.pointer(cmd[:-4] + "at", [x + tw * middle, y + th / 2])
        elif cmd == "dropfiles":    # dropfiles:x,y,<path>|<path>  files dropped on the front window
            from ..appkit_drag import drop_files
            from ..libsystem import guest_path_str

            x, y, paths = arg.split(",", 2)
            drop_files(R, self.front_window(), float(x), float(y),
                       [guest_path_str(os.path.abspath(p)) for p in paths.split("|")])
        elif cmd == "key":          # key:cmd+shift+s, key:return
            from .. import appkit_events as ev

            *mods, name = arg.split("+") if arg != "+" else [arg]
            flags = sum({"cmd": ev.COMMAND, "shift": ev.SHIFT, "alt": ev.OPTION, "ctrl": ev.CONTROL}[m] for m in mods)
            ev.key(R, self.front_window(), name, flags)
            ev.events(R).flags = 0           # and lets go of them
        elif cmd == "hotkey":       # hotkey:cmd+space  a key the program asked to hear of from anywhere
            self.press_hot_key(arg)
        elif cmd == "keys":         # types text through key events
            from .. import appkit_events as ev

            for ch in arg:
                ev.key(R, self.front_window(), ch, ev.SHIFT if ch.isupper() else 0)
            ev.events(R).flags = 0
        elif cmd == "menus":        # lists the menu bar, with what can be chosen now
            self.list_menu(appkit.app_state(R).main_menu)
        elif cmd == "menu":
            item = self.find_menu_item(arg)
            if item is None:
                raise RuntimeError(f"GUI script: no menu item {arg!r}")
            appkit.menu_activated(R, item)
        elif cmd == "shot":
            w = self.front_window()
            if w is not None:
                self.screenshot(w, arg)
        elif cmd == "prerender":
            w = self.front_window()
            if w is not None and hasattr(self, "render"):
                self.render(w)
        elif cmd == "close":
            w = self.front_window()
            if w is not None and appkit.window_should_close(R, w.obj):
                appkit.close_window(R, w.obj)
        elif cmd == "answer":       # what the next open or save panel answers; nothing: cancelled
            self.answers.append(self._answer(arg))
        elif cmd == "quit":
            appkit.terminate(R, quietly=True)
        elif cmd == "dump":
            self.dump()
        elif cmd == "status":       # status:<n> clicks the n-th status item (from 1), status: the first
            from .. import appkit_extras

            items = [i for i in self.status_items if appkit_extras.status_item_visible(R, i)]
            n = int(arg) - 1 if arg.strip() else 0
            if not 0 <= n < len(items):
                raise RuntimeError(f"GUI script: no status item {arg!r} ({len(items)} shown)")
            self.click_status_item(items[n])

    def written(self, w) -> list:
        """The texts drawn in a window: [text, x, y, width, height]."""
        from .image import Reader

        if w is None:
            return []
        from ..autolayout import layout_window

        from PIL import Image, ImageDraw

        for _ in range(2):                                 # (a first look may set off what a second one shows)
            layout_window(self.R, w)
            size = max(1, int(w.frame[2])), max(1, int(w.frame[3]))
            reader = Reader(ImageDraw.Draw(Image.new("RGB", size), "RGBA"), self.text_width)
            self.compose(w, reader)
        return reader.found

    def pointer(self, what: str, at: List[float]) -> None:
        """Scripted mouse: clickat:x,y  dblclickat:x,y  rightclickat:x,y  drag:x0,y0,x1,y1  wheel:x,y,lines"""
        from .. import appkit_events as ev

        R, w = self.R, self.front_window()
        if w is None:
            raise RuntimeError(f"GUI script: no window for {what}")
        if what == "wheel":
            return ev.wheel(R, w, at[0], at[1], 0.0, at[2])
        # what follows a press is queued first: the program may track the mouse itself until the release
        x, y = at[:2]
        button = 1 if what == "rightclickat" else 0
        if what == "drag":
            for i in range(1, 6):
                self.after(0.01 * i, lambda t=i / 5: ev.mouse(R, w, "drag", x + (at[2] - x) * t, y + (at[3] - y) * t))
            self.after(0.06, lambda: ev.mouse(R, w, "up", at[2], at[3]))
        else:
            self.after(0.01, lambda: ev.mouse(R, w, "up", x, y, button))
        if what == "dblclickat":
            self.after(0.02, lambda: ev.mouse(R, w, "down", x, y))
            self.after(0.03, lambda: ev.mouse(R, w, "up", x, y))
        ev.mouse(R, w, "down", x, y, button)

    def windows(self):
        from .. import appkit

        st = appkit.app_state(self.R)
        return [appkit.window(self.R, w) for w in st.windows if not appkit.window(self.R, w).closed]

    def front_window(self):
        ws = [w for w in self.windows() if w.visible]
        seen = [w for w in ws if w.frame[2] > 2 and w.frame[3] > 2]           # (some programs keep one that nobody can see)
        return (seen or ws)[-1] if ws else None

    def walk(self, root: int):
        """A view and everything in it, back to front (hidden ones too)."""
        from .. import appkit

        v = appkit.view(self.R, root)
        yield v
        for s in list(v.subviews):
            yield from self.walk(s)

    def find(self, pred):
        from .. import appkit

        for w in reversed(self.windows()):
            for root in appkit.roots(w):
                for v in self.walk(root):
                    if pred(v) and not appkit.is_hidden(self.R, v):
                        return v
        return None

    def list_menu(self, menu, depth: int = 0) -> None:
        from .. import appkit
        from ..appkit_events import menu_opens

        if not menu or depth > 6:
            return
        if depth:
            menu_opens(self.R, menu)
        for item in list(appkit._menu(self.R, menu).items):
            it = appkit._item(self.R, item)
            if it.separator:
                continue
            on = appkit.item_enabled(self.R, item)
            sys.stderr.write(f"menu {'  ' * depth}{it.title}{'' if on else ' (disabled)'}{' [x]' if it.state else ''}"
                             f"{' <' + it.action + '>' if it.action and not it.submenu else ''}\n")
            self.list_menu(it.submenu, depth + 1)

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
        shown = getattr(self, "popped_up", 0)              # one that popped up last is in front
        found = (search(shown) if shown else None) or (search(st.main_menu) if st.main_menu else None)
        if found is None:
            from .. import appkit_extras

            for item in self.status_items:
                menu = appkit_extras.status_item_menu(R, item)
                found = search(menu) if menu else None
                if found:
                    break
        return found

    def dump(self) -> None:
        from .. import appkit, appkit_extras

        for item in self.status_items:
            sys.stderr.write(f"status item {appkit_extras.status_item_summary(self.R, item)}\n")
        for w in self.windows():
            sys.stderr.write(f"window {w.title!r} visible={w.visible} frame={w.frame}\n")
            for root in appkit.roots(w):
                for v in self.walk(root):
                    sys.stderr.write(f"  {v.kind:8} {appkit.window_rect(self.R, v)} {v.text!r}\n")

    # backend-specific automation primitives
    def click(self, v) -> None:
        from .. import appkit

        appkit.activate_control(self.R, v)

    def type_text(self, v, text: str) -> None:
        from .. import appkit_fields

        appkit_fields.typed(self.R, v, text)

    def screenshot(self, w, path: str) -> None:
        raise NotImplementedError
