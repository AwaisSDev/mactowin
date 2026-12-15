"""Ren'Py visual novels: game/ and renpy/ are portable; add the Windows runtime from the SDK."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Optional

from .. import pe
from ..bundle import MacBundle
from ..download import RemoteZip, cache_dir, url_exists
from ..util import Log, MacToWinError, copy_tree_resolving_links
from .base import FULL, ConvertContext, ConvertResult, Converter, Detection


def _autorun(bundle: MacBundle) -> Optional[Path]:
    p = bundle.resources / "autorun"
    if (p / "renpy").is_dir() and (p / "game").is_dir():
        return p
    return None


def renpy_version(autorun: Path) -> Optional[str]:
    for f in ("renpy/vc_version.py", "renpy/__init__.py"):
        p = autorun / f
        if p.exists():
            text = p.read_text("utf-8", "replace")
            m = re.search(r"^version\s*=\s*['\"](\d+\.\d+\.\d+)", text, re.M) or \
                re.search(r"version_tuple\s*=\s*\((\d+),\s*(\d+),\s*(\d+)", text)
            if m:
                return ".".join(m.groups()) if len(m.groups()) == 3 else m.group(1)
    return None


class RenPyConverter(Converter):
    name = "renpy"
    title = "Ren'Py"

    def detect(self, bundle: MacBundle) -> Optional[Detection]:
        auto = _autorun(bundle)
        if not auto:
            return None
        version = renpy_version(auto)
        det = Detection("renpy", "Ren'Py", FULL, 0.97, version, ["Contents/Resources/autorun/{game,renpy}"])
        libs = [p.name for p in (auto / "lib").iterdir()] if (auto / "lib").is_dir() else []
        mac_lib = next((x for x in libs if "mac" in x), None)
        det.data.update({"autorun": str(auto), "mac_lib": mac_lib,
                         "py_prefix": mac_lib.split("-")[0] if mac_lib and mac_lib.startswith("py") else ""})
        scripts = sorted(p for p in auto.glob("*.py"))
        det.data["script"] = scripts[0].name if scripts else None
        if not version:
            det.notes.append("Ren'Py version not found; pass --runtime-version")
        return det

    def convert(self, bundle: MacBundle, det: Detection, ctx: ConvertContext) -> ConvertResult:
        version = ctx.runtime_version or det.version
        if not version:
            raise MacToWinError("Could not determine the Ren'Py version; pass --runtime-version (e.g. 8.3.4)")
        if ctx.arch != "x64":
            ctx.note("Ren'Py ships x64 Windows binaries only; using x64")
        url = None
        for name in (f"renpy-{version}-sdk.zip", f"renpy-{version}-sdk.7z.exe"):
            cand = f"https://www.renpy.org/dl/{version}/{name}"
            if name.endswith(".zip") and url_exists(cand):
                url = cand
                break
        if not url:
            raise MacToWinError(f"Ren'Py SDK {version} not found on renpy.org")
        auto = Path(det.data["autorun"])
        out = ctx.out_dir
        # game files
        for item in auto.iterdir():
            if item.name == "lib":
                continue
            if item.is_dir():
                copy_tree_resolving_links(item, out / item.name)
            else:
                shutil.copy2(item.resolve(), out / item.name)
        lib_out = out / "lib"
        for item in (auto / "lib").iterdir():
            if "mac" in item.name:
                continue
            if item.is_dir():
                copy_tree_resolving_links(item, lib_out / item.name)
            else:
                lib_out.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, lib_out / item.name)

        # Windows runtime pieces from the SDK, fetched individually with range requests
        rz = RemoteZip(url)
        prefix = det.data.get("py_prefix") or "py3"
        win_dir = None
        for n in rz.names():
            m = re.search(r"/lib/((?:py\d-)?windows-x86_64)/", n)
            if m and (m.group(1).startswith(prefix) or not prefix):
                win_dir = m.group(1)
                break
        if not win_dir:
            raise MacToWinError("Windows runtime not found in the Ren'Py SDK archive")
        root = rz.names()[0].split("/")[0]
        cache = cache_dir() / "renpy" / version
        members = [n for n in rz.names() if f"/lib/{win_dir}/" in n and not n.endswith("/")]
        members.append(f"{root}/renpy.exe")
        Log.info(f"Fetching the Ren'Py {version} Windows runtime ({len(members)} files) from the SDK")
        for n in members:
            rel = n.split("/", 1)[1]
            cached = cache / rel
            if not cached.exists():
                rz.extract(n, cached, quiet=True)
            target = out / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(cached, target)

        script = det.data.get("script")
        exe = out / f"{ctx.exe_name}.exe"
        if script and Path(script).stem != ctx.exe_name:
            # renpy.exe runs "<its own name>.py"
            shutil.move(str(out / script), out / f"{ctx.exe_name}.py")
        pe.edit_executable(out / "renpy.exe", icon_entries=ctx.icon_entries,
                           version=self.version_info(bundle, ctx, exe.name), out=exe)
        (out / "renpy.exe").unlink()
        return ConvertResult(exe, f"Ren'Py {version} Windows runtime (x64)", {"renpy_version": version})
