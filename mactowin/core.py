"""High level analyse/convert pipeline used by the CLI and GUI."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from . import __version__
from .bundle import MacBundle
from .converters import CONVERTERS, BY_NAME, FULL, NONE, PARTIAL, ConvertContext, Detection
from .icons import icns_to_ico
from .inputs import InputWorkspace
from .util import Log, MacToWinError, human_size, rmtree, windows_arch

SUPPORT_RANK = {FULL: 2, PARTIAL: 1, NONE: 0}


@dataclass
class Analysis:
    bundle: MacBundle
    detections: List[Detection]
    _snapshot: Optional[dict] = None

    @property
    def best(self) -> Optional[Detection]:
        convertible = [d for d in self.detections if BY_NAME[_conv_name(d)].can_convert]
        pool = convertible or self.detections
        if not pool:
            return None
        return max(pool, key=lambda d: (SUPPORT_RANK[d.support], d.confidence))

    def to_dict(self) -> dict:
        # Snapshot taken while the bundle still exists (inputs may be extracted to a temp dir).
        if self._snapshot is not None:
            return self._snapshot
        b = self.bundle
        exe = b.executable_info
        best = self.best
        return {
            "app": {
                "name": b.name, "bundle_id": b.identifier, "version": b.version, "path": str(b.path),
                "executable": b.executable.name if b.executable else None,
                "architectures": exe.archs if exe else [],
                "minimum_macos": exe.min_os if exe else None,
                "frameworks": b.framework_names()[:40],
            },
            "verdict": best.support if best else NONE,
            "framework": best.to_dict() if best else None,
            "other_detections": [d.to_dict() for d in self.detections if d is not best],
        }


def _conv_name(det: Detection) -> str:
    # detections from analysis-only detectors may use a framework id that differs from the detector name
    for c in CONVERTERS:
        if c.name == det.framework:
            return c.name
    return {"applescript": "script"}.get(det.framework, "native")


def analyze_bundle(bundle: MacBundle) -> Analysis:
    dets: List[Detection] = []
    for conv in CONVERTERS:
        try:
            d = conv.detect(bundle)
        except Exception as e:  # noqa: BLE001 - a broken detector must not kill the analysis
            Log.debug(f"detector {conv.name} failed: {e!r}")
            continue
        if d:
            dets.append(d)
    # Native analysis is only interesting when nothing else matched.
    if any(d.framework != "native" for d in dets):
        dets = [d for d in dets if d.framework != "native"]
    an = Analysis(bundle, dets)
    an._snapshot = an.to_dict()
    return an


@dataclass
class ConversionOutput:
    app_name: str
    framework: str
    runtime: str
    app_dir: Path
    main_exe: Path
    zip_path: Optional[Path] = None
    installer_script: Optional[Path] = None
    installer: Optional[Path] = None
    report_path: Optional[Path] = None
    warnings: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    verify: Optional[str] = None


def convert_bundle(bundle: MacBundle, out_root: Path, *, arch: str = "x64", framework: Optional[str] = None,
                   runtime_version: Optional[str] = None, console: bool = False, make_zip: bool = True,
                   installer: bool = False, name: Optional[str] = None, force: bool = False,
                   options: Optional[dict] = None) -> ConversionOutput:
    arch = windows_arch(arch)
    analysis = analyze_bundle(bundle)
    if framework:
        if framework not in BY_NAME:
            raise MacToWinError(f"Unknown framework '{framework}'. Known: {', '.join(BY_NAME)}")
        det = next((d for d in analysis.detections if _conv_name(d) == framework), None)
        if det is None:
            det = BY_NAME[framework].detect(bundle)
        if det is None:
            raise MacToWinError(f"{bundle.name} does not look like a {framework} app")
    else:
        det = analysis.best
    if det is None:
        raise MacToWinError(f"Could not identify how {bundle.name} was built")
    conv = BY_NAME[_conv_name(det)]
    if not conv.can_convert or det.support == NONE:
        reasons = "\n  - ".join(det.notes) if det.notes else "no automatic conversion is possible"
        raise MacToWinError(f"{bundle.name} is a {det.display} app and cannot be converted automatically:\n"
                            f"  - {reasons}\nRun `mactowin analyze` for details.")

    display_name = name or bundle.name
    from .util import windows_safe_name

    exe_name = windows_safe_name(display_name)
    out_root = Path(out_root)
    app_dir = out_root / f"{exe_name}-win-{arch}"
    if app_dir.exists():
        if not force and any(app_dir.iterdir()):
            raise MacToWinError(f"Output folder {app_dir} already exists (use --force to overwrite)")
        rmtree(app_dir)
    app_dir.mkdir(parents=True)

    ctx = ConvertContext(out_dir=app_dir, arch=arch, runtime_version=runtime_version, console=console,
                         exe_name=exe_name, options=dict(options or {}))
    if name:
        bundle.info["CFBundleDisplayName"] = name

    icon_path = out_root / f"{exe_name}.ico"
    if bundle.icon_file:
        ctx.icon_entries = icns_to_ico(bundle.icon_file, icon_path)
    if not ctx.icon_entries:
        icon_path = None
        ctx.note("No usable app icon found; keeping the runtime's default icon")

    Log.info(f"Converting {bundle.name} ({det.display}) -> Windows {arch}")
    started = time.time()
    try:
        result = conv.convert(bundle, det, ctx)
    except Exception:
        if not ctx.options.get("keep_failed"):
            rmtree(app_dir)
        raise
    out = ConversionOutput(display_name, det.display, result.runtime, app_dir, result.main_exe,
                           warnings=ctx.warnings, notes=ctx.notes)

    _write_readme(out, bundle, det)
    if icon_path:
        shutil.copy2(icon_path, app_dir / "app.ico")
    if ctx.options.get("verify"):
        out.verify = verify_exe(result.main_exe)
        (ctx.notes if out.verify.startswith("ok") else ctx.warnings).append(f"Smoke test: {out.verify}")
    if make_zip:
        out.zip_path = _make_zip(app_dir)
    out.installer_script = write_inno_script(out_root, out, bundle, arch, icon_path)
    if installer:
        out.installer = compile_installer(out.installer_script)
    out.report_path = out_root / f"{exe_name}-mactowin-report.json"
    report = analysis.to_dict()
    report["conversion"] = {
        "mactowin_version": __version__, "framework": det.display, "runtime": result.runtime,
        "arch": arch, "output": str(app_dir), "main_exe": result.main_exe.name,
        "warnings": ctx.warnings, "notes": ctx.notes, "seconds": round(time.time() - started, 1),
        "verify": out.verify,
    }
    out.report_path.write_text(json.dumps(report, indent=2), "utf-8")
    return out


def convert_path(source: Path, out_root: Path, **kw) -> List[ConversionOutput]:
    results = []
    with InputWorkspace(Path(source)) as apps:
        if len(apps) > 1:
            Log.info(f"Found {len(apps)} apps: {', '.join(a.name for a in apps)}")
        for app in apps:
            results.append(convert_bundle(MacBundle.open(app), out_root, **kw))
    return results


def analyze_path(source: Path) -> List[Analysis]:
    with InputWorkspace(Path(source)) as apps:
        return [analyze_bundle(MacBundle.open(a)) for a in apps]


# --------------------------------------------------------------------------- packaging

def _make_zip(app_dir: Path) -> Path:
    zpath = app_dir.with_suffix(".zip")
    Log.info(f"Creating portable zip {zpath.name}")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(app_dir.rglob("*")):
            if p.is_file():
                zf.write(p, f"{app_dir.name}/{p.relative_to(app_dir).as_posix()}")
    return zpath


def _write_readme(out: ConversionOutput, bundle: MacBundle, det: Detection) -> None:
    lines = [
        f"{out.app_name} for Windows",
        "=" * (len(out.app_name) + 12),
        "",
        f"Converted from the macOS app '{bundle.path.name}' (version {bundle.version}) by mactowin {__version__}.",
        f"Framework : {det.display}",
        f"Runtime   : {out.runtime}",
        f"Start     : {out.main_exe.name}",
        "",
        "The application's own code and assets were reused unchanged; only the platform runtime",
        "was replaced with the official Windows build of the same runtime.",
    ]
    if out.warnings:
        lines += ["", "Warnings:"] + [f"  - {w}" for w in out.warnings]
    if out.notes:
        lines += ["", "Notes:"] + [f"  - {n}" for n in out.notes]
    lines += ["", "Respect the original application's license when redistributing this build."]
    (out.app_dir / "MACTOWIN.txt").write_text("\r\n".join(lines) + "\r\n", "utf-8")


def write_inno_script(out_root: Path, out: ConversionOutput, bundle: MacBundle, arch: str,
                      icon: Optional[Path]) -> Path:
    app_id = uuid.uuid5(uuid.NAMESPACE_URL, f"mactowin:{bundle.identifier or bundle.name}")
    arch_line = {"x64": "x64compatible", "arm64": "arm64", "ia32": ""}[arch]
    publisher = bundle.identifier.split(".")[1].capitalize() if bundle.identifier.count(".") >= 2 else bundle.name
    q = lambda s: s.replace('"', '""')  # noqa: E731
    lines = [
        "; Inno Setup script generated by mactowin (https://jrsoftware.org/isinfo.php)",
        "; Build it with:  iscc \"" + f"{out.app_dir.name}.iss" + "\"",
        "[Setup]",
        f"AppId={{{{{str(app_id).upper()}}}",
        f"AppName={out.app_name}",
        f"AppVersion={bundle.version}",
        f"AppPublisher={publisher}",
        f"DefaultDirName={{autopf}}\\{out.main_exe.stem}",
        f"DefaultGroupName={out.app_name}",
        "DisableProgramGroupPage=yes",
        f"OutputBaseFilename={out.main_exe.stem}-Setup-{arch}",
        "OutputDir=.",
        "Compression=lzma2",
        "SolidCompression=yes",
        "WizardStyle=modern",
        "PrivilegesRequiredOverridesAllowed=dialog",
        f"UninstallDisplayIcon={{app}}\\{out.main_exe.name}",
    ]
    if arch_line:
        lines += [f"ArchitecturesAllowed={arch_line}", f"ArchitecturesInstallIn64BitMode={arch_line}"]
    if icon:
        lines.append(f"SetupIconFile={icon.name}")
    lines += [
        "",
        "[Tasks]",
        'Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; '
        "Flags: unchecked",
        "",
        "[Files]",
        f'Source: "{out.app_dir.name}\\*"; DestDir: "{{app}}"; Flags: ignoreversion recursesubdirs createallsubdirs',
        "",
        "[Icons]",
        f'Name: "{{group}}\\{q(out.app_name)}"; Filename: "{{app}}\\{out.main_exe.name}"',
        f'Name: "{{autodesktop}}\\{q(out.app_name)}"; Filename: "{{app}}\\{out.main_exe.name}"; Tasks: desktopicon',
        "",
        "[Run]",
        f'Filename: "{{app}}\\{out.main_exe.name}"; Description: "{{cm:LaunchProgram,{q(out.app_name)}}}"; '
        "Flags: nowait postinstall skipifsilent",
    ]
    path = out_root / f"{out.app_dir.name}.iss"
    path.write_text("\r\n".join(lines) + "\r\n", "utf-8-sig")
    return path


def find_iscc() -> Optional[str]:
    p = shutil.which("iscc") or shutil.which("ISCC")
    if p:
        return p
    if os.name == "nt":
        for base in (os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", ""),
                     os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
            for ver in ("Inno Setup 6", "Inno Setup 7"):
                cand = Path(base) / ver / "ISCC.exe"
                if cand.exists():
                    return str(cand)
    return None


def compile_installer(iss: Path) -> Optional[Path]:
    iscc = find_iscc()
    if not iscc:
        Log.warn("Inno Setup (iscc) not found; install it from https://jrsoftware.org/isinfo.php to build "
                 f"the installer from {iss.name}")
        return None
    Log.info("Compiling installer with Inno Setup ...")
    proc = subprocess.run([iscc, "/Q", iss.name], cwd=iss.parent, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True)
    if proc.returncode != 0:
        Log.warn(f"Inno Setup failed:\n{proc.stdout[-1500:]}")
        return None
    setups = sorted(iss.parent.glob("*-Setup-*.exe"), key=lambda p: p.stat().st_mtime)
    return setups[-1] if setups else None


# --------------------------------------------------------------------------- smoke test

def verify_exe(exe: Path, seconds: float = 12.0) -> str:
    """Start the converted app briefly. 'ok' if it keeps running or exits cleanly."""
    if os.name == "nt":
        cmd = [str(exe)]
        env = None
    else:
        wine = shutil.which("wine") or shutil.which("wine64")
        if not wine:
            return "skipped (not on Windows and Wine is not installed)"
        cmd = [wine, str(exe)]
        env = {"HOME": os.environ.get("HOME", "/root"), "PATH": "/usr/bin:/bin",
               "WINEDEBUG": "-all", "WINEPREFIX": os.environ.get("WINEPREFIX", str(Path.home() / ".wine")),
               "DISPLAY": os.environ.get("DISPLAY", "")}
    try:
        proc = subprocess.Popen(cmd, cwd=exe.parent, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
    except OSError as e:
        return f"failed to start ({e})"
    try:
        code = proc.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        return f"ok (still running after {seconds:.0f}s)"
    if code == 0:
        return "ok (exited cleanly)"
    tail = (proc.stdout.read() if proc.stdout else b"").decode("utf-8", "replace")[-400:]
    return f"exited with code {code}: {tail.strip()}"


def describe_size(p: Path) -> str:
    total = sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) if p.is_dir() else p.stat().st_size
    return human_size(total)

