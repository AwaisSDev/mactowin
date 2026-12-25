"""NW.js apps: copy app.nw next to the official Windows nw.exe."""

from __future__ import annotations

import re
import shutil
import zipfile
from pathlib import Path
from typing import Optional

from .. import pe
from ..bundle import MacBundle
from ..download import download, fetch_bytes, fetch_json, parse_shasums
from ..macho import is_macho_magic, scan_strings
from ..util import Log, MacLayerError, copy_tree_resolving_links, safe_extract_zip
from .base import FULL, PARTIAL, ConvertContext, ConvertResult, Converter, Detection

VERSIONS_URL = "https://nwjs.io/versions.json"


def _framework(bundle: MacBundle) -> Optional[Path]:
    p = bundle.frameworks / "nwjs Framework.framework"
    return p if p.exists() else None


def _chromium_version(fw: Path) -> Optional[str]:
    versions = fw / "Versions"
    if versions.is_dir():
        for v in sorted(versions.iterdir()):
            if re.match(r"^\d+\.\d+\.\d+\.\d+$", v.name):
                return v.name
    return None


def nw_version_for_chromium(chromium: str) -> Optional[str]:
    try:
        data = fetch_json(VERSIONS_URL, cache_name="nwjs-versions.json")
    except Exception as e:  # noqa: BLE001
        Log.debug(f"nwjs versions: {e}")
        return None
    for v in data.get("versions", []):
        if v.get("components", {}).get("chromium") == chromium:
            return v["version"].lstrip("v")
    return None


class NWjsConverter(Converter):
    name = "nwjs"
    title = "NW.js"

    def detect(self, bundle: MacBundle) -> Optional[Detection]:
        fw = _framework(bundle)
        app_nw = bundle.resources / "app.nw"
        if not fw and not app_nw.exists():
            return None
        evidence = []
        if fw:
            evidence.append("Contents/Frameworks/nwjs Framework.framework")
        if app_nw.exists():
            evidence.append("Contents/Resources/app.nw")
        version = None
        chromium = _chromium_version(fw) if fw else None
        if fw:
            fw_bin = fw / "nwjs Framework"
            if fw_bin.exists():
                found = scan_strings(fw_bin.resolve(), [rb"nwjs/(0\.\d+\.\d+)", rb"NWJS_VERSION[^0-9]{0,8}(0\.\d+\.\d+)"],
                                     max_bytes=400 * 1024 * 1024)
                for m in found.values():
                    version = m.group(1).decode()
                    break
        det = Detection("nwjs", "NW.js", FULL if app_nw.exists() else PARTIAL, 0.97 if fw else 0.6, version, evidence)
        det.data["chromium"] = chromium
        if not app_nw.exists():
            det.notes.append("No Contents/Resources/app.nw found; the app payload may be embedded elsewhere")
        return det

    def convert(self, bundle: MacBundle, det: Detection, ctx: ConvertContext) -> ConvertResult:
        version = ctx.runtime_version or det.version
        if not version and det.data.get("chromium"):
            version = nw_version_for_chromium(det.data["chromium"])
        if not version:
            raise MacLayerError("Could not determine the NW.js version; pass --runtime-version (e.g. 0.94.0)")
        version = version.lstrip("v")
        arch = {"x64": "x64", "ia32": "ia32", "arm64": "arm64"}[ctx.arch]
        base = f"https://dl.nwjs.io/v{version}"
        name = f"nwjs-v{version}-win-{arch}.zip"
        sha = None
        try:
            sha = parse_shasums(fetch_bytes(f"{base}/SHASUMS256.txt", cache_name=f"nwjs-{version}-SHASUMS256.txt",
                                            max_age=None).decode()).get(name)
        except Exception as e:  # noqa: BLE001
            ctx.warn(f"Could not fetch NW.js checksums ({e})")
        runtime_zip = download(f"{base}/{name}", sha256=sha)
        out = ctx.out_dir
        tmp = out / "_nw_runtime"
        with zipfile.ZipFile(runtime_zip) as zf:
            safe_extract_zip(zf, tmp)
        roots = [p for p in tmp.iterdir() if p.is_dir()]
        root = roots[0] if len(roots) == 1 else tmp
        for item in root.iterdir():
            shutil.move(str(item), out / item.name)
        shutil.rmtree(tmp, ignore_errors=True)

        app_nw = bundle.resources / "app.nw"
        target = out / "package.nw"
        if app_nw.is_dir():
            copy_tree_resolving_links(app_nw, target)
        elif app_nw.is_file():
            # zipped package: NW.js accepts a package.nw zip as well
            shutil.copy2(app_nw, target)
        natives = [p for p in target.rglob("*.node")] if target.is_dir() else []
        mac_natives = []
        for p in natives:
            with open(p, "rb") as f:
                if is_macho_magic(f.read(8)):
                    mac_natives.append(p.relative_to(out).as_posix())
        if mac_natives:
            ctx.warn("NW.js native addons must be rebuilt with nw-gyp for Windows: " + ", ".join(mac_natives[:5]))

        exe = out / f"{ctx.exe_name}.exe"
        (out / "nw.exe").replace(exe)
        pe.edit_executable(exe, icon_entries=ctx.icon_entries, version=self.version_info(bundle, ctx, exe.name))
        return ConvertResult(exe, f"NW.js {version} ({arch})", {"nwjs_version": version})
