"""Godot games: the .pck data pack is platform independent; pair it with the
official Windows export template of the same engine version."""

from __future__ import annotations

import shutil
import struct
from pathlib import Path
from typing import Optional, Tuple

from .. import pe
from ..bundle import MacBundle
from ..download import fetch_zip_member, url_exists
from ..macho import scan_strings
from ..util import Log, MacToWinError
from .base import FULL, NONE, PARTIAL, ConvertContext, ConvertResult, Converter, Detection

PCK_MAGIC = b"GDPC"


def read_pck_header(path: Path, offset: int = 0) -> Optional[dict]:
    try:
        with open(path, "rb") as f:
            f.seek(offset)
            head = f.read(4 + 4 * 5 + 8)
    except OSError:
        return None
    if head[:4] != PCK_MAGIC:
        return None
    fmt, major, minor, patch = struct.unpack_from("<IIII", head, 4)
    flags = struct.unpack_from("<I", head, 20)[0] if fmt >= 2 else 0
    return {"format": fmt, "major": major, "minor": minor, "patch": patch, "flags": flags,
            "encrypted": bool(flags & 1) if fmt >= 2 else False}


def list_pck_files(path: Path, offset: int = 0, limit: int = 200000) -> list:
    """File names stored in a (non-encrypted) pack. Best effort for formats 1-3."""
    names = []
    try:
        with open(path, "rb") as f:
            f.seek(offset)
            head = f.read(4 + 16 + 4 + 8 + 8 + 64)
            fmt = struct.unpack_from("<I", head, 4)[0]
            if fmt == 1:
                pos = offset + 4 + 16 + 64
            elif fmt == 2:
                if struct.unpack_from("<I", head, 20)[0] & 1:
                    return []
                pos = offset + 4 + 16 + 4 + 8 + 64
            elif fmt >= 3:
                flags = struct.unpack_from("<I", head, 20)[0]
                if flags & 1:
                    return []
                dir_off = struct.unpack_from("<Q", head, 32)[0]
                pos = offset + dir_off
            else:
                return []
            f.seek(pos)
            count = struct.unpack("<I", f.read(4))[0]
            if count > limit:
                return []
            for _ in range(count):
                plen = struct.unpack("<I", f.read(4))[0]
                if plen > 4096:
                    break
                names.append(f.read(plen).rstrip(b"\0").decode("utf-8", "replace"))
                f.read(8 + 8 + 16 + (4 if fmt >= 2 else 0))
    except (OSError, struct.error):
        return names
    return names


def find_embedded_pck(binary: Path) -> Optional[Tuple[int, int]]:
    """Godot can append the pack to the executable: ... [pck][u64 size]["GDPC"]."""
    try:
        size = binary.stat().st_size
        with open(binary, "rb") as f:
            f.seek(size - 12)
            tail = f.read(12)
        if tail[8:] == PCK_MAGIC:
            pck_size = struct.unpack("<Q", tail[:8])[0]
            start = size - 12 - pck_size
            if start > 0:
                return start, pck_size
    except OSError:
        pass
    return None


def godot_version_string(v: dict) -> str:
    return f"{v['major']}.{v['minor']}" + (f".{v['patch']}" if v["patch"] else "")


def template_name(major: int, arch: str) -> str:
    if major >= 4:
        return {"x64": "windows_release_x86_64.exe", "ia32": "windows_release_x86_32.exe",
                "arm64": "windows_release_arm64.exe"}[arch]
    return {"x64": "windows_64_release.exe", "ia32": "windows_32_release.exe"}.get(arch, "windows_64_release.exe")


class GodotConverter(Converter):
    name = "godot"
    title = "Godot Engine"

    def detect(self, bundle: MacBundle) -> Optional[Detection]:
        res = bundle.resources
        pcks = sorted(res.glob("*.pck")) if res.is_dir() else []
        exe = bundle.executable
        embedded = find_embedded_pck(exe) if exe else None
        status = None
        bin_version = None
        is_godot_binary = False
        if exe and (pcks or embedded or "godot" in bundle.identifier.lower()):
            found = scan_strings(exe, [rb"(\d+\.\d+(?:\.\d+)?)\.(stable|rc\d*|beta\d*|alpha\d*|dev\d*)\.(official|mono|custom_build)",
                                       rb"Godot Engine"], max_bytes=300 * 1024 * 1024)
            for pat, m in found.items():
                if b"Godot Engine" in pat:
                    is_godot_binary = True
                else:
                    bin_version = m.group(1).decode()
                    status = m.group(2).decode()
                    is_godot_binary = True
        if not pcks and not embedded and not is_godot_binary:
            return None
        evidence = []
        header = None
        pck_path = None
        if pcks:
            # Prefer the pack named after the executable.
            stem = exe.stem if exe else ""
            pck_path = next((p for p in pcks if p.stem == stem), pcks[0])
            header = read_pck_header(pck_path)
            evidence.append(f"Contents/Resources/{pck_path.name}")
        elif embedded:
            header = read_pck_header(exe, embedded[0])
            evidence.append("pack embedded in the executable")
        if is_godot_binary:
            evidence.append("executable contains the Godot engine signature")
        if not header and not is_godot_binary:
            return None
        version = godot_version_string(header) if header else bin_version
        det = Detection("godot", "Godot Engine", FULL, 0.97 if header else 0.6, version, evidence)
        det.data.update({"pck": str(pck_path) if pck_path else None, "embedded": embedded,
                         "status": status or "stable", "major": header["major"] if header else
                         int((version or "4").split(".")[0])})
        if header and header.get("encrypted"):
            det.support = NONE
            det.notes.append("The data pack is encrypted with a key compiled into the macOS engine binary; "
                             "the official Windows template cannot read it")
        dotnet = [p.name for p in res.iterdir() if p.is_dir() and p.name.startswith("data_")] if res.is_dir() else []
        if dotnet or (res / "GodotSharp").exists():
            det.support = NONE
            det.notes.append("This is a Godot .NET (C#) export; its bundled .NET runtime is macOS-specific. "
                             "Re-export from the Godot editor for Windows instead")
        native = [p.name for p in bundle.frameworks.iterdir()] if bundle.frameworks.is_dir() else []
        if native and det.support == FULL:
            det.support = PARTIAL
            det.notes.append(f"GDExtension/native libraries need Windows builds: {', '.join(native[:5])}")
        if not header:
            det.support = NONE
            det.notes.append("No .pck data pack found")
        else:
            src = (pck_path, 0) if pck_path else (exe, embedded[0])
            files = list_pck_files(*src)
            det.data["file_count"] = len(files)
            desktop = any(n.endswith((".s3tc.ctex", ".bptc.ctex", ".s3tc.stex")) for n in files)
            mobile = any(n.endswith((".etc2.ctex", ".astc.ctex", ".etc2.stex")) for n in files)
            if mobile and not desktop and det.support == FULL:
                det.support = PARTIAL
                det.notes.append("Textures were imported only for Apple Silicon (ETC2/ASTC); Windows GPUs need "
                                 "S3TC/BPTC, so compressed textures may fail to load")
        return det

    def convert(self, bundle: MacBundle, det: Detection, ctx: ConvertContext) -> ConvertResult:
        if det.support == NONE:
            raise MacToWinError("This Godot app cannot be converted: " + "; ".join(det.notes))
        version = ctx.runtime_version or det.version
        status = det.data.get("status", "stable")
        if ctx.runtime_version and "-" in ctx.runtime_version:
            version, status = ctx.runtime_version.split("-", 1)
        major = int(version.split(".")[0])
        if ctx.arch == "arm64" and major < 4:
            raise MacToWinError("Godot 3 has no Windows ARM64 template; use --arch x64")
        tag = f"{version}-{status}"
        fname = f"Godot_v{tag}_export_templates.tpz"
        url = None
        for repo in ("godot", "godot-builds"):
            candidate = f"https://github.com/godotengine/{repo}/releases/download/{tag}/{fname}"
            if url_exists(candidate):
                url = candidate
                break
        if not url:
            raise MacToWinError(f"Could not find Godot export templates for {tag}")
        member = f"templates/{template_name(major, ctx.arch)}"
        Log.info(f"Fetching only the Windows template from the Godot {tag} templates archive")
        template = fetch_zip_member(url, member, f"godot-{tag}-{Path(member).name}", subdir="godot")

        out = ctx.out_dir
        exe = out / f"{ctx.exe_name}.exe"
        pe.edit_executable(template, icon_entries=ctx.icon_entries,
                           version=self.version_info(bundle, ctx, exe.name), out=exe)
        pck_out = out / f"{ctx.exe_name}.pck"
        if det.data.get("pck"):
            shutil.copy2(det.data["pck"], pck_out)
        else:
            start, size = det.data["embedded"]
            with open(bundle.executable, "rb") as src, open(pck_out, "wb") as dst:
                src.seek(start)
                remaining = size
                while remaining:
                    chunk = src.read(min(remaining, 1024 * 1024))
                    if not chunk:
                        break
                    dst.write(chunk)
                    remaining -= len(chunk)
        # Extra loose files next to the pack (e.g. additional .pck, DLC folders) are copied as-is.
        for extra in bundle.resources.iterdir():
            if extra.suffix == ".pck" and str(extra) != det.data.get("pck"):
                shutil.copy2(extra, out / extra.name)
        return ConvertResult(exe, f"Godot {tag} Windows template ({ctx.arch})", {"godot_version": tag})
