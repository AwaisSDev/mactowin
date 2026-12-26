"""Homebrew bottles as a source of programs and of the libraries they link against.

Homebrew's arm64 bottles are the largest public collection of prebuilt Apple Silicon programs.
A bottle's binaries name their libraries by install path (``/opt/homebrew/opt/<formula>/lib/...``),
which tells us exactly which formula to fetch. Apple's own system libraries that are not part
of libSystem (zlib, ncurses, libedit, sqlite...) are replaced by the matching Homebrew build,
which runs under emulation like the program itself.
"""

from __future__ import annotations

import os
import re
import shutil
import tarfile
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..util import Log, MacLayerError, safe_extract_tar

FORMULA_API = "https://formulae.brew.sh/api/formula/{}.json"
BOTTLE_TAGS = ("arm64_tahoe", "arm64_sequoia", "arm64_sonoma", "arm64_ventura", "arm64_monterey",
               "arm64_big_sur", "all")
INTEL_TAGS = ("tahoe", "sequoia", "sonoma", "ventura", "monterey", "big_sur", "all")
# Where a keg's files are expected: real prefixes, and the placeholders that raw (not yet
# installed) bottles contain in place of them.
PREFIXES = ("/opt/homebrew", "/usr/local", "@@HOMEBREW_PREFIX@@")
CELLARS = ("/opt/homebrew/Cellar", "/usr/local/Cellar", "@@HOMEBREW_CELLAR@@")

# Apple system library -> (formula, library inside the keg)
SYSTEM_SUBSTITUTES: Dict[str, Tuple[str, str]] = {
    "/usr/lib/libz.1.dylib": ("zlib", "lib/libz.1.dylib"),
    "/usr/lib/libncurses.5.4.dylib": ("ncurses", "lib/libncursesw.6.dylib"),
    "/usr/lib/libcurses.dylib": ("ncurses", "lib/libncursesw.6.dylib"),
    "/usr/lib/libform.5.4.dylib": ("ncurses", "lib/libformw.6.dylib"),
    "/usr/lib/libmenu.5.4.dylib": ("ncurses", "lib/libmenuw.6.dylib"),
    "/usr/lib/libpanel.5.4.dylib": ("ncurses", "lib/libpanelw.6.dylib"),
    "/usr/lib/libedit.3.dylib": ("libedit", "lib/libedit.0.dylib"),
    "/usr/lib/libsqlite3.dylib": ("sqlite", "lib/libsqlite3.dylib"),
    "/usr/lib/libxml2.2.dylib": ("libxml2", "lib/libxml2.2.dylib"),
    "/usr/lib/libexpat.1.dylib": ("expat", "lib/libexpat.1.dylib"),
    "/usr/lib/libffi.dylib": ("libffi", "lib/libffi.8.dylib"),
    "/usr/lib/liblzma.5.dylib": ("xz", "lib/liblzma.5.dylib"),
    "/usr/lib/libpcre2-8.0.dylib": ("pcre2", "lib/libpcre2-8.0.dylib"),
    "/usr/lib/libcurl.4.dylib": ("curl", "lib/libcurl.4.dylib"),
    "/usr/lib/libxslt.1.dylib": ("libxslt", "lib/libxslt.1.dylib"),
    "/usr/lib/libexslt.0.dylib": ("libxslt", "lib/libexslt.0.dylib"),
    "/usr/lib/libarchive.2.dylib": ("libarchive", "lib/libarchive.13.dylib"),
    "/usr/lib/libpcap.A.dylib": ("libpcap", "lib/libpcap.A.dylib"),
    # Apple's Tcl 8.5 (its own libraries of scripts come with it: see path_map)
    "/System/Library/Frameworks/Tcl.framework/Versions/8.5/Tcl": ("tcl-tk@8", "lib/libtcl8.6.dylib"),
    "/System/Library/Frameworks/Tcl.framework/Tcl": ("tcl-tk@8", "lib/libtcl8.6.dylib"),
}

_OPT_RE = re.compile(r"^(?:(?:/opt/homebrew|/usr/local|@@HOMEBREW_PREFIX@@)/opt/([^/]+)"
                     r"|(?:/opt/homebrew/Cellar|/usr/local/Cellar|@@HOMEBREW_CELLAR@@)/([^/]+)/[^/]+)/(.+)$")


class Homebrew:
    """Fetches bottles on demand (cached) and finds libraries in them."""

    def __init__(self, allow_fetch: bool = True, extra_kegs: Optional[List[Path]] = None, arch: str = "arm64"):
        self.allow_fetch, self.arch = allow_fetch, arch
        self.kegs: Dict[str, Path] = {}
        for keg in extra_kegs or []:
            self.kegs.setdefault(keg.parent.name, keg)

    # ------------------------------------------------------------------ kegs
    @staticmethod
    def kegs_dir(arch: str = "arm64") -> Path:
        from ..download import cache_dir

        d = cache_dir() / ("homebrew" if arch == "arm64" else f"homebrew-{arch}")
        d.mkdir(parents=True, exist_ok=True)
        return d

    def keg(self, formula: str) -> Optional[Path]:
        if formula in self.kegs:
            return self.kegs[formula]
        if not re.match(r"^[\w.+@-]+$", formula):
            return None
        local = sorted(p for p in (self.kegs_dir(self.arch) / formula).glob("*/.maclayer-complete"))
        if local:
            keg = local[-1].parent
        elif self.allow_fetch:
            keg = fetch_keg(formula, self.arch)
        else:
            return None
        self.kegs[formula] = keg
        return keg

    # ------------------------------------------------------------------ libraries
    def library(self, install_name: str) -> Optional[Path]:
        sub = SYSTEM_SUBSTITUTES.get(install_name)
        if sub:
            keg = self.keg(sub[0])
            path = keg / sub[1] if keg else None
            return path if path and path.exists() else None
        m = _OPT_RE.match(install_name)
        if m:
            formula, rest = m.group(1) or m.group(2), m.group(3)
            keg = self.keg(formula)
            if keg and (keg / rest).exists():
                return keg / rest
        return None

    def path_map(self) -> Dict[str, str]:
        """macOS paths -> host paths for every keg in use (share/, etc/, terminfo...)."""
        mapping: Dict[str, str] = {}
        for formula, keg in self.kegs.items():
            mapping.update(keg_path_map(keg))
            if formula == "ncurses" and (keg / "share" / "terminfo").is_dir():
                mapping["/usr/share/terminfo"] = str(keg / "share" / "terminfo")
        return mapping


def keg_path_map(keg: Path) -> Dict[str, str]:
    name, version = keg.parent.name, keg.name
    mapping: Dict[str, str] = {}
    for cellar in CELLARS:
        mapping[f"{cellar}/{name}/{version}"] = str(keg)
    for prefix in PREFIXES:
        mapping[f"{prefix}/opt/{name}"] = str(keg)
    return mapping


def bottle_info(formula: str, arch: str = "arm64") -> Tuple[str, str, str]:
    """(version, url, sha256) of the newest bottle of a formula for a processor."""
    from ..download import fetch_json

    try:
        meta = fetch_json(FORMULA_API.format(formula), cache_name=f"brew-{formula}.json")
    except MacLayerError as e:
        raise MacLayerError(f"Homebrew has no formula named {formula!r} ({e})") from None
    files = (meta.get("bottle") or {}).get("stable", {}).get("files", {})
    tag = next((t for t in (BOTTLE_TAGS if arch == "arm64" else INTEL_TAGS) if t in files), None)
    if tag is None and arch != "arm64":
        older = _older_bottle(formula)
        if older is not None:
            return older
    if tag is None:
        raise MacLayerError(f"Homebrew has no {'Apple Silicon' if arch == 'arm64' else 'Intel'} bottle for {formula}")
    version = meta["versions"]["stable"]
    if meta.get("revision"):
        version += f"_{meta['revision']}"
    return version, files[tag]["url"], files[tag]["sha256"]


REGISTRY = "https://ghcr.io/v2/homebrew/core/{}/"
ANYONE = {"Authorization": "Bearer QQ=="}                 # what Homebrew's registry accepts for public bottles


def _older_bottle(formula: str) -> Optional[Tuple[str, str, str]]:
    """The last bottle that was built for Intel, of a formula that is no longer built for it."""
    from ..download import fetch_json

    base = REGISTRY.format(formula.replace("@", "/").replace("+", "x"))
    slug = re.sub(r"\W+", "-", formula)
    tags = fetch_json(base + "tags/list?n=1000", cache_name=f"brew-{slug}-tags.json", headers=ANYONE).get("tags") or []

    def order(tag: str):
        return [int(n) for n in re.findall(r"\d+", tag)]
    for tag in sorted(tags, key=order, reverse=True)[:40]:
        index = fetch_json(f"{base}manifests/{tag}", cache_name=f"brew-{slug}-{tag}.json", max_age=None,
                           headers={**ANYONE, "Accept": "application/vnd.oci.image.index.v1+json"})
        for wanted in INTEL_TAGS[:-1]:
            for m in index.get("manifests", ()):
                about = m.get("annotations", {})
                name = about.get("org.opencontainers.image.ref.name", "")
                digest = about.get("sh.brew.bottle.digest")
                if digest and re.search(rf"\.{wanted}(\.\d+)?$", name):
                    return tag.partition("-")[0], f"{base}blobs/sha256:{digest}", digest
    return None


def fetch_keg(formula: str, arch: str = "arm64") -> Path:
    """Download (once) and unpack a formula's bottle; returns <cache>/homebrew/<name>/<version>."""
    from ..download import download

    version, url, sha = bottle_info(formula, arch)
    base = Homebrew.kegs_dir(arch)
    Log.info(f"Fetching Homebrew bottle {formula} {version}")
    tgz = download(url, filename=f"{formula}-{version}.{arch}.bottle.tar.gz", sha256=sha, subdir="bottles",
                   headers=ANYONE)
    # (other programs may be after the same one just now: each unpacks in a folder of its own, the first to be ready puts it in place)
    own = Path(tempfile.mkdtemp(prefix=".u-", dir=base))
    try:
        with tarfile.open(tgz) as tf:
            safe_extract_tar(tf, own)
            links = [(m.name, m.linkname) for m in tf.getmembers() if m.issym()]
        _materialize_links(own, links)
        kegs = sorted((own / formula).iterdir()) if (own / formula).is_dir() else []
        keg = next((k for k in kegs if k.name == version), kegs[-1] if kegs else None)
        if keg is None:
            raise MacLayerError(f"The {formula} bottle did not contain a keg")
        (keg / ".maclayer-complete").write_text(url, "utf-8")
        return _put_in_place(keg, base / formula / keg.name)
    finally:
        shutil.rmtree(own, ignore_errors=True)


def _put_in_place(keg: Path, dest: Path) -> Path:
    dest.parent.mkdir(exist_ok=True)
    for again in range(40):
        if (dest / ".maclayer-complete").is_file():
            return dest
        try:
            if dest.exists():                             # (half of one, from a time when it was unpacked right there)
                dest.rename(keg.parent / "half")
            keg.rename(dest)
            return dest
        except OSError:                                   # (on Windows also while a virus scanner looks at the new files)
            if again == 39:
                raise
            time.sleep(0.25)
    return dest


def _materialize_links(base: Path, links) -> None:
    """Replace symlinks that do not resolve here with copies of their targets.

    Bottles use Unix-style relative links (bin/python3.13 -> ../Frameworks/...). Windows can
    create such links but not follow them.
    """
    import os
    import posixpath

    for _ in range(3):  # a link to a link resolves in a later round
        for name, target in links:
            link = base / name
            # os.path.exists follows the link and is False on any error (Windows can raise
            # PermissionError for a link it cannot follow)
            if os.path.exists(link):
                continue
            src = base / posixpath.normpath(posixpath.join(posixpath.dirname(name), target))
            if not os.path.exists(src):
                continue
            try:
                if link.is_symlink():
                    try:
                        link.unlink()
                    except OSError:
                        os.rmdir(link)  # a directory link on Windows
                if src.is_dir():
                    shutil.copytree(src, link)
                else:
                    shutil.copy2(src, link)
            except OSError:
                pass


def wanted_arch() -> str:
    return "x86_64" if os.environ.get("MACLAYER_ARCH") == "x86_64" else "arm64"


def resolve_formula(spec: str) -> Path:
    """'jq' or 'brew:jq' or 'jq/jq' (formula/binary) -> the executable inside its keg."""
    spec = spec[5:] if spec.startswith("brew:") else spec
    formula, _, binary = spec.replace("\\", "/").partition("/")  # Path() on Windows turns / into \
    keg = Homebrew(arch=wanted_arch()).keg(formula)
    if keg is None:
        raise MacLayerError(f"Could not get Homebrew formula {formula}")
    bindir = keg / "bin"
    if binary:
        exe = bindir / binary
        if not exe.is_file():
            raise MacLayerError(f"{formula} has no program named {binary} (has: "
                                f"{', '.join(p.name for p in sorted(bindir.iterdir()))})")
        return exe
    return keg
