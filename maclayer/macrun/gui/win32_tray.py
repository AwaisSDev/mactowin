"""Status items (NSStatusItem) as icons in the Windows notification area ("system tray").

A message-only window receives the icons' mouse messages; a click shows the item's menu or sends its
button's action, as a click in the macOS menu bar does."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as W
from typing import Dict, Tuple

from .win32 import BITMAPINFOHEADER, _sig, gdi32, user32

shell32 = ctypes.WinDLL("shell32")


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [("cbSize", W.DWORD), ("hWnd", W.HWND), ("uID", W.UINT), ("uFlags", W.UINT),
                ("uCallbackMessage", W.UINT), ("hIcon", W.HICON), ("szTip", W.WCHAR * 128), ("dwState", W.DWORD),
                ("dwStateMask", W.DWORD), ("szInfo", W.WCHAR * 256), ("uVersion", W.UINT),
                ("szInfoTitle", W.WCHAR * 64), ("dwInfoFlags", W.DWORD), ("guidItem", ctypes.c_byte * 16),
                ("hBalloonIcon", W.HICON)]


class ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", W.BOOL), ("xHotspot", W.DWORD), ("yHotspot", W.DWORD), ("hbmMask", W.HBITMAP),
                ("hbmColor", W.HBITMAP)]


_sig(shell32.Shell_NotifyIconW, W.BOOL, W.DWORD, ctypes.POINTER(NOTIFYICONDATAW))
_sig(user32.CreateIconIndirect, W.HICON, ctypes.POINTER(ICONINFO))
_sig(user32.DestroyIcon, W.BOOL, W.HICON)
_sig(user32.TrackPopupMenu, W.BOOL, W.HMENU, W.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.HWND, W.LPVOID)
_sig(user32.DestroyMenu, W.BOOL, W.HMENU)
_sig(gdi32.CreateBitmap, W.HBITMAP, ctypes.c_int, ctypes.c_int, W.UINT, W.UINT, W.LPVOID)

NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 1, 2, 4
WM_APP = 0x8000
WM_LBUTTONUP, WM_RBUTTONUP = 0x202, 0x205
TPM_RIGHTBUTTON, TPM_RETURNCMD, TPM_NONOTIFY = 0x2, 0x100, 0x80
HWND_MESSAGE = -3
SM_CXSMICON = 49


def taskbar_is_dark() -> bool:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return not winreg.QueryValueEx(key, "SystemUsesLightTheme")[0]
    except OSError:
        return True                                       # (Windows before 10 1903: always)


def icon_handle(rgba: bytes, size: int) -> int:
    """An HICON of size x size RGBA pixels."""
    return cursor_handle(size, size, rgba)


def cursor_handle(width: int, height: int, rgba: bytes, x: int = -1, y: int = 0) -> int:
    """An icon, or with a point that points: a cursor."""
    bgra = bytearray(len(rgba))
    bgra[0::4], bgra[1::4], bgra[2::4], bgra[3::4] = rgba[2::4], rgba[1::4], rgba[0::4], rgba[3::4]
    bmi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
    bits = ctypes.c_void_p()
    hdc = user32.GetDC(None)
    color = gdi32.CreateDIBSection(hdc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
    user32.ReleaseDC(None, hdc)
    ctypes.memmove(bits, bytes(bgra), len(bgra))
    mask = gdi32.CreateBitmap(width, height, 1, 1, None)
    info = ICONINFO(x < 0, max(x, 0), y, mask, color)
    icon = user32.CreateIconIndirect(ctypes.byref(info))
    gdi32.DeleteObject(mask)
    gdi32.DeleteObject(color)
    return icon


class Tray:
    def __init__(self, backend):
        self.backend = backend
        self.message = WM_APP + 1
        self.hwnd = None
        self.icons: Dict[int, Tuple[int, int]] = {}      # status item -> (icon id, HICON)
        self.next_id = 1

    def _window(self):
        if self.hwnd is None:
            self.hwnd = user32.CreateWindowExW(0, "MacLayerWindow", "maclayer status items", 0, 0, 0, 0, 0,
                                               W.HWND(HWND_MESSAGE), None, self.backend.hinst, None)
        return self.hwnd

    def _icon(self, item) -> int:
        from .. import appkit_extras

        size = user32.GetSystemMetrics(SM_CXSMICON) or 16
        return icon_handle(appkit_extras.status_item_icon(self.backend.R, item, size, taskbar_is_dark()), size)

    def _data(self, item, icon_id: int, icon: int) -> NOTIFYICONDATAW:
        from .. import appkit_extras

        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._window()
        nid.uID = icon_id
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = self.message
        nid.hIcon = icon
        nid.szTip = appkit_extras.status_item_tooltip(self.backend.R, item)[:127]
        return nid

    def update(self, item) -> None:
        from .. import appkit_extras

        if not appkit_extras.status_item_visible(self.backend.R, item):
            return self.remove(item)
        icon = self._icon(item)
        if item in self.icons:
            icon_id, old = self.icons[item]
            shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self._data(item, icon_id, icon)))
            user32.DestroyIcon(old)
        else:
            icon_id = self.next_id
            self.next_id += 1
            shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self._data(item, icon_id, icon)))
        self.icons[item] = (icon_id, icon)

    def remove(self, item) -> None:
        if item in self.icons:
            icon_id, icon = self.icons.pop(item)
            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = self._window()
            nid.uID = icon_id
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            user32.DestroyIcon(icon)

    def remove_all(self) -> None:
        for item in list(self.icons):
            self.remove(item)

    def on_message(self, wparam, lparam) -> None:
        if (lparam & 0xFFFF) not in (WM_LBUTTONUP, WM_RBUTTONUP):
            return
        item = next((i for i, (icon_id, _h) in self.icons.items() if icon_id == wparam), None)
        if item is not None:
            self.backend.click_status_item(item)

    def pop_up(self, menu, at=None) -> int:
        """Show a popup menu at a point of the screen, or the pointer; the chosen command id (0: none)."""
        pt = W.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        if at is not None:
            pt.x, pt.y = at
        user32.SetForegroundWindow(self._window())
        chosen = user32.TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY, pt.x, pt.y, 0,
                                       self._window(), None)
        user32.PostMessageW(self._window(), 0, 0, 0)       # WM_NULL: lets the menu close properly
        user32.DestroyMenu(menu)
        return int(chosen)
