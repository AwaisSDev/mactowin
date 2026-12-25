"""Create branded launcher .exe files from the prebuilt stub in maclayer/launcher/."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from . import pe
from .util import MacLayerError

LAUNCHER_DIR = Path(__file__).parent / "launcher"


def stub_path(console: bool) -> Path:
    name = "launcher-cli.exe" if console else "launcher-gui.exe"
    p = LAUNCHER_DIR / name
    if not p.exists():
        # Source checkout without prebuilt binaries: try to build with mingw-w64.
        if shutil.which("x86_64-w64-mingw32-gcc") and shutil.which("make"):
            subprocess.run(["make", "-C", str(LAUNCHER_DIR)], check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not p.exists():
            raise MacLayerError(f"Launcher stub {name} is missing. Build it with `make -C {LAUNCHER_DIR}` "
                                "(needs mingw-w64) or reinstall maclayer.")
    return p


def launch_config(exe: str, args: Iterable[str] = (), cwd: Optional[str] = None,
                  env: Optional[Dict[str, str]] = None, wait: bool = True) -> str:
    lines = [f"exe={exe}"]
    for a in args:
        if "\n" in a or "\r" in a:
            raise MacLayerError("Launcher arguments cannot contain newlines")
        lines.append(f"arg={a}")
    if cwd:
        lines.append(f"cwd={cwd}")
    for k, v in (env or {}).items():
        lines.append(f"env={k}={v}")
    lines.append(f"wait={'1' if wait else '0'}")
    return "\n".join(lines) + "\n"


def make_launcher(dest: Path, config: str, *, console: bool = False,
                  icon_entries: Optional[List[Tuple[int, bytes]]] = None,
                  version: Optional[dict] = None) -> Path:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    pe.edit_executable(stub_path(console), icon_entries=icon_entries, version=version,
                       rcdata={"MACLAYER": config.encode("utf-8")}, out=dest)
    return dest
