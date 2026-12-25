"""Assembles send.s and send-x86_64.s into mactowin/macrun/send_code.py (needs llvm-mc, llvm-objcopy, llvm-nm)."""

import re
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent.parent / "mactowin" / "macrun" / "send_code.py"


NAMES = ("msg_send", "length", "char_at", "get_class", "same", "fast_cstring", "count", "object_at", "is_kind", "is_kind_opt", "is_meta",
         "send_super2", "alloc", "alloc_init", "get_property", "set_property", "string_equal")


def assemble(source: str, triple: str):
    with tempfile.TemporaryDirectory() as d:
        obj, text = Path(d) / "a.o", Path(d) / "a.bin"
        # as ELF, whose references within a section are resolved by the assembler
        subprocess.run(["llvm-mc-18", f"-triple={triple}", "-filetype=obj", str(HERE / source), "-o", str(obj)], check=True)
        relocations = subprocess.run(["llvm-objdump-18", "-r", str(obj)], capture_output=True, text=True, check=True).stdout
        assert "R_" not in relocations, relocations
        subprocess.run(["llvm-objcopy-18", "-O", "binary", "--only-section=.text", str(obj), str(text)], check=True)
        names = subprocess.run(["llvm-nm-18", str(obj)], capture_output=True, text=True, check=True).stdout
        places = {m[2]: int(m[1], 16) for m in re.finditer(r"^([0-9a-f]+) [tT] (\w+)$", names, re.M)}
        return text.read_bytes(), {n: places[n] for n in NAMES}


lines = ['"""Machine code for sending messages: made by tools/macrun-arc/build.py from send.s and send-x86_64.s there."""', ""]
for name, source, triple in (("arm64", "send.s", "aarch64-linux-gnu"), ("x86_64", "send-x86_64.s", "x86_64-linux-gnu")):
    code, places = assemble(source, triple)
    hexes = code.hex()
    body = "\n".join(f'    "{hexes[i:i + 104]}"' for i in range(0, len(hexes), 104))
    lines += [f"{name.upper()} = (bytes.fromhex(", body + "),", f"    {places!r})".replace("'", '"'), ""]
lines += ['CODE = {"arm64": ARM64, "x86_64": X86_64}', ""]
OUT.write_text("\n".join(lines))
