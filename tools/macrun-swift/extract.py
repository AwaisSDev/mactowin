"""Extract the Swift runtime libraries for arm64 macOS from swift.org's macOS toolchain.

The open-source Swift project publishes a macOS toolchain (a flat .pkg). Its usr/lib/swift/macosx
holds the Swift runtime and the open-source overlays (libswiftCore, libswift_Concurrency,
libswiftDarwin, libswiftObjectiveC, libswiftDispatch, ...), built by Apple's toolchain for Apple's
ABI: the same libraries macOS ships in /usr/lib/swift. They are Apache-2.0 with the Runtime
Library Exception.

The installer payload is large (gigabytes), so this streams it: xar heap ->
cpio (the payload is gzip or pbzx), keeping only the dylibs, each thinned to the code for one processor.

    python tools/macrun-swift/extract.py swift-6.4.4-RELEASE-osx.pkg runtime/ [x86_64]
"""

from __future__ import annotations

import lzma
import struct
import sys
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

WANT_DIR = "usr/lib/swift/macosx/"
CPU_TYPES = {"arm64": 0x0100000C, "x86_64": 0x01000007}


def xar_payloads(pkg: Path):
    """(name, offset, length, encoding) of every Payload in a flat package."""
    with open(pkg, "rb") as f:
        hdr = f.read(28)
        assert hdr[:4] == b"xar!", "not a flat .pkg"
        hsize, _v, toc_c, _toc_u, _ck = struct.unpack(">HHQQI", hdr[4:28])
        f.seek(hsize)
        root = ET.fromstring(zlib.decompress(f.read(toc_c)))
    heap = hsize + toc_c
    out = []

    def walk(node, prefix):
        for fe in node.findall("file"):
            name = fe.findtext("name") or ""
            if (fe.findtext("type") or "file") == "directory":
                walk(fe, prefix + name + "/")
                continue
            d = fe.find("data")
            if name == "Payload" and d is not None:
                enc = d.find("encoding")
                out.append((prefix + name, heap + int(d.findtext("offset")), int(d.findtext("length")),
                            enc.get("style") if enc is not None else ""))
    walk(root.find("toc"), "")
    return out


def payload_chunks(f, offset: int, length: int):
    """The decompressed payload in pieces: gzip (swift.org's toolchains) or pbzx (chunked xz)."""
    f.seek(offset)
    magic = f.read(4)
    if magic[:2] == b"\x1f\x8b":
        f.seek(offset)
        z = zlib.decompressobj(16 + zlib.MAX_WBITS)
        left = length
        while left > 0:
            block = f.read(min(left, 1 << 22))
            if not block:
                break
            left -= len(block)
            yield z.decompress(block)
        yield z.flush()
        return
    if magic != b"pbzx":
        raise ValueError("payload is neither gzip nor pbzx")
    f.read(8)
    end = offset + length
    while f.tell() < end:
        head = f.read(16)
        if len(head) < 16:
            break
        _flags, n = struct.unpack(">QQ", head)
        chunk = f.read(n)
        yield lzma.decompress(chunk) if chunk[:6] == b"\xfd7zXZ\x00" else chunk


def cpio_files(chunks, want=WANT_DIR):
    """Stream (name, mode, data) from an odc cpio archive (Apple's installer format)."""
    buf = bytearray()
    it = iter(chunks)

    def need(n):
        while len(buf) < n:
            try:
                buf.extend(next(it))
            except StopIteration:
                return False
        return True

    while need(76):
        if buf[:6] != b"070707":
            raise ValueError("unexpected cpio header")
        ino = int(buf[12:18], 8)
        mode = int(buf[18:24], 8)
        namesize = int(buf[59:65], 8)
        filesize = int(buf[65:76], 8)
        need(76 + namesize + filesize)
        name = bytes(buf[76:76 + namesize - 1]).decode("utf-8", "replace")
        if name == "TRAILER!!!":
            return
        body_start = 76 + namesize
        wanted = name.lstrip("./").startswith(want)
        data = bytes(buf[body_start:body_start + filesize]) if wanted else b""
        del buf[:body_start + filesize]
        yield name.lstrip("./"), mode, data, ino


def thin(data: bytes, wanted: int) -> bytes:
    magic = struct.unpack_from(">I", data)[0]
    if magic not in (0xCAFEBABE, 0xCAFEBABF):
        return data
    n = struct.unpack_from(">I", data, 4)[0]
    wide = magic == 0xCAFEBABF
    for i in range(n):
        if wide:
            cpu, _sub, off, size = struct.unpack_from(">iiQQ", data, 8 + i * 32)
        else:
            cpu, _sub, off, size = struct.unpack_from(">iiII", data, 8 + i * 20)
        if cpu == wanted:
            return data[off:off + size]
    raise ValueError("no code for this processor")


def main(pkg: str, dest: str, arch: str = "arm64") -> None:
    out = Path(dest)
    out.mkdir(parents=True, exist_ok=True)
    links = []
    by_inode = {}          # hard links: cpio stores the data with one of the names only
    with open(pkg, "rb") as f:
        for name, off, length, _enc in xar_payloads(Path(pkg)):
            print(f"scanning {name} ({length // 2**20} MB)")
            for path, mode, data, ino in cpio_files(payload_chunks(f, off, length)):
                rel = path[len(WANT_DIR):]
                if "/" in rel or not rel.endswith(".dylib"):
                    continue
                kind = mode & 0o170000
                if kind == 0o120000:
                    links.append((rel, data.decode()))
                elif kind == 0o100000:
                    by_inode.setdefault(ino, []).append(rel)
                    if not data:
                        continue
                    one = thin(data, CPU_TYPES[arch])
                    (out / rel).write_bytes(one)
                    print(f"  {rel}: {len(one) // 1024} KB")
    for names in by_inode.values():
        have = [n for n in names if (out / n).exists()]
        for n in names:
            if have and not (out / n).exists():
                (out / n).write_bytes((out / have[0]).read_bytes())
    for rel, target in links:
        if target and (out / target).is_file() and not (out / rel).exists():
            (out / rel).write_bytes((out / target).read_bytes())


def extract_tree(pkg: str, prefix: str, dest: str) -> None:
    """Everything under prefix (e.g. usr/lib/swift/, the macOS stdlib modules for compiling)."""
    out = Path(dest)
    links = []
    with open(pkg, "rb") as f:
        for _name, off, length, _enc in xar_payloads(Path(pkg)):
            for path, mode, data, _ino in cpio_files(payload_chunks(f, off, length), prefix):
                if not path.startswith(prefix) or ".." in Path(path).parts:
                    continue
                target = out / path[len(prefix):]
                kind = mode & 0o170000
                if kind == 0o040000:
                    target.mkdir(parents=True, exist_ok=True)
                elif kind == 0o120000:
                    links.append((target, data.decode()))
                elif kind == 0o100000 and data:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
    for target, link in links:
        if not target.exists() and not target.is_symlink():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.symlink_to(link)


if __name__ == "__main__":
    if sys.argv[1] == "--tree":      # --tree PKG PREFIX DEST
        extract_tree(sys.argv[2], sys.argv[3], sys.argv[4])
    else:
        main(*sys.argv[1:4])
