"""The Windows backend: AppKit windows become native Win32 windows.

NSWindow -> a top-level window (caption buttons from the style mask), NSButton -> BUTTON,
NSTextField -> STATIC or EDIT, custom NSViews -> child windows painted with GDI through the
program's own -drawRect:, NSMenu -> the window's menu bar, NSTimer -> SetTimer, NSAlert -> MessageBox.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as W
import struct
import sys
import time
import zlib
from typing import Callable, Dict, List, Optional

from . import Backend

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32")
kernel32 = ctypes.WinDLL("kernel32")

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", W.UINT), ("style", W.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", W.HINSTANCE), ("hIcon", W.HICON),
                ("hCursor", W.HANDLE), ("hbrBackground", W.HBRUSH), ("lpszMenuName", W.LPCWSTR),
                ("lpszClassName", W.LPCWSTR), ("hIconSm", W.HICON)]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [("hdc", W.HDC), ("fErase", W.BOOL), ("rcPaint", W.RECT), ("fRestore", W.BOOL),
                ("fIncUpdate", W.BOOL), ("rgbReserved", ctypes.c_byte * 32)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", W.DWORD), ("biWidth", W.LONG), ("biHeight", W.LONG), ("biPlanes", W.WORD),
                ("biBitCount", W.WORD), ("biCompression", W.DWORD), ("biSizeImage", W.DWORD),
                ("biXPelsPerMeter", W.LONG), ("biYPelsPerMeter", W.LONG), ("biClrUsed", W.DWORD),
                ("biClrImportant", W.DWORD)]


def _sig(fn, res, *args):
    fn.restype = res
    fn.argtypes = list(args)
    return fn


_sig(user32.DefWindowProcW, LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
_sig(user32.CreateWindowExW, W.HWND, W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, ctypes.c_int, ctypes.c_int,
     ctypes.c_int, ctypes.c_int, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID)
_sig(user32.RegisterClassExW, W.ATOM, ctypes.POINTER(WNDCLASSEXW))
_sig(user32.SendMessageW, LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
_sig(user32.PostMessageW, W.BOOL, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
_sig(user32.GetMessageW, W.BOOL, ctypes.POINTER(W.MSG), W.HWND, W.UINT, W.UINT)
_sig(user32.PeekMessageW, W.BOOL, ctypes.POINTER(W.MSG), W.HWND, W.UINT, W.UINT, W.UINT)
_sig(user32.TranslateMessage, W.BOOL, ctypes.POINTER(W.MSG))
_sig(user32.DispatchMessageW, LRESULT, ctypes.POINTER(W.MSG))
_sig(user32.SetTimer, ctypes.c_size_t, W.HWND, ctypes.c_size_t, W.UINT, W.LPVOID)
_sig(user32.KillTimer, W.BOOL, W.HWND, ctypes.c_size_t)
_sig(user32.BeginPaint, W.HDC, W.HWND, ctypes.POINTER(PAINTSTRUCT))
_sig(user32.EndPaint, W.BOOL, W.HWND, ctypes.POINTER(PAINTSTRUCT))
_sig(user32.InvalidateRect, W.BOOL, W.HWND, W.LPVOID, W.BOOL)
_sig(user32.MoveWindow, W.BOOL, W.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.BOOL)
_sig(user32.SetWindowTextW, W.BOOL, W.HWND, W.LPCWSTR)
_sig(user32.GetWindowTextW, ctypes.c_int, W.HWND, W.LPWSTR, ctypes.c_int)
_sig(user32.GetWindowTextLengthW, ctypes.c_int, W.HWND)
_sig(user32.AdjustWindowRectEx, W.BOOL, ctypes.POINTER(W.RECT), W.DWORD, W.BOOL, W.DWORD)
_sig(user32.GetClientRect, W.BOOL, W.HWND, ctypes.POINTER(W.RECT))
_sig(user32.GetWindowRect, W.BOOL, W.HWND, ctypes.POINTER(W.RECT))
_sig(gdi32.GetTextExtentPoint32W, W.BOOL, W.HDC, W.LPCWSTR, ctypes.c_int, ctypes.POINTER(W.SIZE))
_sig(user32.MapWindowPoints, ctypes.c_int, W.HWND, W.HWND, ctypes.POINTER(W.RECT), W.UINT)
_sig(user32.PrintWindow, W.BOOL, W.HWND, W.HDC, W.UINT)
_sig(user32.GetDC, W.HDC, W.HWND)
_sig(user32.ReleaseDC, ctypes.c_int, W.HWND, W.HDC)
_sig(user32.FillRect, ctypes.c_int, W.HDC, ctypes.POINTER(W.RECT), W.HBRUSH)
_sig(user32.MessageBoxW, ctypes.c_int, W.HWND, W.LPCWSTR, W.LPCWSTR, W.UINT)
_sig(user32.CreateMenu, W.HMENU)
_sig(user32.CreatePopupMenu, W.HMENU)
_sig(user32.AppendMenuW, W.BOOL, W.HMENU, W.UINT, ctypes.c_size_t, W.LPCWSTR)
_sig(user32.SetMenu, W.BOOL, W.HWND, W.HMENU)
_sig(user32.DrawMenuBar, W.BOOL, W.HWND)
_sig(user32.ShowWindow, W.BOOL, W.HWND, ctypes.c_int)
_sig(user32.UpdateWindow, W.BOOL, W.HWND)
_sig(user32.DestroyWindow, W.BOOL, W.HWND)
_sig(user32.EnableWindow, W.BOOL, W.HWND, W.BOOL)
_sig(user32.SetForegroundWindow, W.BOOL, W.HWND)
_sig(user32.GetSystemMetrics, ctypes.c_int, ctypes.c_int)
_sig(user32.LoadCursorW, W.HANDLE, W.HINSTANCE, W.LPVOID)
_sig(user32.PostQuitMessage, None, ctypes.c_int)
_sig(gdi32.CreateSolidBrush, W.HBRUSH, W.COLORREF)
_sig(gdi32.CreatePen, W.HPEN, ctypes.c_int, ctypes.c_int, W.COLORREF)
_sig(gdi32.SelectObject, W.HGDIOBJ, W.HDC, W.HGDIOBJ)
_sig(gdi32.DeleteObject, W.BOOL, W.HGDIOBJ)
_sig(gdi32.GetStockObject, W.HGDIOBJ, ctypes.c_int)
_sig(gdi32.Ellipse, W.BOOL, W.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int)
_sig(gdi32.Rectangle, W.BOOL, W.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int)
_sig(gdi32.RoundRect, W.BOOL, W.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
     ctypes.c_int)
_sig(gdi32.Polygon, W.BOOL, W.HDC, ctypes.POINTER(W.POINT), ctypes.c_int)
_sig(gdi32.Polyline, W.BOOL, W.HDC, ctypes.POINTER(W.POINT), ctypes.c_int)
_sig(gdi32.SetTextColor, W.COLORREF, W.HDC, W.COLORREF)
_sig(gdi32.SetBkMode, ctypes.c_int, W.HDC, ctypes.c_int)
_sig(gdi32.SetBkColor, W.COLORREF, W.HDC, W.COLORREF)
_sig(gdi32.TextOutW, W.BOOL, W.HDC, ctypes.c_int, ctypes.c_int, W.LPCWSTR, ctypes.c_int)
_sig(gdi32.CreateFontW, W.HFONT, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.DWORD,
     W.DWORD, W.DWORD, W.DWORD, W.DWORD, W.DWORD, W.DWORD, W.DWORD, W.LPCWSTR)
_sig(gdi32.CreateCompatibleDC, W.HDC, W.HDC)
_sig(gdi32.CreateCompatibleBitmap, W.HBITMAP, W.HDC, ctypes.c_int, ctypes.c_int)
_sig(gdi32.BitBlt, W.BOOL, W.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.HDC, ctypes.c_int,
     ctypes.c_int, W.DWORD)
_sig(gdi32.DeleteDC, W.BOOL, W.HDC)
_sig(gdi32.GetDIBits, ctypes.c_int, W.HDC, W.HBITMAP, W.UINT, W.UINT, W.LPVOID, ctypes.c_void_p, W.UINT)
_sig(kernel32.GetModuleHandleW, W.HMODULE, W.LPCWSTR)
_sig(gdi32.CreateDIBSection, W.HBITMAP, W.HDC, ctypes.c_void_p, W.UINT, ctypes.POINTER(ctypes.c_void_p), W.HANDLE,
     W.DWORD)


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte), ("SourceConstantAlpha", ctypes.c_ubyte),
                ("AlphaFormat", ctypes.c_ubyte)]


msimg32 = ctypes.WinDLL("msimg32")
_sig(msimg32.AlphaBlend, W.BOOL, W.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.HDC, ctypes.c_int,
     ctypes.c_int, ctypes.c_int, ctypes.c_int, BLENDFUNCTION)

WM_DESTROY, WM_SIZE, WM_PAINT, WM_CLOSE, WM_ERASEBKGND = 0x2, 0x5, 0xF, 0x10, 0x14
WM_COMMAND, WM_TIMER, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_MOUSEMOVE = 0x111, 0x113, 0x201, 0x202, 0x200
WM_CTLCOLORSTATIC, WM_SETFONT, WM_USER = 0x138, 0x30, 0x400
WS_OVERLAPPED, WS_CAPTION, WS_SYSMENU, WS_THICKFRAME = 0x0, 0xC00000, 0x80000, 0x40000
WS_MINIMIZEBOX, WS_MAXIMIZEBOX, WS_CHILD, WS_VISIBLE, WS_BORDER, WS_TABSTOP = (0x20000, 0x10000, 0x40000000,
                                                                              0x10000000, 0x800000, 0x10000)
WS_CLIPCHILDREN = 0x2000000
WS_EX_CLIENTEDGE = 0x200
BS_PUSHBUTTON, BS_AUTOCHECKBOX, BM_CLICK, BM_GETCHECK, BM_SETCHECK = 0, 3, 0xF5, 0xF0, 0xF1
SS_LEFT, ES_AUTOHSCROLL = 0, 0x80
CBS_DROPDOWNLIST, WS_VSCROLL, CBN_SELCHANGE = 3, 0x200000, 1
CB_ADDSTRING, CB_RESETCONTENT, CB_GETCURSEL, CB_SETCURSEL = 0x143, 0x14B, 0x147, 0x14E
MF_STRING, MF_POPUP, MF_SEPARATOR = 0, 0x10, 0x800
CS_HREDRAW, CS_VREDRAW = 2, 1
SRCCOPY, PW_RENDERFULLCONTENT = 0xCC0020, 2
TRANSPARENT = 1
NULL_BRUSH, NULL_PEN = 5, 8
BG_RGB = (236, 236, 236)


def _rgb(c, over=BG_RGB) -> int:
    r, g, b, a = (list(c) + [1.0] * 4)[:4]
    a = max(0.0, min(1.0, a))
    rr, gg, bb = (int((v * a + o / 255 * (1 - a)) * 255 + .5) for v, o in zip((r, g, b), over))
    return rr | (gg << 8) | (bb << 16)


class GdiPainter:
    def __init__(self, hdc):
        self.hdc = hdc
        self.objects = []

    def _brush(self, color):
        b = gdi32.CreateSolidBrush(_rgb(color))
        self.objects.append(b)
        return b

    def _pen(self, color, width):
        p = gdi32.CreatePen(0, max(1, int(round(width))), _rgb(color))
        self.objects.append(p)
        return p

    def _fill_mode(self, color):
        gdi32.SelectObject(self.hdc, self._brush(color))
        gdi32.SelectObject(self.hdc, gdi32.GetStockObject(NULL_PEN))

    def _stroke_mode(self, color, width):
        gdi32.SelectObject(self.hdc, gdi32.GetStockObject(NULL_BRUSH))
        gdi32.SelectObject(self.hdc, self._pen(color, width))

    @staticmethod
    def _box(r):
        x, y, w, h = r
        return int(round(x)), int(round(y)), int(round(x + w)), int(round(y + h))

    def fill_rect(self, r, color):
        rc = W.RECT(*self._box(r))
        user32.FillRect(self.hdc, ctypes.byref(rc), self._brush(color))

    def stroke_rect(self, r, color, width):
        self._stroke_mode(color, width)
        gdi32.Rectangle(self.hdc, *self._box(r))

    def oval(self, r, color, fill, width):
        self._fill_mode(color) if fill else self._stroke_mode(color, width)
        x0, y0, x1, y1 = self._box(r)
        gdi32.Ellipse(self.hdc, x0, y0, x1 + (1 if fill else 0), y1 + (1 if fill else 0))

    def round_rect(self, r, rx, ry, color, fill, width):
        self._fill_mode(color) if fill else self._stroke_mode(color, width)
        gdi32.RoundRect(self.hdc, *self._box(r), int(2 * rx), int(2 * ry))

    def polygon(self, pts, color):
        self._fill_mode(color)
        arr = (W.POINT * len(pts))(*[W.POINT(int(round(x)), int(round(y))) for x, y in pts])
        gdi32.Polygon(self.hdc, arr, len(pts))

    def polyline(self, pts, color, width, closed):
        self._stroke_mode(color, width)
        pts = list(pts) + ([pts[0]] if closed and pts else [])
        arr = (W.POINT * len(pts))(*[W.POINT(int(round(x)), int(round(y))) for x, y in pts])
        gdi32.Polyline(self.hdc, arr, len(pts))

    def text(self, x, y, s, size, bold, color):
        font = _font(size, bold)
        gdi32.SelectObject(self.hdc, font)
        gdi32.SetBkMode(self.hdc, TRANSPARENT)
        gdi32.SetTextColor(self.hdc, _rgb(color))
        gdi32.TextOutW(self.hdc, int(x), int(y), s, len(s))

    def image(self, r, width, height, rgba, alpha=1.0):
        """Draw RGBA pixels (straight alpha, top row first) scaled into rect r, blended (AlphaBlend)."""
        x, y, w, h = self._box(r)
        if w <= x or h <= y or not width or not height:
            return
        premult = bytearray(width * height * 4)
        for i in range(0, len(premult), 4):
            rr, gg, bb, aa = rgba[i], rgba[i + 1], rgba[i + 2], rgba[i + 3]
            premult[i], premult[i + 1], premult[i + 2], premult[i + 3] = (bb * aa // 255, gg * aa // 255,
                                                                          rr * aa // 255, aa)
        bmi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = ctypes.c_void_p()
        dib = gdi32.CreateDIBSection(self.hdc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        if not dib:
            return
        ctypes.memmove(bits, bytes(premult), len(premult))
        mem = gdi32.CreateCompatibleDC(self.hdc)
        old = gdi32.SelectObject(mem, dib)
        blend = BLENDFUNCTION(0, 0, max(0, min(255, int(alpha * 255))), 1)    # AC_SRC_OVER, AC_SRC_ALPHA
        msimg32.AlphaBlend(self.hdc, x, y, w - x, h - y, mem, 0, 0, width, height, blend)
        gdi32.SelectObject(mem, old)
        gdi32.DeleteDC(mem)
        gdi32.DeleteObject(dib)

    def close(self):
        for o in self.objects:
            gdi32.DeleteObject(o)


_FONTS: Dict[tuple, int] = {}


def _font(size: float, bold: bool):
    key = (round(size, 1), bold)
    f = _FONTS.get(key)
    if f is None:
        px = int(round(size * 96 / 72 * 0.92))
        f = gdi32.CreateFontW(-px, 0, 0, 0, 700 if bold else 400, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")
        _FONTS[key] = f
    return f


class Win32Backend(Backend):
    def __init__(self, R):
        super().__init__(R)
        self.hinst = kernel32.GetModuleHandleW(None)
        self.proc = WNDPROC(self._wndproc)          # keep a reference: Windows calls it
        self.bg_brush = gdi32.CreateSolidBrush(_rgb((236 / 255, 236 / 255, 236 / 255, 1)))
        self.windows_by_hwnd: Dict[int, object] = {}
        self.views_by_hwnd: Dict[int, object] = {}
        self.controls_by_id: Dict[int, object] = {}
        self.menu_items: Dict[int, int] = {}
        self.timers: Dict[int, Callable[[], None]] = {}
        self.next_id = 100
        self.quitting = False
        self.loop_depth = 0
        cursor = user32.LoadCursorW(None, ctypes.c_void_p(32512))   # IDC_ARROW
        for name, style in (("MacToWinWindow", 0), ("MacToWinView", CS_HREDRAW | CS_VREDRAW)):
            wc = WNDCLASSEXW(ctypes.sizeof(WNDCLASSEXW), style, self.proc, 0, 0, self.hinst, None, cursor,
                             self.bg_brush if name == "MacToWinWindow" else None, None, name, None)
            user32.RegisterClassExW(ctypes.byref(wc))
        self.screen_h = user32.GetSystemMetrics(1) or 900
        from .win32_tray import Tray

        self.tray = Tray(self)

    # ---------------------------------------------------------------- windows
    def _style(self, w) -> int:
        s = WS_OVERLAPPED | WS_CAPTION | WS_CLIPCHILDREN
        if w.style & 2:
            s |= WS_SYSMENU
        if w.style & 4:
            s |= WS_MINIMIZEBOX | WS_SYSMENU
        if w.style & 8:
            s |= WS_THICKFRAME | WS_MAXIMIZEBOX | WS_SYSMENU
        return s

    def _outer(self, w, has_menu: bool):
        x, y, cw, ch = w.frame
        rc = W.RECT(0, 0, int(cw), int(ch))
        user32.AdjustWindowRectEx(ctypes.byref(rc), self._style(w), bool(has_menu), 0)
        ow, oh = rc.right - rc.left, rc.bottom - rc.top
        top = max(0, int(self.screen_h - (y + ch)) + rc.top)
        return int(x) + rc.left, top, ow, oh

    def _create(self, w) -> None:
        from .. import appkit

        R = self.R
        st = appkit.app_state(R)
        menu = self._build_menubar(st.main_menu) if st.main_menu else None
        x, y, ow, oh = self._outer(w, menu is not None)
        hwnd = user32.CreateWindowExW(0, "MacToWinWindow", w.title, self._style(w), x, y, ow, oh, None, menu,
                                      self.hinst, None)
        w.native = hwnd
        self.windows_by_hwnd[hwnd] = w
        if w.content:
            for v in self.walk(w.content):
                if v.obj != w.content or v.custom_draw:   # a content view that draws itself needs a window too
                    self._create_view(w, v)

    def _create_view(self, w, v) -> None:
        from .. import appkit

        if v.native is not None:
            return
        x, y, vw, vh = (int(round(c)) for c in appkit.window_rect(self.R, v))
        style = WS_CHILD | (0 if v.hidden else WS_VISIBLE)
        cid = self.next_id
        self.next_id += 1
        if v.custom_draw:
            hwnd = user32.CreateWindowExW(0, "MacToWinView", None, style, x, y, vw, vh, w.native, cid, self.hinst, None)
            self.views_by_hwnd[hwnd] = v
        elif v.kind == "button":
            hwnd = user32.CreateWindowExW(0, "BUTTON", v.text, style | WS_TABSTOP | BS_PUSHBUTTON, x, y + 2, vw,
                                          vh - 4, w.native, cid, self.hinst, None)
        elif v.kind == "checkbox":
            hwnd = user32.CreateWindowExW(0, "BUTTON", v.text, style | WS_TABSTOP | BS_AUTOCHECKBOX, x, y, vw, vh,
                                          w.native, cid, self.hinst, None)
            user32.SendMessageW(hwnd, BM_SETCHECK, 1 if v.state else 0, 0)
        elif v.kind == "field":
            hwnd = user32.CreateWindowExW(WS_EX_CLIENTEDGE, "EDIT", v.text, style | WS_TABSTOP | ES_AUTOHSCROLL,
                                          x, y, vw, vh, w.native, cid, self.hinst, None)
        elif v.kind == "label":
            hwnd = user32.CreateWindowExW(0, "STATIC", v.text, style | SS_LEFT, x, y, vw, vh, w.native, cid,
                                          self.hinst, None)
        elif v.kind == "popup":   # NSPopUpButton: a drop-down list (the height includes the open list)
            hwnd = user32.CreateWindowExW(0, "COMBOBOX", None, style | WS_TABSTOP | WS_VSCROLL | CBS_DROPDOWNLIST,
                                          x, y + 1, vw, 240, w.native, cid, self.hinst, None)
            v.native = hwnd
            self._fill_popup(v)
        else:
            return   # plain containers have no window of their own
        v.native = hwnd
        self.controls_by_id[cid] = v
        if v.kind != "view":
            user32.SendMessageW(hwnd, WM_SETFONT, _font(*v.font), 1)
            if not v.enabled:
                user32.EnableWindow(hwnd, False)

    def show_window(self, w) -> None:
        if w.native is None:
            self._create(w)
        user32.ShowWindow(w.native, 5)   # SW_SHOW
        user32.UpdateWindow(w.native)
        user32.SetForegroundWindow(w.native)

    def hide_window(self, w) -> None:
        if w.native is not None:
            user32.ShowWindow(w.native, 0)

    def close_window(self, w) -> None:
        if w.native is not None:
            hwnd, w.native = w.native, None
            self.windows_by_hwnd.pop(hwnd, None)
            user32.DestroyWindow(hwnd)

    def update_window(self, w) -> None:
        if w.native is None:
            return
        user32.SetWindowTextW(w.native, w.title)
        x, y, ow, oh = self._outer(w, bool(self.menu_items))
        user32.MoveWindow(w.native, x, y, ow, oh, True)

    def rebuild(self, w) -> None:
        if w.native is not None and w.content:
            for v in self.walk(w.content):
                if v.native is None and (v.obj != w.content or v.custom_draw):
                    self._create_view(w, v)

    def add_view(self, w, v) -> None:
        for sub in self.walk(v.obj):
            self._create_view(w, sub)

    def remove_view(self, w, v) -> None:
        for sub in self.walk(v.obj):
            if sub.native is not None:
                user32.DestroyWindow(sub.native)
                self.views_by_hwnd.pop(sub.native, None)
                sub.native = None

    def _fill_popup(self, v) -> None:
        from .. import appkit

        user32.SendMessageW(v.native, CB_RESETCONTENT, 0, 0)
        for t in appkit.popup_titles(self.R, v):
            buf = ctypes.create_unicode_buffer(t)       # LPARAM is an integer: pass the string's address
            user32.SendMessageW(v.native, CB_ADDSTRING, 0, ctypes.addressof(buf))
        user32.SendMessageW(v.native, CB_SETCURSEL, v.selected if v.selected >= 0 else 0xFFFFFFFFFFFFFFFF, 0)

    def update_view(self, w, v, layout=False) -> None:
        from .. import appkit

        if layout:   # move every native control in the subtree (v itself, e.g. a content view, may have none)
            for sub in self.walk(v.obj):
                if sub.native is not None:
                    x, y, vw, vh = (int(round(c)) for c in appkit.window_rect(self.R, sub))
                    if sub.kind == "button":
                        y, vh = y + 2, vh - 4
                    elif sub.kind == "popup":
                        y, vh = y + 1, 240
                    user32.MoveWindow(sub.native, x, y, vw, vh, True)
                    user32.ShowWindow(sub.native, 0 if sub.hidden else 5)
                    if sub.kind != "view":
                        user32.SendMessageW(sub.native, WM_SETFONT, _font(*sub.font), 1)
        if v.native is None:
            if v.window and w.native is not None and not layout:
                self.add_view(w, v)
            return
        if v.custom_draw:
            user32.InvalidateRect(v.native, None, False)
        elif v.kind == "popup":
            self._fill_popup(v)
            user32.EnableWindow(v.native, bool(v.enabled))
        elif v.kind in ("button", "label", "field", "checkbox"):
            if v.kind != "field" or self.read_text(v) != v.text:
                user32.SetWindowTextW(v.native, v.text)
            if v.kind == "checkbox":
                user32.SendMessageW(v.native, BM_SETCHECK, 1 if v.state else 0, 0)
            user32.EnableWindow(v.native, bool(v.enabled))
            if v.kind == "label":
                user32.InvalidateRect(v.native, None, True)

    def read_text(self, v) -> str:
        if v.native is None:
            return v.text
        n = user32.GetWindowTextLengthW(v.native)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(v.native, buf, n + 1)
        return buf.value

    # ---------------------------------------------------------------- menus
    def _build_menubar(self, menu_obj):
        from .. import appkit

        R = self.R
        bar = user32.CreateMenu()
        first = True
        for item in appkit._menu(R, menu_obj).items:
            it = appkit._item(R, item)
            if it.submenu:
                title = it.title or appkit._menu(R, it.submenu).title
                if first and not title:
                    title = R.m.argv[0].replace("\\", "/").rsplit("/", 1)[-1]   # the application menu
                user32.AppendMenuW(bar, MF_POPUP, self._build_popup(it.submenu), title.replace("&", "&&"))
                first = False
        return bar

    def _build_popup(self, menu_obj):
        from .. import appkit

        R = self.R
        popup = user32.CreatePopupMenu()
        for item in appkit._menu(R, menu_obj).items:
            it = appkit._item(R, item)
            if it.separator:
                user32.AppendMenuW(popup, MF_SEPARATOR, 0, None)
            elif it.submenu:
                user32.AppendMenuW(popup, MF_POPUP, self._build_popup(it.submenu), it.title.replace("&", "&&"))
            else:
                mid = self.next_id
                self.next_id += 1
                self.menu_items[mid] = item
                label = it.title.replace("&", "&&") + (f"\tCtrl+{it.key.upper()}" if it.key else "")
                user32.AppendMenuW(popup, MF_STRING, mid, label)
        return popup

    def set_status_item(self, item) -> None:
        super().set_status_item(item)
        self.tray.update(item)

    def remove_status_item(self, item) -> None:
        super().remove_status_item(item)
        self.tray.remove(item)

    def show_status_menu(self, item, menu) -> None:
        from .. import appkit

        chosen = self.tray.pop_up(self._build_popup(menu))
        if chosen in self.menu_items:
            appkit.menu_activated(self.R, self.menu_items[chosen])

    def set_menu(self, menu) -> None:
        for hwnd in list(self.windows_by_hwnd):
            user32.SetMenu(hwnd, self._build_menubar(menu))
            user32.DrawMenuBar(hwnd)

    def message_box(self, message: str, info: str, buttons: List[str]) -> int:
        owner = next(iter(self.windows_by_hwnd), None)
        if len(buttons) >= 2:
            r = user32.MessageBoxW(owner, f"{message}\n\n{info}".strip(), "", 1)   # MB_OKCANCEL
            return 0 if r == 1 else 1
        user32.MessageBoxW(owner, f"{message}\n\n{info}".strip(), "", 0)
        return 0

    # ---------------------------------------------------------------- window procedure
    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            return self._handle(hwnd, msg, wparam, lparam)
        except BaseException as e:   # noqa: BLE001 - never unwind through Windows
            if self.error is None:
                self.error = e
            user32.PostQuitMessage(0)
            return 0

    def _handle(self, hwnd, msg, wparam, lparam):
        from .. import appkit

        R = self.R
        if hwnd == self.tray.hwnd and msg == self.tray.message:
            self.tray.on_message(wparam, lparam)
            return 0
        if msg == WM_PAINT and hwnd in self.views_by_hwnd:
            v = self.views_by_hwnd[hwnd]
            ps = PAINTSTRUCT()
            hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
            rc = W.RECT()
            user32.GetClientRect(hwnd, ctypes.byref(rc))
            mem = gdi32.CreateCompatibleDC(hdc)
            bmp = gdi32.CreateCompatibleBitmap(hdc, max(rc.right, 1), max(rc.bottom, 1))
            old = gdi32.SelectObject(mem, bmp)
            user32.FillRect(mem, ctypes.byref(rc), self.bg_brush)
            painter = GdiPainter(mem)
            try:
                appkit.paint_view(R, v, painter)
            finally:
                painter.close()
                gdi32.BitBlt(hdc, 0, 0, rc.right, rc.bottom, mem, 0, 0, SRCCOPY)
                gdi32.SelectObject(mem, old)
                gdi32.DeleteObject(bmp)
                gdi32.DeleteDC(mem)
                user32.EndPaint(hwnd, ctypes.byref(ps))
            return 0
        if msg == WM_ERASEBKGND and hwnd in self.views_by_hwnd:
            return 1
        if msg == WM_LBUTTONDOWN and hwnd in self.views_by_hwnd:
            appkit.mouse_event(R, self.views_by_hwnd[hwnd], "down", lparam & 0xFFFF, (lparam >> 16) & 0xFFFF)
            return 0
        if msg == WM_LBUTTONUP and hwnd in self.views_by_hwnd:
            appkit.mouse_event(R, self.views_by_hwnd[hwnd], "up", lparam & 0xFFFF, (lparam >> 16) & 0xFFFF)
            return 0
        if msg == WM_COMMAND:
            cid, code = wparam & 0xFFFF, (wparam >> 16) & 0xFFFF
            if lparam == 0 and cid in self.menu_items:
                appkit.menu_activated(R, self.menu_items[cid])
                return 0
            v = self.controls_by_id.get(cid)
            if v is not None and code == 0 and v.kind == "button":    # BN_CLICKED
                appkit.activate_control(R, v)
            elif v is not None and code == CBN_SELCHANGE and v.kind == "popup":
                index = user32.SendMessageW(v.native, CB_GETCURSEL, 0, 0)
                appkit.popup_select(R, v, index if index < 0x80000000 else -1, send_action=True)
            elif v is not None and code == 0 and v.kind == "checkbox":
                v.state = 1 if user32.SendMessageW(v.native, BM_GETCHECK, 0, 0) else 0   # it toggled itself
                if v.action:
                    appkit.perform_action(R, v.action, v.target, v.obj)
            return 0
            return 0
        if msg == WM_CTLCOLORSTATIC:
            gdi32.SetBkMode(wparam, TRANSPARENT)
            v = next((x for x in self.controls_by_id.values() if x.native == lparam), None)
            if v is not None and v.text_color:
                gdi32.SetTextColor(wparam, _rgb(v.text_color))
            return self.bg_brush
        if msg == WM_CLOSE and hwnd in self.windows_by_hwnd:
            w = self.windows_by_hwnd[hwnd]
            if appkit.window_should_close(R, w.obj):
                appkit.close_window(R, w.obj)
            return 0
        if msg == WM_SIZE and hwnd in self.windows_by_hwnd:
            w = self.windows_by_hwnd[hwnd]
            cw, ch = lparam & 0xFFFF, (lparam >> 16) & 0xFFFF
            if cw and ch and w.content:
                from ..autolayout import layout_window

                w.frame = (w.frame[0], w.frame[1], float(cw), float(ch))
                appkit.view(R, w.content).frame = (0.0, 0.0, float(cw), float(ch))
                layout_window(R, w)
                self.update_view(w, appkit.view(R, w.content), layout=True)
            return 0
        if msg == WM_DESTROY and hwnd in self.windows_by_hwnd:
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    # ---------------------------------------------------------------- loop
    def after(self, seconds: float, fn: Callable[[], None]):
        # a thread timer: Windows picks the id, which comes back as WM_TIMER's wParam
        tid = user32.SetTimer(None, 0, max(1, int(seconds * 1000)), None)
        self.timers[tid] = fn
        return tid

    def cancel(self, handle) -> None:
        self.timers.pop(handle, None)
        user32.KillTimer(None, handle)

    def run(self, until: Optional[float] = None) -> None:
        self.start_script()
        self.loop_depth += 1
        msg = W.MSG()
        try:
            while not self.quitting:
                if until is not None:
                    if time.time() >= until:
                        break
                    if not user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):   # PM_REMOVE
                        time.sleep(0.005)
                        continue
                elif user32.GetMessageW(ctypes.byref(msg), None, 0, 0) <= 0:
                    break
                if msg.message == WM_TIMER and not msg.hWnd:
                    fn = self.timers.pop(msg.wParam, None)
                    user32.KillTimer(None, msg.wParam)
                    if fn is not None:
                        try:
                            fn()
                        except BaseException as e:   # noqa: BLE001
                            self.error = e
                            break
                    continue
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
                if self.error is not None:
                    break
        finally:
            self.loop_depth -= 1
        if self.error is not None:
            err, self.error = self.error, None
            raise err

    def quit(self) -> None:
        self.quitting = True
        self.tray.remove_all()          # icons outlive their process in the notification area otherwise
        user32.PostQuitMessage(0)

    # ---------------------------------------------------------------- automation
    def click(self, v) -> None:
        if v.native is not None:
            user32.SendMessageW(v.native, BM_CLICK, 0, 0)   # the real control clicks itself
        else:
            super().click(v)

    def type_text(self, v, text: str) -> None:
        v.text = text
        if v.native is not None:
            user32.SetWindowTextW(v.native, text)

    def measure_text(self, text, font):
        hdc = user32.GetDC(None)
        old = gdi32.SelectObject(hdc, _font(*font))
        try:
            w = h = 0
            for line in (text or " ").split("\n"):
                sz = W.SIZE()
                gdi32.GetTextExtentPoint32W(hdc, line or " ", len(line or " "), ctypes.byref(sz))
                w, h = max(w, sz.cx), h + sz.cy
            return float(w), float(h)
        finally:
            gdi32.SelectObject(hdc, old)
            user32.ReleaseDC(None, hdc)

    def dump(self) -> None:
        """The model's frames, and where each native control really is (client coordinates)."""
        from .. import appkit, appkit_extras

        for item in self.status_items:
            sys.stderr.write(f"status item {appkit_extras.status_item_summary(self.R, item)}"
                             f"{' (tray icon)' if item in self.tray.icons else ''}\n")
        for w in self.windows():
            sys.stderr.write(f"window {w.title!r} visible={w.visible} frame={w.frame}\n")
            if not w.content:
                continue
            for v in self.walk(w.content):
                native = ""
                if v.native is not None and w.native is not None:
                    rc = W.RECT()
                    user32.GetWindowRect(v.native, ctypes.byref(rc))
                    user32.MapWindowPoints(None, w.native, ctypes.byref(rc), 2)
                    native = f" native=({rc.left}, {rc.top})"
                sys.stderr.write(f"  {v.kind:8} {appkit.window_rect(self.R, v)} {v.text!r}{native}\n")

    def screenshot(self, w, path: str) -> None:
        if w.native is None:
            return
        rc = W.RECT()
        user32.GetWindowRect(w.native, ctypes.byref(rc))
        width, height = rc.right - rc.left, rc.bottom - rc.top
        user32.SetForegroundWindow(w.native)
        user32.UpdateWindow(w.native)
        screen = user32.GetDC(None)
        mem = gdi32.CreateCompatibleDC(screen)
        bmp = gdi32.CreateCompatibleBitmap(screen, width, height)
        old = gdi32.SelectObject(mem, bmp)
        # copy what is on screen (the window is in front); PrintWindow misses child controls on
        # some systems, so it is only the fallback
        if not gdi32.BitBlt(mem, 0, 0, width, height, screen, rc.left, rc.top, SRCCOPY):
            user32.PrintWindow(w.native, mem, PW_RENDERFULLCONTENT)
        bih = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(width * height * 4)
        gdi32.GetDIBits(mem, bmp, 0, height, buf, ctypes.byref(bih), 0)
        gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, screen)
        write_png(path, width, height, buf.raw)
        sys.stderr.write(f"[gui] saved {path}\n")


def write_png(path: str, width: int, height: int, bgra: bytes) -> None:
    """A PNG from 32-bit BGRA rows (no external libraries)."""
    import os

    rows = bytearray()
    for y in range(height):
        row = bgra[y * width * 4:(y + 1) * width * 4]
        rows.append(0)
        for x in range(0, len(row), 4):
            rows += bytes((row[x + 2], row[x + 1], row[x]))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                 + chunk(b"IDAT", zlib.compress(bytes(rows), 6)) + chunk(b"IEND", b""))
