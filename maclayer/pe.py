"""Pure-Python editing of Windows PE resources (icons, version info, custom data).

This replaces tools like rcedit/ResourceHacker so maclayer can brand the Windows
executables it produces on any OS without Wine. Strategy:

* parse the existing resource tree (if any),
* modify it in memory,
* serialise it into a fresh section: in place if .rsrc is the last section,
  otherwise appended as a new section (the old bytes are simply left unused),
* drop the Authenticode signature (it is invalid after any modification) and
  recompute the PE checksum.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

from .util import MacLayerError

RT_ICON = 3
RT_GROUP_ICON = 14
RT_VERSION = 16
RT_RCDATA = 10
RT_MANIFEST = 24

Key = Union[int, str]

LANG_EN_US = 1033


@dataclass
class ResData:
    data: bytes
    codepage: int = 0


ResTree = Dict[Key, Dict[Key, Dict[Key, ResData]]]


def _align(v: int, a: int) -> int:
    return (v + a - 1) // a * a if a else v


class PEFile:
    def __init__(self, data: bytes):
        self.data = bytearray(data)
        d = self.data
        if d[:2] != b"MZ":
            raise MacLayerError("Not a PE file (missing MZ header)")
        self.pe_off = struct.unpack_from("<I", d, 0x3C)[0]
        if d[self.pe_off:self.pe_off + 4] != b"PE\0\0":
            raise MacLayerError("Not a PE file (missing PE signature)")
        coff = self.pe_off + 4
        (self.machine, self.nsections, _ts, _sym, _nsym, self.opt_size, _ch) = struct.unpack_from("<HHIIIHH", d, coff)
        self.opt_off = coff + 20
        magic = struct.unpack_from("<H", d, self.opt_off)[0]
        if magic == 0x20B:
            self.pe32plus = True
            self.dd_off = self.opt_off + 112
            nrva_off = self.opt_off + 108
        elif magic == 0x10B:
            self.pe32plus = False
            self.dd_off = self.opt_off + 96
            nrva_off = self.opt_off + 92
        else:
            raise MacLayerError(f"Unknown PE optional header magic {magic:#x}")
        self.n_rva = struct.unpack_from("<I", d, nrva_off)[0]
        self.section_align, self.file_align = struct.unpack_from("<II", d, self.opt_off + 32)
        self.size_of_headers = struct.unpack_from("<I", d, self.opt_off + 60)[0]
        self.sec_off = self.opt_off + self.opt_size

    # -- helpers -----------------------------------------------------------
    @property
    def subsystem(self) -> int:
        return struct.unpack_from("<H", self.data, self.opt_off + 68)[0]

    def set_subsystem(self, value: int) -> None:
        struct.pack_into("<H", self.data, self.opt_off + 68, value)

    def sections(self) -> List[dict]:
        out = []
        for i in range(self.nsections):
            o = self.sec_off + 40 * i
            name = bytes(self.data[o:o + 8]).rstrip(b"\0").decode("ascii", "replace")
            vsize, va, rawsize, rawptr = struct.unpack_from("<IIII", self.data, o + 8)
            out.append({"index": i, "off": o, "name": name, "vsize": vsize, "va": va,
                        "rawsize": rawsize, "rawptr": rawptr})
        return out

    def data_dir(self, idx: int) -> Tuple[int, int]:
        if idx >= self.n_rva:
            return (0, 0)
        return struct.unpack_from("<II", self.data, self.dd_off + 8 * idx)

    def set_data_dir(self, idx: int, rva: int, size: int) -> None:
        struct.pack_into("<II", self.data, self.dd_off + 8 * idx, rva, size)

    def rva_to_off(self, rva: int) -> int:
        for s in self.sections():
            if s["va"] <= rva < s["va"] + max(s["vsize"], s["rawsize"]):
                return rva - s["va"] + s["rawptr"]
        raise MacLayerError(f"RVA {rva:#x} is not inside any section")

    def image_end(self) -> int:
        """File offset just past the last section's raw data."""
        end = self.size_of_headers
        for s in self.sections():
            end = max(end, s["rawptr"] + s["rawsize"])
        return end

    # -- resources: parse ----------------------------------------------------
    def read_resources(self) -> ResTree:
        rva, size = self.data_dir(2)
        tree: ResTree = {}
        if not rva or not size:
            return tree
        base = self.rva_to_off(rva)
        d = self.data

        def read_name(off: int) -> str:
            n = struct.unpack_from("<H", d, base + off)[0]
            return bytes(d[base + off + 2: base + off + 2 + 2 * n]).decode("utf-16-le")

        def read_dir(off: int):
            _c, _t, _ma, _mi, n_named, n_id = struct.unpack_from("<IIHHHH", d, base + off)
            for i in range(n_named + n_id):
                name_field, target = struct.unpack_from("<II", d, base + off + 16 + 8 * i)
                key: Key = read_name(name_field & 0x7FFFFFFF) if name_field & 0x80000000 else name_field & 0xFFFF
                yield key, target

        for tkey, toff in read_dir(0):
            if not toff & 0x80000000:
                continue
            for nkey, noff in read_dir(toff & 0x7FFFFFFF):
                if not noff & 0x80000000:
                    continue
                for lkey, loff in read_dir(noff & 0x7FFFFFFF):
                    if loff & 0x80000000:
                        continue
                    data_rva, dsize, cp, _r = struct.unpack_from("<IIII", d, base + loff)
                    try:
                        doff = self.rva_to_off(data_rva)
                    except MacLayerError:
                        continue
                    tree.setdefault(tkey, {}).setdefault(nkey, {})[lkey] = ResData(bytes(d[doff:doff + dsize]), cp)
        return tree

    # -- resources: write ----------------------------------------------------
    @staticmethod
    def _sorted_keys(keys) -> List[Key]:
        named = sorted((k for k in keys if isinstance(k, str)), key=lambda s: s.upper())
        ids = sorted(k for k in keys if isinstance(k, int))
        return named + ids

    @classmethod
    def build_resource_section(cls, tree: ResTree, base_rva: int) -> bytes:
        types = cls._sorted_keys(tree.keys())
        # 1) directory layout
        dirs: List[Tuple[str, tuple]] = [("root", ())]
        for t in types:
            dirs.append(("type", (t,)))
        for t in types:
            for n in cls._sorted_keys(tree[t].keys()):
                dirs.append(("name", (t, n)))

        def entries_of(kind, path):
            if kind == "root":
                return types
            if kind == "type":
                return cls._sorted_keys(tree[path[0]].keys())
            return cls._sorted_keys(tree[path[0]][path[1]].keys())

        dir_offsets: Dict[tuple, int] = {}
        off = 0
        for kind, path in dirs:
            dir_offsets[path] = off
            off += 16 + 8 * len(entries_of(kind, path))
        leaves = [(t, n, lang) for t in types for n in cls._sorted_keys(tree[t].keys())
                  for lang in cls._sorted_keys(tree[t][n].keys())]
        leaf_offsets = {}
        for leaf in leaves:
            leaf_offsets[leaf] = off
            off += 16
        # 2) strings
        strings: Dict[str, int] = {}
        str_blob = bytearray()
        all_names = set()
        for t in types:
            if isinstance(t, str):
                all_names.add(t)
            for n in tree[t]:
                if isinstance(n, str):
                    all_names.add(n)
                for lang in tree[t][n]:
                    if isinstance(lang, str):
                        all_names.add(lang)
        for s in sorted(all_names):
            strings[s] = off + len(str_blob)
            enc = s.encode("utf-16-le")
            str_blob += struct.pack("<H", len(enc) // 2) + enc
        off += len(str_blob)
        off = _align(off, 8)
        # 3) data
        data_offsets = {}
        data_blob = bytearray()
        for leaf in leaves:
            t, n, lang = leaf
            data_offsets[leaf] = off + len(data_blob)
            data_blob += tree[t][n][lang].data
            while len(data_blob) % 8:
                data_blob += b"\0"

        out = bytearray(off + len(data_blob))

        def name_field(k: Key) -> int:
            return (0x80000000 | strings[k]) if isinstance(k, str) else k

        for kind, path in dirs:
            keys = entries_of(kind, path)
            n_named = sum(1 for k in keys if isinstance(k, str))
            o = dir_offsets[path]
            struct.pack_into("<IIHHHH", out, o, 0, 0, 4, 0, n_named, len(keys) - n_named)
            for i, k in enumerate(keys):
                if kind == "name":
                    target = leaf_offsets[(path[0], path[1], k)]
                else:
                    target = 0x80000000 | dir_offsets[path + (k,)]
                struct.pack_into("<II", out, o + 16 + 8 * i, name_field(k), target)
        for leaf in leaves:
            t, n, lang = leaf
            rd = tree[t][n][lang]
            struct.pack_into("<IIII", out, leaf_offsets[leaf], base_rva + data_offsets[leaf], len(rd.data), rd.codepage, 0)
        str_start = min(strings.values()) if strings else 0
        out[str_start:str_start + len(str_blob)] = str_blob
        data_start = min(data_offsets.values()) if data_offsets else len(out)
        out[data_start:data_start + len(data_blob)] = data_blob
        return bytes(out)

    def write_resources(self, tree: ResTree) -> None:
        secs = self.sections()
        rsrc_rva, _ = self.data_dir(2)
        cert_off, cert_size = self.data_dir(4)
        img_end = self.image_end()
        # Separate overlay: drop the certificate, keep anything else appended to the file.
        overlay = bytes(self.data[img_end:])
        if cert_off and cert_off >= img_end:
            rel = cert_off - img_end
            overlay = overlay[:rel] + overlay[rel + cert_size:]
        self.set_data_dir(4, 0, 0)

        last = max(secs, key=lambda s: s["va"]) if secs else None
        in_place = (last is not None and rsrc_rva and last["va"] <= rsrc_rva < last["va"] + max(last["vsize"], 1)
                    and last["rawptr"] + last["rawsize"] >= img_end)
        if in_place:
            target = last
            va = last["va"]
            rawptr = last["rawptr"]
            payload = self.build_resource_section(tree, va)
            hdr_off = last["off"]
        else:
            end_of_table = self.sec_off + 40 * self.nsections
            first_raw = min((s["rawptr"] for s in secs if s["rawptr"]), default=self.size_of_headers)
            if end_of_table + 40 > min(self.size_of_headers, first_raw):
                self._grow_headers()
                secs = self.sections()
                img_end = self.image_end()
                end_of_table = self.sec_off + 40 * self.nsections
            va = _align(max(s["va"] + max(s["vsize"], s["rawsize"]) for s in secs), self.section_align)
            rawptr = _align(img_end, self.file_align)
            payload = self.build_resource_section(tree, va)
            hdr_off = end_of_table
            self.nsections += 1
            struct.pack_into("<H", self.data, self.pe_off + 6, self.nsections)
            self.data[hdr_off:hdr_off + 8] = b".rsrc\0\0\0" if not any(s["name"] == ".rsrc" for s in secs) else b".rsrc2\0\0"
            target = None
        rawsize = _align(len(payload), self.file_align)
        struct.pack_into("<IIII", self.data, hdr_off + 8, len(payload), va, rawsize, rawptr)
        struct.pack_into("<IIHHI", self.data, hdr_off + 24, 0, 0, 0, 0, 0x40000040)
        del self.data[rawptr:]
        if len(self.data) < rawptr:
            self.data += b"\0" * (rawptr - len(self.data))
        self.data += payload + b"\0" * (rawsize - len(payload))
        self.data += overlay
        self.set_data_dir(2, va, len(payload))
        size_of_image = _align(va + len(payload), self.section_align)
        for s in self.sections():
            size_of_image = max(size_of_image, _align(s["va"] + max(s["vsize"], 1), self.section_align))
        struct.pack_into("<I", self.data, self.opt_off + 56, size_of_image)
        _ = target
        self.update_checksum()

    def _grow_headers(self) -> None:
        """Make room for one more section header by shifting all raw data down."""
        grow = _align(40, self.file_align)
        insert_at = self.size_of_headers
        self.data[insert_at:insert_at] = b"\0" * grow
        self.size_of_headers += grow
        struct.pack_into("<I", self.data, self.opt_off + 60, self.size_of_headers)
        for s in self.sections():
            if s["rawptr"]:
                struct.pack_into("<I", self.data, s["off"] + 20, s["rawptr"] + grow)
        # Debug directory entries carry raw file pointers too.
        dbg_rva, dbg_size = self.data_dir(6)
        if dbg_rva and dbg_size:
            try:
                base = self.rva_to_off(dbg_rva)
                for i in range(dbg_size // 28):
                    o = base + 28 * i + 24
                    ptr = struct.unpack_from("<I", self.data, o)[0]
                    if ptr:
                        struct.pack_into("<I", self.data, o, ptr + grow)
            except MacLayerError:
                pass

    def update_checksum(self) -> None:
        cks_off = self.opt_off + 64
        struct.pack_into("<I", self.data, cks_off, 0)
        d = bytes(self.data)
        if len(d) % 2:
            d += b"\0"
        total = 0
        for (w,) in struct.iter_unpack("<H", d):
            total += w
            total = (total & 0xFFFF) + (total >> 16)
        total = (total & 0xFFFF) + (total >> 16)
        total += len(self.data)
        struct.pack_into("<I", self.data, cks_off, total & 0xFFFFFFFF)

    def save(self, path: Path) -> None:
        Path(path).write_bytes(bytes(self.data))


# --------------------------------------------------------------------------- high level edits

def set_icon(tree: ResTree, entries: List[Tuple[int, bytes]]) -> None:
    """Replace the first icon group (the one Explorer shows) with new images."""
    groups = tree.get(RT_GROUP_ICON, {})
    icons = tree.setdefault(RT_ICON, {})
    group_key: Key = 1
    lang: Key = LANG_EN_US
    if groups:
        group_key = PEFile._sorted_keys(groups.keys())[0]
        old = groups[group_key]
        lang = PEFile._sorted_keys(old.keys())[0]
        # drop icon images referenced only by the old group
        other_ids = set()
        for gk, langs in groups.items():
            if gk == group_key:
                continue
            for rd in langs.values():
                other_ids.update(_group_ids(rd.data))
        for rd in old.values():
            for iid in _group_ids(rd.data):
                if iid not in other_ids:
                    icons.pop(iid, None)
    used = {k for k in icons if isinstance(k, int)}
    next_id = 1
    grp = struct.pack("<HHH", 0, 1, len(entries))
    for size, blob in entries:
        while next_id in used:
            next_id += 1
        used.add(next_id)
        icons[next_id] = {lang: ResData(blob)}
        dim = 0 if size >= 256 else size
        grp += struct.pack("<BBBBHHIH", dim, dim, 0, 0, 1, 32, len(blob), next_id)
    tree.setdefault(RT_GROUP_ICON, {})[group_key] = {lang: ResData(grp)}


def _group_ids(grp: bytes) -> List[int]:
    if len(grp) < 6:
        return []
    count = struct.unpack_from("<H", grp, 4)[0]
    return [struct.unpack_from("<H", grp, 6 + 14 * i + 12)[0] for i in range(count) if 6 + 14 * i + 14 <= len(grp)]


def _vs_block(key: str, value: bytes = b"", text: bool = False, children: List[bytes] = (), value_len=None) -> bytes:
    body = bytearray(b"\0" * 6)
    body += (key + "\0").encode("utf-16-le")
    while len(body) % 4:
        body += b"\0"
    body += value
    for c in children:
        while len(body) % 4:
            body += b"\0"
        body += c
    if value_len is None:
        value_len = len(value) // 2 if text else len(value)
    # wLength excludes trailing padding (the parent pads before the next sibling)
    length = len(body)
    struct.pack_into("<HHH", body, 0, length, value_len, 1 if text or not value else 0)
    return bytes(body)


def _version_parts(v: str) -> Tuple[int, int, int, int]:
    import re

    nums = [int(x) for x in re.findall(r"\d+", v)][:4]
    while len(nums) < 4:
        nums.append(0)
    return tuple(min(n, 65535) for n in nums)  # type: ignore[return-value]


def build_version_info(strings: Dict[str, str], file_version: str, product_version: str) -> bytes:
    fv = _version_parts(file_version)
    pv = _version_parts(product_version)
    fixed = struct.pack("<13I", 0xFEEF04BD, 0x00010000, (fv[0] << 16) | fv[1], (fv[2] << 16) | fv[3],
                        (pv[0] << 16) | pv[1], (pv[2] << 16) | pv[3], 0x3F, 0, 0x40004, 1, 0, 0, 0)
    string_blocks = []
    for k, v in strings.items():
        if v is None:
            continue
        val = (str(v) + "\0").encode("utf-16-le")
        string_blocks.append(_vs_block(k, val, text=True))
    table = _vs_block("040904B0", children=string_blocks)
    sfi = _vs_block("StringFileInfo", children=[table])
    var = _vs_block("Translation", struct.pack("<HH", 0x0409, 0x04B0))
    vfi = _vs_block("VarFileInfo", children=[var])
    root = bytearray(_vs_block("VS_VERSION_INFO", fixed, children=[sfi, vfi]))
    struct.pack_into("<H", root, 4, 0)  # wType binary for root
    return bytes(root)


def set_version_info(tree: ResTree, *, product_name: str, file_description: str, company: str = "",
                     version: str = "1.0.0", copyright: str = "", original_filename: str = "",
                     internal_name: str = "") -> None:
    strings = {
        "CompanyName": company or product_name,
        "FileDescription": file_description,
        "FileVersion": version,
        "InternalName": internal_name or product_name,
        "LegalCopyright": copyright,
        "OriginalFilename": original_filename,
        "ProductName": product_name,
        "ProductVersion": version,
        "Comments": "Converted from macOS with maclayer",
    }
    blob = build_version_info(strings, version, version)
    tree[RT_VERSION] = {1: {LANG_EN_US: ResData(blob)}}


def read_version_strings(tree: ResTree) -> Dict[str, str]:
    """Best-effort parse of the string table of the first version resource (for tests/inspection)."""
    out: Dict[str, str] = {}
    vers = tree.get(RT_VERSION)
    if not vers:
        return out
    blob = next(iter(next(iter(vers.values())).values())).data

    def parse(off: int, end: int, depth: int):
        while off + 6 <= end:
            length, vlen, typ = struct.unpack_from("<HHH", blob, off)
            if length == 0:
                break
            k_end = off + 6
            while blob[k_end:k_end + 2] != b"\0\0":
                k_end += 2
            key = blob[off + 6:k_end].decode("utf-16-le")
            p = _align(k_end + 2, 4)
            if typ == 1 and vlen and depth >= 3:
                out[key] = blob[p:p + vlen * 2].decode("utf-16-le").rstrip("\0")
                p += vlen * 2
            else:
                p += vlen if typ == 0 else vlen * 2
            p = _align(p, 4)
            if p < off + length:
                parse(p, off + length, depth + 1)
            off = _align(off + length, 4)

    parse(0, len(blob), 0)
    return out


def edit_executable(path: Path, *, icon_entries: Optional[List[Tuple[int, bytes]]] = None,
                    version: Optional[dict] = None, rcdata: Optional[Dict[Key, bytes]] = None,
                    out: Optional[Path] = None) -> None:
    pe = PEFile(Path(path).read_bytes())
    tree = pe.read_resources()
    if icon_entries:
        set_icon(tree, icon_entries)
    if version:
        set_version_info(tree, **version)
    if rcdata:
        for k, blob in rcdata.items():
            tree.setdefault(RT_RCDATA, {})[k] = {LANG_EN_US: ResData(blob)}
    pe.write_resources(tree)
    pe.save(out or path)
