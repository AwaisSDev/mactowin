"""The properties of the system's classes, from the Swift SDK's headers: mactowin/macrun/properties.txt.

    python tools/macrun-swift/properties.py --toolchain <Swift toolchain>

One line for every class: its name, then name:type for each property. The type is an Objective-C type encoding, after it
"!" when the value is never nil; before the name "+" for a property of the class itself and "-" for one that can only be
read, and name=getter when the getter is named differently. The macOS layer keeps the values of properties it does nothing
with (mactowin/macrun/properties.py).
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SDK = HERE / "sdk"
OUT = HERE.parent.parent / "mactowin/macrun/properties.txt"
FRAMEWORKS = ("Foundation", "AppKit", "QuartzCore", "Metal")

_BLOCK = re.compile(r"@(interface|protocol)\s+(\w+)(?:<[^>]*>)?\s*(?:\(\s*\w*\s*\))?\s*(?::\s*\w+(?:<[^<>]*(?:<[^<>]*>[^<>]*)*>)?)?\s*(?:<([^>]*)>)?(.*?)@end", re.S)
_PROPERTY = re.compile(r"@property\s*(?:\(([^)]*)\))?\s*([^;]+);")
_WORDS = re.compile(r"\b(_Nonnull|_Nullable|_Null_unspecified|nonnull|nullable|NS_[A-Z_]+\([^)]*\)|NS_[A-Z_]+|__kindof|IBOutlet|NS_SWIFT_NAME\([^)]*\))")


def properties(text: str):
    """(class or protocol, protocols it adopts, [(name, type, attributes, never nil)])"""
    text = re.sub(r"/\*.*?\*/|//[^\n]*", "", text, flags=re.S)
    for kind, name, adopted, body in _BLOCK.findall(text):
        found = []
        for attributes, what in _PROPERTY.findall(body):
            attributes = [a.strip() for a in attributes.split(",") if a.strip()]
            what = re.sub(r"\s+(NS_[A-Z_]+(\([^)]*\))?|API_\w+\([^;]*\)|__attribute__\(\(.*\)\))\s*$", "", what.strip())
            m = re.match(r"(.*?)\(\s*\^\s*(?:_Nonnull|_Nullable)?\s*(\w+)\s*\)", what, re.S)       # a block
            if m:
                pname, ptype = m[2], "id"
            else:
                m = re.match(r"(.*?)(\w+)$", what, re.S)
                if not m:
                    continue
                pname, ptype = m[2], m[1]
            sure = "nullable" not in attributes and "_Nullable" not in what and "weak" not in attributes
            found.append((pname, " ".join(_WORDS.sub(" ", ptype).split()), attributes, sure))
        yield kind, name, [p.strip() for p in adopted.split(",") if p.strip()], found


def encodings(toolchain: Path, types: list) -> dict:
    """What clang says each type is."""
    out = {}
    with tempfile.TemporaryDirectory() as tmp:
        left = list(types)
        while left:                                       # (types the headers only name are left out)
            src = Path(tmp) / "t.m"
            src.write_text("".join(f"#import <{f}/{f}.h>\n" for f in FRAMEWORKS)
                           + "".join(f'const char mt_{i}[] = @encode(__typeof__({t}));\n' for i, t in enumerate(left)))
            r = subprocess.run([str(toolchain / "usr/bin/clang"), "-target", "arm64-apple-macos13", "-isysroot", str(SDK), "-fblocks", "-w",
                                "-ferror-limit=0", "-S", str(src), "-o", "-", "-fmodules", f"-fmodules-cache-path={tmp}/cache"],
                               capture_output=True, text=True)
            if r.returncode == 0:
                for i, text in re.findall(r'^_mt_(\d+):[^\n]*\n\s*\.asciz\s+"([^"]*)"', r.stdout, re.M):
                    out[left[int(i)]] = text
                break
            first = src.read_text().splitlines().index(next(x for x in src.read_text().splitlines() if x.startswith("const char mt_0")))
            bad = {int(n) - 1 - first for n in re.findall(r"t\.m:(\d+):\d+: error", r.stderr)}
            if not bad:
                sys.exit(r.stderr[-3000:])
            left = [t for i, t in enumerate(left) if i not in bad]
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--toolchain", required=True, type=Path)
    a = ap.parse_args()
    classes, protocols, adopts = {}, {}, {}
    for f in FRAMEWORKS:
        for header in sorted((SDK / f"System/Library/Frameworks/{f}.framework/Headers").glob("*.h")):
            for kind, name, adopted, found in properties(header.read_text("utf-8")):
                (classes if kind == "interface" else protocols).setdefault(name, []).extend(found)
                adopts.setdefault((kind, name), []).extend(adopted)

    def inherited(kind, name, seen):
        for p in adopts.get((kind, name), []):
            if p not in seen:
                seen.add(p)
                yield from protocols.get(p, [])
                yield from inherited("protocol", p, seen)
    everything = {}
    for name, own in classes.items():
        everything[name] = own + list(inherited("interface", name, set()))
    for name, own in protocols.items():                   # Metal's objects are known by their protocols alone
        if name.startswith("MTL") and name not in everything:
            everything[name] = own + list(inherited("protocol", name, set()))
    types = encodings(a.toolchain, sorted({t for found in everything.values() for _n, t, _a, _s in found}))
    lines = ["# made by tools/macrun-swift/properties.py"]
    for name in sorted(everything):
        words, seen = [], set()
        for pname, ptype, attributes, sure in everything[name]:
            if ptype not in types:
                continue
            code = re.sub(r"\{[\w?]+=", "{", types[ptype]) if types[ptype][0] == "{" else types[ptype][0] if types[ptype][0] in "@^#:*" else types[ptype]
            of_class = "class" in attributes
            if (pname, of_class) in seen:
                continue
            seen.add((pname, of_class))
            getter = next((x.split("=")[1].strip() for x in attributes if x.startswith("getter")), "")
            words.append(("+" if of_class else "") + ("-" if "readonly" in attributes else "") + pname + (f"={getter}" if getter else "")
                         + ":" + code + ("!" if sure and code == "@" else ""))
        if words:
            lines.append(" ".join([name, *words]))
    OUT.write_text("\n".join(lines) + "\n", "utf-8")
    print(f"{OUT}: {len(lines) - 1} classes, {sum(line.count(':') for line in lines)} properties, {OUT.stat().st_size >> 10} KB")


if __name__ == "__main__":
    main()
