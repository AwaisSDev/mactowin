"""The Windows backend: AppKit windows become native Win32 windows.

NSWindow -> a top-level window (caption buttons from the style mask), push buttons and checkboxes ->
BUTTON, editable NSTextField -> EDIT, NSPopUpButton -> COMBOBOX, NSMenu -> the window's menu bar,
NSTimer -> SetTimer, NSAlert -> MessageBox. Everything else in a window (labels, images, tables, text
views, the program's own views and their -drawRect:) is painted with GDI into the window itself, back to
front, by the same code the offscreen backend uses (gui/draw.py); the mouse finds those views with
-hitTest:, as on macOS.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as W
import functools
import math
import os
import struct
import sys
import time
import zlib
from contextlib import contextmanager
from typing import Callable, Dict, List, Optional

from ..exceptions import guarded
from ..graphics import outline
from . import Backend, fontchoice
from .draw import Shapes, pixels

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32")
kernel32 = ctypes.WinDLL("kernel32")

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
TIMERPROC = ctypes.WINFUNCTYPE(None, W.HWND, W.UINT, ctypes.c_size_t, W.DWORD)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", W.UINT), ("style", W.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", W.HINSTANCE), ("hIcon", W.HICON),
                ("hCursor", W.HANDLE), ("hbrBackground", W.HBRUSH), ("lpszMenuName", W.LPCWSTR),
                ("lpszClassName", W.LPCWSTR), ("hIconSm", W.HICON)]


class OPENFILENAMEW(ctypes.Structure):
    _fields_ = [("lStructSize", W.DWORD), ("hwndOwner", W.HWND), ("hInstance", W.HINSTANCE),
                ("lpstrFilter", ctypes.c_void_p), ("lpstrCustomFilter", ctypes.c_void_p), ("nMaxCustFilter", W.DWORD),
                ("nFilterIndex", W.DWORD), ("lpstrFile", ctypes.c_void_p), ("nMaxFile", W.DWORD),
                ("lpstrFileTitle", ctypes.c_void_p), ("nMaxFileTitle", W.DWORD), ("lpstrInitialDir", W.LPCWSTR),
                ("lpstrTitle", W.LPCWSTR), ("Flags", W.DWORD), ("nFileOffset", W.WORD), ("nFileExtension", W.WORD),
                ("lpstrDefExt", W.LPCWSTR), ("lCustData", W.LPARAM), ("lpfnHook", ctypes.c_void_p),
                ("lpTemplateName", W.LPCWSTR), ("pvReserved", ctypes.c_void_p), ("dwReserved", W.DWORD),
                ("FlagsEx", W.DWORD)]


class BROWSEINFOW(ctypes.Structure):
    _fields_ = [("hwndOwner", W.HWND), ("pidlRoot", ctypes.c_void_p), ("pszDisplayName", ctypes.c_void_p),
                ("lpszTitle", W.LPCWSTR), ("ulFlags", W.UINT), ("lpfn", ctypes.c_void_p), ("lParam", W.LPARAM),
                ("iImage", ctypes.c_int)]


class TEXTMETRICW(ctypes.Structure):
    _fields_ = [(n, W.LONG) for n in ("tmHeight", "tmAscent", "tmDescent", "tmInternalLeading", "tmExternalLeading",
                                      "tmAveCharWidth", "tmMaxCharWidth", "tmWeight", "tmOverhang", "tmDigitizedAspectX",
                                      "tmDigitizedAspectY")] + [
        (n, W.WCHAR) for n in ("tmFirstChar", "tmLastChar", "tmDefaultChar", "tmBreakChar")] + [
        (n, W.BYTE) for n in ("tmItalic", "tmUnderlined", "tmStruckOut", "tmPitchAndFamily", "tmCharSet")]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [("hdc", W.HDC), ("fErase", W.BOOL), ("rcPaint", W.RECT), ("fRestore", W.BOOL),
                ("fIncUpdate", W.BOOL), ("rgbReserved", ctypes.c_byte * 32)]


class TOOLINFOW(ctypes.Structure):
    _fields_ = [("cbSize", W.UINT), ("uFlags", W.UINT), ("hwnd", W.HWND), ("uId", ctypes.c_size_t), ("rect", W.RECT),
                ("hinst", W.HINSTANCE), ("lpszText", ctypes.c_void_p), ("lParam", W.LPARAM)]


class TRACKMOUSEEVENT(ctypes.Structure):
    _fields_ = [("cbSize", W.DWORD), ("dwFlags", W.DWORD), ("hwndTrack", W.HWND), ("dwHoverTime", W.DWORD)]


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
_sig(user32.GetQueueStatus, W.DWORD, W.UINT)
_sig(user32.GetMessageW, W.BOOL, ctypes.POINTER(W.MSG), W.HWND, W.UINT, W.UINT)
_sig(user32.PeekMessageW, W.BOOL, ctypes.POINTER(W.MSG), W.HWND, W.UINT, W.UINT, W.UINT)
_sig(user32.TranslateMessage, W.BOOL, ctypes.POINTER(W.MSG))
_sig(user32.DispatchMessageW, LRESULT, ctypes.POINTER(W.MSG))
_sig(user32.SetTimer, ctypes.c_size_t, W.HWND, ctypes.c_size_t, W.UINT, TIMERPROC)
_sig(user32.RegisterHotKey, W.BOOL, W.HWND, ctypes.c_int, W.UINT, W.UINT)
_sig(user32.UnregisterHotKey, W.BOOL, W.HWND, ctypes.c_int)
_sig(user32.VkKeyScanW, ctypes.c_short, W.WCHAR)
_sig(user32.GetAsyncKeyState, ctypes.c_short, ctypes.c_int)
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
_sig(user32.SetWindowPos, W.BOOL, W.HWND, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.UINT)
_sig(user32.GetSystemMetrics, ctypes.c_int, ctypes.c_int)
_sig(user32.LoadCursorW, W.HANDLE, W.HINSTANCE, W.LPVOID)
_sig(user32.SetCursor, W.HANDLE, W.HANDLE)
_sig(user32.TrackMouseEvent, W.BOOL, ctypes.POINTER(TRACKMOUSEEVENT))
_sig(user32.GetCursorPos, W.BOOL, ctypes.POINTER(W.POINT))
_sig(user32.PostQuitMessage, None, ctypes.c_int)
_sig(gdi32.CreateSolidBrush, W.HBRUSH, W.COLORREF)
_sig(gdi32.SelectObject, W.HGDIOBJ, W.HDC, W.HGDIOBJ)
_sig(gdi32.DeleteObject, W.BOOL, W.HGDIOBJ)
_sig(gdi32.GetStockObject, W.HGDIOBJ, ctypes.c_int)
_sig(gdi32.Polygon, W.BOOL, W.HDC, ctypes.POINTER(W.POINT), ctypes.c_int)
_sig(gdi32.SetTextColor, W.COLORREF, W.HDC, W.COLORREF)
_sig(gdi32.SetBkMode, ctypes.c_int, W.HDC, ctypes.c_int)
_sig(gdi32.SetTextAlign, W.UINT, W.HDC, W.UINT)
_sig(user32.GetActiveWindow, W.HWND)
_sig(gdi32.SetBkColor, W.COLORREF, W.HDC, W.COLORREF)
_sig(gdi32.TextOutW, W.BOOL, W.HDC, ctypes.c_int, ctypes.c_int, W.LPCWSTR, ctypes.c_int)
_sig(gdi32.AddFontMemResourceEx, W.HANDLE, ctypes.c_char_p, W.DWORD, ctypes.c_void_p, ctypes.POINTER(W.DWORD))
_sig(gdi32.CreateFontW, W.HFONT, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.DWORD,
     W.DWORD, W.DWORD, W.DWORD, W.DWORD, W.DWORD, W.DWORD, W.DWORD, W.LPCWSTR)
_sig(gdi32.EnumFontFamiliesW, ctypes.c_int, W.HDC, W.LPCWSTR, ctypes.c_void_p, W.LPARAM)
_sig(gdi32.CreateCompatibleDC, W.HDC, W.HDC)
_sig(gdi32.CreateCompatibleBitmap, W.HBITMAP, W.HDC, ctypes.c_int, ctypes.c_int)
_sig(gdi32.BitBlt, W.BOOL, W.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.HDC, ctypes.c_int,
     ctypes.c_int, W.DWORD)
_sig(gdi32.DeleteDC, W.BOOL, W.HDC)
_sig(gdi32.GetDIBits, ctypes.c_int, W.HDC, W.HBITMAP, W.UINT, W.UINT, W.LPVOID, ctypes.c_void_p, W.UINT)
_sig(gdi32.SaveDC, ctypes.c_int, W.HDC)
_sig(gdi32.RestoreDC, W.BOOL, W.HDC, ctypes.c_int)
_sig(gdi32.IntersectClipRect, ctypes.c_int, W.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int)
_sig(gdi32.BeginPath, W.BOOL, W.HDC)
_sig(gdi32.EndPath, W.BOOL, W.HDC)
_sig(gdi32.SetPolyFillMode, ctypes.c_int, W.HDC, ctypes.c_int)
_sig(gdi32.SelectClipPath, W.BOOL, W.HDC, ctypes.c_int)
_sig(gdi32.CreateRectRgn, W.HRGN, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int)
_sig(user32.SetWindowRgn, ctypes.c_int, W.HWND, W.HRGN, W.BOOL)
_sig(user32.SetCapture, W.HWND, W.HWND)
_sig(user32.ReleaseCapture, W.BOOL)
_sig(user32.GetMenuItemCount, ctypes.c_int, W.HMENU)
_sig(user32.DeleteMenu, W.BOOL, W.HMENU, W.UINT, W.UINT)
_sig(user32.SetFocus, W.HWND, W.HWND)
_sig(user32.GetFocus, W.HWND)
_sig(user32.GetKeyState, ctypes.c_short, ctypes.c_int)
_sig(user32.ScreenToClient, W.BOOL, W.HWND, ctypes.POINTER(W.POINT))
_sig(user32.IsIconic, W.BOOL, W.HWND)
_sig(gdi32.GetTextMetricsW, W.BOOL, W.HDC, ctypes.POINTER(TEXTMETRICW))
_sig(gdi32.GetTextFaceW, ctypes.c_int, W.HDC, ctypes.c_int, W.LPWSTR)
_sig(gdi32.GetFontData, W.DWORD, W.HDC, W.DWORD, W.DWORD, ctypes.c_void_p, W.DWORD)
_sig(user32.ClientToScreen, W.BOOL, W.HWND, ctypes.POINTER(W.POINT))
_sig(kernel32.GetModuleHandleW, W.HMODULE, W.LPCWSTR)
_sig(gdi32.CreateDIBSection, W.HBITMAP, W.HDC, ctypes.c_void_p, W.UINT, ctypes.POINTER(ctypes.c_void_p), W.HANDLE,
     W.DWORD)


shell32 = ctypes.WinDLL("shell32")
_sig(shell32.DragAcceptFiles, None, W.HWND, W.BOOL)
_sig(shell32.DragQueryFileW, W.UINT, W.HANDLE, W.UINT, W.LPWSTR, W.UINT)
_sig(shell32.DragQueryPoint, W.BOOL, W.HANDLE, ctypes.POINTER(W.POINT))
_sig(shell32.DragFinish, None, W.HANDLE)
WM_DROPFILES = 0x233
WM_DESTROY, WM_SIZE, WM_PAINT, WM_CLOSE, WM_ERASEBKGND = 0x2, 0x5, 0xF, 0x10, 0x14
WM_COMMAND, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_MOUSEMOVE = 0x111, 0x201, 0x202, 0x200
WM_RBUTTONDOWN, WM_RBUTTONUP, WM_MOUSEWHEEL, WM_MOUSEHWHEEL = 0x204, 0x205, 0x20A, 0x20E
WM_KEYDOWN, WM_KEYUP, WM_CHAR, WM_SYSKEYDOWN, WM_MOVE, WM_ACTIVATE = 0x100, 0x101, 0x102, 0x104, 0x3, 0x6
WM_CTLCOLORSTATIC, WM_SETFONT, WM_USER, WM_SETFOCUS = 0x138, 0x30, 0x400, 0x7
WS_OVERLAPPED, WS_CAPTION, WS_SYSMENU, WS_THICKFRAME = 0x0, 0xC00000, 0x80000, 0x40000
WS_MINIMIZEBOX, WS_MAXIMIZEBOX, WS_CHILD, WS_VISIBLE, WS_BORDER, WS_TABSTOP = (0x20000, 0x10000, 0x40000000,
                                                                              0x10000000, 0x800000, 0x10000)
WS_CLIPCHILDREN, WS_POPUP = 0x2000000, 0x80000000
WM_SOON = 0x8000 + 77                                    # (WM_APP and more: one's own)
EN_SETFOCUS, EN_CHANGE, EM_GETSEL, EM_SETSEL, EM_SETCUEBANNER = 0x100, 0x300, 0xB0, 0xB1, 0x1501
BS_PUSHBUTTON, BS_AUTOCHECKBOX, BM_CLICK, BM_GETCHECK, BM_SETCHECK = 0, 3, 0xF5, 0xF0, 0xF1
SS_LEFT, ES_AUTOHSCROLL, ES_PASSWORD = 0, 0x80, 0x20
MF_STRING, MF_POPUP, MF_SEPARATOR, MF_CHECKED, MF_GRAYED, MF_BYPOSITION = 0, 0x10, 0x800, 0x8, 0x1, 0x400
WM_INITMENUPOPUP, WM_SETCURSOR, WM_MOUSELEAVE = 0x117, 0x20, 0x2A3
CS_HREDRAW, CS_VREDRAW = 2, 1
SRCCOPY, PW_RENDERFULLCONTENT = 0xCC0020, 2
TRANSPARENT = 1
BG_RGB = (236, 236, 236)

# virtual keys -> the names appkit_events.KEYS uses
VK = {0x0D: "return", 0x09: "tab", 0x08: "delete", 0x1B: "escape", 0x2E: "forwarddelete", 0x24: "home", 0x23: "end",
      0x21: "pageup", 0x22: "pagedown", 0x25: "left", 0x26: "up", 0x27: "right", 0x28: "down",
      **{0x70 + i: f"f{i + 1}" for i in range(12)}}


def _send_text(hwnd, message: int, wparam: int, text: str) -> int:
    """A message whose second value is a text."""
    room = ctypes.create_unicode_buffer(text)
    return user32.SendMessageW(hwnd, message, wparam, ctypes.addressof(room))


def hot_key(code: int, modifiers: int):
    """(MOD_ flags, virtual key) of Windows for a Mac key code with Carbon's modifiers; None: no such key here.
    The modifiers are those of the menus: Ctrl for Command, Alt for Option, the Windows key for Control."""
    from ..appkit_events import _LETTERS, KEYS

    names = {c: n for n, (c, _ch) in KEYS.items()}
    keys = {n: vk for vk, n in VK.items()}
    if code == 49:
        vk = 0x20
    elif code in names:
        vk = keys.get(names[code], 0)
    else:
        ch = next((n for n, c in _LETTERS.items() if c == code), "")
        vk = user32.VkKeyScanW(ch) & 0xFF if ch else 0
    if vk in (0, 0xFF):
        return None
    return sum(m for bit, m in ((0x800, 1), (0x100, 2), (0x200, 4), (0x1000, 8)) if modifiers & bit), vk


def _rgb(c, over=BG_RGB) -> int:
    r, g, b, a = (list(c) + [1.0] * 4)[:4]
    a = max(0.0, min(1.0, a))
    rr, gg, bb = (int((v * a + o / 255 * (1 - a)) * 255 + .5) for v, o in zip((r, g, b), over))
    return rr | (gg << 8) | (bb << 16)


class _PointF(ctypes.Structure):
    _fields_ = [("x", ctypes.c_float), ("y", ctypes.c_float)]


class _GdiPlus:
    """The parts of GDI+ that draw smooth shapes and images, started when first needed."""

    ARGB = 0x26200A                                             # PixelFormat32bppARGB
    SMOOTH, HALF_PIXEL, PIXEL = 4, 4, 2

    def __init__(self):
        self.dll = ctypes.WinDLL("gdiplus")
        P, I, U = ctypes.c_void_p, ctypes.c_int, ctypes.c_uint
        for name, *args in (
                ("GdipCreateFromHDC", W.HDC, P), ("GdipDeleteGraphics", P), ("GdipSetSmoothingMode", P, I),
                ("GdipSetPixelOffsetMode", P, I), ("GdipSetInterpolationMode", P, I),
                ("GdipCreatePath", I, P), ("GdipDeletePath", P), ("GdipAddPathPolygon", P, P, I),
                ("GdipCreateSolidFill", U, P), ("GdipDeleteBrush", P), ("GdipFillPath", P, P, P),
                ("GdipFillRectangleI", P, P, I, I, I, I), ("GdipCreateBitmapFromScan0", I, I, I, I, P, P), ("GdipDisposeImage", P),
                ("GdipCreateImageAttributes", P), ("GdipDisposeImageAttributes", P),
                ("GdipSetImageAttributesWrapMode", P, I, U, I),
                ("GdipSetImageAttributesColorMatrix", P, I, I, P, P, I),
                ("GdipDrawImageRectRectI", P, P, I, I, I, I, I, I, I, I, I, P, P, P)):
            _sig(getattr(self.dll, name), I, *args)

        class StartupInput(ctypes.Structure):
            _fields_ = [("GdiplusVersion", ctypes.c_uint32), ("DebugEventCallback", P),
                        ("SuppressBackgroundThread", W.BOOL), ("SuppressExternalCodecs", W.BOOL)]
        self.token = ctypes.c_size_t()
        self.dll.GdiplusStartup(ctypes.byref(self.token), ctypes.byref(StartupInput(1, None, False, False)), None)

    def make(self, name, *args):
        out = ctypes.c_void_p()
        getattr(self.dll, name)(*args, ctypes.byref(out))
        return out

    @contextmanager
    def graphics(self, hdc):
        g = self.make("GdipCreateFromHDC", hdc)
        self.dll.GdipSetSmoothingMode(g, self.SMOOTH)
        self.dll.GdipSetPixelOffsetMode(g, self.HALF_PIXEL)     # (0, 0) is the corner of a pixel, as in Quartz
        try:
            yield g
        finally:
            self.dll.GdipDeleteGraphics(g)


_gdiplus: List[_GdiPlus] = []


def gdiplus() -> _GdiPlus:
    if not _gdiplus:
        _gdiplus.append(_GdiPlus())
    return _gdiplus[0]


def _argb(c) -> int:
    r, g, b, a = (int(max(0.0, min(1.0, v)) * 255 + 0.5) for v in (list(c) + [1.0] * 4)[:4])
    return a << 24 | r << 16 | g << 8 | b


class GdiPainter(Shapes):
    """Rects and text through GDI, everything with curves, slopes or transparency through GDI+."""

    can_mix = False                                              # (its pixels do not know what is a view's own)

    def __init__(self, hdc):
        self.hdc = hdc
        self.objects = []
        self.ox = self.oy = 0.0
        self.saved = []

    # ---------------------------------------------------------------- clipping
    def push(self, x, y, clip=None):
        """Move the origin to (x, y); draw only inside clip until pop()."""
        self.save()
        if clip is not None:
            self.clip_rect(clip)
        self.saved.append((self.ox, self.oy))
        self.ox, self.oy = self.ox + x, self.oy + y

    def pop(self):
        self.ox, self.oy = self.saved.pop()
        self.restore()

    def save(self):
        gdi32.SaveDC(self.hdc)

    def restore(self):
        gdi32.RestoreDC(self.hdc, -1)

    def clip_rect(self, r):
        gdi32.IntersectClipRect(self.hdc, *self._box(r))

    def clip_path(self, contours, even_odd=False):
        gdi32.BeginPath(self.hdc)
        for pts in contours:
            arr = (W.POINT * len(pts))(*[W.POINT(int(round(self.ox + x)), int(round(self.oy + y))) for x, y in pts])
            gdi32.Polygon(self.hdc, arr, len(pts))
        gdi32.EndPath(self.hdc)
        if not contours:
            gdi32.IntersectClipRect(self.hdc, 0, 0, 0, 0)
            return
        gdi32.SetPolyFillMode(self.hdc, 1 if even_odd else 2)
        gdi32.SelectClipPath(self.hdc, 1)                       # RGN_AND

    # ---------------------------------------------------------------- shapes
    def _brush(self, color):
        b = gdi32.CreateSolidBrush(_rgb(color))
        self.objects.append(b)
        return b

    def _box(self, r):
        x, y, w, h = r
        x, y = self.ox + x, self.oy + y
        return math.floor(x + 0.5), math.floor(y + 0.5), math.floor(x + w + 0.5), math.floor(y + h + 0.5)

    def fill_rect(self, r, color):
        if r[2] <= 0 or r[3] <= 0:
            return
        (x0, x1), (y0, y1) = pixels(self.ox + r[0], r[2]), pixels(self.oy + r[1], r[3])
        if len(color) < 4 or color[3] >= 0.999:
            user32.FillRect(self.hdc, ctypes.byref(W.RECT(x0, y0, x1, y1)), self._brush(color))
        elif color[3] > 0:
            plus = gdiplus()
            brush = plus.make("GdipCreateSolidFill", _argb(color))
            with plus.graphics(self.hdc) as g:
                plus.dll.GdipFillRectangleI(g, brush, x0, y0, x1 - x0, y1 - y0)
            plus.dll.GdipDeleteBrush(brush)

    def clear_rect(self, r):
        pass                                                    # a window has nothing behind it to show

    def fill_path(self, contours, color, even_odd=False):
        plus = gdiplus()
        path = plus.make("GdipCreatePath", 0 if even_odd else 1)
        for pts in contours:
            if len(pts) > 2:
                arr = (_PointF * len(pts))(*[_PointF(self.ox + x, self.oy + y) for x, y in pts])
                plus.dll.GdipAddPathPolygon(path, arr, len(pts))
        brush = plus.make("GdipCreateSolidFill", _argb(color))
        with plus.graphics(self.hdc) as g:
            plus.dll.GdipFillPath(g, brush, path)
        plus.dll.GdipDeleteBrush(brush)
        plus.dll.GdipDeletePath(path)

    def stroke_path(self, contours, color, width, cap=0, join=0, miter=10.0):
        self.fill_path(outline(contours, width, cap, join, miter), color)

    # ---------------------------------------------------------------- text and images
    def text(self, x, y, s, size, bold, color):
        # (where the letters of Apple's system font stand in their line; Windows' has more room above them)
        self.text_on(x, y + 0.97 * size, s, size, bold, color)

    def text_on(self, x, baseline, s, size, bold, color):
        """Text standing on a baseline, whatever the font's ascent."""
        gdi32.SetBkMode(self.hdc, TRANSPARENT)
        gdi32.SetTextColor(self.hdc, _rgb(color))
        before = gdi32.SetTextAlign(self.hdc, 24)                   # TA_BASELINE
        parts = _parts(s, size, bold)
        for part, font in parts:
            gdi32.SelectObject(self.hdc, font)
            units = len(part.encode("utf-16-le")) // 2
            gdi32.TextOutW(self.hdc, math.floor(self.ox + x + 0.5), math.floor(self.oy + baseline + 0.5), part, units)
            if len(parts) > 1:
                sz = W.SIZE()
                gdi32.GetTextExtentPoint32W(self.hdc, part, units, ctypes.byref(sz))
                x += sz.cx
        gdi32.SetTextAlign(self.hdc, before)

    def image(self, r, width, height, rgba, alpha=1.0):
        """Draw RGBA pixels (straight alpha, top row first) scaled into rect r."""
        x0, y0, x1, y1 = self._box(r)
        if x1 <= x0 or y1 <= y0 or not width or not height or alpha <= 0:
            return
        data = bytearray(rgba)
        data[0::4], data[2::4] = data[2::4], data[0::4]             # GDI+ wants blue first
        bits = (ctypes.c_ubyte * len(data)).from_buffer(data)
        plus = gdiplus()
        bitmap = plus.make("GdipCreateBitmapFromScan0", width, height, width * 4, plus.ARGB, bits)
        how = plus.make("GdipCreateImageAttributes")
        plus.dll.GdipSetImageAttributesWrapMode(how, 3, 0, 0)       # edges blend with themselves, not with nothing
        if alpha < 1.0:
            matrix = (ctypes.c_float * 25)(*[1.0 if i % 6 == 0 else 0.0 for i in range(25)])
            matrix[18] = alpha
            plus.dll.GdipSetImageAttributesColorMatrix(how, 0, 1, matrix, None, 0)
        with plus.graphics(self.hdc) as g:
            plus.dll.GdipSetInterpolationMode(g, 5 if (x1 - x0, y1 - y0) == (width, height) else 7)
            plus.dll.GdipDrawImageRectRectI(g, bitmap, x0, y0, x1 - x0, y1 - y0, 0, 0, width, height, plus.PIXEL,
                                            how, None, None)
        plus.dll.GdipDisposeImageAttributes(how)
        plus.dll.GdipDisposeImage(bitmap)

    def close(self):
        for o in self.objects:
            gdi32.DeleteObject(o)


_FONTS: Dict[tuple, int] = {}


_FONT_FILES: Dict[tuple, bytes] = {}


def _font(size: float, bold):
    """The GDI font for a size and a face (see fonts.py)."""
    key = (round(size, 1), bold)
    f = _FONTS.get(key)
    if f is None:
        own = getattr(bold, "own", None)
        if own is not None:                                  # (a face of the program's: GDI knows it by the family's name for Windows)
            f = _FONTS[key] = gdi32.CreateFontW(-int(round(size)), 0, 0, 0, max(own.weight, 700) if bold else own.weight,
                                                int(getattr(bold, "italic", False)), 0, 0, 1, 0, 0, 5, 0, own.gdi[:31])
            return f
        name, scale = fontchoice.on_windows(bold)
        mono, serif = getattr(bold, "mono", False), getattr(bold, "serif", False)
        kind = 0x31 if mono else 0x12 if serif else 0            # what to look for when the font is missing
        f = gdi32.CreateFontW(-int(round(size * scale)), 0, 0, 0, 700 if bold else 400,
                              int(getattr(bold, "italic", False)), 0, 0, 1, 0, 0, 5, kind, name)
        _FONTS[key] = f
    return f


@functools.lru_cache(maxsize=256)
def _line(font: int) -> int:
    """How high a line of a GDI font is."""
    hdc = user32.GetDC(None)
    old = gdi32.SelectObject(hdc, font)
    tm = TEXTMETRICW()
    gdi32.GetTextMetricsW(hdc, ctypes.byref(tm))
    gdi32.SelectObject(hdc, old)
    user32.ReleaseDC(None, hdc)
    return tm.tmHeight


def _parts(s: str, size: float, face) -> list:
    """(part of a text, its font): another one for the characters that the font has not."""
    font = _font(size, face)
    if fontchoice.plain(s) or getattr(face, "own", None) is not None:
        return [(s, font)]
    file, scale = fontchoice.file_on_windows(face)
    found = fontchoice.pieces(s, fontchoice._find(file))
    return [(part, font if which < 0 else _other_font(which, int(round(size * scale)))) for part, which in found]


@functools.lru_cache(maxsize=256)
def _other_font(which: int, pixels: int) -> int:
    return gdi32.CreateFontW(-pixels, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, fontchoice.OTHERS[which][0])


class _TaskButton(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("id", ctypes.c_int), ("text", W.LPCWSTR)]


class _TaskDialog(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("size", W.UINT), ("owner", W.HWND), ("instance", W.HINSTANCE), ("flags", ctypes.c_int),
                ("common", ctypes.c_int), ("title", W.LPCWSTR), ("main_icon", ctypes.c_void_p), ("main", W.LPCWSTR),
                ("content", W.LPCWSTR), ("count", W.UINT), ("buttons", ctypes.POINTER(_TaskButton)), ("default", ctypes.c_int),
                ("radio_count", W.UINT), ("radios", ctypes.c_void_p), ("default_radio", ctypes.c_int),
                ("check", W.LPCWSTR), ("expanded", W.LPCWSTR), ("expanded_label", W.LPCWSTR), ("collapsed_label", W.LPCWSTR),
                ("footer_icon", ctypes.c_void_p), ("footer", W.LPCWSTR), ("callback", ctypes.c_void_p),
                ("data", ctypes.c_void_p), ("width", W.UINT)]


def _task_dialog(owner, message: str, info: str, buttons: List[str]) -> Optional[int]:
    """The index of the button pressed; None: this Windows (or its manifest) has no task dialogs."""
    try:
        show = ctypes.WinDLL("comctl32").TaskDialogIndirect
    except (AttributeError, OSError):
        return None
    given = (_TaskButton * len(buttons))(*[_TaskButton(100 + i, b.replace("&", "&&")) for i, b in enumerate(buttons)])
    d, pressed = _TaskDialog(), ctypes.c_int(0)
    d.size, d.owner, d.title, d.main, d.content = ctypes.sizeof(_TaskDialog), owner, "", message or None, info or None
    d.flags = 0x8 | 0x1000                                # may be cancelled; over its window
    d.count, d.buttons, d.default = len(buttons), given, 100
    if show(ctypes.byref(d), ctypes.byref(pressed), None, None) != 0:
        return None
    if pressed.value >= 100:
        return pressed.value - 100
    cancel = [i for i, b in enumerate(buttons) if b.lower() == "cancel"]
    return cancel[0] if cancel else len(buttons) - 1


class Win32Backend(Backend):
    def __init__(self, R):
        super().__init__(R)
        self.hinst = kernel32.GetModuleHandleW(None)
        self.proc = WNDPROC(self._wndproc)          # keep a reference: Windows calls it
        self.bg_brush = gdi32.CreateSolidBrush(_rgb((236 / 255, 236 / 255, 236 / 255, 1)))
        self.windows_by_hwnd: Dict[int, object] = {}
        self.views_by_hwnd: Dict[int, object] = {}
        self.controls_by_id: Dict[int, object] = {}
        self.menu_items: Dict[int, int] = {}        # command id -> NSMenuItem
        self.menu_ids: Dict[int, int] = {}          # and back
        self.popups: Dict[int, int] = {}            # HMENU -> NSMenu
        self.timers: Dict[int, Callable[[], None]] = {}
        self.soon: Dict[int, Callable[[], None]] = {}     # what is due at once, by number (the first ones have the highest)
        self.soon_number = 0
        self.due: Dict[int, float] = {}                             # when each timer is due
        self.next_id = 100
        self.quitting = False
        self.loop_depth = 0
        self.cursors: Dict[object, int] = {}
        self.tip_window = None
        cursor = user32.LoadCursorW(None, ctypes.c_void_p(32512))   # IDC_ARROW
        for name, style in (("MacLayerWindow", 0), ("MacLayerView", CS_HREDRAW | CS_VREDRAW)):
            wc = WNDCLASSEXW(ctypes.sizeof(WNDCLASSEXW), style, self.proc, 0, 0, self.hinst, None, cursor,
                             self.bg_brush if name == "MacLayerWindow" else None, None, name, None)
            user32.RegisterClassExW(ctypes.byref(wc))
        self.setting = False                        # filling a field in ourselves, not the user
        self.surrogate = ""                         # the first half of a character outside the BMP
        self.last_key = None
        from .win32_tray import Tray

        self.tray = Tray(self)

    # ---------------------------------------------------------------- windows
    def _style(self, w) -> int:
        if not w.style & 1:                          # borderless
            return WS_POPUP | WS_CLIPCHILDREN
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
        ch += w.bar                                      # the client area holds the toolbar and the content
        rc = W.RECT(0, 0, int(cw), int(ch))
        user32.AdjustWindowRectEx(ctypes.byref(rc), self._style(w), bool(has_menu), 0)
        ow, oh = rc.right - rc.left, rc.bottom - rc.top
        from ..screens import first, of_rect

        high = first().frame[3]
        top = int(high - (y + ch)) + rc.top
        if w.style & 1:                                  # its title bar stays within reach
            _fx, fy, _fw, fh = of_rect((x, y, cw, ch)).free
            top = max(int(high - fy - fh), top)
        return int(x) + rc.left, top, ow, oh

    def _moved(self, hwnd, w) -> None:
        """The user (or Windows) moved the window or changed its size: where its content is now."""
        from ..screens import first

        if user32.IsIconic(hwnd):
            return
        at, rc = W.POINT(0, 0), W.RECT()
        user32.ClientToScreen(hwnd, ctypes.byref(at))
        user32.GetClientRect(hwnd, ctypes.byref(rc))
        x, y = float(at.x), first().frame[3] - at.y - rc.bottom
        if abs(x - w.frame[0]) < 1 and abs(y - w.frame[1]) < 1:
            return                                       # (what the program asked for itself)
        w.frame = (x, y, w.frame[2], w.frame[3])
        if w.visible and not w.closed:
            from ..appkit_windows import notify

            notify(self.R, w.obj, "NSWindowDidMoveNotification", "windowDidMove:")

    def _create(self, w) -> None:
        from .. import appkit

        R = self.R
        st = appkit.app_state(R)
        from ..appkit_toolbar import layout_bar

        layout_bar(R, w)
        menu = self._build_menubar(st.main_menu) if st.main_menu else None
        x, y, ow, oh = self._outer(w, menu is not None)
        hwnd = user32.CreateWindowExW(0, "MacLayerWindow", w.title, self._style(w), x, y, ow, oh, None, menu,
                                      self.hinst, None)
        w.native = hwnd
        for which, icon in enumerate(self._app_icons()):
            user32.SendMessageW(hwnd, 0x80, which, icon)              # WM_SETICON: the small one, the large one
        self.windows_by_hwnd[hwnd] = w
        shell32.DragAcceptFiles(hwnd, True)
        for root in appkit.roots(w):
            for v in self.walk(root):
                self._create_view(w, v)

    def _app_icons(self) -> list:
        """The program's own icon, for title bars and the taskbar (where it does not count as one of Python's windows)."""
        if self.app_icons is None:
            self.app_icons = []
            try:
                from PIL import Image

                from .. import appkit_extras
                from ..foundation import info_plist
                from .win32_tray import icon_handle

                info = info_plist(self.R)
                shell32.SetCurrentProcessExplicitAppUserModelID(
                    W.LPCWSTR("MacLayer." + "".join(c for c in str(info.get("CFBundleIdentifier") or "program") if c.isalnum() or c in ".-")[:100]))
                found = appkit_extras.image_rgba(self.R, appkit_extras.named_image(self.R, "NSApplicationIcon"))
                if found is not None and (info.get("CFBundleIconFile") or info.get("CFBundleIconName")):
                    picture = Image.frombytes("RGBA", (found[0], found[1]), bytes(found[2]))
                    for metric in (49, 11):                               # SM_CXSMICON, SM_CXICON
                        size = max(16, user32.GetSystemMetrics(metric))
                        self.app_icons.append(icon_handle(picture.resize((size, size), Image.LANCZOS).tobytes(), size))
            except Exception as e:  # noqa: BLE001 - (a program can do without)
                sys.stderr.write(f"[maclayer] no icon for the windows: {e}\n")
        return self.app_icons

    app_icons: Optional[list] = None

    # ---------------------------------------------------------------- the pointer, tool tips
    SHAPES = {"arrow": 32512, "text": 32513, "hand": 32649, "grab": 32646, "sides": 32644, "updown": 32645, "cross": 32515, "no": 32648}
    shape: object = "arrow"

    def show_cursor(self, shape) -> None:
        self.shape = shape
        user32.SetCursor(self._cursor())

    def _cursor(self):
        """The HCURSOR of the shape that is wanted."""
        shape = self.shape
        if shape is None:
            return None
        made = self.cursors.get(shape)
        if made is None:
            if isinstance(shape, tuple):
                from ..appkit_cursor import picture
                from .win32_tray import cursor_handle

                found = picture(self.R, shape)
                made = cursor_handle(*found) if found is not None else None
            made = self.cursors[shape] = made or user32.LoadCursorW(None, ctypes.c_void_p(self.SHAPES.get(shape, 32512)))
        return made

    def _tip_window(self):
        if self.tip_window is None:
            ctypes.WinDLL("comctl32").InitCommonControls()
            self.tip_window = user32.CreateWindowExW(8, "tooltips_class32", None, WS_POPUP | 3, 0, 0, 0, 0, None, None, self.hinst, None)
            info = self._tip_info("")
            user32.SendMessageW(self.tip_window, WM_USER + 50, 0, ctypes.addressof(info))        # TTM_ADDTOOLW
            user32.SendMessageW(self.tip_window, WM_USER + 24, 0, 400)                           # TTM_SETMAXTIPWIDTH: more lines
        return self.tip_window

    def _tip_info(self, text: str):
        self.tip_text = ctypes.create_unicode_buffer(text)
        return TOOLINFOW(ctypes.sizeof(TOOLINFOW), 0xA0, None, 1, W.RECT(), None, ctypes.addressof(self.tip_text), 0)      # TTF_TRACK, _ABSOLUTE

    def show_tip(self, w, text: str) -> None:
        tip, at, info = self._tip_window(), W.POINT(), self._tip_info(text)
        user32.GetCursorPos(ctypes.byref(at))
        user32.SendMessageW(tip, WM_USER + 57, 0, ctypes.addressof(info))                        # TTM_UPDATETIPTEXTW
        user32.SendMessageW(tip, WM_USER + 18, 0, (at.y + 20 & 0xFFFF) << 16 | at.x + 4 & 0xFFFF)          # TTM_TRACKPOSITION
        user32.SendMessageW(tip, WM_USER + 17, 1, ctypes.addressof(info))                        # TTM_TRACKACTIVATE
        if w.native is not None:                          # (hear of it when the pointer leaves the window)
            track = TRACKMOUSEEVENT(ctypes.sizeof(TRACKMOUSEEVENT), 2, w.native, 0)
            user32.TrackMouseEvent(ctypes.byref(track))

    def hide_tip(self) -> None:
        if self.tip_window is not None:
            info = self._tip_info("")
            user32.SendMessageW(self.tip_window, WM_USER + 17, 0, ctypes.addressof(info))

    def _over_control(self, w, hwnd) -> None:
        """The pointer moves over one of Windows' own controls: it has a shape itself, but a tool tip may belong to it."""
        from ..appkit_cursor import rest

        v, at = self.views_by_hwnd.get(hwnd), W.POINT()
        if v is not None:
            user32.GetCursorPos(ctypes.byref(at))
            user32.ScreenToClient(w.native, ctypes.byref(at))
            rest(self.R, w, v.obj, (at.x, w.frame[3] - (at.y - w.bar)))

    def is_native(self, v) -> bool:
        """Whether Windows has a control for this view; maclayer draws the others."""
        if v.custom_draw or v.kind not in ("button", "checkbox", "field"):
            return False
        if v.kind == "field":                             # one without a bezel lies in a list: drawn
            from ..appkit_labels import frame_style

            return frame_style(self.R, v)[0]
        if v.kind == "button":
            if self.R.state.get(("attributed-title", v.obj)):          # (Windows' has one colour)
                return False
            from .. import appkit_extras
            from .draw import DISCLOSURE, HELP, ROUNDED_DISCLOSURE

            def bag(key, default):
                return appkit_extras.bag_value(self.R, v.obj, key, default)
            shows_image = self.R.state.get(("image", v.obj)) and bag("imagePosition", 2)
            if bag("bezelStyle", 1) in (HELP, DISCLOSURE, ROUNDED_DISCLOSURE):
                return False
            return not shows_image and not v.toggles and bag("bordered", 1) & 0xFF != 0 and \
                not bag("transparent", 0) & 0xFF and "\n" not in v.text and v.frame[3] <= 40
        return True

    def _create_view(self, w, v) -> None:
        from .. import appkit

        if v.native is not None or not self.is_native(v):
            return
        x, y, vw, vh = self._place(v)
        style = WS_CHILD | WS_TABSTOP | (0 if appkit.is_hidden(self.R, v) else WS_VISIBLE)
        cid = self.next_id
        self.next_id += 1
        make = {"button": (0, "BUTTON", v.text, BS_PUSHBUTTON), "checkbox": (0, "BUTTON", v.text, BS_AUTOCHECKBOX),
                "field": (0, "EDIT", v.text, ES_AUTOHSCROLL)}[v.kind]
        if v.kind == "field" and self.R.is_kind(v.obj, "NSSecureTextField"):
            style |= ES_PASSWORD
        hwnd = user32.CreateWindowExW(make[0], make[1], make[2], style | make[3], x, y, vw, vh, w.native, cid,
                                      self.hinst, None)
        v.native = hwnd
        self.controls_by_id[cid] = v
        self.views_by_hwnd[hwnd] = v
        if v.kind == "checkbox":
            user32.SendMessageW(hwnd, BM_SETCHECK, 1 if v.state else 0, 0)
        elif v.kind == "field":
            from ..appkit_fields import field_session, placeholder

            _send_text(hwnd, EM_SETCUEBANNER, 1, placeholder(self.R, v))
            s = field_session(self.R, v.obj)
            if s is not None:                    # already being edited before the window showed
                self.select_text(v, s.anchor, s.head)
        user32.SendMessageW(hwnd, WM_SETFONT, _font(*v.font), 1)
        if not v.enabled:
            user32.EnableWindow(hwnd, False)
        self._clip(v)

    def _client_rect(self, v):
        """A view's rectangle in the window's client area, which starts with the toolbar."""
        from .. import appkit

        # (views may be endless, or for a moment of no size at all: Windows counts in 16 bits)
        x, y, vw, vh = (min(max(c, -30000.0), 30000.0) if c == c else 0.0 for c in appkit.window_rect(self.R, v))
        return x, y + (appkit.window(self.R, v.window).bar if v.window else 0.0), vw, vh

    def _place(self, v):
        """Where a control's window goes (client coordinates)."""
        x, y, vw, vh = (int(round(c)) for c in self._client_rect(v))
        if v.kind == "button":
            from .draw import bezel

            return tuple(int(round(c)) for c in bezel((x, y, vw, vh)))
        if v.kind == "field":                        # (the magnifying glass and the button there are drawn)
            from ..appkit_fields import lead

            # (its frame is drawn, too: Windows' own takes up so much that the words would be cut off in a Mac's low fields)
            x, vw = x + 4 + int(lead(self.R, v)), max(vw - 8 - int(lead(self.R, v)) - int(v.trailing), 1)
            line = _line(_font(*v.font))
            if vh <= 2.2 * line:
                y, vh = y + max((vh - line) // 2, 1), max(min(line, vh - 2), 1)
            else:
                y, vh = y + 2, vh - 4
        return x, y, vw, vh

    def _clip(self, v) -> None:
        """Hide the part of a control its scroll view cuts off (or all of it)."""
        from .. import appkit

        x, y, vw, vh = self._client_rect(v)
        seen, cur = (x, y, vw, vh), v
        while cur.superview:
            cur = appkit.view(self.R, cur.superview)
            if cur.clips:
                seen = appkit.overlap(seen, self._client_rect(cur))
        shown = not appkit.is_hidden(self.R, v) and seen[2] > 0 and seen[3] > 0
        region = None
        if shown and (abs(seen[2] - vw) > 0.5 or abs(seen[3] - vh) > 0.5):
            px, py = self._place(v)[:2]
            left, top = int(round(seen[0] - px)), int(round(seen[1] - py))
            region = gdi32.CreateRectRgn(left, top, left + int(round(seen[2])), top + int(round(seen[3])))
        user32.SetWindowRgn(v.native, region, True)     # Windows owns the region now
        user32.ShowWindow(v.native, 5 if shown else 0)

    def _invalidate(self, w, v=None) -> None:
        """Paint the window again: v's part of it, or all."""
        if w.native is None:
            return
        if v is None:
            self._to_paint(w, None)
            return
        x, y, vw, vh = self._client_rect(v)
        rc = W.RECT(int(x) - 2, int(y) - 2, int(x + vw) + 3, int(y + vh) + 3)
        self._to_paint(w, rc)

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

    def minimize_window(self, w) -> None:
        if w.native is not None:
            user32.ShowWindow(w.native, 6)   # SW_MINIMIZE

    def rebuild(self, w) -> None:
        """The window has another content view."""
        from .. import appkit

        if w.native is None:
            return
        shown = [v for root in appkit.roots(w) for v in self.walk(root)]
        keep = {v.obj for v in shown}
        for hwnd, v in list(self.views_by_hwnd.items()):
            if v.window == w.obj and v.obj not in keep:
                self._drop(v)
        for v in shown:
            self._create_view(w, v)
        self._invalidate(w)

    def _drop(self, v) -> None:
        if v.native is not None:
            self.views_by_hwnd.pop(v.native, None)
            user32.DestroyWindow(v.native)
            v.native = None

    def add_view(self, w, v) -> None:
        for sub in self.walk(v.obj):
            self._create_view(w, sub)
        self._invalidate(w, v)

    def remove_view(self, w, v) -> None:
        for sub in self.walk(v.obj):
            self._drop(sub)
        self._invalidate(w)

    def update_view(self, w, v, layout=False) -> None:
        if layout:   # v moved or changed size: so did every control in it
            for sub in self.walk(v.obj):
                if sub.native is None:
                    self._create_view(w, sub)
                elif not self.is_native(sub):
                    self._drop(sub)
                else:
                    user32.MoveWindow(sub.native, *self._place(sub), True)
                    self._clip(sub)
                    user32.SendMessageW(sub.native, WM_SETFONT, _font(*sub.font), 1)
            self._invalidate(w)
        if v.native is None:
            if self.is_native(v):
                self._create_view(w, v)
            return self._invalidate(w, v)
        if not self.is_native(v):
            self._drop(v)
            return self._invalidate(w, v)
        if v.kind != "field" or self.read_text(v) != v.text:
            self.setting = True              # not the user's doing
            try:
                user32.SetWindowTextW(v.native, v.text)
            finally:
                self.setting = False
        if v.kind == "checkbox":
            user32.SendMessageW(v.native, BM_SETCHECK, 1 if v.state else 0, 0)
        elif v.kind == "field":
            from ..appkit_fields import placeholder

            _send_text(v.native, EM_SETCUEBANNER, 1, placeholder(self.R, v))
        user32.EnableWindow(v.native, bool(v.enabled))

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
        popup = user32.CreatePopupMenu()
        self.popups[popup] = menu_obj
        self._fill_menu(popup, menu_obj)
        return popup

    def _fill_menu(self, popup, menu_obj, opening=False) -> None:
        """Put a menu's items into a popup. opening: it is about to show, so ask which items are enabled."""
        from .. import appkit

        R = self.R
        for item in appkit._menu(R, menu_obj).items:
            it = appkit._item(R, item)
            if getattr(it, "hidden", False):
                continue
            title = it.title.replace("&", "&&")
            if it.separator:
                user32.AppendMenuW(popup, MF_SEPARATOR, 0, None)
            elif it.submenu:
                user32.AppendMenuW(popup, MF_POPUP, self._build_popup(it.submenu), title)
            else:
                mid = self.menu_ids.get(item)
                if mid is None:
                    mid = self.menu_ids[item] = self.next_id
                    self.next_id += 1
                    self.menu_items[mid] = item
                flags = MF_CHECKED if getattr(it, "state", 0) else MF_STRING
                if opening and not appkit.item_enabled(R, item):
                    flags |= MF_GRAYED
                key = shortcut(it.key, R.send(item, "keyEquivalentModifierMask")) if it.key else ""
                user32.AppendMenuW(popup, flags, mid, title + (f"\t{key}" if key else ""))

    def _menu_opens(self, popup) -> None:
        from .. import appkit_events

        menu = self.popups.get(popup)
        if menu is None:
            return
        appkit_events.menu_opens(self.R, menu)
        while user32.GetMenuItemCount(popup) > 0:
            user32.DeleteMenu(popup, 0, MF_BYPOSITION)
        self._fill_menu(popup, menu, opening=True)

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

    def show_context_menu(self, menu, v=None) -> None:
        from .. import appkit

        at = None
        if v is not None and v.kind == "popup" and v.window:     # under the button, as wide as it is
            x, y, _w, h = self._client_rect(v)
            pt = W.POINT(int(x), int(y + h))
            user32.ClientToScreen(appkit.window(self.R, v.window).native, ctypes.byref(pt))
            at = (pt.x, pt.y)
        chosen = self.tray.pop_up(self._build_popup(menu), at)
        if chosen in self.menu_items:
            appkit.menu_activated(self.R, self.menu_items[chosen])

    def set_menu(self, menu) -> None:
        for hwnd in list(self.windows_by_hwnd):
            user32.SetMenu(hwnd, self._build_menubar(menu))
            user32.DrawMenuBar(hwnd)

    def message_box(self, message: str, info: str, buttons: List[str]) -> int:
        """An alert: Windows' task dialog, which has buttons with the program's own titles."""
        if self.script:
            return super().message_box(message, info, buttons)
        owner = user32.GetActiveWindow() or next(iter(self.windows_by_hwnd), None)
        chosen = _task_dialog(owner, message, info, buttons)
        if chosen is not None:
            return chosen
        text = f"{message}\n\n{info}".strip()
        if len(buttons) == 2:
            return 0 if user32.MessageBoxW(owner, text, "", 0x1) == 1 else 1                # OK, Cancel
        if len(buttons) > 2:                              # yes, no and cancel stand for them, as the text says
            text += f"\n\nYes: {buttons[0]}\nNo: {buttons[2]}\nCancel: {buttons[1]}"
            return {6: 0, 7: 2}.get(user32.MessageBoxW(owner, text, "", 0x3), 1)
        user32.MessageBoxW(owner, text, "", 0)
        return 0

    def beep(self) -> None:
        user32.MessageBeep(0)

    def sound_output(self, sound):
        from .win32_sound import Output

        return Output(sound)

    def printers(self) -> List[str]:
        from .win32_print import printers

        return printers()

    def print_dialog(self, **wanted):
        from .win32_print import choose_printer

        return choose_printer(next(iter(self.windows_by_hwnd), None), **wanted)

    def paper_dialog(self, paper, margins):
        from .win32_print import choose_paper

        return choose_paper(next(iter(self.windows_by_hwnd), None), paper, margins)

    def font_dialog(self, size, face):
        from ..fonts import Face

        class LOGFONTW(ctypes.Structure):
            _fields_ = [(n, W.LONG) for n in ("height", "width", "escapement", "orientation", "weight")] + [
                (n, W.BYTE) for n in ("italic", "underline", "strikeout", "charset", "precision", "clip", "quality", "pitch")] + [
                ("name", W.WCHAR * 32)]

        class CHOOSEFONTW(ctypes.Structure):
            _fields_ = [("lStructSize", W.DWORD), ("hwndOwner", W.HWND), ("hDC", W.HDC), ("lpLogFont", ctypes.POINTER(LOGFONTW)),
                        ("iPointSize", ctypes.c_int), ("Flags", W.DWORD), ("rgbColors", W.COLORREF), ("lCustData", W.LPARAM),
                        ("lpfnHook", ctypes.c_void_p), ("lpTemplateName", W.LPCWSTR), ("hInstance", W.HINSTANCE),
                        ("lpszStyle", W.LPWSTR), ("nFontType", W.WORD), ("padding", W.WORD), ("nSizeMin", ctypes.c_int),
                        ("nSizeMax", ctypes.c_int)]
        shown = fontchoice.FACES.get(face.family, (face.family, 1.0))[0]
        if shown.startswith("."):
            shown = "Segoe UI"
        lf = LOGFONTW(height=-round(size * 96 / 72), weight=700 if face.bold else 400, italic=int(face.italic), charset=1, name=shown[:31])
        cf = CHOOSEFONTW(lStructSize=ctypes.sizeof(CHOOSEFONTW), hwndOwner=next(iter(self.windows_by_hwnd), None),
                         lpLogFont=ctypes.pointer(lf), Flags=0x1 | 0x40 | 0x10000 | 0x1000000)   # screen fonts, start with this, must exist, none sideways
        if not ctypes.WinDLL("comdlg32").ChooseFontW(ctypes.byref(cf)):
            return None
        family = face.family if lf.name == shown else lf.name                            # (left alone: still the Mac's name)
        return cf.iPointSize / 10, Face(family, lf.weight >= 600, bool(lf.italic))

    def color_dialog(self, rgba):
        class CHOOSECOLORW(ctypes.Structure):
            _fields_ = [("lStructSize", W.DWORD), ("hwndOwner", W.HWND), ("hInstance", W.HWND),
                        ("rgbResult", W.COLORREF), ("lpCustColors", ctypes.POINTER(W.COLORREF)), ("Flags", W.DWORD),
                        ("lCustData", ctypes.c_void_p), ("lpfnHook", ctypes.c_void_p), ("lpTemplateName", W.LPCWSTR)]
        if not hasattr(self, "custom_colors"):
            self.custom_colors = (W.COLORREF * 16)(*([0xFFFFFF] * 16))
        cc = CHOOSECOLORW()
        cc.lStructSize, cc.hwndOwner = ctypes.sizeof(cc), next(iter(self.windows_by_hwnd), None)
        r, g, b = (int(round(255 * c)) for c in rgba[:3])
        cc.rgbResult, cc.lpCustColors, cc.Flags = r | g << 8 | b << 16, self.custom_colors, 0x1 | 0x2     # RGBINIT, FULLOPEN
        if not ctypes.WinDLL("comdlg32").ChooseColorW(ctypes.byref(cc)):
            return None
        return tuple((cc.rgbResult >> shift & 0xFF) / 255 for shift in (0, 8, 16))

    def file_dialog(self, save, title, directory, name, extensions, folders, either, multiple) -> List[str]:
        owner = next(iter(self.windows_by_hwnd), None)
        if folders:
            return self._folder_dialog(owner, title)
        pattern = ";".join("*." + e for e in extensions or [])
        filters = (f"{pattern}\0{pattern}\0" if pattern else "") + "*.*\0*.*\0\0"
        buf = ctypes.create_unicode_buffer(name, 32768)
        ofn = OPENFILENAMEW()
        ofn.lStructSize = ctypes.sizeof(ofn)
        ofn.hwndOwner = owner
        shown = ctypes.create_unicode_buffer(filters)
        ofn.lpstrFilter = ctypes.addressof(shown)
        ofn.lpstrFile, ofn.nMaxFile = ctypes.addressof(buf), len(buf)
        ofn.lpstrInitialDir = os.path.normpath(directory) if directory else None
        ofn.lpstrTitle = title or None
        ofn.lpstrDefExt = extensions[0] if save and extensions else None
        # explorer style, keep the working directory; ask before replacing, or only files that exist
        ofn.Flags = 0x80000 | 0x8 | 0x4 | (0x2 | 0x800 if save else 0x1000 | (0x200 if multiple else 0))
        comdlg32 = ctypes.WinDLL("comdlg32")
        if not (comdlg32.GetSaveFileNameW if save else comdlg32.GetOpenFileNameW)(ctypes.byref(ofn)):
            return self._folder_dialog(owner, title) if either and not comdlg32.CommDlgExtendedError() else []
        parts = buf[:].split("\0\0", 1)[0].split("\0")
        return parts[:1] if len(parts) == 1 or not parts[1] else [os.path.join(parts[0], p) for p in parts[1:] if p]

    def _folder_dialog(self, owner, title) -> List[str]:
        shell32, ole32 = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32")
        shell32.SHBrowseForFolderW.restype = ctypes.c_void_p
        shell32.SHGetPathFromIDListW.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p)
        ole32.CoTaskMemFree.argtypes = (ctypes.c_void_p,)
        ole32.OleInitialize(None)
        info = BROWSEINFOW()
        info.hwndOwner, info.lpszTitle, info.ulFlags = owner, title or None, 0x1 | 0x40
        item = shell32.SHBrowseForFolderW(ctypes.byref(info))
        if not item:
            return []
        path = ctypes.create_unicode_buffer(1024)
        found = shell32.SHGetPathFromIDListW(item, path)
        ole32.CoTaskMemFree(item)
        return [path.value] if found and path.value else []

    # ---------------------------------------------------------------- window procedure
    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            answer = []
            guarded(self.R, lambda: answer.append(self._handle(hwnd, msg, wparam, lparam)))
            return answer[0] if answer else 0
        except BaseException as e:   # noqa: BLE001 - never unwind through Windows
            if self.error is None:
                self.error = e
            user32.PostQuitMessage(0)
            return 0

    def _painting(self, hwnd) -> dict:
        """rects: what is still to be asked for; next: when that may be; busy: it is being drawn, or the time is waited for."""
        return self.__dict__.setdefault("painting", {}).setdefault(hwnd, {"next": 0.0, "busy": False, "rects": []})

    def _to_paint(self, w, rc) -> None:
        """A part of a window (None: all of it) is to be drawn again: soon, but not before everything else had as much time as the
        last drawing took. (Windows lets drawing go before timers, and there are views that ask for more while they draw.)"""
        state = self._painting(w.native)
        if not state["busy"] and time.monotonic() >= state["next"]:
            user32.InvalidateRect(w.native, ctypes.byref(rc) if rc is not None else None, False)
            return
        if rc is None or len(state["rects"]) > 20:
            state["rects"] = [None]
        elif state["rects"] != [None]:
            state["rects"].append(W.RECT(rc.left, rc.top, rc.right, rc.bottom))
        if not state["busy"]:
            self._paint_later(w.native, state)

    def _paint_later(self, hwnd, state: dict) -> None:
        state["busy"] = True

        def ask():
            state["busy"], rects, state["rects"] = False, state["rects"], []
            for r in rects if hwnd in self.windows_by_hwnd else ():
                user32.InvalidateRect(hwnd, ctypes.byref(r) if r is not None else None, False)
        self.after(max(state["next"] - time.monotonic(), 0.001), ask)

    def _paint(self, hwnd, w) -> None:
        state, began = self._painting(hwnd), time.monotonic()
        waits, state["busy"] = state["busy"], True        # (what is asked for meanwhile comes after this)
        try:
            self._draw(hwnd, w)
        finally:
            now = time.monotonic()
            state["busy"], state["next"] = waits, now + max(1 / 60, now - began)
            if state["rects"] and not waits:
                self._paint_later(hwnd, state)

    def _draw(self, hwnd, w) -> None:
        ps = PAINTSTRUCT()
        hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
        rc = W.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(rc))
        mem = gdi32.CreateCompatibleDC(hdc)
        bmp = gdi32.CreateCompatibleBitmap(hdc, max(rc.right, 1), max(rc.bottom, 1))
        old = gdi32.SelectObject(mem, bmp)
        dirty = ps.rcPaint
        painter = GdiPainter(mem)
        try:
            user32.FillRect(mem, ctypes.byref(rc), self.bg_brush)
            if w.background:
                painter.fill_rect((0, 0, rc.right, rc.bottom), w.background)
            gdi32.IntersectClipRect(mem, dirty.left, dirty.top, dirty.right, dirty.bottom)
            bar = int(w.bar)
            painter.push(0, bar)
            try:
                self.compose(w, painter, skip=lambda v: v.native is not None and v.kind != "field",
                             within=(dirty.left, dirty.top - bar, dirty.right - dirty.left, dirty.bottom - dirty.top))
            finally:
                painter.pop()
        finally:
            gdi32.BitBlt(hdc, dirty.left, dirty.top, dirty.right - dirty.left, dirty.bottom - dirty.top, mem,
                         dirty.left, dirty.top, SRCCOPY)
            gdi32.SelectObject(mem, old)
            painter.close()
            gdi32.DeleteObject(bmp)
            gdi32.DeleteDC(mem)
            user32.EndPaint(hwnd, ctypes.byref(ps))

    @staticmethod
    def _flags() -> int:
        """The modifier keys held down. Ctrl is Command here, as in every menu; the Windows key is Control."""
        from .. import appkit_events as ev

        held = [(0x10, ev.SHIFT), (0x11, ev.COMMAND), (0x12, ev.OPTION), (0x5B, ev.CONTROL)]
        return sum(flag for vk, flag in held if user32.GetKeyState(vk) < 0)

    def _pointer_or_key(self, hwnd, w, msg, wparam, lparam) -> bool:
        """Mouse and keyboard messages of a window, for the views maclayer draws in it."""
        from .. import appkit_events as ev

        R = self.R
        x, y = ctypes.c_short(lparam & 0xFFFF).value, ctypes.c_short(lparam >> 16 & 0xFFFF).value
        if msg not in (WM_MOUSEWHEEL, WM_MOUSEHWHEEL):
            y -= int(w.bar)                          # events are told in the content's coordinates
        if msg in (WM_LBUTTONDOWN, WM_RBUTTONDOWN):
            user32.SetCapture(hwnd)
            ev.mouse(R, w, "down", x, y, 0 if msg == WM_LBUTTONDOWN else 1, flags=self._flags())
        elif msg in (WM_LBUTTONUP, WM_RBUTTONUP):
            user32.ReleaseCapture()
            ev.mouse(R, w, "up", x, y, 0 if msg == WM_LBUTTONUP else 1, flags=self._flags())
        elif msg == WM_MOUSEMOVE:
            ev.mouse(R, w, "drag" if wparam & 3 else "move", x, y, 1 if wparam & 2 else 0, flags=self._flags())
        elif msg in (WM_MOUSEWHEEL, WM_MOUSEHWHEEL):
            pt = W.POINT(x, y)                       # screen coordinates, unlike the other messages
            user32.ScreenToClient(hwnd, ctypes.byref(pt))
            turned = ctypes.c_short(wparam >> 16 & 0xFFFF).value / 120 * 3
            across = msg == WM_MOUSEHWHEEL or bool(self._flags() & ev.SHIFT)
            ev.wheel(R, w, pt.x, pt.y - int(w.bar), (turned if msg == WM_MOUSEWHEEL else -turned) if across else 0.0,
                     0.0 if across else turned)
        elif msg in (WM_KEYDOWN, WM_SYSKEYDOWN):
            name = VK.get(wparam)
            flags = self._flags()
            if name is None and flags & ev.COMMAND and (0x30 <= wparam <= 0x5A):
                name = chr(wparam).lower()
            if name is None:
                return False                         # WM_CHAR brings the text
            self.last_key = name
            ev.key(R, w, name, flags, repeat=bool(lparam & 1 << 30))
        elif msg == WM_CHAR:
            unit = chr(wparam & 0xFFFF)
            if "\ud800" <= unit < "\udc00":
                self.surrogate = unit
                return True
            text = (self.surrogate + unit).encode("utf-16", "surrogatepass").decode("utf-16", "replace")
            self.surrogate = ""
            if text >= " " and text != "\x7f" and not self._flags() & ev.COMMAND:
                ev.key(R, w, text, self._flags() & ~ev.OPTION, text=text)
        else:
            return False
        return True

    def _handle(self, hwnd, msg, wparam, lparam):
        from .. import appkit

        R = self.R
        if msg == WM_SOON:
            self._run_soon()
            return 0
        if self.tray.hwnd is not None and hwnd == self.tray.hwnd and msg == self.tray.message:
            self.tray.on_message(wparam, lparam)
            return 0
        w = self.windows_by_hwnd.get(hwnd)
        if msg == WM_PAINT and w is not None:
            self._paint(hwnd, w)
            return 0
        if msg == WM_ERASEBKGND and w is not None:
            return 1
        if msg == WM_SETCURSOR and w is not None and lparam & 0xFFFF == 1:             # (over the content)
            if wparam == hwnd:
                user32.SetCursor(self._cursor())
                return 1
            self._over_control(w, wparam)
        if msg == WM_MOUSELEAVE:
            from ..appkit_cursor import left

            left(self.R)
        if msg == WM_SETFOCUS and w is not None:
            self._refocus(w)                 # the window came to the front: back to where the user was typing
            return 0
        if w is not None and self._pointer_or_key(hwnd, w, msg, wparam, lparam):
            return 0
        if msg == WM_INITMENUPOPUP:
            self._menu_opens(wparam)
            return 0
        if msg == WM_DROPFILES and w is not None:
            from ..appkit_drag import drop_files
            from ..libsystem import guest_path_str

            pt, paths = W.POINT(), []
            shell32.DragQueryPoint(wparam, ctypes.byref(pt))
            for i in range(shell32.DragQueryFileW(wparam, 0xFFFFFFFF, None, 0)):
                buf = ctypes.create_unicode_buffer(shell32.DragQueryFileW(wparam, i, None, 0) + 1)
                shell32.DragQueryFileW(wparam, i, buf, len(buf))
                paths.append(guest_path_str(buf.value))
            shell32.DragFinish(wparam)
            drop_files(R, w, float(pt.x), float(pt.y - int(w.bar)), paths)
            return 0
        if msg == WM_COMMAND:
            cid, code = wparam & 0xFFFF, (wparam >> 16) & 0xFFFF
            if lparam == 0 and cid in self.menu_items:
                appkit.menu_activated(R, self.menu_items[cid])
                return 0
            v = self.controls_by_id.get(cid)
            if v is not None and code == 0 and v.kind == "button":    # BN_CLICKED
                appkit.activate_control(R, v)
            elif v is not None and code == 0 and v.kind == "checkbox":
                v.state = 0 if user32.SendMessageW(v.native, BM_GETCHECK, 0, 0) else 1   # it toggled itself
                appkit.activate_control(R, v)
            elif v is not None and v.kind == "field" and code in (EN_SETFOCUS, EN_CHANGE) and not self.setting:
                from .. import appkit_fields

                (appkit_fields.editing_began if code == EN_SETFOCUS else appkit_fields.text_changed)(R, v)
            if v is not None and v.kind in ("button", "checkbox") and v.window:
                self._refocus(appkit.window(R, v.window))
            return 0
        if msg == WM_CTLCOLORSTATIC:
            gdi32.SetBkMode(wparam, TRANSPARENT)
            v = next((x for x in self.controls_by_id.values() if x.native == lparam), None)
            if v is not None and v.text_color:
                gdi32.SetTextColor(wparam, _rgb(v.text_color))
            if v is not None and v.kind == "field":       # (one that is not enabled)
                return gdi32.GetStockObject(0)            # WHITE_BRUSH
            return self.bg_brush
        if msg == WM_CLOSE and hwnd in self.windows_by_hwnd:
            w = self.windows_by_hwnd[hwnd]
            if appkit.window_should_close(R, w.obj):
                appkit.close_window(R, w.obj)
            return 0
        if msg == WM_MOVE and hwnd in self.windows_by_hwnd:
            self._moved(hwnd, self.windows_by_hwnd[hwnd])
            return 0
        if msg == 0x7E or msg == 0x1A and wparam == 0x2F:                # WM_DISPLAYCHANGE; the taskbar moved
            from ..screens import changed

            self.after(0.1, lambda: changed(R))
            return 0
        if msg == WM_SIZE and hwnd in self.windows_by_hwnd:
            w = self.windows_by_hwnd[hwnd]
            cw, ch = lparam & 0xFFFF, (lparam >> 16) & 0xFFFF
            ch = max(0, ch - int(w.bar))
            if cw and ch and w.content:
                from ..appkit_extras import fit_theme_frame
                from ..autolayout import layout_window

                w.frame = (w.frame[0], w.frame[1], float(cw), float(ch))
                self._moved(hwnd, w)                     # (its lower edge, which a Mac counts from, may have moved)
                if (w.frame[2], w.frame[3]) != tuple(appkit.view(R, w.content).frame[2:]):
                    R.send(w.content, "setFrameSize:", fargs=(float(cw), float(ch)))
                    fit_theme_frame(R, w)
                layout_window(R, w)
                self.update_view(w, appkit.view(R, w.top), layout=True)
                from ..appkit_windows import resized

                resized(R, w.obj)
            return 0
        if msg == WM_DESTROY and hwnd in self.windows_by_hwnd:
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    # ---------------------------------------------------------------- loop
    def _helper(self) -> int:
        """A window nobody sees, for messages to oneself: whoever's loop runs hands them on, too."""
        if self.helper is None:
            self.helper = user32.CreateWindowExW(0, "MacLayerWindow", "maclayer", 0, 0, 0, 0, 0, W.HWND(-3), None, self.hinst, None)
        return self.helper

    def _go_on_soon(self) -> None:
        """Have _run_soon called: at once, or if there is input or something to draw, after that (Windows' timers come last)."""
        if self.soon and not self.asked:
            self.asked = True
            if user32.GetQueueStatus(0x27) >> 16:           # (QS_INPUT without raw input, QS_PAINT)
                self.after(0.001, self._run_soon)
            else:
                user32.PostMessageW(self._helper(), WM_SOON, 0, 0)

    def _run_soon(self) -> None:
        self.asked = False
        until, last = time.perf_counter() + 0.01, min(self.soon, default=0)
        for number in sorted(self.soon, reverse=True):      # (as they came; what they ask for themselves is for the next time)
            fn = self.soon.pop(number, None)
            if fn is not None:
                self._do(fn)
            if self.error is not None or number == last or time.perf_counter() > until:
                break
        # Windows brings timers only when no message waits. A program that always has more for the main thread to do would never see
        # one, nor would its other threads get their turn (threads.schedule_tick): those whose time has come go off here.
        now = time.perf_counter()
        for tid in sorted((t for t, due in self.due.items() if due < now - 0.005), key=lambda t: self.due[t]):
            if tid in self.due and self.error is None:
                self._fire(tid)
        self._go_on_soon()

    helper: Optional[int] = None
    asked = False

    def after(self, seconds: float, fn: Callable[[], None]):
        if seconds <= 0:                                    # (the shortest a timer of Windows' takes is 10 to 16 ms)
            self.soon_number -= 1
            self.soon[self.soon_number] = fn
            self._go_on_soon()
            return self.soon_number
        # a thread timer: Windows picks the id. It calls _fire, whoever's loop runs just then: a menu that is open, a window that
        # is being moved and a dialog of Windows' own each have one
        if self.timer_call is None:
            self.timer_call = TIMERPROC(lambda _hwnd, _msg, tid, _time: self._fire(tid))
        tid = user32.SetTimer(None, 0, max(1, int(seconds * 1000)), self.timer_call)
        self.timers[tid], self.due[tid] = fn, time.perf_counter() + seconds
        return tid

    timer_call = None
    worked = True

    def _fire(self, tid) -> None:
        # if several are due, the first of them goes first; the one Windows chose stays, and is called again
        now, own = time.perf_counter(), self.due.get(tid, 0.0)
        first = min(self.due, key=lambda t: self.due[t], default=tid)
        if first != tid and self.due[first] < min(own, now):
            tid = first
        fn = self.timers.pop(tid, None)
        self.due.pop(tid, None)
        user32.KillTimer(None, tid)
        if fn is not None:
            self._do(fn)

    def _do(self, fn) -> None:
        if self.error is None:
            self.worked = self.worked or not getattr(fn, "aside", False)
            try:
                guarded(self.R, fn)
            except BaseException as e:   # noqa: BLE001 - (it cannot pass through Windows: the loop raises it)
                self.error = e
                user32.PostThreadMessageW(kernel32.GetCurrentThreadId(), 0, 0, 0)

    def cancel(self, handle) -> None:
        if handle is not None and handle < 0:
            self.soon.pop(handle, None)
            return
        self.timers.pop(handle, None)
        self.due.pop(handle, None)
        user32.KillTimer(None, handle)

    def _control_key(self, msg) -> bool:
        """A key pressed in a native control: menu shortcuts, and Return, Tab and Escape, are the app's."""
        from .. import appkit, appkit_events as ev, appkit_fields

        v = self.views_by_hwnd.get(msg.hWnd)
        if v is None or not v.window:
            return False
        flags, name = self._flags(), VK.get(msg.wParam)
        w = appkit.window(self.R, v.window)
        if flags & ev.COMMAND and 0x30 <= msg.wParam <= 0x5A:
            letter = chr(msg.wParam).lower()
            if letter in "xcvza" and v.kind == "field":
                return False                         # the control edits its own text
            event = ev.new_event(self.R, ev.KEY_DOWN, w.obj, chars=letter, plain=letter, flags=flags)
            return ev.key_equivalent(self.R, event)
        if v.kind == "field" and name in ("return", "tab", "escape", "up", "down"):
            return appkit_fields.field_key(self.R, v, name, flags)
        if name == "tab":
            self.R.send(w.obj, "selectPreviousKeyView:" if flags & ev.SHIFT else "selectNextKeyView:", 0)
            return True
        return False

    def _refocus(self, w) -> None:
        """Clicking a button took the keyboard from the first responder, which it does not on a Mac."""
        from .. import appkit

        first = self.R.state.get(("first-responder", w.obj), 0)
        self.focus(w, appkit.view(self.R, first) if first and self.R.is_kind(first, "NSView") else None)

    def select_text(self, v, anchor, head) -> None:
        if v.native is not None:
            from ..textedit import u16_index

            user32.SendMessageW(v.native, EM_SETSEL, u16_index(v.text, anchor), u16_index(v.text, head))

    def text_selection(self, v):
        if v.native is None or v.kind != "field":
            return None
        from ..textedit import char_index

        got = int(user32.SendMessageW(v.native, EM_GETSEL, 0, 0))
        return char_index(v.text, got & 0xFFFF), char_index(v.text, got >> 16 & 0xFFFF)

    def focus(self, w, v) -> None:
        """The first responder changed: the keyboard follows it."""
        if w.native is not None:
            target = v.native if v is not None and v.native is not None else w.native
            if user32.GetFocus() != target:
                user32.SetFocus(target)

    def run_until(self, ready, until: Optional[float]) -> None:
        self._loop(until, ready)

    def run(self, until: Optional[float] = None) -> None:
        self._loop(until, None)

    def _loop(self, until: Optional[float], ready) -> None:
        from ..runloop_observers import about_to_wait

        self.start_script()
        self.loop_depth += 1
        msg, self.worked = W.MSG(), True
        try:
            while not self.quitting:
                if ready is not None and ready():
                    break
                if self.worked and not user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0):   # (nothing waits: the loop's observers are told)
                    self.worked = False
                    try:
                        guarded(self.R, lambda: about_to_wait(self.R))
                    except BaseException as e:   # noqa: BLE001
                        self.error = e
                        break
                if until is not None:
                    if time.time() >= until:
                        break
                    if not user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):   # PM_REMOVE
                        time.sleep(0.005)
                        continue
                elif user32.GetMessageW(ctypes.byref(msg), None, 0, 0) <= 0:
                    break
                if msg.message != 0x113 or msg.hWnd:              # (WM_TIMER of after(): _fire says)
                    self.worked = True
                if msg.message == 0x312 and not msg.hWnd:             # WM_HOTKEY
                    try:
                        guarded(self.R, lambda number=msg.wParam: self._hot_key_pressed(number))
                    except BaseException as e:   # noqa: BLE001
                        self.error = e
                        break
                    continue
                if msg.message == WM_KEYDOWN and self._control_key(msg):
                    continue
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
                if self.error is not None:
                    break
                if self.R.garbage.due and self.loop_depth == 1:      # (in an inner loop, something further out may have objects in hand)
                    try:
                        self.R.garbage.here()
                    except BaseException as e:   # noqa: BLE001
                        self.error = e
                        break
        finally:
            self.loop_depth -= 1
        if self.error is not None:
            err, self.error = self.error, None
            raise err

    # ---------------------------------------------------------------- keys from anywhere
    def listen_for_key(self, ref, code, modifiers, used) -> bool:
        there = hot_key(code, modifiers)
        ids = self.__dict__.setdefault("hot_key_ids", {})
        number = max(ids.values(), default=0) + 1
        if there is not None:
            flags, vk = there
            if not user32.RegisterHotKey(None, number, flags | 0x4000, vk):     # MOD_NOREPEAT
                return False
            ids[ref] = number
            self.__dict__.setdefault("hot_key_vks", {})[number] = (vk, ref)
        return super().listen_for_key(ref, code, modifiers, used)

    def stop_listening(self, ref) -> None:
        number = self.__dict__.setdefault("hot_key_ids", {}).pop(ref, None)
        if number is not None:
            user32.UnregisterHotKey(None, number)
            self.hot_key_vks.pop(number, None)
        super().stop_listening(ref)

    def _hot_key_pressed(self, number: int) -> None:
        vk, ref = self.__dict__.get("hot_key_vks", {}).get(number, (0, 0))
        _code, _mods, used = self.__dict__.get("hot_keys", {}).get(ref, (0, 0, None))
        if used is None:
            return

        def look():                                       # Windows does not tell when it is let go
            if user32.GetAsyncKeyState(vk) < 0:
                self.after(0.03, look)
            else:
                used(up=True)
        used()
        self.after(0.03, look)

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

    def font_families(self) -> List[str]:
        found = set()

        @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, W.DWORD, W.LPARAM)
        def each(logfont, _metrics, _kind, _param):
            name = ctypes.wstring_at(logfont + 28, 32).split("\0")[0]          # LOGFONTW.lfFaceName
            if name and name[0] != "@":
                found.add(name)
            return 1
        hdc = user32.GetDC(None)
        try:
            gdi32.EnumFontFamiliesW(hdc, None, each, 0)
        finally:
            user32.ReleaseDC(None, hdc)
        return sorted(found)

    def fonts_came(self, data, fonts):
        """For this process alone, until it ends."""
        count = W.DWORD(0)
        gdi32.AddFontMemResourceEx(data, len(data), None, ctypes.byref(count))
        _FONTS.clear()
        _line.cache_clear()

    def font_file(self, size, face):
        """GDI gives a font's file whatever it chose for the name; a collection's fonts one at a time."""
        hdc = user32.GetDC(None)
        old = gdi32.SelectObject(hdc, _font(size, face))
        try:
            tm, name = TEXTMETRICW(), ctypes.create_unicode_buffer(200)
            gdi32.GetTextMetricsW(hdc, ctypes.byref(tm))
            gdi32.GetTextFaceW(hdc, 200, name)
            count = gdi32.GetFontData(hdc, 0, 0, None, 0)
            if count in (0, 0xFFFFFFFF):
                raise ValueError(f"no file for the font {name.value}")
            key = (name.value, tm.tmWeight >= 600, bool(tm.tmItalic))
            data = _FONT_FILES.get(key)
            if data is None:
                buf = ctypes.create_string_buffer(count)
                gdi32.GetFontData(hdc, 0, 0, buf, count)
                data = _FONT_FILES[key] = buf.raw
        finally:
            gdi32.SelectObject(hdc, old)
            user32.ReleaseDC(None, hdc)
        return key, data, float(tm.tmHeight - tm.tmInternalLeading), float(tm.tmAscent)

    def measure_text(self, text, font):
        hdc = user32.GetDC(None)
        old = gdi32.SelectObject(hdc, _font(*font))
        try:
            w = h = 0
            for line in (text or " ").split("\n"):
                wide = high = 0
                for part, f in _parts(line or " ", *font):
                    sz = W.SIZE()
                    gdi32.SelectObject(hdc, f)
                    gdi32.GetTextExtentPoint32W(hdc, part, len(part.encode("utf-16-le")) // 2, ctypes.byref(sz))
                    wide, high = wide + sz.cx, high or sz.cy
                w, h = max(w, wide), h + high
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
            for v in (v for root in appkit.roots(w) for v in self.walk(root)):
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
        # (Windows does not let every program come to the front; above all others its window can be put for a moment)
        above = bool(user32.GetWindowLongW(w.native, -20) & 8)
        user32.SetWindowPos(w.native, -1, 0, 0, 0, 0, 0x13)                         # HWND_TOPMOST; no move, size or activation
        user32.UpdateWindow(w.native)
        time.sleep(0.15)                                                            # until the screen shows it
        screen = user32.GetDC(None)
        mem = gdi32.CreateCompatibleDC(screen)
        bmp = gdi32.CreateCompatibleBitmap(screen, width, height)
        old = gdi32.SelectObject(mem, bmp)
        # copy what is on screen (the window is in front); PrintWindow misses child controls on
        # some systems, so it is only the fallback
        # (only the part that is on the screens: Wine copies nothing at all when some of it is outside)
        x0, y0, sw, sh = (user32.GetSystemMetrics(n) for n in (76, 77, 78, 79))
        left, top = max(rc.left, x0), max(rc.top, y0)
        right, bottom = min(rc.right, x0 + sw), min(rc.bottom, y0 + sh)
        if not gdi32.BitBlt(mem, left - rc.left, top - rc.top, right - left, bottom - top, screen, left, top, SRCCOPY):
            user32.PrintWindow(w.native, mem, PW_RENDERFULLCONTENT)
        if not above:
            user32.SetWindowPos(w.native, -2, 0, 0, 0, 0, 0x13)                     # HWND_NOTOPMOST
        bih = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(width * height * 4)
        gdi32.GetDIBits(mem, bmp, 0, height, buf, ctypes.byref(bih), 0)
        gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, screen)
        write_png(path, width, height, buf.raw)
        sys.stderr.write(f"[gui] saved {path}\n")


def shortcut(key: str, mask: int) -> str:
    """How Windows menus write a key equivalent (Command is Ctrl here, Control the Windows key)."""
    names = {"\r": "Enter", "\x1b": "Esc", "\t": "Tab", " ": "Space", "\x08": "Backspace", "\x7f": "Backspace",
             "\uf700": "Up", "\uf701": "Down", "\uf702": "Left", "\uf703": "Right", "\uf728": "Del",
             "\uf729": "Home", "\uf72b": "End", "\uf72c": "PgUp", "\uf72d": "PgDn"}
    if "\uf704" <= key <= "\uf71b":
        name = f"F{ord(key) - 0xF703}"
    else:
        name = names.get(key, key.upper())
    if key != key.lower():
        mask |= 1 << 17
    return "".join(label for bit, label in ((20, "Ctrl+"), (18, "Win+"), (19, "Alt+"), (17, "Shift+"))
                   if mask >> bit & 1) + name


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
