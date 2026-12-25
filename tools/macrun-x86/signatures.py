#!/usr/bin/env python3
"""Make mactowin/macrun/signatures.py: the types of Apple's functions and methods that an Intel program calls in a
way that cannot be understood without them (see mactowin/macrun/x86_64.py).

The types come from the bindings the objc2 project generates from Apple's headers (https://github.com/madsmtm/objc2,
"Zlib OR Apache-2.0 OR MIT"): unpack its crates (objc2-foundation, objc2-app-kit, ...) into one folder.

    python tools/macrun-x86/signatures.py <folder with the unpacked crates> [--missing]
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

BASIC = {"c_double": "d", "f64": "d", "CGFloat": "d", "NSTimeInterval": "d", "CFTimeInterval": "d", "CFAbsoluteTime": "d",
         "c_float": "f", "f32": "f", "Float32": "f", "Float64": "d", "bool": "B", "Bool": "B", "Boolean": "C", "c_char": "c",
         "c_schar": "c", "c_uchar": "C", "u8": "C", "i8": "c", "c_short": "s", "i16": "s", "u16": "S", "c_ushort": "S",
         "unichar": "S", "UniChar": "S", "c_int": "i", "i32": "i", "c_uint": "I", "u32": "I", "UTF32Char": "I", "c_long": "q",
         "c_ulong": "Q", "c_longlong": "q", "c_ulonglong": "Q", "i64": "q", "u64": "Q", "NSInteger": "q", "NSUInteger": "Q",
         "isize": "q", "usize": "Q", "CFIndex": "q", "size_t": "Q", "Sel": ":", "()": "v", "c_void": "v", "": "v",
         "OSStatus": "i", "OSErr": "s", "FourCharCode": "I", "OSType": "I", "ItemCount": "Q", "ByteCount": "Q", "ExternalBool": "B",
         "Protocol": "@", "AnyClass": "#", "wchar_t": "i", "dev_t": "i", "pid_t": "i", "mode_t": "S", "uid_t": "I"}
# Swift-only or C-only shapes the bindings leave out
STRUCTS = {"NSEdgeInsets": "dddd", "NSDirectionalEdgeInsets": "dddd", "NSDecimal": "[5I]", "NSRange": "QQ", "CFRange": "qq",
           "NSOperatingSystemVersion": "qqq", "NSFastEnumerationState": "QQQQQQQQ", "CATransform3D": "d" * 16,
           "CMTime": "qiIq", "CMTimeRange": "qiIqqiIq", "NSAffineTransformStruct": "dddddd", "CFUUIDBytes": "[16C]",
           "CFGregorianDate": "iccccd", "CFGregorianUnits": "iiiiid", "CFSwappedFloat32": "I", "CFSwappedFloat64": "Q",
           "MTLSize": "QQQ", "MTLOrigin": "QQQ", "MTLRegion": "QQQQQQ", "MTLViewport": "dddddd", "MTLScissorRect": "QQQQ",
           "MTLClearColor": "dddd", "MTLSamplePosition": "ff", "ProcessSerialNumber": "II", "AudioComponentDescription": "IIIII"}

# What the bindings do not have: deprecated or private methods that programs still call, functions that are macros or
# inline there, and mactowin's own spelling of some. R is a rectangle, P a point or size, N a range, T a transform.
EXTRA_METHODS = {
    "initWithFrame:device:": "@@:R@",
    "drawInRect:fromRect:operation:fraction:respectFlipped:hints:": "v@:RRQdB@", "drawAtPoint:fromRect:operation:fraction:": "v@:PRQd",
    "drawRect:withGradientOrientation:": "v@:RQ", "dissolveToPoint:fraction:": "v@:Pd", "compositeToPoint:fromRect:operation:": "v@:PRQ",
    "compositeToPoint:fromRect:operation:fraction:": "v@:PRQd", "dissolveToPoint:fromRect:fraction:": "v@:PRd",
    "convertRectToBase:": "R@:R", "convertRectFromBase:": "R@:R", "dragImage:at:offset:event:pasteboard:source:slideBack:": "v@:@PP@@@B",
    "initWithContentRect:styleMask:backing:defer:screen:": "@@:RQQB@", "convertRectToScreen:": "R@:R", "convertRectFromScreen:": "R@:R",
    "beginSheet:modalForWindow:modalDelegate:didEndSelector:contextInfo:": "v@:@@@:^", "titleRectForBounds:": "R@:R",
    "drawWithExpansionFrame:inView:": "v@:R@", "expansionFrameWithFrame:inView:": "R@:R@", "drawKnobSlotInRect:highlight:": "v@:RB",
    "drawKnob:": "v@:R", "knobRectFlipped:": "R@:B", "drawBarInside:flipped:": "v@:RB", "barRectFlipped:": "R@:B", "rectOfTickMarkAtIndex:": "R@:q",
    "trackMouse:inRect:ofView:untilMouseUp:": "B@:@R@B", "highlight:withFrame:inView:": "v@:BR@", "menuFormRepresentationForItem:": "@@:@",
    "NSRectValue": "R@:", "rectVal": "R@:", "getBytes:maxLength:usedLength:encoding:options:range:remainingRange:": "B@:^Q^QQN^",
    "writePDFInsideRect:toPasteboard:": "v@:R@", "EPSOperationWithView:insideRect:toData:": "@@:@R@", "imageablePageBounds": "R@:",
    "performZoom:": "v@:@", "transform": "T@:", "setTransform:": "v@:T", "affineTransform": "T@:", "setAffineTransform:": "v@:T",
    "transformStruct": "T@:", "setTransformStruct:": "v@:T", "textMatrix": "T@:", "matrix": "@@:", "setMatrix:": "v@:T",
}
EXTRA_FUNCTIONS = {
    "NSIntegralRect": "RR", "NSUnionRect": "RRR", "NSIntersectionRect": "RRR", "NSOffsetRect": "RRdd", "NSInsetRect": "RRdd",
    "NSEqualRects": "BRR", "NSIsEmptyRect": "BR", "NSMouseInRect": "BPRB", "NSPointInRect": "BPR", "NSContainsRect": "BRR",
    "NSIntersectsRect": "BRR", "NSStringFromRect": "@R", "NSRectFromString": "R@", "NSRectFill": "vR", "NSEraseRect": "vR",
    "NSFrameRect": "vR", "NSFrameRectWithWidth": "vRd", "NSRectClip": "vR", "NSHighlightRect": "vR", "NSDrawGrayBezel": "vRR",
    "NSRectFillUsingOperation": "vRQ", "NSFrameRectWithWidthUsingOperation": "vRdQ", "NSDrawWindowBackground": "vR",
    "CGRectGetCenter": "PR", "NSDivideRect": "vR^^dQ", "NSReadPixel": "@P", "NSIntegralRectWithOptions": "RRQ",
    "objc_msgSend_mactowin": "@@:", "CGContextDrawTiledImage": "v^R^", "CGAffineTransformIsIdentity": "BT",
    "CGAffineTransformInvert": "TT", "NSShowAnimationEffect": "vQPP@:^", "NSCopyBits": "vqRP", "CTRunGetTextMatrix": "T^",
    "NSDecimalCompare": "q^^", "CGPointApplyAffineTransform": "PPT", "CGSizeApplyAffineTransform": "PPT",
    "__CGPointApplyAffineTransform": "PPT", "__CGSizeApplyAffineTransform": "PPT", "__CGAffineTransformMake": "Tdddddd",
    "CFUUIDCreateFromUUIDBytes": "@@U", "CFUUIDGetUUIDBytes": "U@", "CATransform3DIsAffine": "BA", "CATransform3DGetAffineTransform": "TA",
    "CAFrameRateRangeMake": "{=fff}fff",
}
SHORT = {"R": "{={=dd}{=dd}}", "P": "{=dd}", "N": "{=QQ}", "T": "{=dddddd}", "U": "{=[16C]}", "A": "{=dddddddddddddddd}"}


class Bindings:
    def __init__(self, folder: Path):
        self.aliases, self.structs = {}, {k: "{=" + v + "}" for k, v in STRUCTS.items()}
        self.fields, self.unknown = {}, Counter()
        self.text = {f: f.read_text() for f in sorted(folder.glob("*/src/**/*.rs"))}
        for t in self.text.values():
            for m in re.finditer(r"pub type (\w+) = ([^;]+);", t):
                self.aliases.setdefault(m.group(1), m.group(2).strip())
            for m in re.finditer(r"pub struct (\w+)\(pub ([\w:]+)\);", t):
                self.aliases.setdefault(m.group(1), m.group(2).split("::")[-1])
            for m in re.finditer(r"pub (?:struct|union) (\w+) \{\n(.*?)\n\}", t, re.S):
                self.fields.setdefault(m.group(1), re.findall(r"^\s*(?:pub(?:\([^)]*\))? )?(\w+): (.+?),?$", m.group(2), re.M))

    def encode(self, t: str, depth: int = 0) -> str:
        t = re.sub(r"\s+", " ", t.strip())
        if not t or t in ("()", "!"):
            return "v"
        if t[0] in "&*" or t.startswith(("Option<", "Retained<", "NonNull<", "Allocated<", "CFRetained<", "unsafe extern", "impl ",
                                         "Result<", "Box<", "&", "DispatchRetained<", "Arc<")):
            inner = re.match(r"(?:Option|Allocated)<(\w+)>$", t)
            if inner and self.aliases.get(inner.group(1), "").startswith(("Option", "unsafe")):
                return "^v"
            return "@"
        t = t.split("::")[-1]
        if t in BASIC:
            return BASIC[t]
        if t in self.structs:
            return self.structs[t]
        m = re.match(r"\[(.+); (\w+)\]$", t)
        if m and depth < 9:
            return f"[{m.group(2)}{self.encode(m.group(1), depth + 1)}]"
        if t in self.aliases and depth < 9:
            return self.encode(self.aliases[t], depth + 1)
        if self.fields.get(t) and depth < 9:
            self.structs[t] = "{=" + "".join(self.encode(f, depth + 1) for _n, f in self.fields[t]) + "}"
            return self.structs[t]
        self.unknown[t] += 1
        return "@"

    def arguments(self, text: str):
        """name: Type pairs, commas inside <> and () aside."""
        out, depth, cur = [], 0, ""
        for i, ch in enumerate(text):
            if ch in "<([":
                depth += 1
            elif ch in ")]" or ch == ">" and text[i - 1] != "-":
                depth -= 1
            if ch == "," and depth == 0:
                out.append(cur)
                cur = ""
            else:
                cur += ch
        out.append(cur)
        return [a.split(":", 1)[1].strip() for a in out if ":" in a and "mtm:" not in a and not a.strip().startswith("//")]

    def functions(self):
        for t in self.text.values():
            t = re.sub(r"^\s*(///|//!).*$", "", t, flags=re.M)
            for m in re.finditer(r"pub (?:unsafe )?(?:extern \"C-unwind\" )?fn (\w+)\s*\(([^{};]*?)\)(?:\s*->\s*([^{;]+?))?\s*[{;]", t):
                if "&self" not in m.group(2) and not re.search(r"#\[unsafe\(method", t[max(0, m.start() - 160):m.start()]):
                    yield m.group(1), self.encode(m.group(3) or "") + "".join(map(self.encode, self.arguments(m.group(2))))

    def methods(self):
        for t in self.text.values():
            t = re.sub(r"^\s*(///|//!).*$", "", t, flags=re.M)
            for m in re.finditer(r"#\[unsafe\(method\(([\w:]+)\)\)\](.*?)fn \w+(?:<[^(]*>)?\s*\((.*?)\)(?:\s*->\s*([^;{]+?))?\s*(?:where[^;]*)?;", t, re.S):
                args = [a for a in self.arguments(re.sub(r"&self\s*,?|this: [^,)]+,?", "", m.group(3)))]
                yield m.group(1), self.encode(m.group(4) or "") + "@:" + "".join(map(self.encode, args))


def spelled(short: str) -> str:
    return "".join(SHORT.get(c, "^v" if c == "^" else c) for c in short)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--missing", action="store_true", help="list what mactowin has and the bindings do not")
    a = ap.parse_args()
    import mactowin.macrun.libsystem as lib  # noqa: F401  (registers everything)
    from mactowin.macrun.objc import _HOST_METHODS
    from mactowin.macrun.x86_64 import plan

    b = Bindings(Path(a.folder))
    ours = {s for table in _HOST_METHODS.values() for s in table}
    found = defaultdict(Counter)
    for sel, types in b.methods():
        found[sel][types] += 1
    methods, functions = {}, {}
    for sel, kinds in found.items():
        # one selector, different types in different classes: how it is called tells whether the result is in memory
        best = sorted(kinds, key=lambda t: (-kinds[t], plan(t).plain))
        in_memory = [t for t in best if plan(t).in_memory][:1]
        others = [t for t in best if not plan(t).in_memory][:1]
        if len({(plan(t).plain, "" if plan(t).plain else t) for t in kinds}) > 1 and sel in ours and a.missing:
            print("several types:", sel, dict(kinds))
        methods[sel] = "|".join(in_memory + [t for t in others if not plan(t).plain]) or others[0]
    known = set(methods)
    methods.update({s: spelled(t) for s, t in EXTRA_METHODS.items()})
    for name, types in b.functions():
        functions.setdefault(name, types)
    known_functions = set(functions)
    functions.update({n: spelled(t) for n, t in EXTRA_FUNCTIONS.items()})
    if a.missing:
        hint = re.compile(r"[Rr]ect|[Ff]rame|[Rr]ange|[Bb]ounds|[Tt]ransform|Insets|InView")
        print("methods without types:", " ".join(sorted(s for s in ours - known - set(EXTRA_METHODS) if hint.search(s))))
        print("functions without types:", " ".join(sorted(n for n in lib._FUNCS if n[:2] in ("CG", "NS", "CT", "CA") and n not in functions)))
        print("unknown types:", b.unknown.most_common(60))
    methods = {s: t for s, t in methods.items() if "|" in t or not plan(t).plain}
    functions = {n: t for n, t in functions.items() if not plan(t).plain}
    by_type = lambda table: defaultdict(list, {})  # noqa: E731
    out = ['"""Types of functions and methods that Intel programs call differently (see x86_64.py).',
           "", "Made by tools/macrun-x86/signatures.py from the bindings of the objc2 project; do not edit.", '"""', "",
           "", "def _table(*groups) -> dict:",
           "    return {name: types for types, names in groups for name in names.split()}", ""]
    for title, table in (("FUNCTIONS", functions), ("METHODS", methods)):
        groups = by_type(table)
        for name, types in table.items():
            groups[types].append(name)
        out += ["", f"{title} = _table("]
        for types in sorted(groups):
            line, lines = "", []
            for name in sorted(groups[types]):
                if len(line) + len(name) > 100:
                    lines.append(line)
                    line = ""
                line += name + " "
            lines.append(line)
            out.append(f"    ({types!r},")
            out += [f"     {ln if i < len(lines) - 1 else ln.rstrip()!r}" if False else
                    f"     {(ln if i < len(lines) - 1 else ln.rstrip())!r}{'' if i < len(lines) - 1 else '),'}" for i, ln in enumerate(lines)]
        out += [")", ""]
    target = ROOT / "mactowin" / "macrun" / "signatures.py"
    target.write_text("\n".join(out).rstrip("\n") + "\n")
    print(f"{len(functions)} functions, {len(methods)} methods -> {target} ({target.stat().st_size // 1024} KB); known: "
          f"{len(known_functions)} functions, {len(known)} methods")


if __name__ == "__main__":
    main()
