"""maclayer's own macOS command-line tools."""

import io
import os
import plistlib
import tarfile
import zipfile

import pytest

from maclayer.macrun.tools import Context, run


def do(command, *args, stdin=b"", env=None):
    """(exit status, output, errors)"""
    out, err = io.BytesIO(), io.BytesIO()
    data = stdin.encode() if isinstance(stdin, str) else stdin
    c = Context(command, io.BytesIO(data), out, err, dict(os.environ, **(env or {})))
    code = run(command, list(args), c)
    return code, out.getvalue().decode("utf-8", "replace"), err.getvalue().decode("utf-8", "replace")


def out(command, *args, stdin=b"", env=None):
    code, text, err = do(command, *args, stdin=stdin, env=env)
    assert code == 0, err
    return text


@pytest.fixture
def here(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    return tmp_path


TEXT = "banana 3\napple 10\ncherry 2\napple 10\n"


@pytest.mark.parametrize("command, stdin, wanted", [
    (("sort",), TEXT, "apple 10\napple 10\nbanana 3\ncherry 2\n"),
    (("sort", "-u"), TEXT, "apple 10\nbanana 3\ncherry 2\n"),
    (("sort", "-k2n", "-r"), TEXT, "cherry 2\nbanana 3\napple 10\napple 10\n"),
    (("sort", "-t,", "-k2,2n"), "a,10\nb,9\n", "b,9\na,10\n"),
    (("sort", "-n"), "10\n9\n-1\n", "-1\n9\n10\n"),
    (("sort", "-rn"), "10\n9\n-1\n", "10\n9\n-1\n"),
    (("uniq", "-c"), "a\na\nb\n", "   2 a\n   1 b\n"),
    (("head", "-n", "2"), TEXT, "banana 3\napple 10\n"),
    (("tail", "-1"), TEXT, "apple 10\n"),
    (("tail", "-n", "+4"), TEXT, "apple 10\n"),
    (("wc", "-l"), TEXT, "       4\n"),
    (("cut", "-d", " ", "-f2"), TEXT, "3\n10\n2\n10\n"),
    (("cut", "-c1-3"), "abcdef\n", "abc\n"),
    (("tr", "a-z", "A-Z"), "abc", "ABC"),
    (("tr", "-d", "[:digit:]"), "a1b2\n", "ab\n"),
    (("tr", "-s", " "), "a   b\n", "a b\n"),
    (("tr", "-cd", "a-z"), "a1 b\n", "ab"),
    (("tr", "\\n", " "), "a\nb\n", "a b "),
    (("sed", "s/a/X/g"), "banana\n", "bXnXnX\n"),
    (("sed", "-n", "2p"), "a\nb\nc\n", "b\n"),
    (("sed", "-E", "s/([a-z]+) ([0-9]+)/\\2 \\1/"), "apple 10\n", "10 apple\n"),
    (("sed", "s/\\(b\\)\\(c\\)/[\\2&]/"), "abc\n", "a[cbc]\n"),
    (("sed", "-e", "/b/d", "-e", "s/^/> /"), "a\nb\nc\n", "> a\n> c\n"),
    (("sed", "2,3d"), "a\nb\nc\nd\n", "a\nd\n"),
    (("sed", "$d"), "a\nb\n", "a\n"),
    (("sed", "/x/,/y/{s/a/A/;}"), "a\nxa\na\nya\na\n", "a\nxA\nA\nyA\na\n"),
    (("sed", "s|/usr|/opt|"), "/usr/bin\n", "/opt/bin\n"),
    (("sed", ":a;N;$!ba;s/\\n/,/g"), "a\nb\nc\n", "a,b,c\n"),
    (("sed", "1i\\\nfirst"), "a\n", "first\na\n"),
    (("sed", "3q"), "1\n2\n3\n4\n", "1\n2\n3\n"),
    (("sed", "y/abc/xyz/"), "cab\n", "zxy\n"),
    (("sed", "s/a/b/2"), "aaa\n", "aba\n"),
    (("sed", "s/x*$//"), "abxx", "ab"),
    (("grep", "-c", "apple"), TEXT, "2\n"),
    (("grep", "-n", "ch"), TEXT, "3:cherry 2\n"),
    (("grep", "-v", "a"), "a\nb\n", "b\n"),
    (("grep", "-o", "[0-9]*"), "a12b3\n", "12\n3\n"),
    (("grep", "-E", "^(a|c)"), TEXT, "apple 10\ncherry 2\napple 10\n"),
    (("grep", "a\\(p\\)\\1"), TEXT, "apple 10\napple 10\n"),
    (("grep", "-i", "-w", "APPLE"), "apples\napple\n", "apple\n"),
    (("grep", "-A1", "ban"), TEXT, "banana 3\napple 10\n"),
    (("grep", "-F", "a.b"), "axb\na.b\n", "a.b\n"),
    (("grep", "[[:space:]]3"), TEXT, "banana 3\n"),
    (("base64",), "hello", "aGVsbG8=\n"),
    (("base64", "-D"), "aGVsbG8=\n", "hello"),
    (("md5",), "abc", "900150983cd24fb0d6963f7d28e17f72\n"),
    (("shasum", "-a", "256"), "abc", "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad  -\n"),
    (("rev",), "abc\n", "cba\n"),
    (("cat", "-n"), "a\nb\n", "     1\ta\n     2\tb\n"),
])
def test_filters(command, stdin, wanted):
    assert out(*command, stdin=stdin) == wanted


@pytest.mark.parametrize("command, wanted", [
    (("echo", "-n", "a", "b"), "a b"), (("printf", "%s-%03d|%.2f\\n", "a", "7", "1.5"), "a-007|1.50\n"),
    (("printf", "%s\\n", "a", "b"), "a\nb\n"), (("printf", "%b", "x\\ty"), "x\ty"), (("printf", "%%%c", "xy"), "%x"),
    (("seq", "3"), "1\n2\n3\n"), (("seq", "5", "-2", "1"), "5\n3\n1\n"),
    (("basename", "/a/b.txt", ".txt"), "b\n"), (("dirname", "/a/b.txt"), "/a\n"), (("dirname", "x"), ".\n"),
    (("expr", "2", "+", "3", "*", "4"), "14\n"), (("expr", "abc", ":", "a\\(.\\)"), "b\n"),
    (("uname",), "Darwin\n"), (("uname", "-m"), "arm64\n"), (("sw_vers", "-productVersion"), "15.0\n"),
    (("sysctl", "-n", "kern.ostype"), "Darwin\n"), (("date", "-u", "-r", "86400", "+%Y-%m-%d %H"), "1970-01-02 00\n"),
    (("date", "-u", "-r", "0", "-v+1m", "-v-1d", "+%F"), "1970-01-31\n"),
    (("date", "-j", "-u", "-f", "%Y-%m-%d %H:%M:%S", "2001-09-09 01:46:40", "+%s"), "1000000000\n"),
])
def test_small_ones(command, wanted):
    assert do(*command)[1] == wanted


def test_test():
    yes = [("test", "a", "=", "a"), ("[", "3", "-gt", "2", "]"), ("test", "!", "-f", "/none"), ("[", "-n", "x", "-a", "1", "-eq", "1", "]"),
           ("test", "-d", "."), ("test", "x")]
    no = [("test", "a", "=", "b"), ("test",), ("test", ""), ("[", "-z", "x", "]")]
    assert [do(*c)[0] for c in yes] == [0] * len(yes) and [do(*c)[0] for c in no] == [1] * len(no)
    assert do("[", "1", "-eq", "x", "]")[0] == 2


def test_files(here):
    out("mkdir", "-p", "a/b/c")
    (here / "a" / "one.txt").write_text("1")
    (here / "a" / "b" / "two.md").write_text("22")
    out("cp", "-R", "a", "copy")
    assert (here / "copy" / "b" / "two.md").read_text() == "22"
    assert do("cp", "a", "nope")[0] == 1                   # a folder needs -R
    out("mv", "copy/one.txt", "copy/b")
    assert out("ls", "copy/b") == "c\none.txt\ntwo.md\n"
    assert out("ls", "-F", "copy") == "b/\n"
    assert out("find", "a", "-name", "*.md") == "a/b/two.md\n"
    assert out("find", "a", "-type", "d").splitlines() == ["a", "a/b", "a/b/c"]
    assert out("find", "a", "-type", "f", "!", "-name", "*.md", "-o", "-empty", "-type", "d").splitlines() == ["a/b/c", "a/one.txt"]
    assert out("find", "a", "-maxdepth", "1", "-type", "f", "-print0") == "a/one.txt\0"
    out("find", "copy", "-name", "one.txt", "-delete")
    assert out("find", "copy", "-type", "f") == "copy/b/two.md\n"
    assert do("rm", "copy")[0] == 1 and do("rm", "-f", "none")[0] == 0 and do("rm", "none")[0] == 1
    out("rm", "-r", "copy")
    assert not (here / "copy").exists() and (here / "a" / "one.txt").exists()
    out("touch", "-t", "202001020304", "new")
    assert out("date", "-r", "new", "+%Y%m%d%H%M") == "202001020304\n"
    assert do("mkdir", "a")[2] == "mkdir: a: File exists\n"
    assert do("cat", "missing") == (1, "", "cat: missing: No such file or directory\n")
    path = out("mktemp", "-d", env={"TMPDIR": str(here).replace("\\", "/")}).strip()
    assert os.path.isdir(Context("x").host(path))
    if os.name != "nt":
        out("chmod", "700", "new")
        assert os.stat("new").st_mode & 0o777 == 0o700
        out("chmod", "g+r,u-x", "new")
        assert os.stat("new").st_mode & 0o777 == 0o640
        out("ln", "-s", "one.txt", "a/link")
        assert out("readlink", "a/link") == "one.txt\n"


def test_tar_as_programs_call_it(here):
    (here / "top" / "in").mkdir(parents=True)
    (here / "top" / "in" / "f.txt").write_text("text")
    (here / "top" / "._f.txt").write_text("junk")
    out("tar", "-cjf", "x.tbz", "top")
    assert out("tar", "tf", "x.tbz").splitlines() == ["top/", "top/._f.txt", "top/in/", "top/in/f.txt"]
    (here / "to").mkdir()
    out("tar", "-jxmkC", "to", "--strip-components", "1", "--disable-copyfile", "--exclude", "._*", stdin=(here / "x.tbz").read_bytes())
    assert sorted(p.name for p in (here / "to").rglob("*")) == ["f.txt", "in"]
    out("tar", "xzf", "x.tbz", "-C", "to", "top/in/f.txt")
    assert (here / "to" / "top" / "in" / "f.txt").read_text() == "text"


def test_tar_in_several_parts(here):
    """Parallel compressors write one stream after another."""
    import bz2
    import gzip

    plain = io.BytesIO()
    with tarfile.open(fileobj=plain, mode="w") as t:
        for i in range(40):
            info = tarfile.TarInfo(f"f{i}")
            info.size = 1000
            t.addfile(info, io.BytesIO(bytes([i]) * 1000))
    data = plain.getvalue()
    for n, pack in enumerate((bz2.compress, gzip.compress)):
        (here / str(n)).mkdir()
        out("tar", "-xC", str(n), stdin=b"".join(pack(data[i:i + 7000]) for i in range(0, len(data), 7000)))
        assert sorted(int(p.name[1:]) for p in (here / str(n)).iterdir()) == list(range(40))
        assert (here / str(n) / "f39").read_bytes() == bytes([39]) * 1000


def test_tar_stays_in_its_folder(here):
    bad = io.BytesIO()
    with tarfile.open(fileobj=bad, mode="w") as t:
        for name, link in (("../out.txt", None), ("way", ".."), ("way/out2.txt", None)):
            info = tarfile.TarInfo(name)
            if link:
                info.type, info.linkname = tarfile.SYMTYPE, link
            t.addfile(info)
    (here / "safe").mkdir()
    do("tar", "-xf", "-", "-C", "safe", stdin=bad.getvalue())
    assert not (here / "out.txt").exists() and not (here / "out2.txt").exists()


def test_zip_and_ditto(here):
    (here / "d").mkdir()
    (here / "d" / "caf\u00e9.txt").write_text("x" * 100)
    out("ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", "d", "d.zip")
    with zipfile.ZipFile("d.zip") as z:
        assert z.namelist() == ["d/", "d/caf\u00e9.txt"]
    out("ditto", "-x", "-k", "d.zip", "back")
    assert (here / "back" / "d" / "caf\u00e9.txt").read_text() == "x" * 100
    out("ditto", "d", "same")
    assert (here / "same" / "caf\u00e9.txt").exists()
    out("zip", "-qr", "e", "d")
    out("unzip", "-qo", "e.zip", "-d", "e")
    assert (here / "e" / "d" / "caf\u00e9.txt").exists()
    assert out("unzip", "-p", "e.zip", "*.txt") == "x" * 100
    out("gzip", "d/caf\u00e9.txt")
    assert out("gzcat", "d/caf\u00e9.txt.gz") == "x" * 100
    out("gunzip", "d/caf\u00e9.txt.gz")
    assert (here / "d" / "caf\u00e9.txt").exists() and not (here / "d" / "caf\u00e9.txt.gz").exists()


def test_defaults(here):
    out("defaults", "write", "org.example.app", "Name", "Ada Lovelace")
    out("defaults", "write", "org.example.app", "Count", "-int", "3")
    out("defaults", "write", "org.example.app", "On", "-bool", "yes")
    out("defaults", "write", "org.example.app", "List", "-array", "a", "-int", "2")
    out("defaults", "write", "org.example.app", "List", "-array-add", "b c")
    out("defaults", "write", "org.example.app", "Map", "-dict", "k", "v")
    assert out("defaults", "read", "org.example.app", "Name") == "Ada Lovelace\n"
    assert out("defaults", "read", "org.example.app", "On") == "1\n"
    assert out("defaults", "read-type", "org.example.app", "Count") == "Type is integer\n"
    assert out("defaults", "read", "org.example.app", "List") == '(\n    a,\n    2,\n    "b c"\n)\n'
    assert "Name = \"Ada Lovelace\";" in out("defaults", "read", "org.example.app")
    assert do("defaults", "read", "org.example.app", "None")[0] == 1
    out("defaults", "delete", "org.example.app", "Name")
    assert do("defaults", "read", "org.example.app", "Name")[0] == 1
    assert plistlib.loads(out("defaults", "export", "org.example.app", "-").encode())["Map"] == {"k": "v"}
    assert out("defaults", "domains") == "org.example.app\n"
    out("defaults", "write", str(here / "own").replace("\\", "/"), "x", "-float", "1.5")
    assert plistlib.loads((here / "own.plist").read_bytes()) == {"x": 1.5}


def test_plutil(here):
    (here / "a.plist").write_bytes(plistlib.dumps({"n": 1, "l": ["x", {"y": True}]}))
    assert out("plutil", "a.plist") == "a.plist: OK\n"
    out("plutil", "-convert", "binary1", "a.plist")
    assert (here / "a.plist").read_bytes()[:6] == b"bplist"
    assert out("plutil", "-convert", "json", "-o", "-", "a.plist") == '{"l":["x",{"y":true}],"n":1}'
    assert out("plutil", "-extract", "l.1.y", "raw", "a.plist") == "true\n"
    out("plutil", "-replace", "l.0", "-string", "new", "a.plist")
    assert plistlib.loads((here / "a.plist").read_bytes())["l"][0] == "new"
    (here / "bad.plist").write_text("<plist><dict>")
    assert do("plutil", "-lint", "bad.plist")[0] == 1


def test_open_says_what_it_would_do(here, monkeypatch):
    monkeypatch.setenv("MACLAYER_NO_OPEN", "1")
    (here / "f.txt").write_text("x")
    assert do("open", "f.txt") == (0, "", "[open] f.txt\n")
    assert do("open", "-R", "f.txt")[2] == "[open] show f.txt\n"
    assert do("open", "https://example.org/a?b")[2] == "[open] https://example.org/a?b\n"
    assert do("open", "missing.txt")[0] == 1
    assert do("open", "-a", "No Such Program")[0] == 1


def test_xargs_and_env():
    assert out("xargs", "-n2", "echo", stdin="a b c") == "a b\nc\n"
    assert out("xargs", "-I", "{}", "echo", "<{}>", stdin="a b\nc\n") == "<a b>\n<c>\n"
    assert out("printenv", "HERE", env={"HERE": "yes"}) == "yes\n"
    assert {"en_US.UTF-8", "de_DE.UTF-8", "C"} <= set(out("locale", "-a").splitlines())
    assert do("no-such-tool")[0] == 127


def test_every_package_is_installed():
    """A folder of the source that pyproject.toml does not name would be missing from an installed maclayer."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    named = set(re.findall(r'"([\w.]+)"', re.search(r"^packages = \[(.*?)\]", (root / "pyproject.toml").read_text("utf-8"), re.M | re.S).group(1)))
    found = {".".join(f.parent.relative_to(root).parts) for f in (root / "maclayer").rglob("__init__.py")}
    assert found == named
