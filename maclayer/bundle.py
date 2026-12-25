"""Representation of a macOS application bundle (Something.app)."""

from __future__ import annotations

import plistlib
import re
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Dict, Iterator, List, Optional

from .macho import MachOInfo, is_macho, parse_macho
from .util import MacLayerError, windows_safe_name


def read_plist(path: Path) -> dict:
    try:
        with open(path, "rb") as f:
            data = plistlib.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        # Some hand-written plists contain stray characters; try a lenient decode.
        try:
            raw = Path(path).read_bytes()
            raw = re.sub(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]", b"", raw)
            data = plistlib.loads(raw)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}


@dataclass
class NativeBinary:
    path: Path
    rel: str
    info: MachOInfo


@dataclass
class MacBundle:
    path: Path
    info: Dict = field(default_factory=dict)

    @classmethod
    def open(cls, path: Path) -> "MacBundle":
        path = Path(path)
        contents = path / "Contents"
        if not contents.is_dir():
            raise MacLayerError(f"{path} does not look like a macOS .app bundle (no Contents folder)")
        info = read_plist(contents / "Info.plist") if (contents / "Info.plist").exists() else {}
        return cls(path=path, info=info)

    # -- basic paths -------------------------------------------------------
    @property
    def contents(self) -> Path:
        return self.path / "Contents"

    @property
    def resources(self) -> Path:
        return self.contents / "Resources"

    @property
    def frameworks(self) -> Path:
        return self.contents / "Frameworks"

    @property
    def macos_dir(self) -> Path:
        return self.contents / "MacOS"

    # -- metadata ----------------------------------------------------------
    @property
    def name(self) -> str:
        for key in ("CFBundleDisplayName", "CFBundleName"):
            v = self.info.get(key)
            if isinstance(v, str) and v.strip() and "$(" not in v:
                return v.strip()
        return self.path.name[:-4] if self.path.name.endswith(".app") else self.path.name

    @property
    def safe_name(self) -> str:
        return windows_safe_name(self.name)

    @property
    def identifier(self) -> str:
        return str(self.info.get("CFBundleIdentifier", ""))

    @property
    def version(self) -> str:
        v = self.info.get("CFBundleShortVersionString") or self.info.get("CFBundleVersion") or "1.0.0"
        return str(v)

    @property
    def copyright(self) -> str:
        return str(self.info.get("NSHumanReadableCopyright", ""))

    @property
    def executable(self) -> Optional[Path]:
        exe = self.info.get("CFBundleExecutable")
        if exe and (self.macos_dir / exe).exists():
            return self.macos_dir / exe
        if self.macos_dir.is_dir():
            for p in sorted(self.macos_dir.iterdir()):
                if p.is_file():
                    return p
        return None

    @cached_property
    def executable_info(self) -> Optional[MachOInfo]:
        exe = self.executable
        return parse_macho(exe) if exe else None

    @property
    def executable_is_script(self) -> bool:
        exe = self.executable
        if not exe:
            return False
        try:
            with open(exe, "rb") as f:
                return f.read(2) == b"#!"
        except OSError:
            return False

    @property
    def icon_file(self) -> Optional[Path]:
        name = self.info.get("CFBundleIconFile")
        candidates = []
        if isinstance(name, str) and name:
            candidates.append(self.resources / name)
            if not name.endswith(".icns"):
                candidates.append(self.resources / f"{name}.icns")
        for c in candidates:
            if c.is_file():
                return c
        icns = sorted(self.resources.glob("*.icns")) if self.resources.is_dir() else []
        # Prefer something that looks like the app icon over document icons.
        for c in icns:
            if c.stem.lower() in ("appicon", "icon", "app", self.name.lower(), "electron"):
                return c
        return icns[0] if icns else None

    # -- scanning ----------------------------------------------------------
    def iter_files(self) -> Iterator[Path]:
        for p in self.path.rglob("*"):
            if p.is_file() and not p.is_symlink():
                yield p

    def native_binaries(self, root: Optional[Path] = None, limit: int = 2000) -> List[NativeBinary]:
        """Every Mach-O file under root (default: the whole bundle)."""
        root = root or self.path
        out: List[NativeBinary] = []
        for p in root.rglob("*"):
            if len(out) >= limit:
                break
            try:
                if p.is_symlink() or not p.is_file() or p.stat().st_size < 64:
                    continue
            except OSError:
                continue
            if is_macho(p):
                info = parse_macho(p)
                if info:
                    out.append(NativeBinary(p, str(p.relative_to(self.path)), info))
        return out

    def framework_names(self) -> List[str]:
        if not self.frameworks.is_dir():
            return []
        return sorted(p.name for p in self.frameworks.iterdir())

    def framework_version(self, framework: str) -> Optional[str]:
        fw = self.frameworks / framework
        for plist in (fw / "Resources" / "Info.plist", fw / "Versions" / "A" / "Resources" / "Info.plist",
                      fw / "Versions" / "Current" / "Resources" / "Info.plist"):
            if plist.exists():
                info = read_plist(plist)
                v = info.get("CFBundleShortVersionString") or info.get("CFBundleVersion")
                if v:
                    return str(v)
        return None


def find_app_bundles(root: Path, max_depth: int = 4) -> List[Path]:
    """Locate .app bundles inside an extracted archive/disk image (not nested helper apps)."""
    root = Path(root)
    if root.name.endswith(".app") and (root / "Contents").is_dir():
        return [root]
    found: List[Path] = []

    def walk(d: Path, depth: int) -> None:
        if depth > max_depth:
            return
        try:
            entries = sorted(d.iterdir())
        except OSError:
            return
        for e in entries:
            if e.is_symlink():
                continue
            if e.is_dir():
                if e.name.endswith(".app") and (e / "Contents").is_dir():
                    found.append(e)
                elif not e.name.startswith((".", "__MACOSX")):
                    walk(e, depth + 1)

    walk(root, 0)
    return found
