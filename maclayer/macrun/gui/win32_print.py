"""Windows' print and page setup dialogs, and a PDF's pages on a printer."""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes as W
from typing import List, Optional

comdlg32 = ctypes.WinDLL("comdlg32")                                  # type: ignore[attr-defined]
gdi32 = ctypes.WinDLL("gdi32")                                        # type: ignore[attr-defined]
kernel32 = ctypes.WinDLL("kernel32")                                  # type: ignore[attr-defined]
_PACK = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 1

PD_PAGENUMS, PD_NOSELECTION, PD_RETURNDC, PD_RETURNDEFAULT, PD_COPIES = 0x2, 0x4, 0x100, 0x400, 0x40000
PSD_MARGINS, PSD_HUNDREDTHS = 0x2, 0x8
HORZRES, VERTRES, LOGPIXELSX, LOGPIXELSY, PHYSICALWIDTH, PHYSICALHEIGHT, OFFSET_X, OFFSET_Y = 8, 10, 88, 90, 110, 111, 112, 113


class PRINTDLGW(ctypes.Structure):
    _pack_ = _PACK
    _fields_ = [("size", W.DWORD), ("owner", W.HWND), ("devmode", W.HGLOBAL), ("devnames", W.HGLOBAL), ("dc", W.HDC),
                ("flags", W.DWORD), ("first", W.WORD), ("last", W.WORD), ("least", W.WORD), ("most", W.WORD),
                ("copies", W.WORD), ("instance", W.HINSTANCE), ("data", W.LPARAM), ("hook", ctypes.c_void_p),
                ("setup_hook", ctypes.c_void_p), ("template", W.LPCWSTR), ("setup_template", W.LPCWSTR),
                ("template_handle", W.HGLOBAL), ("setup_template_handle", W.HGLOBAL)]


class PAGESETUPDLGW(ctypes.Structure):
    _pack_ = _PACK
    _fields_ = [("size", W.DWORD), ("owner", W.HWND), ("devmode", W.HGLOBAL), ("devnames", W.HGLOBAL), ("flags", W.DWORD),
                ("paper", W.POINT), ("least", W.RECT), ("margins", W.RECT), ("instance", W.HINSTANCE), ("data", W.LPARAM),
                ("setup_hook", ctypes.c_void_p), ("paint_hook", ctypes.c_void_p), ("template", W.LPCWSTR),
                ("template_handle", W.HGLOBAL)]


class DOCINFOW(ctypes.Structure):
    _fields_ = [("size", ctypes.c_int), ("name", W.LPCWSTR), ("output", W.LPCWSTR), ("kind", W.LPCWSTR), ("how", W.DWORD)]


class DEVMODEW(ctypes.Structure):
    _fields_ = [("name", W.WCHAR * 32), ("spec", W.WORD), ("driver", W.WORD), ("size", W.WORD), ("extra", W.WORD),
                ("fields", W.DWORD), ("orientation", ctypes.c_short), ("paper", ctypes.c_short), ("length", ctypes.c_short),
                ("width", ctypes.c_short)]                 # (what follows is not needed here)


for _f, _res, *_args in ((kernel32.GlobalLock, ctypes.c_void_p, W.HGLOBAL), (kernel32.GlobalUnlock, W.BOOL, W.HGLOBAL),
                         (kernel32.GlobalFree, W.HGLOBAL, W.HGLOBAL), (gdi32.GetDeviceCaps, ctypes.c_int, W.HDC, ctypes.c_int),
                         (gdi32.StartDocW, ctypes.c_int, W.HDC, ctypes.c_void_p), (gdi32.EndDoc, ctypes.c_int, W.HDC),
                         (gdi32.StartPage, ctypes.c_int, W.HDC), (gdi32.EndPage, ctypes.c_int, W.HDC),
                         (gdi32.AbortDoc, ctypes.c_int, W.HDC), (gdi32.DeleteDC, W.BOOL, W.HDC),
                         (gdi32.ResetDCW, W.HDC, W.HDC, ctypes.c_void_p)):
    _f.restype, _f.argtypes = _res, tuple(_args)


def printers() -> List[str]:
    """Their names, the default one first."""
    spool = ctypes.WinDLL("winspool.drv")                             # type: ignore[attr-defined]

    class Info4(ctypes.Structure):
        _fields_ = [("name", W.LPWSTR), ("server", W.LPWSTR), ("attributes", W.DWORD)]
    need, count = W.DWORD(), W.DWORD()
    spool.EnumPrintersW(6, None, 4, None, 0, ctypes.byref(need), ctypes.byref(count))         # local ones and connections
    buf = ctypes.create_string_buffer(max(1, need.value))
    if not spool.EnumPrintersW(6, None, 4, buf, need, ctypes.byref(need), ctypes.byref(count)):
        return []
    names = [p.name for p in ctypes.cast(buf, ctypes.POINTER(Info4))[:count.value]]
    size = W.DWORD(300)
    default = ctypes.create_unicode_buffer(300)
    if spool.GetDefaultPrinterW(default, ctypes.byref(size)):
        names.sort(key=lambda n: n != default.value)
    return names


class PrinterJob:
    def __init__(self, dc, title: str, chosen: PRINTDLGW):
        self.dc, self.title = dc, title
        self.all = not chosen.flags & PD_PAGENUMS
        self.first, self.last, self.copies = chosen.first, chosen.last, max(1, chosen.copies)

    def print(self, pdf: bytes) -> bool:
        """Each page as a picture in the printer's own points (at most 300 to an inch, which is what pictures of text
        need), in strips so that a page never needs much memory at once."""
        import pypdfium2 as pdfium

        from .win32 import BITMAPINFOHEADER

        dc, doc = self.dc, pdfium.PdfDocument(pdf)
        about = DOCINFOW(ctypes.sizeof(DOCINFOW), self.title or "maclayer", None, None, 0)
        if gdi32.StartDocW(dc, ctypes.byref(about)) <= 0:             # (also when the user gave no file name)
            gdi32.DeleteDC(dc)
            return False
        across, down = gdi32.GetDeviceCaps(dc, LOGPIXELSX), gdi32.GetDeviceCaps(dc, LOGPIXELSY)
        left, top = gdi32.GetDeviceCaps(dc, OFFSET_X), gdi32.GetDeviceCaps(dc, OFFSET_Y)
        paper_w = gdi32.GetDeviceCaps(dc, PHYSICALWIDTH) * 72 / across
        paper_h = gdi32.GetDeviceCaps(dc, PHYSICALHEIGHT) * 72 / down
        gdi32.StretchDIBits.argtypes = (W.HDC, *[ctypes.c_int] * 8, ctypes.c_void_p, ctypes.c_void_p, W.UINT, W.DWORD)
        gdi32.SetStretchBltMode(W.HDC(dc), 4)
        ok = True
        for _copy in range(self.copies):
            for page in doc:
                w, h = page.get_size()
                fit = min(1.0, paper_w / w, paper_h / h) if paper_w and paper_h else 1.0
                sharp = min(300, across) / 72 * fit
                im = page.render(scale=sharp).to_pil().convert("RGB")
                b, g, r = im.split()[::-1]
                from PIL import Image

                im = Image.merge("RGB", (b, g, r))
                kx, ky = w * fit / 72 * across / im.width, h * fit / 72 * down / im.height
                ok = gdi32.StartPage(dc) > 0 and ok
                for y in range(0, im.height, 256):
                    strip = im.crop((0, y, im.width, min(im.height, y + 256)))
                    row = (strip.width * 3 + 3) // 4 * 4
                    head = BITMAPINFOHEADER()
                    head.biSize, head.biWidth, head.biHeight = ctypes.sizeof(head), strip.width, -strip.height
                    head.biPlanes, head.biBitCount = 1, 24
                    y0, y1 = round(y * ky), round((y + strip.height) * ky)
                    gdi32.StretchDIBits(dc, -left, y0 - top, round(strip.width * kx), y1 - y0, 0, 0, strip.width, strip.height,
                                        strip.tobytes("raw", "RGB", row), ctypes.byref(head), 0, 0xCC0020)
                ok = gdi32.EndPage(dc) > 0 and ok
        ok = gdi32.EndDoc(dc) > 0 and ok
        gdi32.DeleteDC(dc)
        return ok


def _lying(dialog, paper) -> Optional[object]:
    """Turns the printer's paper the way the document lies."""
    if not dialog.devmode:
        return None
    at = kernel32.GlobalLock(dialog.devmode)
    try:
        mode = ctypes.cast(at, ctypes.POINTER(DEVMODEW)).contents
        mode.orientation = 2 if paper[0] > paper[1] else 1
        mode.fields |= 1                                              # DM_ORIENTATION
        if dialog.dc:
            gdi32.ResetDCW(dialog.dc, at)
    finally:
        kernel32.GlobalUnlock(dialog.devmode)
    return dialog


def _default() -> PRINTDLGW:
    d = PRINTDLGW()
    d.size, d.flags = ctypes.sizeof(d), PD_RETURNDEFAULT | PD_RETURNDC
    comdlg32.PrintDlgW(ctypes.byref(d))
    return d


def choose_printer(owner, title, paper, panel, all, first, last, copies) -> Optional[PrinterJob]:
    d = _default()
    if not d.dc and not panel:
        sys.stderr.write("maclayer: there is no printer to print on\n")
        return None
    _lying(d, paper)
    if not panel:
        d.copies = copies
        return PrinterJob(d.dc, title, d)
    if d.dc:
        gdi32.DeleteDC(d.dc)
    d.dc, d.owner = None, owner
    d.flags = PD_RETURNDC | PD_NOSELECTION | PD_COPIES | (0 if all else PD_PAGENUMS)
    d.first, d.last, d.least, d.most = max(1, min(first, 65535)), max(1, min(last, 65535)), 1, 65535
    d.copies = max(1, copies)
    chosen = comdlg32.PrintDlgW(ctypes.byref(d))
    for handle in (d.devmode, d.devnames):
        if handle:
            kernel32.GlobalFree(handle)
    return PrinterJob(d.dc, title, d) if chosen and d.dc else None


def choose_paper(owner, paper, margins):
    d = PAGESETUPDLGW()
    d.size, d.owner, d.flags = ctypes.sizeof(d), owner, PSD_MARGINS | PSD_HUNDREDTHS
    held = _default()
    if held.dc:
        gdi32.DeleteDC(held.dc)
        held.dc = None
    _lying(held, paper)
    d.devmode, d.devnames = held.devmode, held.devnames
    k = 2540 / 72                                                     # hundredths of a millimetre to a point
    d.margins = W.RECT(*(int(m * k) for m in margins))
    if not comdlg32.PageSetupDlgW(ctypes.byref(d)):
        return None
    m = d.margins
    return (round(d.paper.x / k), round(d.paper.y / k)), tuple(v / k for v in (m.left, m.top, m.right, m.bottom))
