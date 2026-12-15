"""npm registry helpers and Windows replacements for macOS-only Node native addons."""

from __future__ import annotations

import base64
import hashlib
import io
import re
import tarfile
import urllib.error
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .download import download, fetch_bytes, fetch_json
from .util import Log, MacToWinError

REGISTRY = "https://registry.npmjs.org"


def _quote(name: str) -> str:
    return name.replace("/", "%2F")


def package_meta(name: str, version: str) -> Optional[dict]:
    try:
        return fetch_json(f"{REGISTRY}/{_quote(name)}/{version}", cache_name=f"npm-{_quote(name)}-{version}.json",
                          max_age=None)
    except (MacToWinError, urllib.error.HTTPError, ValueError):
        return None


def fetch_tarball(name: str, version: str) -> Optional[Path]:
    meta = package_meta(name, version)
    if not meta:
        return None
    dist = meta.get("dist", {})
    url = dist.get("tarball")
    if not url:
        return None
    path = download(url, filename=f"{_quote(name)}-{version}.tgz", subdir="npm")
    integ = dist.get("integrity", "")
    if integ.startswith("sha512-"):
        digest = base64.b64encode(hashlib.sha512(path.read_bytes()).digest()).decode()
        if digest != integ[7:]:
            path.unlink(missing_ok=True)
            raise MacToWinError(f"npm integrity check failed for {name}@{version}")
    return path


def tar_members(path: Path) -> Dict[str, bytes]:
    out = {}
    with tarfile.open(path) as tf:
        for m in tf.getmembers():
            if m.isfile():
                f = tf.extractfile(m)
                if f:
                    out[m.name] = f.read()
    return out


_ABI_CACHE: Optional[list] = None


def electron_abi(electron_version: str) -> Optional[str]:
    """NODE_MODULE_VERSION for an Electron version, from the node-abi package's registry."""
    global _ABI_CACHE
    major = electron_version.split(".")[0]
    if _ABI_CACHE is None:
        try:
            latest = fetch_json(f"{REGISTRY}/node-abi/latest", cache_name="npm-node-abi-latest.json")
            tgz = fetch_tarball("node-abi", latest["version"])
            if tgz:
                import json

                _ABI_CACHE = json.loads(tar_members(tgz)["package/abi_registry.json"])
        except Exception as e:  # noqa: BLE001
            Log.debug(f"could not load node-abi registry: {e}")
            _ABI_CACHE = []
    for entry in _ABI_CACHE or []:
        if entry.get("runtime") == "electron" and str(entry.get("target", "")).split(".")[0] == major:
            return str(entry["abi"])
    return None


# --------------------------------------------------------------------------- native addon resolution

@dataclass
class NativeModule:
    """A macOS .node file found inside an Electron/NW.js app."""
    rel_path: str             # path of the .node file inside the app (posix)
    package_root: str         # e.g. node_modules/better-sqlite3
    package_name: str
    package_version: str
    package_json: dict = field(default_factory=dict)


@dataclass
class Resolution:
    ok: bool
    method: str = ""
    # files to write: path inside app -> bytes
    files: Dict[str, bytes] = field(default_factory=dict)
    # mac .node paths that become obsolete (left in place but harmless)
    replaces: List[str] = field(default_factory=list)
    detail: str = ""


_PLATFORM_PKG = re.compile(r"^(?P<base>.+)-(darwin|macos|mac|osx)-(?P<arch>arm64|x64|universal|x86_64)$")


def _win_platform_names(base: str, arch: str) -> List[str]:
    return [f"{base}-win32-{arch}-msvc", f"{base}-win32-{arch}", f"{base}-windows-{arch}",
            f"{base}-win32-{arch}-gnu"]


def resolve_native_module(mod: NativeModule, *, runtime: str, runtime_version: str, arch: str,
                          read_file: Callable[[str], Optional[bytes]],
                          list_files: Callable[[str], List[str]]) -> Resolution:
    """Find Windows binaries for a macOS native addon.

    runtime: "electron" or "node-webkit"; read_file/list_files read from the app tree.
    """
    name, version, pkg_root = mod.package_name, mod.package_version, mod.package_root
    tries: List[str] = []

    # 0) prebuildify packages often ship every platform already.
    existing = [p for p in list_files(pkg_root) if f"win32-{arch}" in p and p.endswith(".node")]
    if existing:
        return Resolution(True, "bundled prebuilds", detail=f"already contains {existing[0]}")

    # 1) napi-rs / esbuild style platform packages: foo-darwin-arm64 -> foo-win32-x64-msvc
    m = _PLATFORM_PKG.match(name)
    if m:
        base = m.group("base")
        for cand in _win_platform_names(base, arch):
            tries.append(cand)
            tgz = _safe_tarball(cand, version)
            if not tgz:
                continue
            parent = pkg_root[: -len(name)]  # ".../node_modules/"
            files = {f"{parent}{cand}/{k[len('package/'):]}": v for k, v in tar_members(tgz).items()
                     if k.startswith("package/")}
            return Resolution(True, f"npm platform package {cand}@{version}", files=files, replaces=[mod.rel_path])

    # 2) prebuilds/win32-<arch>/ inside the published npm tarball (prebuildify / node-gyp-build)
    tgz = _safe_tarball(name, version)
    tries.append(f"{name}@{version} npm tarball")
    if tgz:
        members = tar_members(tgz)
        pre = {k: v for k, v in members.items() if k.startswith(f"package/prebuilds/win32-{arch}/")}
        if pre:
            files = {f"{pkg_root}/{k[len('package/'):]}": v for k, v in pre.items()}
            return Resolution(True, "prebuilds from npm tarball", files=files, replaces=[mod.rel_path])

    pj = mod.package_json or {}
    # 3) node-pre-gyp "binary" config
    binary = pj.get("binary") if isinstance(pj.get("binary"), dict) else None
    if binary and binary.get("host") and binary.get("module_path"):
        res = _node_pre_gyp(mod, binary, runtime, runtime_version, arch)
        if res:
            return res
        tries.append("node-pre-gyp release")

    # 4) prebuild-install GitHub release assets
    repo = _github_repo(pj)
    if repo:
        res = _prebuild_install(mod, repo, runtime, runtime_version, arch, binary)
        if res:
            return res
        tries.append(f"prebuild GitHub release ({repo})")

    return Resolution(False, detail="tried: " + ", ".join(tries))


def _safe_tarball(name: str, version: str) -> Optional[Path]:
    try:
        return fetch_tarball(name, version)
    except (MacToWinError, urllib.error.HTTPError) as e:
        Log.debug(f"tarball {name}@{version}: {e}")
        return None


def _github_repo(pj: dict) -> Optional[str]:
    repo = pj.get("repository")
    url = repo.get("url", "") if isinstance(repo, dict) else (repo or "")
    if isinstance(url, str):
        m = re.search(r"github\.com[/:]([^/]+/[^/.#]+)", url)
        if m:
            return m.group(1)
        m = re.match(r"^(?:github:)?([\w.-]+/[\w.-]+)$", url)
        if m:
            return m.group(1)
    return None


def _extract_tgz_files(data: bytes) -> Dict[str, bytes]:
    out = {}
    with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        for m in tf.getmembers():
            if m.isfile() and ".." not in Path(m.name).parts:
                f = tf.extractfile(m)
                if f:
                    out[m.name.lstrip("./")] = f.read()
    return out


def _try_fetch(url: str) -> Optional[bytes]:
    try:
        Log.debug(f"trying {url}")
        return fetch_bytes(url)
    except (MacToWinError, urllib.error.HTTPError, urllib.error.URLError):
        return None


def _prebuild_install(mod: NativeModule, repo: str, runtime: str, rver: str, arch: str,
                      binary: Optional[dict]) -> Optional[Resolution]:
    name = mod.package_name.split("/")[-1]
    v = mod.package_version
    candidates = []
    abi = electron_abi(rver) if runtime == "electron" else None
    if abi:
        candidates.append(f"{name}-v{v}-electron-v{abi}-win32-{arch}.tar.gz")
    napi_versions = (binary or {}).get("napi_versions") or [3, 4, 5, 6, 7, 8, 9]
    for n in sorted(napi_versions, reverse=True):
        candidates.append(f"{name}-v{v}-napi-v{n}-win32-{arch}.tar.gz")
    for c in candidates:
        data = _try_fetch(f"https://github.com/{repo}/releases/download/v{v}/{c}")
        if not data:
            continue
        files = {f"{mod.package_root}/{k}": d for k, d in _extract_tgz_files(data).items()}
        return Resolution(True, f"prebuild release asset {c}", files=files, replaces=[mod.rel_path])
    return None


def _node_pre_gyp(mod: NativeModule, binary: dict, runtime: str, rver: str, arch: str) -> Optional[Resolution]:
    major_minor = ".".join(rver.split(".")[:2])
    napi = binary.get("napi_versions") or [None]
    for napi_v in sorted(napi, key=lambda x: x or 0, reverse=True):
        subs = {
            "name": mod.package_name.split("/")[-1], "version": mod.package_version,
            "module_name": binary.get("module_name", ""), "platform": "win32", "arch": arch,
            "configuration": "Release", "toolset": "", "libc": "unknown",
            "node_abi": f"electron-v{major_minor}" if runtime == "electron" else f"node-webkit-v{rver}",
            "napi_build_version": str(napi_v) if napi_v else "",
            "node_napi_label": f"napi-v{napi_v}" if napi_v else f"electron-v{major_minor}",
        }

        def expand(t: str) -> str:
            return re.sub(r"\{(\w+)\}", lambda m: subs.get(m.group(1), m.group(0)), t)

        host = binary["host"].rstrip("/") + "/"
        remote = expand(binary.get("remote_path", "")).strip("/")
        pkg = expand(binary.get("package_name", "{module_name}-v{version}-{node_abi}-{platform}-{arch}.tar.gz"))
        url = host + (remote + "/" if remote else "") + pkg
        data = _try_fetch(url)
        if not data:
            continue
        module_path = expand(binary["module_path"]).lstrip("./")
        files = {}
        for k, d in _extract_tgz_files(data).items():
            fname = k.split("/")[-1]
            files[f"{mod.package_root}/{module_path.rstrip('/')}/{fname}"] = d
        return Resolution(True, f"node-pre-gyp binary {pkg}", files=files, replaces=[mod.rel_path])
    return None


def find_package_root(rel_path: str) -> Optional[Tuple[str, str]]:
    """'node_modules/@a/b/build/Release/x.node' -> ('node_modules/@a/b', '@a/b')."""
    parts = rel_path.split("/")
    idx = None
    for i, p in enumerate(parts):
        if p == "node_modules":
            idx = i
    if idx is None or idx + 1 >= len(parts):
        return None
    if parts[idx + 1].startswith("@") and idx + 2 < len(parts):
        name = "/".join(parts[idx + 1: idx + 3])
        root = "/".join(parts[: idx + 3])
    else:
        name = parts[idx + 1]
        root = "/".join(parts[: idx + 2])
    return root, name
