"""Read and rewrite Electron ASAR archives.

Layout: [uint32 4][uint32 header_pickle_size] then the header pickle
([uint32 payload_size][uint32 json_len][json][pad to 4]) followed by file data.
File offsets in the JSON are relative to the start of the data block.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import struct
from pathlib import Path
from typing import Dict, Iterator, Optional, Tuple

BLOCK_SIZE = 4 * 1024 * 1024


class Asar:
    def __init__(self, path: Path):
        self.path = Path(path)
        with open(self.path, "rb") as f:
            size_pickle = f.read(8)
            _four, header_size = struct.unpack("<II", size_pickle)
            header_pickle = f.read(header_size)
        _payload, json_len = struct.unpack_from("<II", header_pickle, 0)
        self.header = json.loads(header_pickle[8:8 + json_len].decode("utf-8"))
        self.data_offset = 8 + header_size

    @property
    def unpacked_dir(self) -> Path:
        return self.path.with_name(self.path.name + ".unpacked")

    def walk(self, node: Optional[dict] = None, prefix: str = "") -> Iterator[Tuple[str, dict]]:
        node = node if node is not None else self.header
        for name, entry in node.get("files", {}).items():
            path = f"{prefix}{name}"
            if "files" in entry:
                yield path + "/", entry
                yield from self.walk(entry, path + "/")
            else:
                yield path, entry

    def files(self) -> Dict[str, dict]:
        return {p: e for p, e in self.walk() if not p.endswith("/")}

    def get_entry(self, path: str) -> Optional[dict]:
        node = self.header
        for part in path.strip("/").split("/"):
            files = node.get("files")
            if not files or part not in files:
                return None
            node = files[part]
        return node

    def read(self, path: str) -> bytes:
        entry = self.get_entry(path)
        if entry is None or "files" in entry:
            raise KeyError(path)
        if entry.get("unpacked"):
            return (self.unpacked_dir / path).read_bytes()
        if "link" in entry:
            return self.read(entry["link"])
        with open(self.path, "rb") as f:
            f.seek(self.data_offset + int(entry["offset"]))
            return f.read(int(entry["size"]))

    def extract_all(self, dest: Path) -> None:
        dest = Path(dest)
        for path, entry in self.walk():
            target = dest / path
            if ".." in Path(path).parts:
                continue
            if path.endswith("/"):
                target.mkdir(parents=True, exist_ok=True)
            elif "link" in entry:
                continue
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(self.read(path))

    def add_unpacked_file(self, path: str, source: Path) -> None:
        """Register a file that lives in app.asar.unpacked (and copy it there)."""
        parts = path.strip("/").split("/")
        node = self.header
        for part in parts[:-1]:
            files = node.setdefault("files", {})
            node = files.setdefault(part, {"files": {}})
            if "files" not in node:
                raise ValueError(f"{part} is a file, not a directory, in {path}")
        data = Path(source).read_bytes()
        target = self.unpacked_dir / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if Path(source).resolve() != target.resolve():
            shutil.copy2(source, target)
        entry = {"size": len(data), "unpacked": True, "integrity": integrity(data)}
        if Path(source).stat().st_mode & 0o111:
            entry["executable"] = True
        node.setdefault("files", {})[parts[-1]] = entry

    def save(self, dest: Optional[Path] = None) -> Path:
        """Write the archive with the (possibly modified) header. Data offsets are unchanged."""
        dest = Path(dest or self.path)
        js = json.dumps(self.header, separators=(",", ":")).encode("utf-8")
        pad = (4 - len(js) % 4) % 4
        pickle = struct.pack("<II", len(js) + 4 + pad, len(js)) + js + b"\0" * pad
        size_pickle = struct.pack("<II", 4, len(pickle))
        tmp = dest.with_name(dest.name + ".tmp")
        with open(self.path, "rb") as src, open(tmp, "wb") as out:
            out.write(size_pickle + pickle)
            src.seek(self.data_offset)
            shutil.copyfileobj(src, out, 1024 * 1024)
        tmp.replace(dest)
        self.path = dest
        self.data_offset = 8 + len(pickle)
        return dest


def integrity(data: bytes) -> dict:
    blocks = [hashlib.sha256(data[i:i + BLOCK_SIZE]).hexdigest() for i in range(0, max(len(data), 1), BLOCK_SIZE)]
    return {"algorithm": "SHA256", "hash": hashlib.sha256(data).hexdigest(), "blockSize": BLOCK_SIZE,
            "blocks": blocks}


def create(src_dir: Path, dest: Path, unpack=lambda rel: False) -> Path:
    """Pack a directory into an asar (used by tests and for NW.js/Electron rebuilds)."""
    src_dir = Path(src_dir)
    header: dict = {"files": {}}
    blobs = []
    offset = 0
    unpacked_root = Path(str(dest) + ".unpacked")

    def add_dir(d: Path, node: dict, rel: str):
        for p in sorted(d.iterdir()):
            r = f"{rel}{p.name}"
            if p.is_dir():
                child = {"files": {}}
                node["files"][p.name] = child
                add_dir(p, child, r + "/")
            else:
                nonlocal offset
                data = p.read_bytes()
                if unpack(r):
                    t = unpacked_root / r
                    t.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(p, t)
                    node["files"][p.name] = {"size": len(data), "unpacked": True, "integrity": integrity(data)}
                else:
                    node["files"][p.name] = {"size": len(data), "offset": str(offset), "integrity": integrity(data)}
                    blobs.append(data)
                    offset += len(data)

    add_dir(src_dir, header, "")
    js = json.dumps(header, separators=(",", ":")).encode("utf-8")
    pad = (4 - len(js) % 4) % 4
    pickle = struct.pack("<II", len(js) + 4 + pad, len(js)) + js + b"\0" * pad
    with open(dest, "wb") as out:
        out.write(struct.pack("<II", 4, len(pickle)) + pickle)
        for b in blobs:
            out.write(b)
    return Path(dest)
