"""Command line interface: `maclayer analyze|convert|frameworks|doctor|cache`."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from typing import List, Optional

from . import __version__
from .converters import CONVERTERS, FULL, NONE, PARTIAL
from .util import Log, MacLayerError

SUPPORT_LABEL = {FULL: "CONVERTIBLE", PARTIAL: "PARTIALLY CONVERTIBLE", NONE: "NOT CONVERTIBLE"}

FRAMEWORK_TABLE = [
    ("electron", "Electron", "app.asar + official Windows Electron runtime; native addons swapped via npm/GitHub prebuilds"),
    ("nwjs", "NW.js", "app.nw + official Windows NW.js runtime"),
    ("godot", "Godot 3/4", ".pck + matching Windows export template (fetched by HTTP range, ~30 MB)"),
    ("love", "LÖVE", ".love fused with the official Windows love.exe"),
    ("renpy", "Ren'Py", "game + renpy folders with the Windows runtime from the matching SDK"),
    ("java", "Java", "jars + Windows JRE (Temurin, or Zulu FX for JavaFX) + native launcher; LWJGL/JavaFX natives swapped"),
    ("python", "Python", "py2app/PyInstaller bytecode + Windows embeddable Python; extension modules from PyPI wheels"),
    ("unity", "Unity", "analysis only (needs the developer's Windows build)"),
    ("flutter/qt/tauri/.NET", "compiled frameworks", "analysis only (rebuild from source)"),
    ("native", "Swift/Objective-C/C++", "binary: analysis only. SwiftUI *source*: `maclayer port` builds a native Windows app"),
]


def _print_analysis(an, as_json: bool = False) -> None:
    d = an.to_dict()
    if as_json:
        print(json.dumps(d, indent=2))
        return
    app = d["app"]
    best = an.best
    print()
    print(f"  {app['name']}  {app['version']}  ({app['bundle_id'] or 'no bundle id'})")
    print(f"  {'-' * 60}")
    print(f"  Executable   : {app['executable']}  [{', '.join(app['architectures']) or 'n/a'}]"
          + (f", macOS {app['minimum_macos']}+" if app['minimum_macos'] else ""))
    if best:
        print(f"  Built with   : {best.display}  (confidence {best.confidence:.0%})")
        print(f"  Verdict      : {SUPPORT_LABEL[best.support]}")
        for e in best.evidence:
            print(f"    evidence   : {e}")
        for n in best.notes:
            print(f"    note       : {n}")
    else:
        print("  Built with   : unknown")
        print("  Verdict      : NOT CONVERTIBLE")
    others = [x for x in an.detections if x is not best]
    if others:
        print(f"  Also matched : {', '.join(o.display for o in others)}")
    if best and best.support == NONE:
        _suggest_alternatives(app["name"])
    print()


def _suggest_alternatives(name: str) -> None:
    if os.name == "nt" and shutil.which("winget"):
        import subprocess

        try:
            proc = subprocess.run(["winget", "search", "--name", name, "--accept-source-agreements"],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=30)
            lines = [line for line in proc.stdout.splitlines() if line.strip()][:6]
            if proc.returncode == 0 and len(lines) > 2:
                print("  winget has possible native Windows versions:")
                for line in lines:
                    print(f"    {line}")
                return
        except (OSError, subprocess.SubprocessError):
            pass
    print("  Tip          : check whether the developer offers a Windows version or the source code")


def cmd_analyze(args) -> int:
    from .core import analyze_path

    analyses = analyze_path(Path(args.input))
    if args.json:
        print(json.dumps([a.to_dict() for a in analyses], indent=2))
    else:
        for an in analyses:
            _print_analysis(an)
    best = [a.best for a in analyses]
    return 0 if any(b and b.support != NONE for b in best) else 2


def cmd_convert(args) -> int:
    from .core import convert_path, describe_size

    opts = {"verify": args.verify, "keep_failed": args.keep_failed, "company": args.company,
            "offline": args.offline}
    if args.offline:
        os.environ["MACLAYER_OFFLINE"] = "1"
    results = convert_path(Path(args.input), Path(args.output), arch=args.arch, framework=args.framework,
                           runtime_version=args.runtime_version, console=args.console,
                           make_zip=not args.no_zip, installer=args.installer, name=args.name, force=args.force,
                           options=opts)
    for r in results:
        print()
        print(f"  Converted {r.app_name}  ({r.framework} -> {r.runtime})")
        print(f"    app folder : {r.app_dir}  ({describe_size(r.app_dir)})")
        print(f"    start with : {r.main_exe}")
        if r.zip_path:
            print(f"    portable   : {r.zip_path}  ({describe_size(r.zip_path)})")
        if r.installer:
            print(f"    installer  : {r.installer}")
        elif r.installer_script:
            print(f"    installer  : build with Inno Setup: iscc \"{r.installer_script}\"")
        if r.verify:
            print(f"    smoke test : {r.verify}")
        print(f"    report     : {r.report_path}")
        for w in r.warnings:
            print(f"    WARNING    : {w}")
    print()
    return 1 if any(r.verify and not r.verify.startswith(("ok", "skipped")) for r in results) else 0


def cmd_port(args) -> int:
    from .swiftport import port

    src = args.source
    tmp = None
    if src.startswith(("https://", "git@")) or src.endswith(".git"):
        import subprocess
        import tempfile

        tmp = tempfile.mkdtemp(prefix="maclayer-src-")
        Log.info(f"Cloning {src} ...")
        proc = subprocess.run(["git", "clone", "--depth", "1", src, tmp], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True)
        if proc.returncode != 0:
            raise MacLayerError(f"git clone failed:\n{proc.stdout[-1000:]}")
        src = tmp
    res = port(Path(src), Path(args.output), build=args.build, name=args.name)
    p = res.project
    print()
    print(f"  Swift app      : {p.name}  ({len(p.sources)} source files, entry {p.main_file.name if p.main_file else '?'})")
    shimmed = sorted(m for m in p.imports if m in ("SwiftUI", "AppKit", "Combine", "os", "OSLog",
                                                   "UniformTypeIdentifiers"))
    if shimmed:
        print(f"  Apple APIs     : {', '.join(shimmed)} -> maclayer runtime (SwiftCrossUI / WinUI 3)")
    print(f"  Swift package  : {res.package_dir}")
    for w in res.warnings:
        print(f"  WARNING        : {w}")
    if args.build:
        if res.built:
            print(f"  Built          : {res.exe}")
            print(f"  App folder     : {res.dist_dir}")
        else:
            bad = res.files_with_errors
            total = len(p.sources)
            print(f"  Build FAILED   : {len(res.errors)} error(s) in {len(bad)} of {total} files "
                  f"({total - len(bad)} files compiled as-is); full log in {res.package_dir / 'build.log'}")
            manual = res.manual_work
            if manual:
                print("  Needs manual porting (Apple-only APIs with no automatic Windows mapping):")
                for f, cats in sorted(manual.items()):
                    print(f"    {f}")
                    for cat, advice in cats.items():
                        print(f"        - {cat}: {advice}")
            if not res.errors:
                log = (res.package_dir / "build.log").read_text("utf-8", "replace").splitlines()
                print("  Last lines of the build log:")
                for line in log[-60:]:
                    print(f"    {line}")
            other = [e for e in res.errors if e.split(":", 1)[0] not in manual]
            if other:
                print("  Other errors:")
                for e in other[:args.max_errors]:
                    print(f"    {e}")
                if len(other) > args.max_errors:
                    print(f"    ... {len(other) - args.max_errors} more")
    else:
        print("  Next           : build on Windows with Swift installed:")
        print(f"                   maclayer port \"{args.source}\" -o \"{args.output}\" --build")
    print()
    return 0 if (res.built or not args.build) else 1


def cmd_run(args) -> int:
    from .macrun.cli import run_program

    if args.mac_arch:
        os.environ["MACLAYER_ARCH"] = args.mac_arch

    return run_program(Path(args.program), args.args, lib_paths=args.lib_path, maps=args.map, trace=args.trace)


def cmd_wrap(args) -> int:
    from .macrun.cli import wrap_program

    if args.mac_arch:
        os.environ["MACLAYER_ARCH"] = args.mac_arch

    exe = wrap_program(Path(args.program), Path(args.output), name=args.name)
    print(f"\n  Windows program: {exe}\n  Copy the folder to a PC and run {exe.name}.\n")
    return 0


def cmd_frameworks(_args) -> int:
    print()
    print(f"  {'id':<22} {'framework':<22} method")
    print(f"  {'-' * 22} {'-' * 22} {'-' * 50}")
    for fid, title, how in FRAMEWORK_TABLE:
        print(f"  {fid:<22} {title:<22} {how}")
    print()
    return 0


def cmd_doctor(_args) -> int:
    from .core import find_iscc
    from .download import cache_dir
    from .inputs import find_7zip
    from .launcher_build import LAUNCHER_DIR

    checks = [
        ("Python", sys.version.split()[0], True),
        ("Platform", sys.platform, True),
        ("Launcher stubs", "present" if (LAUNCHER_DIR / "launcher-gui.exe").exists() else "missing", True),
        ("7-Zip (for .dmg)", find_7zip() or "not found - needed for .dmg input", bool(find_7zip())),
        ("Inno Setup (installers)", find_iscc() or "not found - optional", bool(find_iscc())),
        ("Swift toolchain (port --build)", _swift_version() or "not found - needed to build Swift ports",
         bool(_swift_version())),
        ("Pillow (extra icon formats)", _has_pillow(), _has_pillow() != "not installed - optional"),
        ("Cache", str(cache_dir()), True),
    ]
    print()
    for label, value, ok in checks:
        print(f"  [{'ok' if ok else '--'}] {label:<32} {value}")
    print()
    return 0


def _swift_version() -> str:
    from .swiftport import find_swift

    swift = find_swift()
    if not swift:
        return ""
    import subprocess

    try:
        out = subprocess.run([swift, "--version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return swift
    first = out.strip().splitlines()[0] if out.strip() else swift
    return first[:70]


def _has_pillow() -> str:
    try:
        import PIL  # type: ignore

        return f"Pillow {PIL.__version__}"
    except ImportError:
        return "not installed - optional"


def cmd_cache(args) -> int:
    from .download import cache_dir
    from .util import rmtree

    d = cache_dir()
    if args.action == "clear":
        rmtree(d)
        print(f"Cleared {d}")
    else:
        from .core import describe_size

        print(f"{d}  ({describe_size(d)})")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="maclayer",
        description="Convert macOS apps (.app/.dmg/.zip/.pkg) into Windows apps by reusing their cross-platform "
                    "payload with the official Windows runtime of the same framework.")
    p.add_argument("--version", action="version", version=f"maclayer {__version__}")
    p.add_argument("-v", "--verbose", action="store_true", help="show debug output")
    p.add_argument("-q", "--quiet", action="store_true", help="only show warnings and results")
    sub = p.add_subparsers(dest="command")

    a = sub.add_parser("analyze", help="inspect a Mac app and say whether/how it can be converted")
    a.add_argument("input", help=".app folder, .dmg, .zip, .pkg or .tar.gz")
    a.add_argument("--json", action="store_true", help="machine-readable output")
    a.set_defaults(func=cmd_analyze)

    c = sub.add_parser("convert", help="convert a Mac app into a Windows app")
    c.add_argument("input", help=".app folder, .dmg, .zip, .pkg or .tar.gz")
    c.add_argument("-o", "--output", default="maclayer-out", help="output directory (default: maclayer-out)")
    c.add_argument("--arch", default="x64", help="target Windows architecture: x64 (default), arm64, ia32")
    c.add_argument("--framework", choices=[cv.name for cv in CONVERTERS if cv.can_convert],
                   help="force a framework instead of auto-detecting")
    c.add_argument("--runtime-version", help="override the detected runtime version (e.g. 33.2.0 for Electron)")
    c.add_argument("--name", help="Windows app name (default: the Mac app's name)")
    c.add_argument("--company", help="company name written into the .exe version info")
    c.add_argument("--console", action="store_true", help="use console launchers (shows stdout; for debugging)")
    c.add_argument("--installer", action="store_true", help="also compile a setup.exe with Inno Setup if available")
    c.add_argument("--no-zip", action="store_true", help="don't create the portable .zip")
    c.add_argument("--verify", action="store_true", help="start the result briefly to check it launches "
                                                         "(Windows, or Wine on Linux)")
    c.add_argument("--offline", action="store_true", help="only use already-cached runtimes")
    c.add_argument("--force", action="store_true", help="overwrite an existing output folder")
    c.add_argument("--keep-failed", action="store_true", help="keep partial output when conversion fails")
    c.set_defaults(func=cmd_convert)

    po = sub.add_parser("port", help="port a SwiftUI macOS app's *source code* to a native Windows app")
    po.add_argument("source", help="folder with the app's Swift sources (Xcode project or package) or a git URL")
    po.add_argument("-o", "--output", default="maclayer-out", help="output directory (default: maclayer-out)")
    po.add_argument("--build", action="store_true", help="compile with the Swift toolchain (on Windows: a .exe)")
    po.add_argument("--name", help="override the app name")
    po.add_argument("--max-errors", type=int, default=30, help="compiler errors to show (default 30)")
    po.set_defaults(func=cmd_port)

    r = sub.add_parser("run", help="run a compiled macOS program or app here (no source needed)")
    r.add_argument("program", help="Mach-O executable, .app bundle, Homebrew bottle (.tar.gz) or keg folder")
    r.add_argument("args", nargs=argparse.REMAINDER, help="arguments for the program")
    r.add_argument("--lib-path", action="append", help="folder with extra .dylib files the program needs")
    r.add_argument("--map", action="append", help="map a macOS path to a local one: /opt/x=C:\\x")
    r.add_argument("--trace", action="store_true", help="log every macOS library call")
    r.add_argument("--mac-arch", choices=["arm64", "x86_64"], help="which processor's code to run, if there is a choice")
    r.set_defaults(func=cmd_run)

    w = sub.add_parser("wrap", help="package a compiled macOS program or app as a Windows .exe folder")
    w.add_argument("program", help="Mach-O executable, .app bundle, Homebrew bottle (.tar.gz) or keg folder")
    w.add_argument("-o", "--output", default="maclayer-out", help="output directory")
    w.add_argument("--name", help="name of the Windows program")
    w.add_argument("--mac-arch", choices=["arm64", "x86_64"], help="which processor's code to use, if there is a choice")
    w.set_defaults(func=cmd_wrap)

    f = sub.add_parser("frameworks", help="list supported frameworks and how they are converted")
    f.set_defaults(func=cmd_frameworks)

    d = sub.add_parser("doctor", help="check optional tools and environment")
    d.set_defaults(func=cmd_doctor)

    k = sub.add_parser("cache", help="show or clear the runtime download cache")
    k.add_argument("action", nargs="?", choices=["show", "clear"], default="show")
    k.set_defaults(func=cmd_cache)
    return p


MAC_FILES = (".app", ".dmg", ".zip", ".pkg", ".tbz", ".tgz", ".xz", ".gz", ".bz2")


def _names_a_program(word: str) -> bool:
    """`maclayer SomeApp.dmg` (also: a file dropped on maclayer.exe) and `maclayer cask:iterm2` mean `maclayer run ...`."""
    return word.startswith(("cask:", "brew:")) or word.rstrip("/\\").lower().endswith(MAC_FILES) and os.path.exists(word)


def _own_console() -> bool:
    """Whether this console was opened for maclayer alone (by a double-click) and closes with it."""
    if os.name != "nt" or not (sys.stdin and sys.stdin.isatty()):
        return False
    import ctypes

    ids = (ctypes.c_uint32 * 8)()
    return 0 < ctypes.windll.kernel32.GetConsoleProcessList(ids, 8) <= 2         # (the launcher and this)


def _ask() -> int:
    """maclayer.exe was double-clicked: ask what to open, and stay until the window is closed."""
    print(f"MacLayer {__version__}: runs Mac apps on Windows.\n\n"
          "Drag a Mac app into this window (.app, .dmg, .zip or .pkg) and press Enter,\n"
          "or type the name of one from https://formulae.brew.sh/cask/, for example  cask:hex-fiend\n"
          "Just Enter closes this window.\n")
    while True:
        try:
            wish = input("> ").strip().strip('"')
        except (EOFError, KeyboardInterrupt):
            return 0
        if not wish:
            return 0
        if wish.startswith("maclayer "):
            wish = wish[9:].strip()
        import shlex

        words = [wish] if os.path.exists(wish) else [w.strip('"') for w in shlex.split(wish, posix=False)]
        if len(words) == 1 and not _names_a_program(words[0]) and not os.path.exists(words[0]):
            words[0] = f"cask:{words[0]}"
        try:
            main(words)
        except SystemExit:                                # (what argparse and programs that end do)
            pass
        print()


def main(argv: Optional[List[str]] = None) -> int:
    if argv is None and len(sys.argv) > 1 and _own_console():        # (a file was dropped on maclayer.exe: what went wrong has to stay readable)
        code = main(sys.argv[1:])
        if code:
            input("Press Enter to close this window. ")
        return code
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and _names_a_program(argv[0]):
        argv.insert(0, "run")
    if not argv and _own_console():                                 # (double-clicked)
        return _ask()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.verbose:
        Log.verbosity = 2
    elif args.quiet:
        Log.verbosity = 0
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except MacLayerError as e:
        print(f"\nmaclayer: error: {e}\n", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
