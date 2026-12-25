"""Port macOS Swift/SwiftUI *source code* to Windows.

Compiled Mach-O binaries cannot become Windows programs, but Swift itself compiles
for Windows. What is missing there are Apple's frameworks. This module:

1. finds the app's Swift sources (Xcode project folder or Swift package),
2. strips Xcode-only constructs (#Preview blocks),
3. generates a Swift package that builds the unchanged sources against
   maclayer's compatibility runtime: modules named ``SwiftUI``, ``AppKit``,
   ``Combine``, ``os``/``OSLog`` ... implemented on top of SwiftCrossUI, which
   renders with native WinUI 3 on Windows (GTK on Linux, AppKit on macOS),
4. optionally builds it with the Swift toolchain and collects a runnable folder.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from ..util import Log, MacLayerError, windows_safe_name

RUNTIME_DIR = Path(__file__).parent / "runtime"
SCUI_URL = "https://github.com/moreSwift/swift-cross-ui"
SCUI_VERSION = "0.11.0"

# Apple module -> maclayer runtime module that provides it on Windows. The runtime
# modules have unique names: a module literally named `SwiftUI` or `os` would be picked
# up by third-party packages that test `canImport(SwiftUI)` and expect Apple's API.
SHIM_MODULES = {
    "SwiftUI": "MacLayerSwiftUI",
    "AppKit": "MacLayerAppKit",
    "Combine": "MacLayerCombine",
    "os": "MacLayerOS",
    "OSLog": "MacLayerOS",
    "UniformTypeIdentifiers": "MacLayerUniformTypeIdentifiers",
    "Sparkle": "MacLayerSparkle",
    "AVFoundation": "MacLayerAVFoundation",
    "UserNotifications": "MacLayerUserNotifications",
}

# Swift packages that only exist for Apple platforms: dropped from the Windows build,
# their modules are provided by the runtime (see SHIM_MODULES).
MAC_ONLY_PACKAGES = {"sparkle"}
SHIMMED = set(SHIM_MODULES)
NATIVE = {"Foundation", "Dispatch", "Swift", "Observation", "FoundationEssentials", "FoundationNetworking",
          "RegexBuilder", "Synchronization", "_Concurrency", "XCTest", "Testing"}
UNSUPPORTED_HINTS = {
    "Metal": "GPU code written for Metal; needs a Direct3D/Vulkan port",
    "MetalKit": "Metal views; needs a Direct3D/Vulkan port",
    "SpriteKit": "Apple's 2D game engine; no Windows implementation",
    "SceneKit": "Apple's 3D engine; no Windows implementation",
    "RealityKit": "Apple-only AR/3D framework",
    "CoreData": "Apple's persistence framework; replace with SQLite (e.g. GRDB) or files",
    "SwiftData": "Apple's persistence framework; replace with SQLite (e.g. GRDB) or files",
    "CloudKit": "iCloud only exists on Apple platforms",
    "StoreKit": "App Store purchases only exist on Apple platforms",
    "WidgetKit": "macOS widgets have no Windows equivalent",
    "WebKit": "use SwiftCrossUI's WebView instead of WKWebView",
    "AVFoundation": "only AVAudioPlayer is provided; video/capture need a Windows media API",
    "AVKit": "media playback UI needs a Windows media API",
    "Carbon": "legacy macOS API",
    "IOKit": "macOS driver/hardware API",
    "ServiceManagement": "macOS login items / helpers",
    "Sparkle": "macOS updater; use a Windows updater",
    "QuartzCore": "Core Animation layers",
    "CoreGraphics": "partially available through Foundation's CGFloat/CGRect/CGPoint/CGSize",
    "CoreImage": "Apple image filters",
    "Vision": "Apple ML/vision framework",
    "CoreML": "Apple ML framework; use ONNX Runtime on Windows",
    "UserNotifications": "notifications need the Windows toast API",
    "ScriptingBridge": "AppleScript automation",
}


@dataclass
class PackageDependency:
    """A Swift package the Xcode project depends on."""
    url: str = ""
    path: str = ""
    requirement: str = ""      # SwiftPM requirement expression, e.g. from: "1.4.6"
    products: List[str] = field(default_factory=list)

    @property
    def identity(self) -> str:
        ref = self.url or self.path
        return ref.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")

    def swiftpm(self) -> str:
        if self.path:
            return f'.package(path: "{self.path}")'
        return f'.package(url: "{self.url}", {self.requirement})'


@dataclass
class SwiftProject:
    root: Path
    name: str
    sources: List[Path]
    main_file: Optional[Path]
    imports: Dict[str, List[str]] = field(default_factory=dict)  # module -> ["file:line", ...]
    resources: List[Path] = field(default_factory=list)
    packages: List[PackageDependency] = field(default_factory=list)

    @property
    def unsupported(self) -> Dict[str, List[str]]:
        provided = {prod for pkg in self.packages for prod in pkg.products}
        return {m: locs for m, locs in self.imports.items()
                if m not in SHIMMED and m not in NATIVE and m not in provided}


def _pbx_blocks(text: str, isa: str) -> Dict[str, str]:
    """Return {object id: body} for every object of the given isa in a project.pbxproj."""
    out = {}
    for m in re.finditer(r"^\s*([0-9A-F]{24})\s*(?:/\*.*?\*/)?\s*=\s*\{", text, re.M):
        start = m.end() - 1
        end = _skip_balanced(text, start)
        body = text[start:end]
        if re.search(rf"\bisa\s*=\s*{isa}\s*;", body):
            out[m.group(1)] = body
    return out


def _pbx_value(body: str, key: str) -> Optional[str]:
    m = re.search(rf"\b{key}\s*=\s*(\"(?:[^\"\\\\]|\\\\.)*\"|[^;\s]+)\s*;", body)
    if not m:
        return None
    v = m.group(1)
    return v[1:-1] if v.startswith('"') else v


def xcode_package_dependencies(src: Path) -> List[PackageDependency]:
    """Read the Swift package dependencies declared in the Xcode project(s) under src."""
    deps: Dict[str, PackageDependency] = {}
    for pbx in sorted(Path(src).rglob("project.pbxproj")):
        if any(part in _SKIP_DIRS for part in pbx.parts):
            continue
        text = pbx.read_text("utf-8", "replace")
        refs: Dict[str, PackageDependency] = {}
        for oid, body in _pbx_blocks(text, "XCRemoteSwiftPackageReference").items():
            url = _pbx_value(body, "repositoryURL") or ""
            kind = _pbx_value(body, "kind") or ""
            if kind == "exactVersion":
                req = f'exact: "{_pbx_value(body, "version")}"'
            elif kind == "upToNextMinorVersion":
                req = f'.upToNextMinor(from: "{_pbx_value(body, "minimumVersion")}")'
            elif kind == "branch":
                req = f'branch: "{_pbx_value(body, "branch")}"'
            elif kind == "revision":
                req = f'revision: "{_pbx_value(body, "revision")}"'
            elif kind == "versionRange":
                req = f'"{_pbx_value(body, "minimumVersion")}"..<"{_pbx_value(body, "maximumVersion")}"'
            else:
                req = f'from: "{_pbx_value(body, "minimumVersion") or "0.0.1"}"'
            refs[oid] = PackageDependency(url=url, requirement=req)
        for oid, body in _pbx_blocks(text, "XCLocalSwiftPackageReference").items():
            rel = _pbx_value(body, "relativePath") or _pbx_value(body, "path") or ""
            refs[oid] = PackageDependency(path=str((pbx.parent.parent / rel).resolve()))
        for _oid, body in _pbx_blocks(text, "XCSwiftPackageProductDependency").items():
            name = _pbx_value(body, "productName")
            pm = re.search(r"\bpackage\s*=\s*([0-9A-F]{24})", body)
            if name and pm and pm.group(1) in refs:
                dep = refs[pm.group(1)]
                if name not in dep.products:
                    dep.products.append(name)
        for dep in refs.values():
            if dep.identity.lower() in MAC_ONLY_PACKAGES:
                continue
            key = dep.url or dep.path
            if key in deps:
                deps[key].products = sorted(set(deps[key].products) | set(dep.products))
            elif dep.products:
                deps[key] = dep
    return list(deps.values())


# Apple APIs that have no automatic Windows mapping, with the advice shown in the report.
MANUAL_API_HINTS = [
    (re.compile(r"\bNS(Text(View|Storage|Container)|LayoutManager|Ruler\w*)\b"),
     "AppKit text engine", "rewrite with SwiftUI TextEditor/TextField (or a native Windows RichEdit control)"),
    (re.compile(r"\bNS(View|ViewRepresentable|ViewController|Window\w*|Responder|Event|Visual\w*|Bezier\w*|"
                r"Font|Color|Image|Appearance|Menu\w*|StatusItem|StatusBar|ScrollView|TableView|OutlineView|"
                r"Tracking\w*|Cursor|Screen|Animation\w*|Graphics\w*)\b"),
     "AppKit UI classes", "express the UI in SwiftUI, or wrap a native Windows control"),
    (re.compile(r"Objective-C|#selector|@objc|NSObject|perform\(Selector"),
     "Objective-C runtime", "use Swift closures instead of selectors/@objc"),
    (re.compile(r"\b(CF\w+|kCF\w+|DistributedNotificationCenter|NSWorkspace\.shared\.notificationCenter)\b"),
     "macOS system services", "use Windows equivalents (registry/AppData for preferences, Win32 notifications)"),
    (re.compile(r"\bUI(View|Application|Color|Image|Font|ViewController|Screen)\w*\b"),
     "UIKit (Catalyst/iOS)", "express the UI in SwiftUI"),
    (re.compile(r"\b(CG(Context|Image|Path|Color)\w*|CA(Layer|Animation)\w*)\b"),
     "Core Graphics / Core Animation drawing", "use SwiftUI shapes/Canvas or a Windows drawing API"),
    (re.compile(r"\bBundle\b.*\bimage\b|\bNSImage\b"),
     "bundle images", "load images with SwiftUI Image(\"name\") (exported to the Assets folder)"),
]


def classify_errors(errors: List[str]) -> Dict[str, Dict[str, str]]:
    """{file: {category: advice}} for errors caused by Apple-only APIs."""
    out: Dict[str, Dict[str, str]] = {}
    for e in errors:
        file = e.split(":", 1)[0]
        for rx, category, advice in MANUAL_API_HINTS:
            if rx.search(e):
                out.setdefault(file, {})[category] = advice
                break
    return out


@dataclass
class PortResult:
    project: SwiftProject
    package_dir: Path
    built: bool = False
    exe: Optional[Path] = None
    dist_dir: Optional[Path] = None
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def manual_work(self) -> Dict[str, Dict[str, str]]:
        return classify_errors(self.errors)

    @property
    def files_with_errors(self) -> List[str]:
        return sorted({e.split(":", 1)[0] for e in self.errors})


_SKIP_DIRS = {".build", ".git", "DerivedData", "Pods", "Carthage", "node_modules", ".swiftpm", "build"}
_IMPORT_RE = re.compile(r"^\s*(?:@\w+(?:\([^)]*\))?\s+)*import\s+(?:(?:class|struct|enum|protocol|func|var|let|typealias)\s+)?([A-Za-z_][\w]*)",
                        re.M)


def _is_test_dir(p: Path) -> bool:
    n = p.name.lower()
    return n.endswith(("tests", "uitests", ".xctest")) or n in ("test", "tests", "preview content")


def find_project(src: Path) -> SwiftProject:
    """Locate the app's sources: the folder containing the `@main ... : App` type."""
    src = Path(src)
    if not src.exists():
        raise MacLayerError(f"Source folder not found: {src}")
    swift_files = []
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS and not _is_test_dir(Path(d))
                       and not d.endswith((".xcodeproj", ".xcworkspace", ".xcassets", ".appex"))]
        for f in filenames:
            if f.endswith(".swift") and f != "Package.swift":
                swift_files.append(Path(dirpath) / f)
    if not swift_files:
        raise MacLayerError(f"No Swift source files found in {src}")
    mains = []
    for f in swift_files:
        text = f.read_text("utf-8", "replace")
        if re.search(r"@main\b", text) and re.search(r":\s*(?:SwiftUI\.)?App\b", text):
            mains.append(f)
    if not mains:
        raise MacLayerError("No SwiftUI `@main struct ...: App` found. maclayer can port SwiftUI apps; "
                            "AppKit-only (NSApplicationDelegate/storyboard) apps need their UI rewritten")
    # Prefer the shallowest app entry point (the main app rather than helper targets).
    main = sorted(mains, key=lambda p: (len(p.relative_to(src).parts), str(p)))[0]
    app_root = main.parent
    # In Xcode projects every file of the app target usually lives under the folder of the
    # @main file; widen to its parent when sibling folders hold shared code but no other @main.
    sources = [f for f in swift_files if app_root in f.parents or f.parent == app_root]
    others = [m for m in mains if m != main]
    if len(sources) < 2 and app_root != src and not others:
        sources = swift_files
    m = re.search(r"struct\s+(\w+)\s*:\s*(?:SwiftUI\.)?App\b", main.read_text("utf-8", "replace"))
    name = re.sub(r"App$", "", m.group(1)) if m and m.group(1) != "App" else app_root.name
    proj = SwiftProject(root=app_root, name=name or "App", sources=sorted(sources), main_file=main)
    for f in proj.sources:
        for i, line in enumerate(f.read_text("utf-8", "replace").splitlines(), 1):
            mm = _IMPORT_RE.match(line)
            if mm:
                proj.imports.setdefault(mm.group(1), []).append(f"{f.relative_to(src)}:{i}")
    for p in app_root.rglob("*"):
        if p.is_dir() and p.suffix == ".xcassets":
            proj.resources.append(p)
    proj.packages = xcode_package_dependencies(src)
    return proj


# --------------------------------------------------------------------------- source transforms

def _skip_balanced(text: str, i: int) -> int:
    """Given text[i] == '{', return the index after the matching '}' (string/comment aware)."""
    depth = 0
    n = len(text)
    while i < n:
        c = text[i]
        if text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if text.startswith('"""', i):
            j = text.find('"""', i + 3)
            i = n if j < 0 else j + 3
            continue
        if c == '"':
            i += 1
            while i < n and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
            i += 1
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


def strip_previews(text: str) -> str:
    """Remove `#Preview { ... }` / `#Preview("x", traits: ...) { ... }` blocks."""
    out = []
    pos = 0
    for m in re.finditer(r"^[ \t]*#Preview\b", text, re.M):
        if m.start() < pos:
            continue
        brace = text.find("{", m.end())
        if brace < 0:
            continue
        end = _skip_balanced(text, brace)
        out.append(text[pos:m.start()])
        pos = end
    out.append(text[pos:])
    return "".join(out)


_IMPORT_LINE = re.compile(r"^(?P<lead>\s*(?:@\w+(?:\([^)]*\))?\s+)*import\s+(?:(?:class|struct|enum|protocol|func|var|let|typealias)\s+)?)"
                          r"(?P<mod>[A-Za-z_]\w*)(?P<sub>(?:\.\w+)*)", re.M)


def rewrite_imports(text: str) -> str:
    """Point Apple framework imports, `canImport` checks and qualified names at the runtime."""
    def imp(m):
        mod = m.group("mod")
        if mod in SHIM_MODULES:
            return f"{m.group('lead')}{SHIM_MODULES[mod]}"
        return m.group(0)

    text = _IMPORT_LINE.sub(imp, text)
    for apple, shim in SHIM_MODULES.items():
        text = re.sub(rf"canImport\(\s*{apple}\s*\)", f"canImport({shim})", text)
        text = re.sub(rf"(?<![\w.]){apple}\.(?=[A-Z])", f"{shim}.", text)
    return text


_NETWORKING = re.compile(r"\b(URLSession|URLRequest|HTTPURLResponse|URLResponse|URLSessionTask)\b")


def _inject_after_imports(text: str, lines: List[str]) -> str:
    """Insert extra import lines after the last top-level import."""
    last = None
    for m in _IMPORT_LINE.finditer(text):
        last = m
    block = "\n".join(lines) + "\n"
    if last is None:
        return block + text
    end = text.find("\n", last.end())
    end = len(text) if end < 0 else end + 1
    return text[:end] + block + text[end:]


def _split_args(args: str) -> List[str]:
    """Split a call's argument list on top-level commas (string/bracket aware)."""
    parts, depth, cur, i = [], 0, [], 0
    while i < len(args):
        c = args[i]
        if c == '"':
            j = i + 1
            while j < len(args) and args[j] != '"':
                j += 2 if args[j] == "\\" else 1
            cur.append(args[i:j + 1])
            i = j + 1
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        if c == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    if "".join(cur).strip():
        parts.append("".join(cur))
    return parts


def _skip_parens(text: str, i: int) -> int:
    """text[i] == '(' -> index after the matching ')'."""
    depth = 0
    while i < len(text):
        c = text[i]
        if c == '"':
            i += 1
            while i < len(text) and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return len(text)


def rewrite_textfield_callbacks(text: str) -> str:
    """TextField(..., onEditingChanged: f, onCommit: g) -> TextField(...).onSubmit(perform: g)."""
    out, pos = [], 0
    for m in re.finditer(r"\b(TextField|SecureField)\(", text):
        if m.start() < pos:
            continue
        open_i = m.end() - 1
        close_i = _skip_parens(text, open_i)
        args = _split_args(text[open_i + 1:close_i - 1])
        commit = [a for a in args if a.strip().startswith("onCommit:")]
        if not commit and not any(a.strip().startswith("onEditingChanged:") for a in args):
            continue
        kept = [a for a in args if not a.strip().startswith(("onCommit:", "onEditingChanged:"))]
        call = f"{m.group(1)}({','.join(kept).strip()})"
        if commit:
            call += f".onSubmit(perform: {commit[0].split(':', 1)[1].strip()})"
        out.append(text[pos:m.start()])
        out.append(call)
        pos = close_i
    out.append(text[pos:])
    return "".join(out)


def title_untitled_windows(text: str, app_name: str) -> str:
    """macOS titles an untitled WindowGroup with the app name; on Windows it would be the .exe name."""
    title = app_name.replace("\\", "\\\\").replace('"', '\\"')
    return re.sub(r"\bWindowGroup\s*(\(\s*\))?\s*\{", f'WindowGroup("{title}") {{', text)


def transform_source(text: str, app_name: Optional[str] = None) -> str:
    text = strip_previews(text)
    if app_name:
        text = title_untitled_windows(text, app_name)
    text = rewrite_textfield_callbacks(text)
    # SwiftUI's TextField is generic over its label; custom TextFieldStyles spell TextField<Self._Label>.
    text = re.sub(r"\bTextField<\s*(?:Self\.)?_Label\s*>", "TextField", text)
    imports = {m.group("mod") for m in _IMPORT_LINE.finditer(text)}
    text = rewrite_imports(text)
    extra = []
    # On Apple platforms `import Foundation` also makes Combine's ObservableObject/@Published visible.
    if "Foundation" in imports and not imports & {"SwiftUI", "Combine", "AppKit"}:
        extra.append("import MacLayerCombine")
    # URLSession & co. live in FoundationNetworking outside Apple platforms.
    if _NETWORKING.search(text) and "FoundationNetworking" not in imports:
        extra += ["#if canImport(FoundationNetworking)", "import FoundationNetworking", "#endif"]
    if extra:
        text = _inject_after_imports(text, extra)
    return text


# --------------------------------------------------------------------------- package generation

def _runtime_modules() -> List[str]:
    return sorted(p.name for p in RUNTIME_DIR.iterdir() if p.is_dir() and not p.name.startswith("."))


def prepare_swiftcrossui() -> Path:
    """A pinned copy of SwiftCrossUI with its Android backend disabled.

    The Android backend pulls in swift-java, whose plugins rely on symbolic links that Git
    on Windows does not create by default, which breaks Windows builds. Windows apps never
    need it, so maclayer builds against a patched checkout kept in its cache.
    """
    local = os.environ.get("MACLAYER_SCUI_PATH")
    if local:
        return Path(local)
    from ..download import cache_dir

    dest = cache_dir() / f"swiftcrossui-{SCUI_VERSION}-maclayer" / "swift-cross-ui"
    marker = dest / ".maclayer-patched"
    if marker.exists():
        return dest
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    git = shutil.which("git")
    if not git:
        raise MacLayerError("git is required to fetch SwiftCrossUI (it is also required by the Swift toolchain)")
    Log.info(f"Fetching SwiftCrossUI {SCUI_VERSION} ...")
    proc = subprocess.run([git, "-c", "advice.detachedHead=false", "clone", "--depth", "1", "--branch",
                           f"v{SCUI_VERSION}", SCUI_URL, str(dest)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if proc.returncode != 0:
        raise MacLayerError(f"Could not fetch SwiftCrossUI:\n{proc.stdout[-1500:]}")
    manifest = dest / "Package.swift"
    text = manifest.read_text("utf-8")
    patched = re.sub(r"androidBackendSupported\s*=\s*!invokedByXcode", "androidBackendSupported = false", text)
    if patched == text:
        Log.warn("SwiftCrossUI manifest layout changed; Android backend could not be disabled")
    manifest.write_text(patched, "utf-8")
    marker.write_text(SCUI_VERSION, "utf-8")
    return dest


def _scui_dependency() -> str:
    return f'.package(path: "{prepare_swiftcrossui().as_posix()}")'


def host_backend() -> str:
    """SwiftCrossUI backend for the machine doing the build."""
    if os.name == "nt":
        return "WinUIBackend"
    if sys.platform == "darwin":
        return "AppKitBackend"
    return "GtkBackend"


def package_swift(app_target: str, modules: List[str], packages: Optional[List[PackageDependency]] = None,
                  backend: Optional[str] = None) -> str:
    packages = packages or []
    backend = backend or host_backend()
    deps = {
        "MacLayerSupport": ['.product(name: "SwiftCrossUI", package: "swift-cross-ui")'],
        "MacLayerSwiftUI": ['"MacLayerSupport"', '"MacLayerFoundation"', '.product(name: "SwiftCrossUI", package: "swift-cross-ui")',
                    '.product(name: "ImageFormats", package: "swift-image-formats")',
                    '.product(name: "DefaultBackend", package: "swift-cross-ui")',
                    f'.product(name: "{backend}", package: "swift-cross-ui")'],
        "MacLayerFoundation": [],
        "MacLayerCombine": ['"MacLayerFoundation"', '.product(name: "SwiftCrossUI", package: "swift-cross-ui")'],
        "MacLayerAppKit": ['"MacLayerSwiftUI"'],
        "MacLayerOS": [],
        "MacLayerUniformTypeIdentifiers": [],
        "MacLayerSparkle": [],
        "MacLayerAVFoundation": ['"MacLayerSupport"'],
        "MacLayerUserNotifications": ['"MacLayerSupport"'],
    }
    links = {
        "MacLayerSwiftUI": ['.linkedLibrary("user32", .when(platforms: [.windows]))'],
        "MacLayerSupport": ['.linkedLibrary("shell32", .when(platforms: [.windows]))',
                            '.linkedLibrary("user32", .when(platforms: [.windows]))',
                            '.linkedLibrary("winmm", .when(platforms: [.windows]))'],
    }
    targets = []
    for m in modules:
        d = ", ".join(deps.get(m, []))
        ls = ", ".join(links.get(m, []))
        targets.append(f'        .target(name: "{m}", dependencies: [{d}], path: "Runtime/{m}", '
                       f'swiftSettings: [.unsafeFlags(["-suppress-warnings"])], linkerSettings: [{ls}]),')
    app_deps = ", ".join([f'"{m}"' for m in modules if m != "MacLayerSupport"] +
                         [f'.product(name: "{prod}", package: "{p.identity}")' for p in packages for prod in p.products])
    extra_pkgs = "".join(f"\n        {p.swiftpm()}," for p in packages)
    return f"""// swift-tools-version:5.10
// Generated by maclayer: builds the original macOS sources against maclayer's
// compatibility runtime (SwiftUI/AppKit/Combine/os shims over SwiftCrossUI).
import PackageDescription

let package = Package(
    name: "{app_target}",
    platforms: [.macOS(.v14)],
    dependencies: [
        {_scui_dependency()},
        .package(url: "https://github.com/stackotter/swift-image-formats", .upToNextMinor(from: "0.6.0")),{extra_pkgs}
    ],
    targets: [
{chr(10).join(targets)}
        .executableTarget(
            name: "{app_target}",
            dependencies: [{app_deps}],
            path: "Sources/{app_target}",
            swiftSettings: [.define("MACLAYER"), .unsafeFlags(["-suppress-warnings"])]
        ),
    ]
)
"""


def generate_package(proj: SwiftProject, out: Path) -> Path:
    target = re.sub(r"[^A-Za-z0-9_]", "", proj.name) or "App"
    pkg = Path(out)
    if pkg.exists():
        # keep the build cache (.build) so re-porting does not recompile dependencies
        for item in pkg.iterdir():
            if item.name not in (".build",):
                shutil.rmtree(item) if item.is_dir() else item.unlink()
    src_out = pkg / "Sources" / target
    src_out.mkdir(parents=True)
    for f in proj.sources:
        rel = f.relative_to(proj.root) if proj.root in f.parents else Path(f.name)
        dest = src_out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(transform_source(f.read_text("utf-8", "replace"), proj.name), "utf-8")
    modules = _runtime_modules()
    shutil.copytree(RUNTIME_DIR, pkg / "Runtime", ignore=shutil.ignore_patterns(".*"))
    (pkg / "Package.swift").write_text(package_swift(target, modules, proj.packages), "utf-8")
    (pkg / "maclayer-port.json").write_text(json.dumps({
        "app": proj.name, "target": target, "source_root": str(proj.root),
        "files": [str(f.relative_to(proj.root)) for f in proj.sources if proj.root in f.parents],
        "imports": proj.imports, "unsupported": proj.unsupported,
        "packages": [{"url": p.url, "path": p.path, "requirement": p.requirement, "products": p.products}
                     for p in proj.packages],
    }, indent=2), "utf-8")
    return pkg


# --------------------------------------------------------------------------- assets

def _best_png(folder: Path) -> Optional[Path]:
    """The largest PNG described by an .imageset/.appiconset Contents.json (or present in it)."""
    pngs = [p for p in folder.glob("*.png")] + [p for p in folder.glob("*.PNG")]
    if not pngs:
        return None
    from ..icons import png_size

    def size(p: Path) -> int:
        try:
            w, h = png_size(p.read_bytes()[:32])
            return w * h
        except Exception:  # noqa: BLE001
            return 0

    return max(pngs, key=size)


def export_assets(proj: SwiftProject, dest: Path) -> Dict[str, Path]:
    """Copy image sets from asset catalogs to dest/<name>.png; returns {"AppIcon": path} too."""
    out: Dict[str, Path] = {}
    for catalog in proj.resources:
        for imageset in catalog.rglob("*.imageset"):
            png = _best_png(imageset)
            if png:
                dest.mkdir(parents=True, exist_ok=True)
                target = dest / f"{imageset.stem}.png"
                shutil.copy2(png, target)
                out[imageset.stem] = target
        for iconset in catalog.rglob("*.appiconset"):
            png = _best_png(iconset)
            if png and "AppIcon" not in out:
                out["AppIcon"] = png
    return out


def brand_exe(exe: Path, proj: SwiftProject, icon_png: Optional[Path]) -> None:
    """Give the Windows .exe the app's icon and version information."""
    from .. import icons, pe

    entries = None
    if icon_png:
        try:
            entries = icons.png_to_ico_entries(icon_png)
        except Exception as e:  # noqa: BLE001
            Log.warn(f"App icon not converted: {e}")
    version = {"product_name": proj.name, "file_description": proj.name, "version": "1.0.0",
               "original_filename": exe.name}
    try:
        pe.edit_executable(exe, icon_entries=entries, version=version)
    except Exception as e:  # noqa: BLE001
        Log.warn(f"Could not brand {exe.name}: {e}")


# --------------------------------------------------------------------------- building

def find_swift() -> Optional[str]:
    p = shutil.which("swift")
    if p:
        return p
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Swift" / "Toolchains"
        for exe in sorted(base.glob("*/usr/bin/swift.exe"), reverse=True):
            return str(exe)
    return None


_ERR_RE = re.compile(r"^(?P<file>(?:[A-Za-z]:)?[^:\n]+\.swift):(?P<line>\d+):(?P<col>\d+): error: (?P<msg>.+?)\r?$",
                     re.M)


def replace_links(checkouts: Path) -> int:
    """Copies in place of the symbolic links of downloaded packages: Git for Windows makes text files of links, or, where it may make
    links, ones that do not lead to folders. The number of links replaced."""
    replaced = 0
    git = shutil.which("git")
    for repo in sorted(checkouts.iterdir()) if git and checkouts.is_dir() else []:
        listed = subprocess.run([git, "ls-files", "-s", "-z"], cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
        for line in listed.decode("utf-8", "replace").split("\0"):
            if not line.startswith("120000 "):
                continue
            blob, link = line.split()[1], repo / line.split("\t", 1)[1]
            to = subprocess.run([git, "cat-file", "blob", blob], cwd=repo, stdout=subprocess.PIPE).stdout.decode("utf-8", "replace")
            real = Path(os.path.normpath(link.parent / to))
            if repo not in real.parents or real in link.parents or not real.exists() or not os.path.lexists(link):
                continue                                     # (out of the package, around itself, or nowhere)
            if link.is_dir() and not link.is_symlink():
                continue                                     # (copied already)
            try:
                link.unlink()
            except PermissionError:                          # (a link to a folder, as Windows sees it)
                os.rmdir(link)
            shutil.copytree(real, link) if real.is_dir() else shutil.copy2(real, link)
            replaced += 1
    return replaced


def build_package(pkg: Path, release: bool = True) -> tuple:
    env = dict(os.environ)
    # Only build the backend for this OS (Swift Build would otherwise compile GTK on Windows).
    env.setdefault("SCUI_DEFAULT_BACKEND", host_backend())
    swift = find_swift()
    if not swift:
        raise MacLayerError("The Swift toolchain was not found. Install it from https://www.swift.org/install/ "
                            "(on Windows: `winget install Swift.Toolchain`), then re-run with --build")
    if os.name == "nt":
        subprocess.run([swift, "package", "resolve"], cwd=pkg, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        replace_links(pkg / ".build" / "checkouts")
    cmd = [swift, "build", "-c", "release" if release else "debug"]
    Log.info("Building with Swift (the first build downloads and compiles SwiftCrossUI; this takes a while) ...")
    proc = subprocess.run(cmd, cwd=pkg, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          encoding="utf-8", errors="replace", env=env)
    out = re.sub(r"\x1b\[[0-9;]*m", "", proc.stdout)
    errors = []
    seen = set()
    for m in _ERR_RE.finditer(out):
        key = (m.group("file"), m.group("line"), m.group("msg"))
        if key in seen:
            continue
        seen.add(key)
        f = m.group("file").replace("\\", "/")
        short = f.split("/Sources/", 1)[-1] if "/Sources/" in f else f.split("/Runtime/", 1)[-1]
        errors.append(f"{short}:{m.group('line')}: {m.group('msg')}")
    return proc.returncode == 0, errors, out


def collect_dist(pkg: Path, target: str, dist: Path, release: bool = True) -> Path:
    """Copy the built executable plus everything it needs to run on its own."""
    bin_dir = pkg / ".build" / ("release" if release else "debug")
    exe_name = f"{target}.exe" if os.name == "nt" else target
    exe = bin_dir / exe_name
    if not exe.exists():
        raise MacLayerError(f"Built executable not found: {exe}")
    if dist.exists():
        shutil.rmtree(dist)
    dist.mkdir(parents=True)
    shutil.copy2(exe, dist / exe_name)
    for item in bin_dir.iterdir():
        if item.suffix.lower() in (".dll", ".so") or item.name.endswith(".resources") or item.suffix == ".bundle":
            if item.is_dir():
                shutil.copytree(item, dist / item.name, dirs_exist_ok=True)
            else:
                shutil.copy2(item, dist / item.name)
    if os.name == "nt":
        _copy_swift_runtime_dlls(dist)
        _bundle_windows_app_runtime(pkg, dist)
    return dist / exe_name


def windows_app_sdk_version(pkg: Path) -> str:
    """Major.minor of the Windows App SDK that SwiftCrossUI's WinUI backend was built against."""
    for header in (pkg / ".build").glob("checkouts/swift-winui/Sources/CWinAppSDK/nuget/include/"
                                         "WindowsAppSDK-VersionInfo.h"):
        text = header.read_text("utf-8", "replace")
        major = re.search(r"WINDOWSAPPSDK_RELEASE_MAJOR\s+(\d+)", text)
        minor = re.search(r"WINDOWSAPPSDK_RELEASE_MINOR\s+(\d+)", text)
        if major and minor:
            return f"{major.group(1)}.{minor.group(1)}"
    return "1.5"


def _bundle_windows_app_runtime(pkg: Path, dist: Path) -> None:
    """WinUI 3 apps need Microsoft's Windows App Runtime. SwiftCrossUI's bootstrap runs
    WindowsAppRuntimeInstaller.exe from the app folder when the runtime is missing."""
    from ..download import download

    version = windows_app_sdk_version(pkg)
    arch = "arm64" if os.environ.get("PROCESSOR_ARCHITECTURE", "").upper() == "ARM64" else "x64"
    url = f"https://aka.ms/windowsappsdk/{version}/latest/windowsappruntimeinstall-{arch}.exe"
    try:
        installer = download(url, filename=f"WindowsAppRuntimeInstall-{version}-{arch}.exe", subdir="winappsdk")
        shutil.copy2(installer, dist / "WindowsAppRuntimeInstaller.exe")
    except MacLayerError as e:
        Log.warn(f"Could not bundle the Windows App Runtime installer ({e}); users without the runtime "
                 f"must install Windows App SDK {version} from Microsoft")


def _copy_swift_runtime_dlls(dist: Path) -> None:
    """Bundle the Swift runtime so the app runs on machines without Swift installed."""
    candidates = []
    swift = find_swift()
    if swift:
        candidates.append(Path(swift).parent)
    root = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Swift"
    candidates += sorted(root.glob("Runtimes/*/usr/bin"), reverse=True)
    for d in candidates:
        dlls = list(d.glob("*.dll"))
        if any(p.name.lower().startswith("swiftcore") for p in dlls):
            for p in dlls:
                if not (dist / p.name).exists():
                    shutil.copy2(p, dist / p.name)
            return
    Log.warn("Swift runtime DLLs not found; the app needs the Swift runtime installed on the target PC")


def port(src: Path, out_root: Path, *, build: bool = False, name: Optional[str] = None) -> PortResult:
    proj = find_project(Path(src))
    if name:
        proj.name = name
    target = re.sub(r"[^A-Za-z0-9_]", "", proj.name) or "App"
    out_root = Path(out_root)
    pkg = generate_package(proj, out_root / f"{windows_safe_name(proj.name)}-swiftport")
    res = PortResult(proj, pkg)
    for mod, locs in sorted(proj.unsupported.items()):
        hint = UNSUPPORTED_HINTS.get(mod, "no Windows implementation in maclayer's runtime yet")
        res.warnings.append(f"import {mod} ({len(locs)}x, e.g. {locs[0]}): {hint}")
    assets = export_assets(proj, pkg / "Assets")
    if build:
        ok, errors, log = build_package(pkg)
        (pkg / "build.log").write_text(log, "utf-8")
        res.errors = errors
        report = json.loads((pkg / "maclayer-port.json").read_text("utf-8"))
        report.update({"built": ok, "errors": errors, "manual_work": res.manual_work})
        (pkg / "maclayer-port.json").write_text(json.dumps(report, indent=2), "utf-8")
        if ok:
            res.built = True
            suffix = "win-x64" if os.name == "nt" else f"{sys.platform}-build"
            res.dist_dir = out_root / f"{windows_safe_name(proj.name)}-{suffix}"
            res.exe = collect_dist(pkg, target, res.dist_dir)
            if (pkg / "Assets").is_dir():
                shutil.copytree(pkg / "Assets", res.dist_dir / "Assets", dirs_exist_ok=True)
            if os.name == "nt":
                brand_exe(res.exe, proj, assets.get("AppIcon"))
    return res


__all__ = ["port", "find_project", "generate_package", "build_package", "strip_previews", "PortResult",
           "SwiftProject"]
