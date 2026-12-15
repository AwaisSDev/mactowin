"""Electron apps: reuse app.asar / app folder with the official Windows Electron runtime."""

from __future__ import annotations

import json
import re
import shutil
import zipfile
from pathlib import Path
from typing import List, Optional

from .. import npm, pe
from ..asar import Asar
from ..bundle import MacBundle
from ..download import download, fetch_bytes, parse_shasums
from ..macho import is_macho_magic, scan_strings
from ..util import Log, MacToWinError, copy_tree_resolving_links, safe_extract_zip
from .base import FULL, PARTIAL, ConvertContext, ConvertResult, Converter, Detection

MAC_ONLY_RESOURCE_SUFFIXES = (".icns", ".lproj", ".car", ".nib", ".storyboardc", ".provisionprofile")
SKIP_RESOURCES = {"default_app.asar", "electron.asar", "Info.plist", "PkgInfo", "_CodeSignature"}


class AppTree:
    """Uniform access to an Electron app payload, packed (asar) or not."""

    def __init__(self, resources_out: Path):
        self.res = resources_out
        self.asar: Optional[Asar] = None
        asar_path = resources_out / "app.asar"
        if asar_path.exists():
            self.asar = Asar(asar_path)
            self._files = list(self.asar.files().keys())
        else:
            app = resources_out / "app"
            self._files = [p.relative_to(app).as_posix() for p in app.rglob("*") if p.is_file()] if app.exists() else []
        self.dirty = False

    def files(self) -> List[str]:
        return self._files

    def list(self, prefix: str) -> List[str]:
        prefix = prefix.rstrip("/") + "/"
        return [f for f in self._files if f.startswith(prefix)]

    def read(self, path: str) -> Optional[bytes]:
        try:
            if self.asar:
                return self.asar.read(path)
            return (self.res / "app" / path).read_bytes()
        except (KeyError, OSError):
            return None

    def write(self, path: str, data: bytes) -> None:
        if self.asar:
            tmp = self.asar.unpacked_dir / path
            tmp.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_bytes(data)
            self.asar.add_unpacked_file(path, tmp)
            self.dirty = True
        else:
            t = self.res / "app" / path
            t.parent.mkdir(parents=True, exist_ok=True)
            t.write_bytes(data)
        if path not in self._files:
            self._files.append(path)

    def is_unpacked(self, path: str) -> bool:
        if not self.asar:
            return True
        e = self.asar.get_entry(path)
        return bool(e and e.get("unpacked"))

    def save(self) -> None:
        if self.asar and self.dirty:
            self.asar.save()


def electron_version(bundle: MacBundle) -> Optional[str]:
    v = bundle.framework_version("Electron Framework.framework")
    if v and re.match(r"^\d+\.\d+\.\d+", v):
        return v
    fw_bin = bundle.frameworks / "Electron Framework.framework" / "Electron Framework"
    if fw_bin.exists():
        found = scan_strings(fw_bin.resolve(), [rb"Electron/(\d+\.\d+\.\d+(?:-[\w.]+)?)"])
        for m in found.values():
            return m.group(1).decode()
    return None


class ElectronConverter(Converter):
    name = "electron"
    title = "Electron"

    def detect(self, bundle: MacBundle) -> Optional[Detection]:
        fw = bundle.frameworks / "Electron Framework.framework"
        res = bundle.resources
        has_app = (res / "app.asar").exists() or (res / "app").is_dir()
        if not fw.exists() and not has_app:
            return None
        evidence = []
        if fw.exists():
            evidence.append("Contents/Frameworks/Electron Framework.framework")
        if (res / "app.asar").exists():
            evidence.append("Contents/Resources/app.asar")
        elif (res / "app").is_dir():
            evidence.append("Contents/Resources/app/")
        if not fw.exists():
            # app/ folders exist in other frameworks too; need package.json
            if not (res / "app" / "package.json").exists() and not (res / "app.asar").exists():
                return None
        version = electron_version(bundle)
        det = Detection("electron", "Electron", FULL, 0.98 if fw.exists() else 0.6, version, evidence)
        if not has_app:
            det.support = PARTIAL
            det.notes.append("No app.asar or app/ folder found: the app may be the default Electron shell")
        # quick native module scan for the report
        natives = {p.relative_to(res / "app.asar.unpacked").as_posix()
                   for p in (res / "app.asar.unpacked").rglob("*.node")} if (res / "app.asar.unpacked").exists() else set()
        if (res / "app").is_dir():
            natives |= {p.relative_to(res / "app").as_posix() for p in (res / "app").rglob("*.node")}
        if (res / "app.asar").exists():
            try:
                natives |= {p for p in Asar(res / "app.asar").files() if p.endswith(".node")}
            except Exception:  # noqa: BLE001
                pass
        if natives:
            det.notes.append(f"{len(natives)} native Node addon(s) found; mactowin will look for Windows builds")
            det.data["native_count"] = len(natives)
        return det

    # ------------------------------------------------------------------
    def convert(self, bundle: MacBundle, det: Detection, ctx: ConvertContext) -> ConvertResult:
        version = ctx.runtime_version or det.version
        if not version:
            version = self._version_from_package(bundle)
            if not version:
                raise MacToWinError("Could not determine the Electron version; pass --runtime-version")
            ctx.warn(f"Electron version guessed from package.json: {version}")
        arch = ctx.arch
        base = f"https://github.com/electron/electron/releases/download/v{version}"
        zip_name = f"electron-v{version}-win32-{arch}.zip"
        sha = None
        try:
            sums = parse_shasums(fetch_bytes(f"{base}/SHASUMS256.txt", cache_name=f"electron-{version}-SHASUMS256.txt",
                                             max_age=None).decode())
            sha = sums.get(zip_name)
        except Exception as e:  # noqa: BLE001
            ctx.warn(f"Could not fetch Electron checksums ({e}); continuing without verification")
        runtime_zip = download(f"{base}/{zip_name}", sha256=sha)
        out = ctx.out_dir
        with zipfile.ZipFile(runtime_zip) as zf:
            safe_extract_zip(zf, out)

        exe = out / f"{ctx.exe_name}.exe"
        (out / "electron.exe").replace(exe)
        res_out = out / "resources"
        (res_out / "default_app.asar").unlink(missing_ok=True)

        self._copy_resources(bundle, res_out, ctx)
        tree = AppTree(res_out)
        if not tree.files():
            ctx.warn("The app payload is empty; the result will show the default Electron window")

        self._fix_native_modules(tree, version, ctx)
        tree.save()

        pe.edit_executable(exe, icon_entries=ctx.icon_entries,
                           version=self.version_info(bundle, ctx, exe.name))
        return ConvertResult(exe, f"Electron {version} ({arch})", {"electron_version": version})

    def _version_from_package(self, bundle: MacBundle) -> Optional[str]:
        res = bundle.resources
        pj = None
        if (res / "app.asar").exists():
            try:
                pj = json.loads(Asar(res / "app.asar").read("package.json"))
            except Exception:  # noqa: BLE001
                pj = None
        elif (res / "app" / "package.json").exists():
            pj = json.loads((res / "app" / "package.json").read_text("utf-8"))
        if not pj:
            return None
        for sect in ("devDependencies", "dependencies"):
            spec = (pj.get(sect) or {}).get("electron")
            if spec:
                m = re.search(r"(\d+\.\d+\.\d+)", spec)
                if m:
                    return m.group(1)
        return None

    def _copy_resources(self, bundle: MacBundle, res_out: Path, ctx: ConvertContext) -> None:
        res = bundle.resources
        if not res.exists():
            return
        for item in sorted(res.iterdir()):
            if item.name in SKIP_RESOURCES or item.name.endswith(MAC_ONLY_RESOURCE_SUFFIXES):
                continue
            target = res_out / item.name
            if item.is_dir():
                copy_tree_resolving_links(item, target)
            elif item.is_file():
                shutil.copy2(item.resolve(), target)
        # report Mach-O executables shipped as extra resources (ffmpeg, helpers, ...)
        macho_files = []
        for p in res_out.rglob("*"):
            if p.is_file() and p.suffix != ".node":
                try:
                    with open(p, "rb") as f:
                        if is_macho_magic(f.read(8)):
                            macho_files.append(p.relative_to(res_out).as_posix())
                except OSError:
                    pass
        if macho_files:
            shown = ", ".join(macho_files[:6]) + (" ..." if len(macho_files) > 6 else "")
            ctx.warn(f"{len(macho_files)} macOS-only helper binaries were copied but cannot run on Windows: {shown}")

    def _fix_native_modules(self, tree: AppTree, version: str, ctx: ConvertContext) -> None:
        natives = [f for f in tree.files() if f.endswith(".node")]
        if not natives:
            return
        handled_pkgs = set()
        for rel in natives:
            data = tree.read(rel)
            if data is not None and not is_macho_magic(data[:8]):
                continue  # already a non-mac binary (e.g. a bundled Windows prebuild)
            root = npm.find_package_root(rel)
            if not root:
                ctx.warn(f"Native addon {rel} is not inside node_modules; it must be rebuilt for Windows manually")
                continue
            pkg_root, pkg_name = root
            if pkg_root in handled_pkgs:
                continue
            handled_pkgs.add(pkg_root)
            pj_raw = tree.read(f"{pkg_root}/package.json")
            pj = json.loads(pj_raw) if pj_raw else {}
            pver = pj.get("version", "")
            mod = npm.NativeModule(rel, pkg_root, pj.get("name", pkg_name), pver, pj)
            if not pver:
                ctx.warn(f"Native addon {rel}: package version unknown, cannot fetch a Windows build")
                continue
            if ctx.options.get("offline"):
                res = npm.Resolution(False, detail="offline")
            else:
                Log.info(f"Looking for a Windows build of native addon {mod.package_name}@{pver} ...")
                try:
                    res = npm.resolve_native_module(mod, runtime="electron", runtime_version=version, arch=ctx.arch,
                                                    read_file=tree.read, list_files=tree.list)
                except MacToWinError as e:
                    res = npm.Resolution(False, detail=str(e))
            if res.ok:
                for path, blob in res.files.items():
                    tree.write(path, blob)
                ctx.note(f"Native addon {mod.package_name}@{pver}: Windows binary from {res.method}")
            else:
                ctx.warn(f"Native addon {mod.package_name}@{pver} has no Windows build available "
                         f"({res.detail}). Rebuild it on Windows with `npx @electron/rebuild` and replace "
                         f"resources/{'app.asar.unpacked' if tree.asar else 'app'}/{pkg_root}.")
