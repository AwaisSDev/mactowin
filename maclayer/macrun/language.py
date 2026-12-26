"""The user's languages and country, as macOS writes them: en_US, zh_Hans_CN."""

from __future__ import annotations

import functools
import os
import re
from typing import List

# names of .lproj folders from before there were codes
OLD_NAMES = {"en": "English", "de": "German", "fr": "French", "es": "Spanish", "it": "Italian", "ja": "Japanese", "nl": "Dutch"}


def _from_environment() -> str:
    for var in ("LC_ALL", "LC_TIME", "LANG"):
        name = (os.environ.get(var) or "").split(".")[0].split("@")[0]
        if re.fullmatch(r"[a-z]{2,3}([_-][A-Za-z]{4})?([_-]([A-Z]{2}|\d{3}))?", name):
            return name.replace("-", "_")
    return ""


@functools.lru_cache(None)
def _from_windows() -> tuple:
    """(the languages of the user interface: en-US..., the country whose formats are used: US)"""
    import ctypes

    kernel = ctypes.WinDLL("kernel32")                                # type: ignore[attr-defined]
    n, size = ctypes.c_ulong(), ctypes.c_ulong()
    tags: List[str] = []
    if kernel.GetUserPreferredUILanguages(8, ctypes.byref(n), None, ctypes.byref(size)) and size.value:       # MUI_LANGUAGE_NAME
        names = ctypes.create_unicode_buffer(size.value)
        if kernel.GetUserPreferredUILanguages(8, ctypes.byref(n), names, ctypes.byref(size)):
            tags = [t for t in names[:size.value].split("\0") if t]
    own = ctypes.create_unicode_buffer(85)
    place = own.value if kernel.GetUserDefaultLocaleName(own, 85) else ""
    country = re.search(r"-([A-Z]{2}|\d{3})(?:_|$)", place)
    return tags or ([place] if re.match(r"[a-z]{2,3}\b", place) else []), country[1] if country else ""


def identifier() -> str:
    """NSLocale's: the first language with the country."""
    name = _from_environment()
    if name:
        return name
    if os.name == "nt":
        tags, country = _from_windows()
        if tags:
            parts = tags[0].split("-")
            country = country or next((p for p in parts[1:] if re.fullmatch(r"[A-Z]{2}|\d{3}", p)), "")
            return "_".join([p for p in parts if not re.fullmatch(r"[A-Z]{2}|\d{3}", p)] + ([country] if country else []))
    else:
        import locale

        try:
            name = (locale.getlocale()[0] or "").split(".")[0]
        except ValueError:
            name = ""
        if re.fullmatch(r"[a-z]{2,3}_[A-Z]{2}", name):
            return name
    return "en_US"


def languages() -> List[str]:
    """NSLocale.preferredLanguages: en-US, de-DE..."""
    if not _from_environment() and os.name == "nt" and _from_windows()[0]:
        return list(_from_windows()[0])
    return [identifier().replace("_", "-")]


def folders() -> List[str]:
    """The names a folder with the user's translation may have (without .lproj), the best ones first."""
    out: List[str] = []
    for tag in languages():
        parts = tag.split("-")
        for k in range(len(parts), 0, -1):
            out += ["-".join(parts[:k]), "_".join(parts[:k])]
        if len(parts) > 2:
            out.append(f"{parts[0]}_{parts[-1]}")
        if parts[0] in OLD_NAMES:
            out.append(OLD_NAMES[parts[0]])
    return list(dict.fromkeys(out))
