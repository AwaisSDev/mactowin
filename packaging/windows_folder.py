"""The download for Windows: a folder with everything `maclayer` needs, Python included. Nothing has to be installed.

    python packaging/windows_folder.py dist      makes dist/maclayer-<version>-win-x64/ and a .zip of it (on any system)

(Not a single .exe: programs that a Mac app starts are Python processes of their own, for which there has to be a real Python.)"""

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from maclayer import __version__  # noqa: E402
from maclayer.launcher_build import launch_config, make_launcher  # noqa: E402
from maclayer.macrun.cli import WHEELS, windows_python  # noqa: E402

README = """MacLayer {version} for Windows

Runs Mac apps on Windows, without their source code. Many apps work; not every one does, and all are slower than on a Mac.

Double-click maclayer.exe and follow what it says, or drop a Mac app (.app, .dmg, .zip, .pkg) on it.
In a terminal:

    maclayer run cask:hex-fiend          an app by its name on https://formulae.brew.sh/cask/
    maclayer run SomeApp.dmg             an app you downloaded
    maclayer run brew:figlet Hello       a command-line tool
    maclayer wrap SomeApp.dmg -o out     makes a folder with an .exe of it
    maclayer --help

Files that end in .dmg need 7-Zip: https://www.7-zip.org
Help, source code and what does not work yet: https://github.com/AwaisSDev/MacLayer

MacLayer is under the MIT licence: LICENSE. Other people's work in this folder:
- Python (PSF licence): python\\LICENSE.txt
{wheels}- what MacLayer's runtime is built from: python\\site-packages\\maclayer\\macrun\\NOTICES.md
"""


def main() -> int:
    name = f"maclayer-{__version__}-win-x64"
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "dist").resolve() / name
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    site = windows_python(out, WHEELS)
    shutil.copytree(ROOT / "maclayer", site / "maclayer", ignore=shutil.ignore_patterns("__pycache__"))
    make_launcher(out / "maclayer.exe", launch_config("python\\python.exe", ["-I", "-m", "maclayer"], cwd="*", wait=True), console=True,
                  version={"product_name": "MacLayer", "file_description": "MacLayer: Mac apps on Windows", "version": __version__,
                           "original_filename": "maclayer.exe"})
    shutil.copy2(ROOT / "LICENSE", out / "LICENSE")
    wheels = "".join(f"- {project} {version} ({licence})\n" for project, version, _s, _a, licence in WHEELS)
    (out / "README.txt").write_text(README.format(version=__version__, wheels=wheels).replace("\n", "\r\n"), "utf-8", newline="")
    archive = shutil.make_archive(str(out), "zip", out.parent, name)
    print(f"{archive}: {Path(archive).stat().st_size / 1e6:.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
