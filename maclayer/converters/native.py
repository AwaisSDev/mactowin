"""Analysis-only detectors for apps whose code is compiled for macOS.

These cannot be transplanted onto a Windows runtime; the detection exists so the
report can explain *why* and what the realistic options are.
"""

from __future__ import annotations

from typing import List, Optional

from ..bundle import MacBundle
from ..macho import scan_strings
from .base import NONE, Converter, Detection


class _AnalysisOnly(Converter):
    can_convert = False

    def convert(self, bundle, det, ctx):  # pragma: no cover - never called
        raise NotImplementedError


def _links(bundle: MacBundle, needle: str) -> bool:
    info = bundle.executable_info
    return bool(info and any(needle in d for d in info.dylibs))


class UnityDetector(_AnalysisOnly):
    name = "unity"
    title = "Unity"

    def detect(self, bundle: MacBundle) -> Optional[Detection]:
        fw = bundle.frameworks
        res = bundle.resources
        if not ((fw / "UnityPlayer.dylib").exists() or (res / "Data" / "globalgamemanagers").exists()
                or (res / "Data" / "Managed").is_dir() or (res / "unity default resources").exists()):
            return None
        il2cpp = (fw / "GameAssembly.dylib").exists()
        version = None
        ggm = res / "Data" / "globalgamemanagers"
        if ggm.exists():
            m = scan_strings(ggm, [rb"(20\d\d\.\d+\.\d+[abfp]\d+|6000\.\d+\.\d+[abfp]\d+)"], max_bytes=4 * 1024 * 1024)
            for mm in m.values():
                version = mm.group(1).decode()
        det = Detection("unity", "Unity", NONE, 0.95, version, ["Unity player files"])
        det.notes.append("Unity games are built per platform. " + (
            "This build uses IL2CPP (game code compiled to native macOS code), so it cannot be converted."
            if il2cpp else
            "This Mono build's C# assemblies are portable, but the Windows player for exactly this Unity version "
            "is not freely downloadable as a standalone file; ask the developer for a Windows build."))
        return det


class FlutterDetector(_AnalysisOnly):
    name = "flutter"
    title = "Flutter"

    def detect(self, bundle):
        if not (bundle.frameworks / "FlutterMacOS.framework").exists():
            return None
        return Detection("flutter", "Flutter", NONE, 0.95, None, ["FlutterMacOS.framework"],
                         ["Flutter compiles Dart code ahead-of-time to macOS machine code (App.framework). "
                          "Rebuild from source with `flutter build windows`."])


class QtDetector(_AnalysisOnly):
    name = "qt"
    title = "Qt (C++)"

    def detect(self, bundle):
        names = bundle.framework_names()
        if not any(n.startswith("QtCore") for n in names) and not _links(bundle, "QtCore"):
            return None
        return Detection("qt", "Qt (C++)", NONE, 0.9, None, ["Qt frameworks"],
                         ["Qt is cross-platform at the source level, but this app is compiled C++ for macOS. "
                          "Rebuild from source for Windows (or check whether the developer ships a Windows build)."])


class TauriDetector(_AnalysisOnly):
    name = "tauri"
    title = "Tauri"

    def detect(self, bundle):
        exe = bundle.executable
        if not exe or not _links(bundle, "WebKit"):
            return None
        found = scan_strings(exe, [rb"tauri[:/_-]"], max_bytes=64 * 1024 * 1024)
        if not found:
            return None
        return Detection("tauri", "Tauri", NONE, 0.8, None, ["executable embeds Tauri + links WebKit"],
                         ["Tauri apps are Rust binaries with their web assets compiled in. "
                          "Rebuild from source with `tauri build` on Windows."])


class DotNetDetector(_AnalysisOnly):
    name = "dotnet"
    title = ".NET (Xamarin.Mac / MAUI / Avalonia)"

    def detect(self, bundle):
        mono = (bundle.contents / "MonoBundle").is_dir()
        managed = list(bundle.macos_dir.glob("*.dll")) if bundle.macos_dir.is_dir() else []
        if not mono and not managed:
            return None
        det = Detection("dotnet", ".NET", NONE, 0.85, None,
                        ["Contents/MonoBundle" if mono else "managed .dll assemblies in Contents/MacOS"])
        if mono:
            det.notes.append("Xamarin.Mac/.NET for macOS apps call AppKit directly; they need a Windows UI rewrite.")
        else:
            det.notes.append("Cross-platform .NET UI apps (e.g. Avalonia) can usually be republished for win-x64 "
                             "from source with `dotnet publish -r win-x64`.")
        return det


class WebKitWrapperDetector(_AnalysisOnly):
    name = "script"
    title = "Script/AppleScript app"

    def detect(self, bundle):
        scripts = bundle.resources / "Scripts" / "main.scpt"
        if scripts.exists():
            return Detection("applescript", "AppleScript applet", NONE, 0.95, None, ["Resources/Scripts/main.scpt"],
                             ["AppleScript only exists on macOS."])
        if bundle.executable_is_script:
            return Detection("script", "Shell-script app", NONE, 0.7, None, ["Contents/MacOS executable is a script"],
                             ["The app is a shell script; port it to PowerShell/batch or run it under WSL."])
        return None


class NativeDetector(_AnalysisOnly):
    """Fallback: describe a compiled Cocoa/Swift/C++ app."""

    name = "native"
    title = "Native macOS"

    def detect(self, bundle):
        info = bundle.executable_info
        if not info:
            return None
        libs = info.dylibs
        kind: List[str] = []
        if any("libswift" in d or "SwiftUI" in d for d in libs):
            kind.append("Swift")
        if any("AppKit" in d or "Cocoa" in d for d in libs):
            kind.append("AppKit/Cocoa")
        if any("SwiftUI" in d for d in libs):
            kind.append("SwiftUI")
        if any("UIKit" in d for d in libs):
            kind.append("UIKit (Mac Catalyst / iOS)")
        if any("SDL" in d for d in libs):
            kind.append("SDL")
        if any("libwx_" in d for d in libs):
            kind.append("wxWidgets")
        title = "Native macOS app" + (f" ({', '.join(kind)})" if kind else "")
        det = Detection("native", title, NONE, 0.5, None, [f"Mach-O {', '.join(info.archs)} executable"])
        det.notes.append("The program is machine code compiled against macOS system frameworks, so the binary "
                         "itself cannot become a Windows program.")
        if "SwiftUI" in title or "Swift" in title:
            det.notes.append("If you have the app's Swift source (e.g. it is open source), run "
                             "`maclayer port <source folder or git URL> --build` on Windows: it compiles the "
                             "SwiftUI code into a native Windows app and lists any AppKit code that needs porting.")
        else:
            det.notes.append("Options: a Windows build from the developer, or rebuilding from source.")
        return det
