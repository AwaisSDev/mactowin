"""`maclayer run` and `maclayer wrap`: execute or package compiled macOS programs."""

from __future__ import annotations

import io
import os
import re
import shutil
import struct
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..util import Log, MacLayerError, safe_extract_tar, windows_safe_name
from .loader import CPUS, architecture, load_macho, slices

def resolve_program(target: Path, workdir: Optional[Path] = None) -> Tuple[Path, Dict[str, str]]:
    """Find the Mach-O executable to run and the macOS->host path mappings it needs.

    Accepts a Mach-O file, a .app bundle, a Homebrew bottle (.tar.gz), an extracted keg or
    ``brew:<formula>[/<program>]`` (downloads the formula's bottle, for Apple silicon unless MACLAYER_ARCH says x86_64),
    ``cask:<name>`` (an app from Homebrew's catalogue, downloaded from its maker), or an app in a .dmg, .zip or .pkg.
    """
    if str(target).startswith("brew:"):
        from .homebrew import resolve_formula

        target = resolve_formula(str(target))
    from .casks import is_archive, resolve_cask, unpacked_app

    if str(target).startswith("cask:"):
        target = resolve_cask(str(target))
    target = Path(target)
    if target.is_file() and target.name.endswith((".tar.gz", ".tgz")):
        dest = Path(workdir or tempfile.mkdtemp(prefix="maclayer-bottle-"))
        with tarfile.open(target) as tf:
            safe_extract_tar(tf, dest)
        kegs = [p for p in dest.glob("*/*") if (p / "bin").is_dir()]
        if not kegs and not list(dest.glob("**/*.app")):
            raise MacLayerError(f"{target.name} does not look like a Homebrew bottle, and there is no app in it")
        target = kegs[0] if kegs else target
    if is_archive(target):
        target = unpacked_app(target)
    if target.is_dir() and target.name.endswith(".app"):
        from ..bundle import MacBundle

        exe = MacBundle.open(target).executable
        if not exe:
            raise MacLayerError(f"{target} has no executable")
        return exe, {}
    if target.is_dir() and (target / "bin").is_dir():
        bins = sorted(p for p in (target / "bin").iterdir() if p.is_file() and _is_macho(p))
        if not bins:
            raise MacLayerError(f"No Mach-O executables in {target / 'bin'}")
        name = target.parent.name
        main = next((b for b in bins if b.name == name), bins[0])
        target = main
    if not target.is_file():
        raise MacLayerError(f"Not found: {target}")
    return target, homebrew_path_map(target)


def _is_macho(p: Path) -> bool:
    from ..macho import is_macho

    return is_macho(p)


def homebrew_path_map(exe: Path) -> Dict[str, str]:
    """Map Homebrew's install paths (compiled into the binary) to an extracted keg."""
    exe = exe.resolve()
    if exe.parent.name != "bin":
        return {}
    keg = exe.parent.parent              # .../<name>/<version>
    version = keg.name
    if not re.match(r"^[\w.+-]+$", version):
        return {}
    from .homebrew import PREFIXES, keg_path_map

    mapping: Dict[str, str] = keg_path_map(keg)
    for prefix in PREFIXES:
        for sub in ("share", "etc", "lib", "include", "libexec", "var"):
            if (keg / sub).is_dir():
                mapping[f"{prefix}/{sub}"] = str(keg / sub)
    return mapping


def sibling_kegs(exe: Path) -> List[Path]:
    """Kegs laid out next to the program's keg (<root>/<formula>/<version>), as in a wrapped folder."""
    exe = Path(exe).resolve()
    app = next((p for p in exe.parents if p.suffix == ".app"), None)
    if app is not None:                                   # a wrapped app has them in a folder beside it
        return sorted(k for k in (app.parent / "kegs").glob("*/*") if k.is_dir())
    if exe.parent.name != "bin" or len(exe.parents) < 4:
        return []
    root = exe.parents[2].parent
    return sorted(k for k in root.glob("*/*") if k.is_dir() and ((k / "lib").is_dir() or (k / "bin").is_dir()))


def make_homebrew(exe: Path, allow_fetch: bool = True):
    from .homebrew import Homebrew

    return Homebrew(arch=architecture(str(exe)), allow_fetch=allow_fetch and not os.environ.get("MACLAYER_NO_FETCH"),
                    extra_kegs=sibling_kegs(exe))


def enable_terminal() -> None:
    """Let Windows consoles interpret the ANSI/VT escape sequences macOS programs print."""
    if os.name != "nt":
        return
    import ctypes

    if hasattr(ctypes.WinDLL("ntdll"), "wine_get_version"):               # type: ignore[attr-defined]
        import _winapi

        if hasattr(_winapi, "CopyFile2"):                 # older versions of Wine stop at this call; shutil can do without
            del _winapi.CopyFile2
    try:
        import ctypes

        k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        for std in (-11, -12):  # STD_OUTPUT_HANDLE, STD_ERROR_HANDLE
            h = k32.GetStdHandle(std)
            mode = ctypes.c_uint32()
            if k32.GetConsoleMode(h, ctypes.byref(mode)):
                k32.SetConsoleMode(h, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except (OSError, AttributeError):
        pass


_WIN_ABS = re.compile(r"^[A-Za-z]:[\\/]")


def guest_argument(arg: str) -> str:
    """An absolute Windows path on the command line becomes a path the macOS program understands."""
    if os.name == "nt" and _WIN_ABS.match(arg):
        from .libsystem import guest_path_str

        return guest_path_str(arg)
    return arg


def guest_environment(env: Dict[str, str]) -> Dict[str, str]:
    """The environment a macOS program sees: Windows paths (and ;-separated lists of them) in
    MSYS form, Unix defaults filled in, and the host Python's own settings left out."""
    env = {k: v for k, v in env.items() if k not in ("PYTHONPATH", "PYTHONHOME", "PYTHONSAFEPATH")}
    env.setdefault("TERM", "xterm-256color")
    if os.name != "nt":
        return env
    from .libsystem import guest_path_str
    from .process import user_shell

    for k, v in list(env.items()):
        parts = v.split(";")
        if v and all(_WIN_ABS.match(p) for p in parts if p):
            env[k] = ":".join(guest_path_str(p) for p in parts if p)
    env.setdefault("HOME", guest_path_str(os.path.expanduser("~")))
    # a Mac's own folders first: Windows has other programs named sort and find
    system = ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    env["PATH"] = ":".join(system + [p for p in env.get("PATH", "").split(":") if p and p not in system])
    env.setdefault("TMPDIR", guest_path_str(tempfile.gettempdir()))
    env.setdefault("USER", os.environ.get("USERNAME", "user"))
    env["SHELL"] = user_shell()                           # (another one is a Windows program's)
    return env


def run_program(target: Path, args: List[str], *, lib_paths: Optional[List[str]] = None,
                maps: Optional[List[str]] = None, trace: bool = False) -> int:
    from .runtime import Machine

    exe, mapping = resolve_program(target)
    for m in maps or []:
        if "=" not in m:
            raise MacLayerError(f"--map expects MAC_PATH=HOST_PATH, got {m}")
        mac, host = m.split("=", 1)
        mapping[mac] = host
    search = [Path(p) for p in (lib_paths or [])] + [exe.parent.parent / "lib"]
    env = guest_environment(dict(os.environ))
    args = [guest_argument(a) for a in args]
    if os.name == "nt":  # the Unix places macOS programs expect
        tmp = tempfile.gettempdir()
        for mac in ("/tmp", "/private/tmp", "/var/tmp"):
            mapping.setdefault(mac, tmp)
    from .process import unix_map

    for mac, host in unix_map().items():
        mapping.setdefault(mac, host)
    enable_terminal()
    name = env.pop("MACLAYER_ARGV0", "") or exe.name       # (what whoever started it calls it: see process)
    opened = not args and Path(target).resolve() != exe.resolve() and exe.parent.name == "MacOS"
    if opened:                                             # an app, as the Finder opens it: some behave otherwise in a terminal
        for k in ("TERM", "COLORTERM", "TERM_PROGRAM", "TERM_PROGRAM_VERSION", "TERM_SESSION_ID", "SHLVL", "PWD", "OLDPWD", "_", "LS_COLORS", "PS1"):
            env.pop(k, None)
        env.setdefault("XPC_SERVICE_NAME", f"application.{exe.name}")
        env.setdefault("XPC_FLAGS", "0x0")
    machine = Machine(exe, [name] + list(args), env=env, search_paths=search, path_map=mapping, trace=trace,
                      homebrew=make_homebrew(exe))
    machine.opened = opened
    if os.environ.get("MACLAYER_STUCK"):
        from .stuck import watch

        watch(machine, float(os.environ["MACLAYER_STUCK"]))
    return machine.run()


def needed_kegs(exe: Path, homebrew, bundle: Optional[Path] = None) -> List[Path]:
    """Every Homebrew keg the program's libraries come from (fetching them if needed)."""

    seen, kegs, queue = set(), [], [Path(exe)]
    if bundle is not None:                                # an app: also what its own libraries and tools need
        for f in bundle.rglob("*"):
            if not f.is_file() or f.is_symlink() or f.stat().st_size < 4096:
                continue
            with open(f, "rb") as h:
                head = h.read(4096)
            try:
                if CPUS[homebrew.arch] in slices(head):
                    queue.append(f)
            except (MacLayerError, struct.error):         # no program
                pass
    while queue:
        img = load_macho(str(queue.pop()), arch=homebrew.arch)
        for name in img.dylibs:
            if name in seen:
                continue
            seen.add(name)
            path = homebrew.library(name)
            if path is None:
                if not name.startswith(("/usr/lib/", "/System/")) and bundle is None:
                    raise MacLayerError(f"{exe.name} needs {name}, which could not be found")
                continue
            keg = next((k for k in homebrew.kegs.values() if k in path.parents), None)
            if keg is not None and keg not in kegs:
                kegs.append(keg)
            queue.append(path)
    return kegs


# --------------------------------------------------------------------------- wrap

LAUNCH_MODULE = "maclayer.macrun"
KEG_EXTRAS = shutil.ignore_patterns(".brew", "INSTALL_RECEIPT.json", "include", "*.a", "man", "doc", "info", "pkgconfig", "cmake")
# Windows wheels from PyPI, checksum-verified: (project, version, end of the file's name, only for apps, licence)
WHEELS = (("unicorn", "2.1.4", "cp37-abi3-win_amd64.whl", False, "GPLv2, the processor's emulator: https://www.unicorn-engine.org"),
          ("kiwisolver", "1.5.1", "cp{tag}-cp{tag}-win_amd64.whl", True, "BSD, Auto Layout's solver: https://github.com/nucleic/kiwi"),
          ("pillow", "13.0.0", "cp{tag}-cp{tag}-win_amd64.whl", True, "MIT-CMU, images: https://python-pillow.org"),
          ("pypdfium2", "5.16.0", "py3-none-win_amd64.whl", True, "BSD and Apache 2.0, PDF pages: https://github.com/pypdfium2-team/pypdfium2"),
          ("pypdf", "7.4.2", "py3-none-any.whl", True, "BSD, PDF files: https://github.com/py-pdf/pypdf"),
          ("tzdata", "2026.6", "py2.py3-none-any.whl", False, "Apache 2.0, time zones: https://github.com/python/tzdata"),
          ("tzlocal", "5.4.5", "py3-none-any.whl", False, "MIT, the PC's time zone: https://github.com/regebro/tzlocal"))


def windows_python(out: Path, wheels, python_version: str = "3.12") -> Path:
    """Put the official Windows embeddable Python and these libraries into out/python. The folder where its modules go."""
    from ..converters.base import ConvertContext
    from ..converters.python_app import PythonConverter
    from ..download import download, fetch_json

    full = PythonConverter()._install_python(out / "python", python_version, ConvertContext(out_dir=out, arch="x64"))
    minor = ".".join(full.split(".")[:2])
    tag = minor.replace(".", "")
    site = out / "python" / "site-packages"
    site.mkdir(parents=True, exist_ok=True)
    (out / "python" / f"python{tag}._pth").write_text(f"python{tag}.zip\n.\nsite-packages\nimport site\n", "utf-8")
    for project, version, suffix, _for_apps, _licence in wheels:
        suffix = suffix.format(tag=tag)
        data = fetch_json(f"https://pypi.org/pypi/{project}/{version}/json", cache_name=f"pypi-{project}-{version}.json")
        wheel = next((f for f in data["urls"] if f["filename"].endswith(suffix)), None)
        if not wheel:
            raise MacLayerError(f"No Windows wheel of {project} {version} for Python {minor} found on PyPI")
        whl = download(wheel["url"], filename=wheel["filename"], sha256=wheel["digests"]["sha256"], subdir="wheels")
        with zipfile.ZipFile(whl) as zf:
            zf.extractall(site)
    return site


def wrap_program(target: Path, out_root: Path, name: Optional[str] = None, python_version: str = "3.12") -> Path:
    """Package a macOS program or app as a Windows folder with a native .exe launcher.

    The folder contains the Mac program, maclayer's runtime, the official Windows embeddable
    Python and the Unicorn CPU emulator, so it runs on a PC without anything installed.
    """
    from ..launcher_build import launch_config, make_launcher

    exe, _mapping = resolve_program(target)
    keg = exe.parent.parent if exe.parent.name == "bin" else exe.parent
    bundle = next((p for p in exe.parents if p.suffix == ".app"), None)   # a GUI app bundle
    app_name = windows_safe_name(name or (bundle.stem if bundle else exe.name))
    out = Path(out_root) / f"{app_name}-win-x64"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    # 1) the Mac program (with its keg: share/, lib/ ...) and the kegs of the libraries it uses
    mac_dir = out / "mac"
    if bundle is not None:
        shutil.copytree(bundle, mac_dir / bundle.name, symlinks=False)
        rel_exe = Path("mac") / bundle.name / exe.relative_to(bundle)
        for k in needed_kegs(exe, make_homebrew(exe), bundle):
            Log.info(f"Bundling {k.parent.name} {k.name}")
            shutil.copytree(k, mac_dir / "kegs" / k.parent.name / k.name, symlinks=False, ignore=KEG_EXTRAS)
    elif exe.parent.name == "bin":
        copied = set()
        for k in [keg] + needed_kegs(exe, make_homebrew(exe)):
            if k.resolve() in copied:
                continue
            copied.add(k.resolve())
            Log.info(f"Bundling {k.parent.name} {k.name}")
            shutil.copytree(k, mac_dir / k.parent.name / k.name, symlinks=False,
                            ignore=KEG_EXTRAS)
        rel_exe = Path("mac") / keg.parent.name / keg.name / "bin" / exe.name
    else:
        (mac_dir).mkdir()
        shutil.copy2(exe, mac_dir / exe.name)
        rel_exe = Path("mac") / exe.name

    # 2) Windows' Python, 3) the libraries maclayer's runtime needs
    wheels = [w for w in WHEELS if bundle is not None or not w[3]]
    site = windows_python(out, wheels, python_version)

    # 4) maclayer's runtime
    pkg_src = Path(__file__).resolve().parent.parent
    pkg_dst = site / "maclayer"
    pkg_dst.mkdir()
    for f in ("__init__.py", "util.py", "macho.py", "bundle.py", "download.py"):
        shutil.copy2(pkg_src / f, pkg_dst / f)
    arch = architecture(str(exe))                         # (the libraries for the other processor stay out)
    shutil.copytree(pkg_src / "macrun", pkg_dst / "macrun", ignore=shutil.ignore_patterns(
        "__pycache__", *(["x86_64"] if arch == "arm64" else ["swift", "metal-lib"])))
    if arch != "arm64":
        shutil.copytree(pkg_src / "macrun" / arch / "swift", pkg_dst / "macrun" / arch / "swift")
        for f in (pkg_dst / "macrun").glob("*.dylib"):
            f.unlink()

    # 5) native launcher: <name>.exe -> python.exe -m maclayer.macrun <mac program> <args>
    win_rel = str(rel_exe).replace("/", "\\")
    # cwd "*": a command-line tool works in the directory it is started from
    gui_app = bundle is not None
    cfg = launch_config("python\\pythonw.exe" if gui_app else "python\\python.exe",
                        ["-I", "-m", LAUNCH_MODULE, "{app}\\" + win_rel], cwd="*", wait=True)
    icons = _bundle_icon(bundle) if gui_app else None
    make_launcher(out / f"{app_name}.exe", cfg, console=not gui_app, icon_entries=icons,
                  version={"product_name": app_name, "file_description": f"{app_name} (macOS program)",
                           "version": "1.0.0", "original_filename": f"{app_name}.exe"})
    (out / "README.txt").write_text(
        f"{app_name} for Windows\r\n\r\nThis folder runs the original macOS ({'Apple Silicon' if arch == 'arm64' else 'Intel'}) program\r\n"
        f"{rel_exe.as_posix()} with maclayer's runtime: the Unicorn CPU emulator executes its code\r\n"
        f"and maclayer answers its macOS system calls. Run {app_name}.exe{'' if gui_app else ' from a terminal'}.\r\n\r\n"
        "Other people's work in this folder, besides the program itself:\r\n"
        + "".join(f"- {project} {version} ({licence})\r\n" for project, version, _s, _a, licence in wheels)
        + "- what maclayer's runtime is built from: python\\site-packages\\maclayer\\macrun\\NOTICES.md\r\n", "utf-8")
    Log.info(f"Wrapped {exe.name} -> {out / (app_name + '.exe')}")
    return out / f"{app_name}.exe"


def _bundle_icon(bundle: Path):
    """The app's icon (from its .icns) for the Windows .exe, if it has one."""
    try:
        from ..bundle import MacBundle
        from ..icons import build_ico_images, read_icns

        icns = MacBundle.open(bundle).icon_file
        return build_ico_images(read_icns(icns)) if icns else None
    except Exception:  # noqa: BLE001 - an icon is a nicety
        return None


def _ensure_stdio(program: str) -> None:
    """A windowed launch (pythonw.exe) has no stdout/stderr: send the program's output to a log."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    name = re.sub(r"[^\w.-]", "_", Path(program).name.replace(".app", "")) or "app"
    path = Path(tempfile.gettempdir()) / f"maclayer-{name}.log"
    log = open(path, "w", buffering=1, encoding="utf-8", errors="replace")
    if sys.stdout is None:
        sys.stdout = log
    if sys.stderr is None:
        sys.stderr = log
    if sys.stdin is None:
        sys.stdin = io.TextIOWrapper(io.BytesIO())


class _Quiet(io.TextIOWrapper):
    """maclayer's own remarks. When nobody reads them any more, that is no reason for the program to end."""

    def write(self, text: str) -> int:
        try:
            super().write(text)
            super().flush()
        except (OSError, ValueError):
            pass
        return len(text)

    def flush(self) -> None:
        try:
            super().flush()
        except (OSError, ValueError):
            pass


def main(argv: Optional[List[str]] = None) -> int:
    """python -m maclayer.macrun <program> [args...]"""
    from .companions import follow
    from .conpty import attach

    argv = list(sys.argv[1:] if argv is None else argv)
    attach()
    _ensure_stdio(argv[0] if argv else "maclayer")
    if isinstance(sys.stderr, io.TextIOWrapper):
        before = sys.stderr
        sys.stderr = _Quiet(before.buffer, encoding="utf-8", errors="backslashreplace", line_buffering=True)
        sys.stderr.before = before                        # type: ignore[attr-defined] - (it would close the file when it goes)
    if not argv:
        print("usage: python -m maclayer.macrun <macOS program> [args...]", file=sys.stderr)
        return 2
    follow(argv[0])
    try:
        return run_program(Path(argv[0]), argv[1:], trace=bool(os.environ.get("MACLAYER_TRACE")))
    except MacLayerError as e:
        print(f"maclayer: {e}", file=sys.stderr)
        _log(argv, str(e))
        return 1
    except Exception:
        import traceback

        _log(argv, traceback.format_exc())
        raise


def _log(argv: List[str], text: str) -> None:
    """Programs started by other programs often have nowhere to say why they failed: MACLAYER_LOG names a file for it."""
    where = os.environ.get("MACLAYER_LOG")
    if os.path.isabs(where or ""):
        with open(where, "a", encoding="utf-8") as f:
            f.write(f"{' '.join(argv)}\n    {text}\n")
