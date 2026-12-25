"""Assembles arc.s, send.s and their Intel versions into maclayer/macrun/send_code.py (needs llvm-mc, llvm-objcopy, llvm-nm)."""

import re
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent.parent / "maclayer" / "macrun" / "send_code.py"


NAMES = ("msg_send", "length", "char_at", "get_class", "same", "fast_cstring", "count", "object_at", "is_kind", "is_kind_opt", "is_meta",
         "send_super2", "alloc", "alloc_init", "alloc_message", "new", "get_property", "set_property", "string_equal")
ARC_NAMES = ("retain", "release", "block_copy", "store_strong", "load_weak", "unchanged", "pool_push")


def assemble(source: str, triple: str, wanted):
    with tempfile.TemporaryDirectory() as d:
        obj, text = Path(d) / "a.o", Path(d) / "a.bin"
        # as ELF, whose references within a section are resolved by the assembler
        subprocess.run(["llvm-mc-18", f"-triple={triple}", "-filetype=obj", str(HERE / source), "-o", str(obj)], check=True)
        relocations = subprocess.run(["llvm-objdump-18", "-r", str(obj)], capture_output=True, text=True, check=True).stdout
        assert "R_" not in relocations, relocations
        subprocess.run(["llvm-objcopy-18", "-O", "binary", "--only-section=.text", str(obj), str(text)], check=True)
        names = subprocess.run(["llvm-nm-18", str(obj)], capture_output=True, text=True, check=True).stdout
        places = {m[2]: int(m[1], 16) for m in re.finditer(r"^([0-9a-f]+) [tT] (\w+)$", names, re.M)}
        return text.read_bytes(), {n: places[n] for n in wanted}


lines = ['"""Machine code for reference counts and for sending messages: made by tools/macrun-arc/build.py from the .s files there."""', ""]
for what, names in (("arc", ARC_NAMES), ("send", NAMES)):
    for arch, source, triple in (("ARM64", f"{what}.s", "aarch64-linux-gnu"), ("X86_64", f"{what}-x86_64.s", "x86_64-linux-gnu")):
        code, places = assemble(source, triple, names)
        hexes = code.hex()
        body = "\n".join(f'    "{hexes[i:i + 104]}"' for i in range(0, len(hexes), 104))
        lines += [f"{what.upper()}_{arch} = (bytes.fromhex(", body + "),", f"    {places!r})".replace("'", '"'), ""]
lines += ['ARC = {"arm64": ARC_ARM64, "x86_64": ARC_X86_64}', 'CODE = {"arm64": SEND_ARM64, "x86_64": SEND_X86_64}', ""]
OUT.write_text("\n".join(lines))
