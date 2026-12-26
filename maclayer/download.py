"""Cached, checksum-verified downloads of official runtimes.

Also contains RemoteZip, which extracts single members from a huge remote zip
using HTTP range requests (used for Godot export templates, which are ~1 GB but
we only need one ~80 MB executable from them).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct
import sys
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path
from typing import Dict, Optional

from . import __version__
from .util import Log, MacLayerError, human_size

USER_AGENT = f"maclayer/{__version__} (+https://github.com/AwaisSDev/MacLayer)"


def cache_dir() -> Path:
    env = os.environ.get("MACLAYER_CACHE")
    if env:
        p = Path(env)
    elif os.name == "nt":
        p = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "maclayer" / "cache"
    elif sys.platform == "darwin":
        p = Path.home() / "Library" / "Caches" / "maclayer"
    else:
        p = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "maclayer"
    p.mkdir(parents=True, exist_ok=True)
    return p


def offline() -> bool:
    return os.environ.get("MACLAYER_OFFLINE", "") not in ("", "0")


def _request(url: str, headers: Optional[Dict[str, str]] = None, method: str = "GET") -> urllib.request.Request:
    h = {"User-Agent": USER_AGENT}
    if headers:
        h.update(headers)
    if "api.github.com" in url and os.environ.get("GITHUB_TOKEN"):
        h["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
    return urllib.request.Request(url, headers=h, method=method)


def _open(url: str, headers=None, method="GET", timeout=60, retries=3):
    if offline():
        raise MacLayerError(f"Offline mode (MACLAYER_OFFLINE) and {url} is not cached")
    last: Optional[Exception] = None
    for attempt in range(retries):
        try:
            return urllib.request.urlopen(_request(url, headers, method), timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code in (404, 410, 403, 401, 416):
                raise
            last = e
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            last = e
        time.sleep(1.5 * (attempt + 1))
    raise MacLayerError(f"Download failed for {url}: {last}")


def fetch_bytes(url: str, cache_name: Optional[str] = None, max_age: Optional[float] = None,
                headers: Optional[Dict[str, str]] = None) -> bytes:
    """GET a small resource (JSON, checksum list), optionally cached on disk."""
    path = cache_dir() / "meta" / cache_name if cache_name else None
    if path and path.exists() and (max_age is None or time.time() - path.stat().st_mtime < max_age):
        return path.read_bytes()
    try:
        with _open(url, headers=headers) as r:
            data = r.read()
    except MacLayerError:
        if path and path.exists():
            return path.read_bytes()  # stale but better than nothing when offline
        raise
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.part")              # (another process must not read half of it)
        try:
            tmp.write_bytes(data)
            tmp.replace(path)
        except PermissionError:                              # (on Windows: while another one reads it; then that is new enough)
            tmp.unlink(missing_ok=True)
    return data


def fetch_json(url: str, cache_name: Optional[str] = None, max_age: Optional[float] = 24 * 3600,
               headers: Optional[Dict[str, str]] = None):
    return json.loads(fetch_bytes(url, cache_name, max_age, headers).decode("utf-8"))


def url_exists(url: str) -> bool:
    try:
        with _open(url, headers={"Range": "bytes=0-0"}, retries=1) as r:
            return r.status in (200, 206)
    except (urllib.error.HTTPError, MacLayerError):
        return False


def put_in_place(tmp: Path, dest: Path) -> Path:
    """A finished download gets its name. Several programs may be after the same file at once: the first one's stays, because another may
    be reading it already (Windows refuses to open a file that is just being replaced)."""
    for attempt in range(40):
        try:
            if os.name == "nt":
                tmp.rename(dest)                             # (never onto one that is there)
            else:
                tmp.replace(dest)
            return dest
        except FileExistsError:
            tmp.unlink(missing_ok=True)
            return dest
        except PermissionError:                              # (a virus scanner looks at the new file)
            time.sleep(0.05 * (attempt + 1))
    raise MacLayerError(f"{dest} cannot be written: another program uses it")


def download(url: str, filename: Optional[str] = None, sha256: Optional[str] = None,
             sha512: Optional[str] = None, subdir: str = "downloads",
             headers: Optional[Dict[str, str]] = None) -> Path:
    """Download to the cache (once) and verify the checksum if one is known."""
    filename = filename or url.rsplit("/", 1)[-1].split("?")[0]
    dest_dir = cache_dir() / subdir
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / filename
    if dest.exists():
        if _verify(dest, sha256, sha512, quiet=True):
            Log.debug(f"cache hit: {dest}")
            return dest
        dest.unlink(missing_ok=True)
    Log.info(f"Downloading {url}")
    tmp = dest.with_suffix(f"{dest.suffix}.{os.getpid()}.part")          # (another process may want it too)
    try:
        with _open(url, headers=headers, timeout=120) as r, open(tmp, "wb") as out:
            total = int(r.headers.get("Content-Length") or 0)
            done = 0
            last_print = 0.0
            while True:
                chunk = r.read(1024 * 256)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                now = time.time()
                if Log.verbosity >= 1 and sys.stderr.isatty() and now - last_print > 0.25:
                    pct = f"{done * 100 // total}%" if total else human_size(done)
                    print(f"\r    {pct} of {human_size(total) if total else '?'}", end="", file=sys.stderr)
                    last_print = now
            if sys.stderr.isatty() and Log.verbosity >= 1:
                print("\r" + " " * 40 + "\r", end="", file=sys.stderr)
    except urllib.error.HTTPError as e:
        tmp.unlink(missing_ok=True)
        raise MacLayerError(f"Download failed ({e.code}) for {url}") from e
    if not _verify(tmp, sha256, sha512):
        tmp.unlink(missing_ok=True)
        raise MacLayerError(f"Checksum mismatch for {filename}; the download may be corrupted or tampered with")
    return put_in_place(tmp, dest)


def file_hash(path: Path, algo: str = "sha256") -> str:
    h = hashlib.new(algo)
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _verify(path: Path, sha256: Optional[str], sha512: Optional[str], quiet: bool = False) -> bool:
    if sha256:
        ok = file_hash(path, "sha256").lower() == sha256.lower()
    elif sha512:
        ok = file_hash(path, "sha512").lower() == sha512.lower()
    else:
        return True
    if not ok and not quiet:
        Log.warn(f"checksum mismatch for {path.name}")
    return ok


def parse_shasums(text: str) -> Dict[str, str]:
    """Parse "<hash> *<name>" / "<hash>  <name>" lines."""
    out = {}
    for line in text.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2:
            out[parts[-1].lstrip("*")] = parts[0]
    return out


# --------------------------------------------------------------------------- remote zip

class RemoteZip:
    """Read the central directory of a remote zip and pull out single members."""

    def __init__(self, url: str):
        self.url = url
        self.size = 0
        self.entries: Dict[str, tuple] = {}
        self._resolve()
        self._read_directory()

    def _range(self, start: int, end: int) -> bytes:
        with _open(self.url, headers={"Range": f"bytes={start}-{end}"}, timeout=120) as r:
            if r.status != 206:
                raise MacLayerError("Server does not support range requests")
            return r.read()

    def _resolve(self) -> None:
        with _open(self.url, headers={"Range": "bytes=0-0"}) as r:
            self.url = r.geturl()  # follow redirects once (GitHub -> CDN)
            cr = r.headers.get("Content-Range", "")
            if "/" not in cr:
                raise MacLayerError("Server does not support range requests")
            self.size = int(cr.rsplit("/", 1)[1])

    def _read_directory(self) -> None:
        tail_len = min(self.size, 65536 + 22)
        tail = self._range(self.size - tail_len, self.size - 1)
        i = tail.rfind(b"PK\x05\x06")
        if i < 0:
            raise MacLayerError("Not a zip file (no end of central directory)")
        _sig, _d, _cd, _n1, n, cd_size, cd_off, _cl = struct.unpack_from("<IHHHHIIH", tail, i)
        if cd_off == 0xFFFFFFFF or n == 0xFFFF:
            j = tail.rfind(b"PK\x06\x07")
            loc_off = struct.unpack_from("<Q", tail, j + 8)[0]
            z64 = self._range(loc_off, loc_off + 56 - 1)
            n, cd_size, cd_off = struct.unpack_from("<QQQ", z64, 32)
        cd = self._range(cd_off, cd_off + cd_size - 1)
        p = 0
        for _ in range(n):
            (_sig, _vm, _vn, _fl, method, _t, _dt, crc, csize, usize, nlen, xlen, clen, _ds, _ia, _ea,
             loff) = struct.unpack_from("<IHHHHHHIIIHHHHHII", cd, p)
            name = cd[p + 46: p + 46 + nlen].decode("utf-8", "replace")
            extra = cd[p + 46 + nlen: p + 46 + nlen + xlen]
            if 0xFFFFFFFF in (csize, usize, loff):
                q = 0
                while q + 4 <= len(extra):
                    hid, hlen = struct.unpack_from("<HH", extra, q)
                    if hid == 1:
                        vals = list(struct.unpack_from("<" + "Q" * (hlen // 8), extra, q + 4))
                        if usize == 0xFFFFFFFF:
                            usize = vals.pop(0)
                        if csize == 0xFFFFFFFF:
                            csize = vals.pop(0)
                        if loff == 0xFFFFFFFF:
                            loff = vals.pop(0)
                    q += 4 + hlen
            self.entries[name] = (method, crc, csize, usize, loff)
            p += 46 + nlen + xlen + clen

    def names(self):
        return list(self.entries)

    def extract(self, name: str, dest: Path, quiet: bool = False) -> Path:
        method, crc, csize, usize, loff = self.entries[name]
        hdr = self._range(loff, loff + 30 - 1)
        nlen, xlen = struct.unpack_from("<HH", hdr, 26)
        start = loff + 30 + nlen + xlen
        (Log.debug if quiet else Log.info)(
            f"Fetching {name} ({human_size(csize)}) from {self.url.split('?')[0].rsplit('/', 1)[-1]}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(f"{dest.suffix}.{os.getpid()}.part")          # (another process may want it too)
        dec = zlib.decompressobj(-15) if method == 8 else None
        if method not in (0, 8):
            raise MacLayerError(f"Unsupported compression method {method} for {name}")
        crc_now = 0
        with open(tmp, "wb") as out:
            pos = start
            end = start + csize
            step = 16 * 1024 * 1024
            while pos < end:
                chunk = self._range(pos, min(end, pos + step) - 1)
                pos += len(chunk)
                data = dec.decompress(chunk) if dec else chunk
                crc_now = zlib.crc32(data, crc_now)
                out.write(data)
            if dec:
                tail = dec.flush()
                crc_now = zlib.crc32(tail, crc_now)
                out.write(tail)
        if (crc_now & 0xFFFFFFFF) != crc:
            tmp.unlink(missing_ok=True)
            raise MacLayerError(f"CRC mismatch extracting {name}")
        return put_in_place(tmp, dest)


def fetch_zip_member(url: str, member: str, dest_name: str, subdir: str = "members") -> Path:
    """Cache a single member of a remote zip, falling back to a full download if ranges fail."""
    dest = cache_dir() / subdir / dest_name
    if dest.exists():
        return dest
    try:
        rz = RemoteZip(url)
        if member not in rz.entries:
            raise MacLayerError(f"{member} not found in {url}")
        return rz.extract(member, dest)
    except MacLayerError as e:
        if "not found" in str(e):
            raise
        Log.warn(f"Range download failed ({e}); downloading the whole archive instead")
        import zipfile

        archive = download(url)
        with zipfile.ZipFile(archive) as zf, zf.open(member) as src, open(dest, "wb") as out:
            shutil.copyfileobj(src, out)
        return dest
