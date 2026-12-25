"""Small shared helpers: logging, errors, safe file operations."""

from __future__ import annotations

import os
import re
import shutil
import stat
import sys
import tarfile
import zipfile
from pathlib import Path
from typing import Iterable, Optional


class MacLayerError(Exception):
    """An error that should be shown to the user without a traceback."""


class Log:
    """Tiny logger with verbosity levels; prints to stderr."""

    verbosity = 1  # 0 = quiet, 1 = normal, 2 = verbose

    @classmethod
    def info(cls, msg: str) -> None:
        if cls.verbosity >= 1:
            print(f"[maclayer] {msg}", file=sys.stderr, flush=True)

    @classmethod
    def debug(cls, msg: str) -> None:
        if cls.verbosity >= 2:
            print(f"[maclayer:debug] {msg}", file=sys.stderr, flush=True)

    @classmethod
    def warn(cls, msg: str) -> None:
        print(f"[maclayer] WARNING: {msg}", file=sys.stderr, flush=True)


_INVALID_WIN_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def windows_safe_name(name: str, fallback: str = "App") -> str:
    """Turn an arbitrary app name into a valid Windows file name stem."""
    cleaned = _INVALID_WIN_CHARS.sub("", name).strip().rstrip(". ")
    if not cleaned:
        cleaned = fallback
    if cleaned.upper() in _RESERVED:
        cleaned = f"{cleaned}_"
    return cleaned[:120]


def _is_within(base: Path, target: Path) -> bool:
    try:
        target.resolve().relative_to(base.resolve())
        return True
    except ValueError:
        return False


def safe_extract_zip(zf: zipfile.ZipFile, dest: Path, members: Optional[Iterable[str]] = None) -> None:
    """Extract a zip without allowing path traversal; restores unix exec bits and symlinks."""
    dest.mkdir(parents=True, exist_ok=True)
    infos = zf.infolist() if members is None else [zf.getinfo(m) for m in members]
    for info in infos:
        name = info.filename.replace("\\", "/")
        if name.startswith("/") or ".." in Path(name).parts:
            raise MacLayerError(f"Refusing to extract unsafe path from archive: {info.filename}")
        target = dest / name
        if not _is_within(dest, target):
            raise MacLayerError(f"Refusing to extract unsafe path from archive: {info.filename}")
        mode = (info.external_attr >> 16) & 0xFFFF
        if info.is_dir() or name.endswith("/"):
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if stat.S_ISLNK(mode):
            link_target = zf.read(info).decode("utf-8", "replace")
            _make_symlink_or_copy_later(target, link_target)
            continue
        with zf.open(info) as src, open(target, "wb") as out:
            shutil.copyfileobj(src, out, 1024 * 1024)
        if mode & 0o111 and os.name != "nt":
            target.chmod(target.stat().st_mode | 0o755)


_PENDING_LINKS: list = []


def _make_symlink_or_copy_later(target: Path, link_target: str) -> None:
    """Symlinks inside mac bundles (frameworks) are common; create them if possible."""
    try:
        if target.exists() or target.is_symlink():
            target.unlink()
        os.symlink(link_target, target)
    except OSError:
        # Windows without developer mode: remember and materialise as copies later.
        _PENDING_LINKS.append((target, link_target))


def materialize_pending_links() -> None:
    while _PENDING_LINKS:
        target, link_target = _PENDING_LINKS.pop(0)
        src = (target.parent / link_target)
        try:
            if src.is_dir():
                shutil.copytree(src, target, dirs_exist_ok=True)
            elif src.exists():
                shutil.copy2(src, target)
        except OSError:
            pass


def safe_extract_tar(tf: tarfile.TarFile, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for member in tf.getmembers():
        name = member.name
        if name.startswith("/") or ".." in Path(name).parts:
            raise MacLayerError(f"Refusing to extract unsafe path from archive: {name}")
        if member.islnk() and (member.linkname.startswith("/") or ".." in Path(member.linkname).parts):
            raise MacLayerError(f"Refusing hard link out of the archive: {name}")
        if os.name == "nt":                                   # (names that Windows does not allow, such as oo::Slot.ntcl)
            member.name = re.sub(r'[<>:"|?*\x00-\x1f]', "_", name)
            if member.islnk():
                member.linkname = re.sub(r'[<>:"|?*\x00-\x1f]', "_", member.linkname)
    try:
        tf.extractall(dest, filter="data")  # type: ignore[call-arg]
    except TypeError:  # Python < 3.12
        tf.extractall(dest)


def copy_tree_resolving_links(src: Path, dst: Path, ignore=None) -> None:
    """Copy a directory, turning symlinks into real files (Windows-friendly).

    Links that point outside the tree or are dangling are skipped.
    """
    src = Path(src)
    dst = Path(dst)
    dst.mkdir(parents=True, exist_ok=True)
    root_resolved = src.resolve()
    for entry in sorted(os.listdir(src)):
        if ignore and ignore(src / entry):
            continue
        s = src / entry
        d = dst / entry
        if s.is_symlink():
            real = s.resolve()
            if not real.exists():
                continue
            if s.is_dir():
                # Avoid infinite loops on framework "Current" links: copy the real dir.
                copy_tree_resolving_links(real, d, ignore)
            else:
                shutil.copy2(real, d)
        elif s.is_dir():
            copy_tree_resolving_links(s, d, ignore)
        else:
            shutil.copy2(s, d)
    _ = root_resolved


def rmtree(path: Path) -> None:
    def onerror(func, p, _exc):
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            pass

    if Path(path).exists():
        shutil.rmtree(path, onerror=onerror)


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def version_tuple(v: str) -> tuple:
    parts = []
    for p in re.split(r"[.\-+]", v):
        parts.append(int(p) if p.isdigit() else 0)
    return tuple(parts)


def windows_arch(arch: str) -> str:
    a = arch.lower()
    if a in ("x64", "amd64", "x86_64"):
        return "x64"
    if a in ("arm64", "aarch64"):
        return "arm64"
    if a in ("ia32", "x86", "i386", "i686"):
        return "ia32"
    raise MacLayerError(f"Unknown target architecture: {arch} (use x64, arm64 or ia32)")
