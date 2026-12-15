"""Turn whatever the user gave us (.app, .zip, .dmg, .pkg, .tar.gz) into a .app folder on disk."""

from __future__ import annotations

import gzip
import io
import lzma
import os
import shutil
import struct
import subprocess
import tarfile
import tempfile
import zipfile
import zlib
from pathlib import Path
from typing import List, Optional

from .bundle import find_app_bundles
from .util import Log, MacToWinError, materialize_pending_links, safe_extract_tar, safe_extract_zip


def find_7zip() -> Optional[str]:
    for name in ("7zz", "7z", "7za", "7z.exe"):
        p = shutil.which(name)
        if p:
            return p
    if os.name == "nt":
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                     os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")):
            cand = Path(base) / "7-Zip" / "7z.exe"
            if cand.exists():
                return str(cand)
    return None


def _run_7z(archive: Path, dest: Path) -> None:
    seven = find_7zip()
    if not seven:
        raise MacToWinError(
            f"Extracting {archive.suffix} files needs 7-Zip. Install it from https://www.7-zip.org/ "
            "(Windows) or your package manager (p7zip / 7zip), or extract the .app yourself and pass "
            "the .app folder to mactowin.")
    dest.mkdir(parents=True, exist_ok=True)
    # -snl keeps symlinks as links where possible; -y answers prompts.
    cmd = [seven, "x", "-y", "-snl", f"-o{dest}", str(archive)]
    Log.debug("running " + " ".join(cmd))
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if proc.returncode not in (0, 1):  # 1 = warnings (e.g. unsupported HFS+ metadata)
        # Older 7-Zip builds do not know -snl.
        cmd.remove("-snl")
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if proc.returncode not in (0, 1):
            raise MacToWinError(f"7-Zip could not extract {archive}:\n{proc.stdout[-2000:]}")


# --------------------------------------------------------------------------- xar (.pkg)

def _xar_extract(pkg: Path, dest: Path) -> List[Path]:
    """Minimal xar reader for flat .pkg installers. Returns extracted Payload paths."""
    import xml.etree.ElementTree as ET

    with open(pkg, "rb") as f:
        hdr = f.read(28)
        if hdr[:4] != b"xar!":
            raise MacToWinError(f"{pkg} is not a flat .pkg (xar) archive")
        hsize, _ver, toc_c, _toc_u, _cksum = struct.unpack(">HHQQI", hdr[4:28])
        f.seek(hsize)
        toc = zlib.decompress(f.read(toc_c))
        heap = hsize + toc_c
        root = ET.fromstring(toc)
        payloads: List[Path] = []

        def walk(node, prefix: Path):
            for fe in node.findall("file"):
                name = fe.findtext("name") or ""
                if not name or "/" in name or name in ("..", "."):
                    continue
                typ = fe.findtext("type") or "file"
                p = prefix / name
                if typ == "directory":
                    (dest / p).mkdir(parents=True, exist_ok=True)
                    walk(fe, p)
                    continue
                data_el = fe.find("data")
                if data_el is None:
                    continue
                off = int(data_el.findtext("offset") or 0)
                length = int(data_el.findtext("length") or 0)
                enc = data_el.find("encoding")
                style = enc.get("style") if enc is not None else ""
                f.seek(heap + off)
                blob = f.read(length)
                if "gzip" in (style or "") or "zlib" in (style or ""):
                    blob = zlib.decompress(blob)
                elif "bzip2" in (style or ""):
                    import bz2
                    blob = bz2.decompress(blob)
                out = dest / p
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(blob)
                if name == "Payload":
                    payloads.append(out)

        walk(root.find("toc"), Path())
        return payloads


def _pbzx_decompress(data: bytes) -> bytes:
    """Apple's pbzx stream (chunked xz) used by newer installer payloads."""
    if data[:4] != b"pbzx":
        raise ValueError("not pbzx")
    pos = 12
    out = io.BytesIO()
    while pos < len(data):
        _flags, length = struct.unpack_from(">QQ", data, pos)
        pos += 16
        chunk = data[pos:pos + length]
        pos += length
        out.write(lzma.decompress(chunk) if chunk[:6] == b"\xfd7zXZ\x00" else chunk)
    return out.getvalue()


def _cpio_extract(data: bytes, dest: Path) -> None:
    """Extract an odc ("070707") or newc ("070701") cpio archive."""
    pos = 0
    links = []
    while pos < len(data):
        magic = data[pos:pos + 6]
        if magic == b"070707":
            h = data[pos:pos + 76]
            mode = int(h[18:24], 8)
            namesize = int(h[59:65], 8)
            filesize = int(h[65:76], 8)
            name = data[pos + 76: pos + 76 + namesize - 1].decode("utf-8", "replace")
            body_start = pos + 76 + namesize
            body = data[body_start: body_start + filesize]
            pos = body_start + filesize
        elif magic in (b"070701", b"070702"):
            h = data[pos:pos + 110]
            mode = int(h[14:22], 16)
            filesize = int(h[54:62], 16)
            namesize = int(h[94:102], 16)
            name = data[pos + 110: pos + 110 + namesize - 1].decode("utf-8", "replace")
            body_start = (pos + 110 + namesize + 3) & ~3
            body = data[body_start: body_start + filesize]
            pos = (body_start + filesize + 3) & ~3
        else:
            break
        if name == "TRAILER!!!":
            break
        name = name.lstrip("./") if name not in (".",) else ""
        if not name or ".." in Path(name).parts:
            continue
        target = dest / name
        kind = mode & 0o170000
        if kind == 0o040000:
            target.mkdir(parents=True, exist_ok=True)
        elif kind == 0o120000:
            links.append((target, body.decode("utf-8", "replace")))
        elif kind == 0o100000:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
            if mode & 0o111 and os.name != "nt":
                target.chmod(0o755)
    for target, link in links:
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.symlink(link, target)
        except OSError:
            src = target.parent / link
            if src.is_file():
                shutil.copy2(src, target)
            elif src.is_dir():
                shutil.copytree(src, target, dirs_exist_ok=True)


def extract_pkg(pkg: Path, dest: Path) -> None:
    raw = dest / "_xar"
    payloads = _xar_extract(pkg, raw)
    if not payloads:
        raise MacToWinError(f"No Payload found in {pkg}")
    for i, payload in enumerate(payloads):
        data = payload.read_bytes()
        if data[:2] == b"\x1f\x8b":
            data = gzip.decompress(data)
        elif data[:4] == b"pbzx":
            data = _pbzx_decompress(data)
        elif data[:6] == b"\xfd7zXZ\x00":
            data = lzma.decompress(data)
        _cpio_extract(data, dest / f"payload{i}")


# --------------------------------------------------------------------------- entry point

class InputWorkspace:
    """Context manager yielding the list of .app bundles found in the input."""

    def __init__(self, source: Path, workdir: Optional[Path] = None):
        self.source = Path(source)
        self._tmp: Optional[tempfile.TemporaryDirectory] = None
        self.workdir = workdir

    def __enter__(self) -> List[Path]:
        src = self.source
        if not src.exists():
            raise MacToWinError(f"Input not found: {src}")
        if src.is_dir():
            apps = find_app_bundles(src)
            if not apps:
                raise MacToWinError(f"No .app bundle found in {src}")
            return apps
        if self.workdir is None:
            self._tmp = tempfile.TemporaryDirectory(prefix="mactowin-in-")
            dest = Path(self._tmp.name)
        else:
            dest = Path(self.workdir)
            dest.mkdir(parents=True, exist_ok=True)
        name = src.name.lower()
        Log.info(f"Extracting {src.name} ...")
        if zipfile.is_zipfile(src) and not name.endswith((".dmg", ".pkg")):
            with zipfile.ZipFile(src) as zf:
                safe_extract_zip(zf, dest)
            materialize_pending_links()
        elif name.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz", ".tbz", ".txz")):
            with tarfile.open(src) as tf:
                safe_extract_tar(tf, dest)
        elif name.endswith(".pkg") or name.endswith(".mpkg"):
            with open(src, "rb") as f:
                magic = f.read(4)
            if magic == b"xar!":
                extract_pkg(src, dest)
            else:
                _run_7z(src, dest)
        elif name.endswith((".dmg", ".sparseimage", ".iso", ".7z", ".rar", ".xip")):
            _run_7z(src, dest)
            # A DMG sometimes contains a .pkg instead of an .app.
            if not find_app_bundles(dest, max_depth=5):
                for pkg in list(dest.rglob("*.pkg")):
                    if pkg.is_file():
                        extract_pkg(pkg, dest / (pkg.stem + "_pkg"))
        else:
            raise MacToWinError(f"Don't know how to open {src.name}. Supported: .app, .zip, .dmg, .pkg, .tar.gz")
        apps = find_app_bundles(dest, max_depth=6)
        if not apps:
            raise MacToWinError(f"No .app bundle found inside {src.name}")
        return apps

    def __exit__(self, *exc) -> None:
        if self._tmp is not None:
            try:
                self._tmp.cleanup()
            except OSError:
                pass
