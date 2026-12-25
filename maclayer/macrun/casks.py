"""Mac apps by name: ``cask:<name>`` is looked up in Homebrew's catalogue, which gives the address where the app's maker publishes it
and the checksum of that file. Archives (.dmg, .zip, .pkg...) are unpacked into the cache once."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Optional

from ..util import Log, MacLayerError, windows_safe_name
from .homebrew import INTEL_TAGS, wanted_arch

CASK_API = "https://formulae.brew.sh/api/cask/{}.json"
ARCHIVES = (".dmg", ".zip", ".pkg", ".mpkg", ".xip", ".7z", ".tar", ".tbz", ".tar.bz2", ".tar.xz", ".txz", ".tgz", ".tar.gz")


def is_archive(path: Path) -> bool:
    return path.name.lower().endswith(ARCHIVES) and path.is_file()


def resolve_cask(spec: str) -> Path:
    """'cask:hex-fiend' -> the .app, downloaded and unpacked."""
    from ..download import download, fetch_json

    token = spec[5:] if spec.startswith("cask:") else spec
    if not re.fullmatch(r"[a-z0-9][a-z0-9@._+-]*", token):
        raise MacLayerError(f"“{token}” is not a name of Homebrew's catalogue of apps (https://formulae.brew.sh/cask/)")
    try:
        about = fetch_json(CASK_API.format(token), cache_name=f"cask-{token}.json", max_age=24 * 3600)
    except OSError as e:
        raise MacLayerError(f"Homebrew's catalogue of apps has no “{token}” ({e}): see https://formulae.brew.sh/cask/") from e
    if wanted_arch() == "x86_64":                           # (what it says first is for the newest Mac, with Apple silicon)
        other = about.get("variations") or {}
        about = {**about, **next((other[tag] for tag in INTEL_TAGS if tag in other), {})}
    url, sha = about["url"], about.get("sha256")
    ending = next((e for e in sorted(ARCHIVES, key=len, reverse=True) if url.split("?")[0].lower().endswith(e)), "")
    name = windows_safe_name(f"{token}-{about['version']}-{wanted_arch()}")
    agent = (about.get("url_specs") or {}).get("user_agent")
    file = download(url, filename=name + ending, sha256=None if sha in (None, "no_check") else sha, subdir="casks",
                    headers={"User-Agent": agent} if agent and not agent.startswith(":") else None)
    if not ending:                                          # (an address that does not tell what is there)
        with open(file, "rb") as f:
            ending = ".zip" if f.read(2) == b"PK" else ".dmg"
        file = Path(shutil.copy2(file, file.with_name(name + ending)))
    wanted = next((a["app"][0] for a in about.get("artifacts", []) if isinstance(a.get("app"), list)), None)
    return unpacked_app(file, wanted if isinstance(wanted, str) else None)


def unpacked_app(archive: Path, wanted: Optional[str] = None) -> Path:
    """The app in a .dmg, .zip or .pkg, unpacked into the cache. (wanted: its name, if there are several.)"""
    from ..download import cache_dir
    from ..inputs import InputWorkspace, find_app_bundles

    stat = archive.stat()
    mark = hashlib.sha256(f"{archive.resolve()}|{stat.st_size}|{stat.st_mtime_ns}".encode()).hexdigest()[:12]
    folder = cache_dir() / "apps" / f"{windows_safe_name(archive.name)[:40]}-{mark}"
    if not folder.is_dir():
        folder.parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix="unpack-", dir=folder.parent))
        try:
            with InputWorkspace(archive, workdir=tmp / "x"):
                pass
            os.replace(tmp / "x", folder)
        except OSError:
            if not folder.is_dir():                         # (another process may have been quicker)
                raise
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    apps = find_app_bundles(folder, max_depth=6)
    if not apps:
        raise MacLayerError(f"No app in {archive.name}")
    app = next((a for a in apps if wanted and a.name == os.path.basename(wanted)), apps[0])
    if len(apps) > 1:
        Log.info(f"{archive.name} has {len(apps)} apps; this is {app.name}")
    return app
