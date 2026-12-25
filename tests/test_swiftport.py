"""Swift source porting: project discovery, source transforms, package generation."""

import os
import shutil
from pathlib import Path

import pytest

from maclayer.swiftport import (RUNTIME_DIR, SHIM_MODULES, find_project, generate_package, port, rewrite_imports,
                                strip_previews)
from maclayer.util import MacLayerError

FIXTURE = Path(__file__).parent / "swift_fixtures" / "MacNotes"


def test_strip_previews_handles_nesting_and_strings():
    src = '''import SwiftUI
struct A: View { var body: some View { Text("}") } }
#Preview("Dark", traits: .sizeThatFitsLayout) {
    VStack { Text("{ not a brace") ; A() }
}
#Preview { A() }
let after = 1
'''
    out = strip_previews(src)
    assert "#Preview" not in out
    assert 'Text("}")' in out and "let after = 1" in out


def test_rewrite_imports():
    src = ("import SwiftUI\nimport os.log\n@preconcurrency import Combine\n#if canImport(AppKit)\nimport AppKit\n#endif\n"
           "import Foundation\nlet c: SwiftUI.Color = .red\nlet x = mySwiftUI.y\n")
    out = rewrite_imports(src)
    assert "import MacLayerSwiftUI\n" in out and "import MacLayerOS\n" in out
    assert "@preconcurrency import MacLayerCombine" in out
    assert "canImport(MacLayerAppKit)" in out and "import Foundation" in out
    assert "MacLayerSwiftUI.Color" in out and "mySwiftUI.y" in out


def test_find_project_fixture():
    proj = find_project(FIXTURE)
    assert proj.name == "MacNotes"
    assert proj.main_file.name == "MacNotesApp.swift"
    assert sorted(p.name for p in proj.sources) == ["ContentView.swift", "MacNotesApp.swift", "Models.swift",
                                                    "SettingsView.swift"]
    assert {"SwiftUI", "Combine", "AppKit", "os", "Foundation"} <= set(proj.imports)
    assert proj.unsupported == {}


def test_find_project_skips_tests_and_reports_unsupported(tmp_path):
    app = tmp_path / "Proj" / "Game"
    app.mkdir(parents=True)
    (app / "GameApp.swift").write_text("import SwiftUI\nimport SpriteKit\n@main\nstruct GameApp: App {}\n")
    (app / "View.swift").write_text("import SwiftUI\n")
    tests = tmp_path / "Proj" / "GameTests"
    tests.mkdir()
    (tests / "T.swift").write_text("import XCTest\n")
    proj = find_project(tmp_path / "Proj")
    assert proj.name == "Game"
    assert all("Tests" not in str(p) for p in proj.sources)
    assert list(proj.unsupported) == ["SpriteKit"]


def test_no_swiftui_app(tmp_path):
    (tmp_path / "main.swift").write_text("import AppKit\nNSApplicationMain(CommandLine.argc, CommandLine.unsafeArgv)\n")
    with pytest.raises(MacLayerError, match="SwiftUI"):
        find_project(tmp_path)


def test_generate_package(tmp_path):
    pkg = generate_package(find_project(FIXTURE), tmp_path / "pkg")
    manifest = (pkg / "Package.swift").read_text()
    assert 'name: "MacNotes"' in manifest and "swift-cross-ui" in manifest
    for shim in set(SHIM_MODULES.values()) | {"MacLayerSupport"}:
        assert f'name: "{shim}"' in manifest
        assert (pkg / "Runtime" / shim).is_dir()
    content = (pkg / "Sources" / "MacNotes" / "ContentView.swift").read_text()
    assert "import MacLayerSwiftUI" in content and "#Preview" not in content
    # the app's own logic is untouched
    original = (FIXTURE / "MacNotes" / "Models.swift").read_text()
    ported = (pkg / "Sources" / "MacNotes" / "Models.swift").read_text()
    assert ported == original.replace("import Combine", "import MacLayerCombine")


def test_regenerate_keeps_build_cache(tmp_path):
    pkg = generate_package(find_project(FIXTURE), tmp_path / "pkg")
    (pkg / ".build").mkdir()
    (pkg / ".build" / "marker").write_text("x")
    generate_package(find_project(FIXTURE), tmp_path / "pkg")
    assert (pkg / ".build" / "marker").exists()


def test_runtime_has_no_module_named_like_apple_frameworks():
    # A runtime module literally called SwiftUI/os/Combine would leak into third-party packages.
    names = {p.name for p in RUNTIME_DIR.iterdir() if p.is_dir()}
    assert not names & {"SwiftUI", "AppKit", "Combine", "os", "OSLog", "UniformTypeIdentifiers"}


@pytest.mark.network
@pytest.mark.skipif(not shutil.which("swift"), reason="needs the Swift toolchain")
def test_build_and_run_ported_app(tmp_path):
    """Full pipeline: port + compile the macOS sample app (GTK on Linux, WinUI on Windows)."""
    res = port(FIXTURE, tmp_path, build=True)
    assert res.built, "\n".join(res.errors)
    assert res.exe.exists()
    if os.name != "nt" and not shutil.which("xvfb-run"):
        return
    import subprocess

    cmd = [str(res.exe)] if os.name == "nt" else ["xvfb-run", "-a", str(res.exe)]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        proc.wait(timeout=10)
        out = proc.stdout.read().decode("utf-8", "replace")
        pytest.fail(f"app exited early with {proc.returncode}: {out[-800:]}")
    except subprocess.TimeoutExpired:
        proc.kill()


PBXPROJ = """// !$*UTF8*$!
{
	objects = {
		AAAAAAAAAAAAAAAAAAAAAAA1 /* XCRemoteSwiftPackageReference "Differ" */ = {
			isa = XCRemoteSwiftPackageReference;
			repositoryURL = "https://github.com/tonyarnold/Differ";
			requirement = {
				kind = upToNextMajorVersion;
				minimumVersion = 1.4.6;
			};
		};
		AAAAAAAAAAAAAAAAAAAAAAA2 /* XCRemoteSwiftPackageReference "swift-collections" */ = {
			isa = XCRemoteSwiftPackageReference;
			repositoryURL = "https://github.com/apple/swift-collections.git";
			requirement = {
				kind = exactVersion;
				version = 1.1.0;
			};
		};
		AAAAAAAAAAAAAAAAAAAAAAA3 /* Differ */ = {
			isa = XCSwiftPackageProductDependency;
			package = AAAAAAAAAAAAAAAAAAAAAAA1 /* XCRemoteSwiftPackageReference "Differ" */;
			productName = Differ;
		};
		AAAAAAAAAAAAAAAAAAAAAAA4 /* OrderedCollections */ = {
			isa = XCSwiftPackageProductDependency;
			package = AAAAAAAAAAAAAAAAAAAAAAA2 /* XCRemoteSwiftPackageReference "swift-collections" */;
			productName = OrderedCollections;
		};
	};
}
"""


def test_xcode_package_dependencies(tmp_path):
    from maclayer.swiftport import package_swift, xcode_package_dependencies

    proj = tmp_path / "App.xcodeproj"
    proj.mkdir()
    (proj / "project.pbxproj").write_text(PBXPROJ)
    deps = {d.identity: d for d in xcode_package_dependencies(tmp_path)}
    assert deps["Differ"].requirement == 'from: "1.4.6"' and deps["Differ"].products == ["Differ"]
    assert deps["swift-collections"].requirement == 'exact: "1.1.0"'
    manifest = package_swift("App", ["MacLayerSwiftUI"], list(deps.values()))
    assert '.package(url: "https://github.com/tonyarnold/Differ", from: "1.4.6")' in manifest
    assert '.product(name: "OrderedCollections", package: "swift-collections")' in manifest


def test_classify_errors_and_foundation_fixes():
    from maclayer.swiftport import classify_errors, transform_source

    errs = ["App/Editor.swift:3: cannot find type 'NSTextView' in scope",
            "App/Prefs.swift:9: cannot find 'CFPreferencesCopyAppValue' in scope",
            "App/Line.swift:19: '#selector' can only be used with the Objective-C runtime",
            "App/Model.swift:4: some ordinary error"]
    m = classify_errors(errs)
    assert "AppKit text engine" in m["App/Editor.swift"]
    assert "macOS system services" in m["App/Prefs.swift"]
    assert "Objective-C runtime" in m["App/Line.swift"]
    assert "App/Model.swift" not in m
    out = transform_source("import Foundation\nfinal class U: ObservableObject {\n"
                           "  func f() { URLSession.shared.dataTask(with: URL(string: \"x\")!) }\n}\n")
    assert "import MacLayerCombine" in out and "import FoundationNetworking" in out


def test_textfield_callback_rewrite():
    from maclayer.swiftport import rewrite_textfield_callbacks

    src = ('TextField("New", text: $t, onCommit: add)\n'
           'TextField("A", text: $b, onEditingChanged: { _ in }, onCommit: { x("y, z)") })\n'
           'TextField("Plain", text: $c)\n')
    out = rewrite_textfield_callbacks(src)
    assert 'TextField("New", text: $t).onSubmit(perform: add)' in out
    assert 'TextField("A", text: $b).onSubmit(perform: { x("y, z)") })' in out
    assert 'TextField("Plain", text: $c)\n' in out


def test_mac_only_packages_are_substituted(tmp_path):
    from maclayer.swiftport import transform_source, xcode_package_dependencies

    proj = tmp_path / "A.xcodeproj"
    proj.mkdir()
    (proj / "project.pbxproj").write_text(PBXPROJ.replace("tonyarnold/Differ", "sparkle-project/Sparkle")
                                          .replace("productName = Differ", "productName = Sparkle"))
    assert [d.identity for d in xcode_package_dependencies(tmp_path)] == ["swift-collections"]
    assert "import MacLayerSparkle" in transform_source("import Sparkle\n")


def test_host_backend_in_manifest():
    from maclayer.swiftport import package_swift

    m = package_swift("App", ["MacLayerSwiftUI"], backend="WinUIBackend")
    assert 'name: "WinUIBackend"' in m and "GtkBackend" not in m


def test_untitled_windows_get_the_app_name():
    from maclayer.swiftport import title_untitled_windows

    out = title_untitled_windows('WindowGroup {\n}\nWindowGroup("Keep") { }\nWindowGroup(id: "x") { }\n', 'My "App"')
    assert out.startswith('WindowGroup("My \\"App\\"") {')
    assert 'WindowGroup("Keep")' in out and 'WindowGroup(id: "x")' in out


def test_links_in_packages_become_copies(tmp_path):
    """Git for Windows writes a link as a small text file: what it leads to is put there."""
    import shutil
    import subprocess

    from maclayer.swiftport import replace_links

    if not shutil.which("git"):
        pytest.skip("needs git")
    repo = tmp_path / "checkouts" / "package"
    (repo / "Sources" / "Shared").mkdir(parents=True)
    (repo / "Sources" / "Shared" / "a.swift").write_text("let a = 1\n")
    (repo / "Sources" / "App").mkdir()

    def git(*words, **more):
        return subprocess.run(["git", *words], cwd=repo, check=True, stdout=subprocess.PIPE, **more).stdout.decode().strip()

    git("init", "-q")
    for name, to in (("Sources/App/Shared", "../Shared"), ("Sources/App/out", "../../../../elsewhere")):
        blob = git("hash-object", "-w", "--stdin", input=to.encode())
        git("update-index", "--add", "--cacheinfo", f"120000,{blob},{name}")
        (repo / name).write_text(to)
    assert replace_links(tmp_path / "checkouts") == 1
    assert (repo / "Sources" / "App" / "Shared" / "a.swift").read_text() == "let a = 1\n"
    assert (repo / "Sources" / "App" / "out").read_text() == "../../../../elsewhere"
    assert replace_links(tmp_path / "checkouts") == 0
