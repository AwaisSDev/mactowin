"""macOS's text encodings: CFStringEncoding and NSStringEncoding numbers, Python codecs, IANA charset
names and the names macOS shows for them (CFStringGetNameOfEncoding).

An NSStringEncoding is either one of Foundation's own small numbers (NSUTF8StringEncoding = 4, ...)
or a CFStringEncoding with the top bit set (0x80000000 | cf), which is what
CFStringConvertEncodingToNSStringEncoding gives for encodings Foundation never numbered.
"""

from __future__ import annotations

from typing import Dict, List, NamedTuple, Optional


class Encoding(NamedTuple):
    cf: int
    ns: int                 # 0: none of Foundation's own numbers (use 0x80000000 | cf)
    codec: Optional[str]    # Python codec, None where Python has none
    iana: Optional[str]
    name: str


def _e(cf, ns, codec, iana, name):
    return Encoding(cf, ns, codec, iana, name)


TABLE: List[Encoding] = [
    _e(0x0000, 30, "mac_roman", "macintosh", "Western (Mac OS Roman)"),
    _e(0x0001, 0, "shift_jis", "x-mac-japanese", "Japanese (Mac OS)"),
    _e(0x0002, 0, "big5", "x-mac-trad-chinese", "Traditional Chinese (Mac OS)"),
    _e(0x0003, 0, "euc_kr", "x-mac-korean", "Korean (Mac OS)"),
    _e(0x0004, 0, None, "x-mac-arabic", "Arabic (Mac OS)"),
    _e(0x0005, 0, None, "x-mac-hebrew", "Hebrew (Mac OS)"),
    _e(0x0006, 0, "mac_greek", "x-mac-greek", "Greek (Mac OS)"),
    _e(0x0007, 0, "mac_cyrillic", "x-mac-cyrillic", "Cyrillic (Mac OS)"),
    _e(0x0019, 0, "gb2312", "x-mac-simp-chinese", "Simplified Chinese (Mac OS)"),
    _e(0x001D, 0, "mac_latin2", "x-mac-centraleurroman", "Central European (Mac OS)"),
    _e(0x0021, 6, None, "x-mac-symbol", "Symbol (Mac OS)"),
    _e(0x0023, 0, "mac_turkish", "x-mac-turkish", "Turkish (Mac OS)"),
    _e(0x0024, 0, "mac_croatian", "x-mac-croatian", "Croatian (Mac OS)"),
    _e(0x0025, 0, "mac_iceland", "x-mac-icelandic", "Icelandic (Mac OS)"),
    _e(0x0026, 0, "mac_romanian", "x-mac-romanian", "Romanian (Mac OS)"),
    _e(0x0098, 0, "mac_cyrillic", "x-mac-ukrainian", "Ukrainian (Mac OS)"),
    _e(0x0100, 10, "utf-16", "utf-16", "Unicode (UTF-16)"),
    _e(0x04000100, 0, "utf-7", "utf-7", "Unicode (UTF-7)"),
    _e(0x08000100, 4, "utf-8", "utf-8", "Unicode (UTF-8)"),
    _e(0x0C000100, 0x8C000100, "utf-32", "utf-32", "Unicode (UTF-32)"),
    _e(0x10000100, 0x90000100, "utf-16-be", "utf-16be", "Unicode (UTF-16BE)"),
    _e(0x14000100, 0x94000100, "utf-16-le", "utf-16le", "Unicode (UTF-16LE)"),
    _e(0x18000100, 0x98000100, "utf-32-be", "utf-32be", "Unicode (UTF-32BE)"),
    _e(0x1C000100, 0x9C000100, "utf-32-le", "utf-32le", "Unicode (UTF-32LE)"),
    _e(0x0201, 5, "latin-1", "iso-8859-1", "Western (ISO Latin 1)"),
    _e(0x0202, 9, "iso8859_2", "iso-8859-2", "Central European (ISO Latin 2)"),
    _e(0x0203, 0, "iso8859_3", "iso-8859-3", "Western (ISO Latin 3)"),
    _e(0x0204, 0, "iso8859_4", "iso-8859-4", "Central European (ISO Latin 4)"),
    _e(0x0205, 0, "iso8859_5", "iso-8859-5", "Cyrillic (ISO 8859-5)"),
    _e(0x0206, 0, "iso8859_6", "iso-8859-6", "Arabic (ISO 8859-6)"),
    _e(0x0207, 0, "iso8859_7", "iso-8859-7", "Greek (ISO 8859-7)"),
    _e(0x0208, 0, "iso8859_8", "iso-8859-8", "Hebrew (ISO 8859-8)"),
    _e(0x0209, 0, "iso8859_9", "iso-8859-9", "Turkish (ISO Latin 5)"),
    _e(0x020A, 0, "iso8859_10", "iso-8859-10", "Nordic (ISO Latin 6)"),
    _e(0x020B, 0, "iso8859_11", "iso-8859-11", "Thai (ISO 8859-11)"),
    _e(0x020D, 0, "iso8859_13", "iso-8859-13", "Baltic (ISO Latin 7)"),
    _e(0x020E, 0, "iso8859_14", "iso-8859-14", "Celtic (ISO Latin 8)"),
    _e(0x020F, 0, "iso8859_15", "iso-8859-15", "Western (ISO Latin 9)"),
    _e(0x0210, 0, "iso8859_16", "iso-8859-16", "Romanian (ISO Latin 10)"),
    _e(0x0400, 0, "cp437", "cp437", "Latin-US (DOS)"),
    _e(0x0405, 0, "cp737", "ibm737", "Greek (DOS)"),
    _e(0x0406, 0, "cp775", "ibm775", "Baltic (DOS)"),
    _e(0x0410, 0, "cp850", "ibm850", "Western (DOS Latin 1)"),
    _e(0x0412, 0, "cp852", "ibm852", "Central European (DOS Latin 2)"),
    _e(0x0413, 0, "cp855", "ibm855", "Cyrillic (DOS)"),
    _e(0x0414, 0, "cp857", "ibm857", "Turkish (DOS)"),
    _e(0x0419, 0, "cp866", "cp866", "Russian (DOS)"),
    _e(0x041D, 0, "cp874", "windows-874", "Thai (Windows, DOS)"),
    _e(0x0420, 8, "cp932", "shift_jis", "Japanese (Windows, DOS)"),
    _e(0x0421, 0, "cp936", "gbk", "Simplified Chinese (Windows, DOS)"),
    _e(0x0422, 0, "cp949", "ks_c_5601-1987", "Korean (Windows, DOS)"),
    _e(0x0423, 0, "cp950", "big5", "Traditional Chinese (Windows, DOS)"),
    _e(0x0500, 12, "cp1252", "windows-1252", "Western (Windows Latin 1)"),
    _e(0x0501, 15, "cp1250", "windows-1250", "Central European (Windows Latin 2)"),
    _e(0x0502, 11, "cp1251", "windows-1251", "Cyrillic (Windows)"),
    _e(0x0503, 13, "cp1253", "windows-1253", "Greek (Windows)"),
    _e(0x0504, 14, "cp1254", "windows-1254", "Turkish (Windows Latin 5)"),
    _e(0x0505, 0, "cp1255", "windows-1255", "Hebrew (Windows)"),
    _e(0x0506, 0, "cp1256", "windows-1256", "Arabic (Windows)"),
    _e(0x0507, 0, "cp1257", "windows-1257", "Baltic (Windows)"),
    _e(0x0508, 0, "cp1258", "windows-1258", "Vietnamese (Windows)"),
    _e(0x0600, 1, "ascii", "us-ascii", "Western (ASCII)"),
    _e(0x0632, 0, "gb18030", "gb18030", "Chinese (GB 18030)"),
    _e(0x0820, 21, "iso2022_jp", "iso-2022-jp", "Japanese (ISO 2022-JP)"),
    _e(0x0830, 0, None, "iso-2022-cn", "Chinese (ISO 2022-CN)"),
    _e(0x0840, 0, "iso2022_kr", "iso-2022-kr", "Korean (ISO 2022-KR)"),
    _e(0x0920, 3, "euc_jp", "euc-jp", "Japanese (EUC)"),
    _e(0x0930, 0, "gb2312", "gb2312", "Simplified Chinese (GB 2312)"),
    _e(0x0931, 0, None, "euc-tw", "Traditional Chinese (EUC)"),
    _e(0x0940, 0, "euc_kr", "euc-kr", "Korean (EUC)"),
    _e(0x0A01, 0, "shift_jis", "shift_jis", "Japanese (Shift JIS)"),
    _e(0x0A02, 0, "koi8_r", "koi8-r", "Cyrillic (KOI8-R)"),
    _e(0x0A03, 0, "big5", "big5", "Traditional Chinese (Big 5)"),
    _e(0x0A04, 0, "mac_roman", "x-mac-roman-latin1", "Western (Mac Mail)"),
    _e(0x0A05, 0, "hz", "hz-gb-2312", "Simplified Chinese (HZ GB 2312)"),
    _e(0x0A06, 0, "big5hkscs", "big5-hkscs", "Traditional Chinese (Big 5 HKSCS)"),
    _e(0x0A08, 0, "koi8_u", "koi8-u", "Ukrainian (KOI8-U)"),
    _e(0x0B01, 2, "latin-1", "x-nextstep", "Western (NextStep)"),
    _e(0x0BFF, 7, "ascii", None, "Non-lossy ASCII"),
    _e(0x0C02, 0, "cp037", "ibm037", "Western (EBCDIC Latin 1)"),
]

BY_CF: Dict[int, Encoding] = {e.cf: e for e in TABLE}
BY_NS: Dict[int, Encoding] = {e.ns: e for e in TABLE if e.ns}
BY_IANA: Dict[str, Encoding] = {e.iana: e for e in reversed(TABLE) if e.iana}
INVALID = 0xFFFFFFFF            # kCFStringEncodingInvalidId


def ns_from_cf(cf: int) -> int:
    e = BY_CF.get(cf & 0xFFFFFFFF)
    if e is None:
        return 0 if cf & 0xFFFFFFFF == INVALID else 0x80000000 | (cf & 0xFFFFFFFF)
    return e.ns or (0x80000000 | e.cf)


def cf_from_ns(ns: int) -> int:
    ns &= 0xFFFFFFFF
    e = BY_NS.get(ns)
    if e is not None:
        return e.cf
    if ns & 0x80000000:
        return ns & 0x7FFFFFFF
    return INVALID


def by_ns(ns: int) -> Optional[Encoding]:
    return BY_CF.get(cf_from_ns(ns))


def codec_for_ns(ns: int) -> Optional[str]:
    e = by_ns(ns)
    return e.codec if e else None


def codec_for_cf(cf: int) -> Optional[str]:
    e = BY_CF.get(cf & 0xFFFFFFFF)
    return e.codec if e else None


def available_ns() -> List[int]:
    """The NSStringEncodings +[NSString availableStringEncodings] lists (those with a codec)."""
    return [e.ns or (0x80000000 | e.cf) for e in TABLE if e.codec]


def available_cf() -> List[int]:
    return [e.cf for e in TABLE if e.codec]
