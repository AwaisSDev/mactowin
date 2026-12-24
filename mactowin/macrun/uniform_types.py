"""Uniform type identifiers: UTType (UniformTypeIdentifiers) and the older C functions."""

from __future__ import annotations

from typing import Dict, List, Optional

from .foundation import new_array, new_string, py_str
from .libsystem import libc
from .objc import Runtime, _R, classmethod_, data_provider, host_class, method

# identifier: (what it conforms to, file name extensions, MIME types, description, the name of its UTType constant)
TYPES: Dict[str, tuple] = {}


def _t(ident: str, parents: str = "", exts: str = "", mime: str = "", text: str = "", const: str = "") -> None:
    TYPES[ident] = (parents.split(), exts.split(), mime.split(), text, const)


_t("public.item", const="Item")
_t("public.content", const="Content")
_t("public.composite-content", "public.content", const="CompositeContent")
_t("public.data", "public.item", text="data", const="Data")
_t("public.directory", "public.item", text="directory", const="Directory")
_t("public.folder", "public.directory", text="folder", const="Folder")
_t("public.volume", "public.folder", text="volume", const="Volume")
_t("public.symlink", "public.item", text="alias", const="SymbolicLink")
_t("com.apple.alias-file", "public.data", text="alias", const="AliasFile")
_t("com.apple.package", "public.directory", text="package", const="Package")
_t("com.apple.bundle", "public.directory", "bundle", text="bundle", const="Bundle")
_t("com.apple.plugin", "com.apple.bundle com.apple.package", "plugin", text="plug-in", const="PluginBundle")
_t("com.apple.framework", "com.apple.bundle", "framework", text="framework", const="Framework")
_t("com.apple.application", "public.executable", text="application", const="Application")
_t("com.apple.application-bundle", "com.apple.application com.apple.bundle com.apple.package", "app", text="application",
   const="ApplicationBundle")
_t("public.executable", "public.item", text="executable", const="Executable")
_t("public.unix-executable", "public.data public.executable", mime="application/x-executable",
   text="Unix executable", const="UnixExecutable")
_t("com.microsoft.windows-executable", "public.data public.executable", "exe", "application/x-msdownload",
   "Windows executable", "EXE")
_t("public.text", "public.data public.content", text="text", const="Text")
_t("public.plain-text", "public.text", "txt text", "text/plain", "plain text document", "PlainText")
_t("public.utf8-plain-text", "public.plain-text", text="Unicode text", const="UTF8PlainText")
_t("public.utf16-plain-text", "public.plain-text", text="Unicode text", const="UTF16PlainText")
_t("public.utf16-external-plain-text", "public.plain-text", text="Unicode text", const="UTF16ExternalPlainText")
_t("public.delimited-values-text", "public.text", text="delimited text", const="DelimitedText")
_t("public.comma-separated-values-text", "public.delimited-values-text", "csv", "text/csv", "CSV document",
   "CommaSeparatedText")
_t("public.tab-separated-values-text", "public.delimited-values-text", "tsv tab", "text/tab-separated-values",
   "TSV document", "TabSeparatedText")
_t("public.rtf", "public.text", "rtf", "text/rtf application/rtf", "rich text document", "RTF")
_t("com.apple.rtfd", "com.apple.package public.composite-content", "rtfd", text="rich text document", const="RTFD")
_t("com.apple.flat-rtfd", "public.data", text="rich text", const="FlatRTFD")
_t("public.html", "public.text", "html htm shtml shtm", "text/html", "HTML text", "HTML")
_t("com.apple.webarchive", "public.data public.composite-content", "webarchive", "application/x-webarchive",
   "web archive", "WebArchive")
_t("public.xml", "public.text", "xml", "application/xml text/xml", "XML text", "XML")
_t("public.json", "public.text", "json", "application/json", "JSON file", "JSON")
_t("public.yaml", "public.text", "yml yaml", "application/x-yaml", "YAML document", "YAML")
_t("net.daringfireball.markdown", "public.plain-text", "md markdown mdown", "text/markdown", "Markdown document")
_t("public.css", "public.text", "css", "text/css", "CSS")
_t("com.apple.property-list", "public.data", "plist", "application/x-plist", "property list", "PropertyList")
_t("com.apple.xml-property-list", "public.xml com.apple.property-list", text="XML property list",
   const="XMLPropertyList")
_t("com.apple.binary-property-list", "com.apple.property-list", text="binary property list",
   const="BinaryPropertyList")
_t("public.source-code", "public.plain-text", text="source code", const="SourceCode")
_t("public.assembly-source", "public.source-code", "s", text="assembly source", const="AssemblyLanguageSource")
_t("public.c-source", "public.source-code", "c", "text/x-csrc", "C source", "CSource")
_t("public.c-header", "public.source-code", "h", "text/x-chdr", "C header source", "CHeader")
_t("public.c-plus-plus-source", "public.source-code", "cc cp cpp cxx c++", "text/x-c++src", "C++ source", "CPlusPlusSource")
_t("public.c-plus-plus-header", "public.source-code", "h++ hh hpp hxx", "text/x-c++hdr", "C++ header source",
   "CPlusPlusHeader")
_t("public.objective-c-source", "public.source-code", "m", text="Objective-C source", const="ObjectiveCSource")
_t("public.objective-c-plus-plus-source", "public.source-code", "mm", text="Objective-C++ source",
   const="ObjectiveCPlusPlusSource")
_t("public.swift-source", "public.source-code", "swift", text="Swift source", const="SwiftSource")
_t("public.script", "public.source-code", text="script", const="Script")
_t("public.shell-script", "public.script", "sh command", "application/x-sh", "shell script", "ShellScript")
_t("public.bash-script", "public.shell-script", "bash", text="bash script")
_t("public.zsh-script", "public.shell-script", "zsh", text="zsh script")
_t("public.python-script", "public.script", "py", "text/x-python-script", "Python script", "PythonScript")
_t("public.ruby-script", "public.script", "rb rbw", "text/x-ruby-script", "Ruby script", "RubyScript")
_t("public.perl-script", "public.script", "pl pm", "text/x-perl-script", "Perl script", "PerlScript")
_t("public.php-script", "public.script", "php php3 php4 ph3 ph4 phtml", "text/php", "PHP script", "PHPScript")
_t("com.netscape.javascript-source", "public.script public.source-code", "js jscript javascript mjs",
   "text/javascript", "JavaScript", "JavaScript")
_t("com.apple.applescript.text", "public.script", "applescript", text="AppleScript text", const="AppleScript")
_t("com.apple.applescript.script", "public.data public.script", "scpt", text="script", const="OSAScript")
_t("com.apple.applescript.script-bundle", "com.apple.bundle com.apple.package public.script", "scptd",
   text="script bundle", const="OSAScriptBundle")
_t("com.sun.java-source", "public.source-code", "java jav", text="Java source")
_t("org.iso.sql", "public.text", "sql", "application/sql", "SQL source")
_t("public.log", "public.plain-text", "log", text="log file", const="Log")
_t("public.vcard", "public.text", "vcf vcard", "text/vcard text/x-vcard", "vCard", "VCard")
_t("com.apple.ical.ics", "public.text", "ics", "text/calendar", "Calendar event")
_t("public.message", "public.item", text="message", const="Message")
_t("public.email-message", "public.data public.message", "eml", "message/rfc822", "email message", "EmailMessage")
_t("public.contact", "public.item", const="Contact")
_t("public.url", "public.data", text="URL", const="URL")
_t("public.file-url", "public.url", text="file URL", const="FileURL")
_t("com.apple.web-internet-location", "public.data", "webloc", text="Web internet location", const="InternetLocation")
_t("public.image", "public.data public.content", text="image", const="Image")
_t("public.jpeg", "public.image", "jpeg jpg jpe", "image/jpeg image/jpg", "JPEG image", "JPEG")
_t("public.tiff", "public.image", "tiff tif", "image/tiff", "TIFF image", "TIFF")
_t("com.compuserve.gif", "public.image", "gif", "image/gif", "GIF image", "GIF")
_t("public.png", "public.image", "png", "image/png", "PNG image", "PNG")
_t("com.apple.icns", "public.image", "icns", "image/x-icns", "Apple icon image", "ICNS")
_t("com.microsoft.bmp", "public.image", "bmp dib", "image/bmp image/x-bmp", "Windows bitmap image", "BMP")
_t("com.microsoft.ico", "public.image", "ico", "image/vnd.microsoft.icon image/x-icon", "Windows icon image", "ICO")
_t("public.camera-raw-image", "public.image", "raw", text="Camera RAW image", const="RAWImage")
_t("public.svg-image", "public.image", "svg svgz", "image/svg+xml", "SVG document", "SVG")
_t("public.heif", "public.image", "heif", "image/heif", "HEIF image", "HEIF")
_t("public.heic", "public.image", "heic", "image/heic", "HEIF image", "HEIC")
_t("org.webmproject.webp", "public.image", "webp", "image/webp", "WebP image", "WebP")
_t("com.adobe.photoshop-image", "public.image", "psd", "image/vnd.adobe.photoshop", "Adobe Photoshop document")
_t("com.adobe.pdf", "public.data public.composite-content", "pdf", "application/pdf", "PDF document", "PDF")
_t("com.adobe.encapsulated-postscript", "public.image", "eps epsf", "image/eps", "Encapsulated PostScript")
_t("com.adobe.postscript", "public.data", "ps", "application/postscript", "PostScript")
_t("public.3d-content", "public.content", const="3DContent")
_t("public.audiovisual-content", "public.data public.content", text="audiovisual content", const="AudiovisualContent")
_t("public.movie", "public.audiovisual-content", text="movie", const="Movie")
_t("public.video", "public.movie", text="video", const="Video")
_t("public.audio", "public.audiovisual-content", text="audio", const="Audio")
_t("com.apple.quicktime-movie", "public.movie", "mov qt", "video/quicktime", "QuickTime movie", "QuickTimeMovie")
_t("public.mpeg", "public.movie", "mpg mpeg mpe m75 m15", "video/mpeg", "MPEG movie", "MPEG")
_t("public.mpeg-4", "public.movie", "mp4 mpg4", "video/mp4", "MPEG-4 movie", "MPEG4Movie")
_t("public.avi", "public.movie", "avi vfw", "video/avi", "AVI movie", "AVI")
_t("org.matroska.mkv", "public.movie", "mkv", "video/x-matroska", "Matroska video")
_t("public.mp3", "public.audio", "mp3 mpga", "audio/mpeg audio/mp3", "MP3 audio", "MP3")
_t("public.mpeg-4-audio", "public.audio", "mp4a", "audio/mp4", "MPEG-4 audio", "MPEG4Audio")
_t("com.apple.m4a-audio", "public.mpeg-4-audio", "m4a", "audio/x-m4a", "Apple MPEG-4 audio", "AppleProtectedMPEG4Audio")
_t("com.microsoft.waveform-audio", "public.audio", "wav wave", "audio/wav audio/x-wav", "Waveform audio", "WAV")
_t("public.aiff-audio", "public.audio", "aiff aif", "audio/aiff audio/x-aiff", "AIFF audio", "AIFF")
_t("public.midi-audio", "public.audio", "midi mid", "audio/midi", "MIDI audio", "MIDI")
_t("org.xiph.flac", "public.audio", "flac", "audio/flac", "FLAC audio")
_t("public.playlist", "public.item", const="Playlist")
_t("public.m3u-playlist", "public.text public.playlist", "m3u m3u8", "audio/mpegurl", "M3U playlist", "M3UPlaylist")
_t("public.archive", "public.data", text="archive", const="Archive")
_t("org.gnu.gnu-zip-archive", "public.archive", "gz gzip", "application/x-gzip application/gzip", "GZip archive", "GZIP")
_t("public.bzip2-archive", "public.archive", "bz2 bz", "application/x-bzip2", "bzip2 archive", "BZ2")
_t("public.zip-archive", "public.archive", "zip", "application/zip", "ZIP archive", "ZIP")
_t("public.tar-archive", "public.archive", "tar", "application/x-tar", "TAR archive", "TAR")
_t("org.gnu.gnu-zip-tar-archive", "org.gnu.gnu-zip-archive", "tgz", text="GZip TAR archive")
_t("org.7-zip.7-zip-archive", "public.archive", "7z", "application/x-7z-compressed", "7-Zip archive")
_t("com.apple.archive", "public.archive", "aar", const="AppleArchive")
_t("public.disk-image", "public.archive", text="disk image", const="DiskImage")
_t("com.apple.disk-image-udif", "public.disk-image", "dmg", "application/x-apple-diskimage", "Apple disk image")
_t("com.apple.installer-package-archive", "public.data", "pkg", text="Installer package")
_t("public.font", "public.data", text="font", const="Font")
_t("public.truetype-ttf-font", "public.font", "ttf", "font/ttf", "TrueType font")
_t("public.opentype-font", "public.font", "otf", "font/otf", "OpenType font")
_t("public.presentation", "public.composite-content", text="presentation", const="Presentation")
_t("public.spreadsheet", "public.content", text="spreadsheet", const="Spreadsheet")
_t("public.database", "public.data", text="database", const="Database")
_t("org.openxmlformats.wordprocessingml.document", "public.data public.composite-content", "docx",
   text="Microsoft Word document")
_t("com.microsoft.word.doc", "public.data public.composite-content", "doc", "application/msword",
   "Microsoft Word 97 - 2004 document")
_t("org.openxmlformats.spreadsheetml.sheet", "public.data public.spreadsheet", "xlsx", text="Microsoft Excel workbook")
_t("org.idpf.epub-container", "public.data public.composite-content", "epub", "application/epub+zip",
   "EPUB document", "EPUB")
_t("com.apple.systempreference.prefpane", "com.apple.package com.apple.bundle", "prefpane", text="preference pane",
   const="SystemPreferencesPane")
_t("com.apple.quicklook-generator", "com.apple.bundle com.apple.package", "qlgenerator", const="QuickLookGenerator")
_t("com.apple.xpc-service", "com.apple.bundle com.apple.package", "xpc", const="XPCService")
_t("com.apple.spotlight-importer", "com.apple.bundle com.apple.package", "mdimporter", const="SpotlightImporter")
_t("com.apple.resolvable", const="Resolvable")
_t("com.apple.security.private-key", "public.data", text="private key")
_t("public.x509-certificate", "public.data", "cer crt der", "application/x-x509-ca-cert", "certificate",
   "X509Certificate")
_t("com.rsa.pkcs-12", "public.data", "p12 pfx", "application/x-pkcs12", "personal information exchange file", "PKCS12")

_declared = False


def _load_declarations(R: Runtime) -> None:
    """The types the program itself declares in its Info.plist."""
    global _declared
    if _declared:
        return
    _declared = True
    from .foundation import info_plist

    try:
        info = info_plist(R)
    except Exception:  # noqa: BLE001 - a program without one
        return
    for key in ("UTExportedTypeDeclarations", "UTImportedTypeDeclarations"):
        for d in info.get(key) or []:
            ident = str(d.get("UTTypeIdentifier", "")).lower()
            if not ident or ident in TYPES:
                continue

            def listed(v) -> List[str]:
                return [str(x).lower() for x in (v if isinstance(v, list) else [v] if v else [])]

            tags = d.get("UTTypeTagSpecification") or {}
            TYPES[ident] = (listed(d.get("UTTypeConformsTo")), listed(tags.get("public.filename-extension")),
                            listed(tags.get("public.mime-type")), d.get("UTTypeDescription", ""), "")


def conforms(a: str, b: str) -> bool:
    a, b = a.lower(), b.lower()
    seen, todo = set(), [a]
    while todo:
        t = todo.pop()
        if t == b:
            return True
        if t not in seen:
            seen.add(t)
            todo += TYPES.get(t, ((),))[0]
    return False


def for_extension(R: Runtime, ext: str) -> str:
    """The identifier for a file name extension; made up ("dyn....") when nobody declared one."""
    _load_declarations(R)
    ext = ext.lower().lstrip(".")
    for ident, t in TYPES.items():
        if ext in t[1]:
            return ident
    return _dynamic("e", ext)


def for_mime(R: Runtime, mime: str) -> str:
    _load_declarations(R)
    mime = mime.lower()
    return next((ident for ident, t in TYPES.items() if mime in t[2]), _dynamic("m", mime))


def _dynamic(kind: str, tag: str) -> str:
    return f"dyn.ah62{kind}" + tag.encode("utf-8").hex()


def _dynamic_tag(ident: str, kind: str) -> str:
    head = f"dyn.ah62{kind}"
    try:
        return bytes.fromhex(ident[len(head):]).decode("utf-8") if ident.startswith(head) else ""
    except ValueError:
        return ""


def extensions(R: Runtime, ident: str) -> List[str]:
    _load_declarations(R)
    dyn = _dynamic_tag(ident, "e")
    return [dyn] if dyn else list(TYPES.get(ident.lower(), ((), ()))[1])


def mimes(R: Runtime, ident: str) -> List[str]:
    dyn = _dynamic_tag(ident, "m")
    return [dyn] if dyn else list(TYPES.get(ident.lower(), ((), (), ()))[2])


def matching_extensions(R: Runtime, ident: str) -> Optional[List[str]]:
    """Every extension of a file a type (or one that conforms to it) covers; None: any file."""
    if ident.lower() in ("public.item", "public.data", "public.content"):
        return None
    _load_declarations(R)
    out = extensions(R, ident)
    for other in TYPES:
        if other != ident and conforms(other, ident):
            out += [e for e in TYPES[other][1] if e not in out]
    return out


# ======================================================================= UTType

host_class("UTType", "NSObject", size=24)


def new_type(R: Runtime, ident: str) -> int:
    cache = R.data_cells.setdefault("uttypes", {})
    ident = ident.lower() if not ident.startswith("dyn.") else ident
    if ident not in cache:
        cache[ident] = obj = R.alloc(R.host("UTType"))
        R.state[obj] = ("uttype", ident)
    return cache[ident]


def identifier(R: Runtime, obj: int) -> str:
    st = R.state.get(obj)
    return st[1] if isinstance(st, tuple) and st and st[0] == "uttype" else py_str(R, obj) if obj else ""


for _ident, _type in list(TYPES.items()):
    if _type[4]:
        def _provide(R, _i=_ident):
            cell = R.m.alloc_data(8)
            R.m.put_u64(cell, new_type(R, _i))
            return cell
        data_provider("_UTType" + _type[4])(_provide)


@classmethod_("UTType", "typeWithIdentifier:")
def _with_identifier(R, cls, sel):
    _load_declarations(R)
    ident = py_str(R, R.x(2))
    R.ret(new_type(R, ident) if ident.lower() in TYPES or ident.startswith("dyn.") else 0)


@classmethod_("UTType", "exportedTypeWithIdentifier:", "importedTypeWithIdentifier:",
              "exportedTypeWithIdentifier:conformingToType:", "importedTypeWithIdentifier:conformingToType:")
def _declared_type(R, cls, sel):
    _load_declarations(R)
    ident = py_str(R, R.x(2)).lower()
    TYPES.setdefault(ident, ([identifier(R, R.x(3))] if "conforming" in sel and R.x(3) else ["public.data"], [], [], "", ""))
    R.ret(new_type(R, ident))


def _allowed(R: Runtime, ident: str, parent: int) -> int:
    """typeWith...:conformingToType:'s answer: an unknown tag is of any type asked for."""
    return new_type(R, ident) if not parent or ident.startswith("dyn.") or conforms(ident, identifier(R, parent)) else 0


@classmethod_("UTType", "typeWithFilenameExtension:", "typeWithFilenameExtension:conformingToType:")
def _with_extension(R, cls, sel):
    R.ret(_allowed(R, for_extension(R, py_str(R, R.x(2))), R.x(3) if "conforming" in sel else 0) if R.x(2) else 0)


@classmethod_("UTType", "typeWithMIMEType:", "typeWithMIMEType:conformingToType:")
def _with_mime(R, cls, sel):
    R.ret(_allowed(R, for_mime(R, py_str(R, R.x(2))), R.x(3) if "conforming" in sel else 0) if R.x(2) else 0)


def _for_tag(R: Runtime, tag: str, kind: str) -> str:
    return for_mime(R, tag) if "mime" in kind else for_extension(R, tag)


@classmethod_("UTType", "typeWithTag:tagClass:conformingToType:")
def _with_tag(R, cls, sel):
    R.ret(_allowed(R, _for_tag(R, py_str(R, R.x(2)), py_str(R, R.x(3))), R.x(4)))


@classmethod_("UTType", "typesWithTag:tagClass:conformingToType:")
def _with_tags(R, cls, sel):
    t = _allowed(R, _for_tag(R, py_str(R, R.x(2)), py_str(R, R.x(3))), R.x(4))
    R.ret(new_array(R, [t] if t else []))


@method("UTType", "identifier", "description")
def _identifier(R, obj, sel):
    R.ret(new_string(R, identifier(R, obj)))


@method("UTType", "preferredFilenameExtension", "preferredMIMEType")
def _preferred(R, obj, sel):
    tags = (extensions if "Extension" in sel else mimes)(R, identifier(R, obj))
    R.ret(new_string(R, tags[0]) if tags else 0)


@method("UTType", "localizedDescription")
def _localized(R, obj, sel):
    text = TYPES.get(identifier(R, obj), ((), (), (), ""))[3]
    R.ret(new_string(R, text) if text else 0)


@method("UTType", "tags")
def _tags(R, obj, sel):
    from .foundation_collections import new_dictionary

    ident = identifier(R, obj)
    R.ret(new_dictionary(R, [(new_string(R, k), new_array(R, [new_string(R, x) for x in v])) for k, v in (
        ("public.filename-extension", extensions(R, ident)), ("public.mime-type", mimes(R, ident))) if v]))


@method("UTType", "conformsToType:", "isSubtypeOfType:")
def _conforms(R, obj, sel):
    a, b = identifier(R, obj), identifier(R, R.x(2))
    R.ret(1 if conforms(a, b) and (sel != "isSubtypeOfType:" or a != b) else 0)


@method("UTType", "isSupertypeOfType:")
def _super(R, obj, sel):
    a, b = identifier(R, obj), identifier(R, R.x(2))
    R.ret(1 if a != b and conforms(b, a) else 0)


@method("UTType", "isDynamic", "isDeclared", "isPublicType")
def _kind(R, obj, sel):
    ident = identifier(R, obj)
    R.ret(1 if {"isDynamic": ident.startswith("dyn."), "isDeclared": ident in TYPES,
                "isPublicType": ident.startswith("public.")}[sel] else 0)


@method("UTType", "isEqual:")
def _equal(R, obj, sel):
    R.ret(1 if R.x(2) == obj else 0)                         # there is one object for each type


@method("UTType", "copyWithZone:")
def _copy(R, obj, sel):
    R.ret(obj)


# ======================================================================= the C functions

def _text(L, i: int) -> str:
    return py_str(_R(L), L.arg(i)) if L.arg(i) else ""


@libc("UTTypeConformsTo")
def _c_conforms(L):
    _load_declarations(_R(L))
    L.ret(1 if conforms(_text(L, 0), _text(L, 1)) else 0)


@libc("UTTypeEqual")
def _c_equal(L):
    L.ret(1 if _text(L, 0).lower() == _text(L, 1).lower() else 0)


@libc("UTTypeCreatePreferredIdentifierForTag")
def _c_for_tag(L):
    R = _R(L)
    ident = _for_tag(R, _text(L, 1), _text(L, 0))
    L.ret(new_string(R, ident))


@libc("UTTypeCreateAllIdentifiersForTag")
def _c_all_for_tag(L):
    R = _R(L)
    L.ret(new_array(R, [new_string(R, _for_tag(R, _text(L, 1), _text(L, 0)))]))


@libc("UTTypeCopyPreferredTagWithClass")
def _c_tag(L):
    R = _R(L)
    tags = (mimes if "mime" in _text(L, 1) else extensions)(R, _text(L, 0))
    L.ret(new_string(R, tags[0]) if tags else 0)


@libc("UTTypeCopyAllTagsWithClass")
def _c_tags(L):
    R = _R(L)
    tags = (mimes if "mime" in _text(L, 1) else extensions)(R, _text(L, 0))
    L.ret(new_array(R, [new_string(R, t) for t in tags]) if tags else 0)


@libc("UTTypeCopyDescription")
def _c_description(L):
    text = TYPES.get(_text(L, 0).lower(), ((), (), (), ""))[3]
    L.ret(new_string(_R(L), text) if text else 0)


@libc("UTTypeIsDeclared", "UTTypeIsDynamic")
def _c_declared(L):
    _load_declarations(_R(L))
    ident = _text(L, 0)
    L.ret(1 if (ident.startswith("dyn.") if L.stub_kind.endswith("Dynamic") else ident.lower() in TYPES) else 0)


@method("NSURL", "URLByAppendingPathComponent:conformingToType:", "URLByAppendingPathExtensionForType:")
def _url_for_type(R, obj, sel):
    """A file's URL with the type's file name extension, unless the name has a fitting one."""
    kind = R.x(3) if sel.startswith("URLByAppendingPathComponent") else R.x(2)
    url = R.send(obj, "URLByAppendingPathComponent:", R.x(2)) if kind != R.x(2) else obj
    ext = R.send(kind, "preferredFilenameExtension") if kind else 0
    if ext and py_str(R, R.send(url, "pathExtension") or new_string(R, "")).lower() != py_str(R, ext).lower():
        url = R.send(url, "URLByAppendingPathExtension:", ext)
    R.ret(url)
