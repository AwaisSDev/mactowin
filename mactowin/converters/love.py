"""LÖVE (love2d) games: the .love file is a portable zip; fuse it with the Windows love.exe."""

from __future__ import annotations

import re
import shutil
import zipfile
from pathlib import Path
from typing import Optional

from .. import pe
from ..bundle import MacBundle
from ..download import download
from ..util import MacToWinError, safe_extract_zip
from .base import FULL, ConvertContext, ConvertResult, Converter, Detection


def _find_love_file(bundle: MacBundle) -> Optional[Path]:
    if not bundle.resources.is_dir():
        return None
    loves = sorted(bundle.resources.glob("*.love"))
    return loves[0] if loves else None


def _version_from_conf(love_file: Path) -> Optional[str]:
    try:
        with zipfile.ZipFile(love_file) as zf:
            names = [n for n in zf.namelist() if n.endswith("conf.lua")]
            names.sort(key=len)
            if names:
                text = zf.read(names[0]).decode("utf-8", "replace")
                m = re.search(r"\.version\s*=\s*[\"'](\d+\.\d+(?:\.\d+)?)[\"']", text)
                if m:
                    return m.group(1)
    except zipfile.BadZipFile:
        pass
    return None


class LoveConverter(Converter):
    name = "love"
    title = "LÖVE"

    def detect(self, bundle: MacBundle) -> Optional[Detection]:
        love_fw = bundle.frameworks / "love.framework"
        love_file = _find_love_file(bundle)
        if not love_file and not love_fw.exists():
            return None
        evidence = []
        if love_fw.exists():
            evidence.append("Contents/Frameworks/love.framework")
        if love_file:
            evidence.append(f"Contents/Resources/{love_file.name}")
        version = bundle.framework_version("love.framework")
        if version:
            version = re.sub(r"[^\d.].*$", "", version)
        if not version and love_file:
            version = _version_from_conf(love_file)
        det = Detection("love", "LÖVE", FULL, 0.97 if love_file else 0.5, version, evidence)
        if not love_file:
            det.support = "none"
            det.notes.append("love.framework found but no .love game file (plain LÖVE runtime?)")
        else:
            det.data["love_file"] = str(love_file)
            try:
                with zipfile.ZipFile(love_file) as zf:
                    libs = [n for n in zf.namelist() if n.endswith((".dylib", ".so"))]
                if libs:
                    det.notes.append(f"Game bundles native Lua modules ({', '.join(libs[:3])}); "
                                     "they need Windows .dll equivalents")
            except zipfile.BadZipFile:
                det.notes.append(".love file is not a zip archive")
        return det

    def convert(self, bundle: MacBundle, det: Detection, ctx: ConvertContext) -> ConvertResult:
        love_file = Path(det.data["love_file"])
        version = ctx.runtime_version or det.version or "11.5"
        if not det.version and not ctx.runtime_version:
            ctx.warn("LÖVE version not detected; assuming 11.5")
        arch = {"x64": "win64", "ia32": "win32", "arm64": "win64"}[ctx.arch]
        if ctx.arch == "arm64":
            ctx.note("LÖVE has no native Windows ARM64 build; using x64 (runs under emulation)")
        url = f"https://github.com/love2d/love/releases/download/{version}/love-{version}-{arch}.zip"
        runtime_zip = download(url)
        out = ctx.out_dir
        tmp = out / "_love_runtime"
        with zipfile.ZipFile(runtime_zip) as zf:
            safe_extract_zip(zf, tmp)
        roots = [p for p in tmp.iterdir() if p.is_dir()]
        root = roots[0] if len(roots) == 1 else tmp
        love_exe = root / "love.exe"
        if not love_exe.exists():
            raise MacToWinError("love.exe not found in the LÖVE Windows runtime archive")
        for item in root.iterdir():
            if item.name in ("love.exe", "lovec.exe", "game.ico", "love.ico", "changes.txt", "readme.txt"):
                continue
            target = out / ("love-license.txt" if item.name == "license.txt" else item.name)
            shutil.move(str(item), target)

        exe = out / f"{ctx.exe_name}.exe"
        branded = out / "_branded.exe"
        pe.edit_executable(love_exe, icon_entries=ctx.icon_entries,
                           version=self.version_info(bundle, ctx, exe.name), out=branded)
        # Fusing = appending the .love zip to the executable (official LÖVE distribution method).
        with open(exe, "wb") as dst:
            for part in (branded, love_file):
                with open(part, "rb") as src:
                    shutil.copyfileobj(src, dst, 1024 * 1024)
        branded.unlink()
        shutil.rmtree(tmp, ignore_errors=True)
        return ConvertResult(exe, f"LÖVE {version} ({arch})", {"love_version": version})
