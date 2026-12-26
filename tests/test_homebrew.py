"""Packages from Homebrew: put in their place in one step, whoever else wants them at the same time."""

import io
import os
import tarfile
from concurrent.futures import ThreadPoolExecutor

from maclayer.macrun import homebrew


def test_a_package_many_want_at_once(tmp_path, monkeypatch):
    bottle = tmp_path / "tool-1.0.bottle.tar.gz"
    with tarfile.open(bottle, "w:gz") as tf:
        for i in range(60):
            info = tarfile.TarInfo(f"tool/1.0/lib/part{i}")
            info.size = 5
            tf.addfile(info, io.BytesIO(b"part\n"))
        link = tarfile.TarInfo("tool/1.0/bin/first")
        link.type, link.linkname = tarfile.SYMTYPE, "../lib/part0"
        tf.addfile(link)
    monkeypatch.setenv("MACLAYER_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(homebrew, "bottle_info", lambda formula, arch: ("1.0", "https://example.com/tool", "0"))
    monkeypatch.setattr("maclayer.download.download", lambda *a, **k: bottle)
    half = homebrew.Homebrew.kegs_dir() / "tool" / "1.0" / "lib"         # what an older version left when it was interrupted
    half.mkdir(parents=True)
    (half / "part0").write_text("pa")
    with ThreadPoolExecutor(6) as pool:
        kegs = list(pool.map(lambda _n: homebrew.fetch_keg("tool"), range(12)))
    assert set(kegs) == {half.parent}
    assert (kegs[0] / "bin" / "first").read_text() == "part\n" and len(list(half.iterdir())) == 60
    assert [p.name for p in homebrew.Homebrew.kegs_dir().iterdir()] == ["tool"]


def test_the_first_download_stays(tmp_path, monkeypatch):
    """Two programs after the same file: what is there already is not replaced on Windows, because somebody may be reading it."""
    from maclayer import download

    dest = tmp_path / "file"
    first, second = tmp_path / "a.part", tmp_path / "b.part"
    first.write_text("first"), second.write_text("second")
    assert download.put_in_place(first, dest) == dest and dest.read_text() == "first"
    if os.name != "nt":                                     # (as Windows does it)
        def rename(self, target):
            if target.exists():
                raise FileExistsError(17, "there already", str(target))
            os.rename(self, target)
        monkeypatch.setattr(type(dest), "rename", rename)
        monkeypatch.setattr(download, "os", type("os", (), {"name": "nt"}))
    assert download.put_in_place(second, dest) == dest and dest.read_text() == "first" and not second.exists()
