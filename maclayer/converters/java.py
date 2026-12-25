"""Java apps: jars are portable; bundle a Windows JRE and a native launcher.

Understands the common macOS packagings: jpackage, appbundler (JVMMainClassName),
Apple's legacy JavaApplicationStub ("Java" dict), libGDX packr, and plain jars.
"""

from __future__ import annotations

import json
import re
import shutil
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..bundle import MacBundle
from ..download import download, fetch_json
from ..launcher_build import launch_config, make_launcher
from ..macho import is_macho
from ..util import Log, MacLayerError, copy_tree_resolving_links, safe_extract_zip
from .base import FULL, NONE, PARTIAL, ConvertContext, ConvertResult, Converter, Detection

MAC_ONLY_JVM_OPTS = ("-XstartOnFirstThread", "-Xdock:")
LTS = (8, 11, 17, 21, 25)
NATIVE_CLASSIFIER = re.compile(
    r"^(?P<artifact>.+?)-(?P<version>\d[\w.]*?)-(?P<classifier>natives-(?:macos|osx|mac)(?:-arm64|-aarch64)?|mac(?:-aarch64)?)\.jar$")
KNOWN_GROUPS = {"lwjgl": "org.lwjgl", "javafx": "org.openjfx", "jinput": "net.java.jinput",
                "gluegen": "org.jogamp.gluegen", "jogl": "org.jogamp.jogl", "gdx": "com.badlogicgames.gdx"}


def _class_major(data: bytes) -> Optional[int]:
    if data[:4] == b"\xca\xfe\xba\xbe" and len(data) >= 8:
        return int.from_bytes(data[6:8], "big")
    return None


def required_java(jars: List[Path], main_class: Optional[str]) -> Optional[int]:
    """Lowest Java feature release able to run the jars (from class file versions)."""
    best = 0
    for jar in jars[:40]:
        try:
            with zipfile.ZipFile(jar) as zf:
                names = [n for n in zf.namelist() if n.endswith(".class") and not n.startswith("META-INF/versions/")]
                if main_class:
                    mc = main_class.replace(".", "/") + ".class"
                    names = [mc] + [n for n in names if n != mc] if mc in names else names
                for n in names[:25]:
                    major = _class_major(zf.read(n)[:8])
                    if major:
                        best = max(best, major)
        except (zipfile.BadZipFile, OSError, KeyError):
            continue
    return best - 44 if best >= 49 else None


def runtime_release(home: Path) -> Dict[str, str]:
    out = {}
    rel = home / "release"
    if rel.exists():
        for line in rel.read_text("utf-8", "replace").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"')
    return out


def _jar_main_class(jar: Path) -> Optional[str]:
    try:
        with zipfile.ZipFile(jar) as zf:
            mf = zf.read("META-INF/MANIFEST.MF").decode("utf-8", "replace")
    except (KeyError, zipfile.BadZipFile, OSError):
        return None
    mf = re.sub(r"\r?\n ", "", mf)
    m = re.search(r"^Main-Class:\s*(\S+)", mf, re.M)
    return m.group(1) if m else None


class JavaConverter(Converter):
    name = "java"
    title = "Java"

    # ---------------------------------------------------------------- detect
    def detect(self, bundle: MacBundle) -> Optional[Detection]:
        spec = self._find_spec(bundle)
        if not spec:
            return None
        jars = [Path(j) for j in spec["jars"]]
        det = Detection("java", "Java", FULL, spec.pop("confidence", 0.9), None, spec.pop("evidence"))
        det.data.update(spec)
        rel = runtime_release(Path(spec["runtime_home"])) if spec.get("runtime_home") else {}
        java_version = rel.get("JAVA_VERSION")
        req = required_java(jars, spec.get("main_class"))
        if java_version:
            feature = int(java_version.split(".")[1] if java_version.startswith("1.") else java_version.split(".")[0])
            det.version = java_version
            det.evidence.append(f"bundled runtime Java {java_version}")
        else:
            feature = req or 17
            det.version = str(feature) + ("" if req else " (assumed)")
        det.data["feature"] = max(feature, req or 0)
        det.data["javafx"] = "javafx" in rel.get("MODULES", "") or any("javafx" in j.name for j in jars)
        if spec.get("main_module") and not jars:
            det.support = NONE
            det.notes.append("Modular app linked into its runtime image (jlink); the application classes live "
                             "inside the macOS runtime and cannot be reused")
        swaps = [j.name for j in jars if NATIVE_CLASSIFIER.match(j.name)]
        if swaps:
            det.notes.append(f"{len(swaps)} macOS native jar(s) will be swapped for Windows versions: "
                             + ", ".join(swaps[:4]))
        loose = [p.name for p in Path(spec["app_root"]).rglob("*")
                 if p.suffix in (".dylib", ".jnilib") and p.is_file()]
        if loose:
            det.support = PARTIAL
            det.notes.append(f"Loose macOS native libraries need Windows .dll equivalents: {', '.join(loose[:5])}")
        return det

    def _find_spec(self, bundle: MacBundle) -> Optional[dict]:
        c = bundle.contents
        info = bundle.info
        # jpackage
        app_dir = c / "app"
        cfgs = sorted(app_dir.glob("*.cfg")) if app_dir.is_dir() else []
        if cfgs:
            cfg = self._parse_jpackage_cfg(cfgs[0])
            jars = [self._sub(p, {"$APPDIR": str(app_dir), "$ROOTDIR": str(c)}) for p in cfg["classpath"]]
            main_jar = cfg.get("mainjar")
            if main_jar:
                main_jar = self._sub(main_jar, {"$APPDIR": str(app_dir), "$ROOTDIR": str(c)})
                if main_jar not in jars:
                    jars.insert(0, main_jar)
            jars = self._expand_jars(jars)
            return {"kind": "jpackage", "evidence": [f"Contents/app/{cfgs[0].name} (jpackage)"],
                    "app_root": str(app_dir), "jars": [str(j) for j in jars],
                    "main_class": cfg.get("mainclass") or (_jar_main_class(Path(main_jar)) if main_jar else None),
                    "main_module": cfg.get("mainmodule"),
                    "main_jar": main_jar, "jvm_options": cfg["options"], "arguments": cfg["arguments"],
                    "runtime_home": str(c / "runtime" / "Contents" / "Home"), "confidence": 0.98}
        # appbundler
        if "JVMMainClassName" in info or "JVMMainModuleName" in info:
            java_dir = c / "Java"
            jars = sorted(java_dir.rglob("*.jar")) if java_dir.is_dir() else []
            cp = info.get("JVMClassPath")
            if isinstance(cp, str) and cp:
                jars = self._expand_jars([self._sub(x, {"$APP_ROOT": str(bundle.path), "$JAVAROOT": str(java_dir)})
                                          for x in cp.split(":")]) or jars
            runtime = info.get("JVMRuntime")
            home = c / "PlugIns" / runtime / "Contents" / "Home" if runtime else None
            opts = [self._sub(o, {"$APP_ROOT": str(bundle.path), "$JAVAROOT": str(java_dir)})
                    for o in (info.get("JVMOptions") or []) if isinstance(o, str)]
            for k, v in (info.get("JVMDefaultOptions") or {}).items():
                opts.append(f"{k}{v}")
            return {"kind": "appbundler", "evidence": ["Info.plist JVMMainClassName (appbundler)"],
                    "app_root": str(java_dir), "jars": [str(j) for j in jars],
                    "main_class": info.get("JVMMainClassName"), "main_module": info.get("JVMMainModuleName"),
                    "jvm_options": opts, "arguments": [a for a in info.get("JVMArguments") or [] if isinstance(a, str)],
                    "runtime_home": str(home) if home and home.exists() else None, "confidence": 0.97}
        # Apple's legacy stub
        jd = info.get("Java") or info.get("JavaX")
        if isinstance(jd, dict) and (jd.get("MainClass") or jd.get("ClassPath")):
            javaroot = c / "Resources" / "Java"
            subs = {"$JAVAROOT": str(javaroot), "$APP_PACKAGE": str(bundle.path), "$USER_HOME": "%USERPROFILE%"}
            cp = jd.get("ClassPath") or []
            cp = cp.split(":") if isinstance(cp, str) else cp
            jars = self._expand_jars([self._sub(x, subs) for x in cp]) or sorted(javaroot.rglob("*.jar"))
            vmopts = jd.get("VMOptions") or []
            vmopts = vmopts.split() if isinstance(vmopts, str) else list(vmopts)
            for k, v in (jd.get("Properties") or {}).items():
                vmopts.append(f"-D{k}={self._sub(str(v), subs)}")
            args = jd.get("Arguments") or []
            args = args.split() if isinstance(args, str) else list(args)
            return {"kind": "apple-stub", "evidence": ["Info.plist Java dictionary (JavaApplicationStub)"],
                    "app_root": str(javaroot), "jars": [str(j) for j in jars], "main_class": jd.get("MainClass"),
                    "jvm_options": [self._sub(o, subs) for o in vmopts], "arguments": args,
                    "runtime_home": None, "confidence": 0.95}
        # packr (libGDX)
        for cfg_path in [c / "Resources" / "config.json"] + sorted((c / "Resources").glob("*.json"))[:5]:
            if not cfg_path.is_file():
                continue
            try:
                cfg = json.loads(cfg_path.read_text("utf-8"))
            except (ValueError, OSError):
                continue
            if isinstance(cfg, dict) and "mainClass" in cfg and "classPath" in cfg:
                res = c / "Resources"
                jars = self._expand_jars([str(res / p) for p in cfg.get("classPath", [])])
                jre = res / "jre"
                return {"kind": "packr", "evidence": [f"Contents/Resources/{cfg_path.name} (packr)"],
                        "app_root": str(res), "jars": [str(j) for j in jars], "main_class": cfg["mainClass"],
                        "jvm_options": list(cfg.get("vmArgs", [])), "arguments": [],
                        "runtime_home": str(jre) if jre.exists() else None, "confidence": 0.95}
        # plain jars with a Main-Class next to some launcher
        for root in (c / "Java", c / "Resources" / "Java", c / "Resources"):
            if not root.is_dir():
                continue
            jars = sorted(root.glob("*.jar"))
            mains = [(j, _jar_main_class(j)) for j in jars]
            mains = [(j, m) for j, m in mains if m]
            if mains:
                main_jar, main_class = mains[0]
                return {"kind": "jar", "evidence": [f"{main_jar.relative_to(bundle.path)} has Main-Class"],
                        "app_root": str(root), "jars": [str(j) for j in jars], "main_class": main_class,
                        "main_jar": str(main_jar), "jvm_options": [], "arguments": [], "runtime_home": None,
                        "confidence": 0.7}
        return None

    @staticmethod
    def _sub(s: str, subs: Dict[str, str]) -> str:
        for k, v in subs.items():
            s = s.replace(k, v)
        return s

    @staticmethod
    def _expand_jars(items: List[str]) -> List[Path]:
        out: List[Path] = []
        for it in items:
            p = Path(it)
            if p.name == "*":
                out.extend(sorted(p.parent.glob("*.jar")))
            elif p.is_dir():
                out.extend(sorted(p.glob("*.jar")))
            elif p.exists():
                out.append(p)
        return out

    @staticmethod
    def _parse_jpackage_cfg(path: Path) -> dict:
        res = {"classpath": [], "options": [], "arguments": []}
        section = ""
        for line in path.read_text("utf-8", "replace").splitlines():
            line = line.strip()
            if line.startswith("[") and line.endswith("]"):
                section = line[1:-1]
                continue
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            if section == "Application":
                if k == "app.classpath":
                    # one entry per line (new jpackage) or ':'-separated (old)
                    res["classpath"].extend(x for x in re.split(r":(?=\$)", v) if x)
                elif k in ("app.mainclass", "app.mainjar", "app.mainmodule"):
                    res[k.split(".")[1]] = v
            elif section == "JavaOptions" and k == "java-options":
                res["options"].append(v)
            elif section == "ArgOptions" and k == "arguments":
                res["arguments"].append(v)
        return res

    # --------------------------------------------------------------- convert
    def convert(self, bundle: MacBundle, det: Detection, ctx: ConvertContext) -> ConvertResult:
        if det.support == NONE:
            raise MacLayerError("This Java app cannot be converted: " + "; ".join(det.notes))
        d = det.data
        out = ctx.out_dir
        app_root = Path(d["app_root"])
        app_out = out / "app"
        # copy the application directory (jars + resources), skipping any bundled mac runtime
        skip = {Path(d["runtime_home"]).resolve()} if d.get("runtime_home") else set()
        copy_tree_resolving_links(app_root, app_out,
                                  ignore=lambda p: p.resolve() in skip or p.name in ("jre", "runtime", "_CodeSignature")
                                  or p.suffix in (".icns", ".cfg"))
        # also keep non-jar jars outside app_root (rare) by copying them into app/lib
        mapping: Dict[str, str] = {}
        for j in d["jars"]:
            jp = Path(j)
            try:
                rel = jp.relative_to(app_root)
                mapping[j] = str(Path("app") / rel)
            except ValueError:
                (app_out / "lib").mkdir(parents=True, exist_ok=True)
                shutil.copy2(jp, app_out / "lib" / jp.name)
                mapping[j] = str(Path("app") / "lib" / jp.name)

        mapping = self._swap_native_jars(out, mapping, ctx)
        for p in app_out.rglob("*"):
            if p.is_file() and (p.suffix in (".dylib", ".jnilib") or (p.suffix == "" and is_macho(p))):
                ctx.warn(f"macOS native library copied but unusable on Windows: {p.relative_to(out)}")

        feature = int(ctx.runtime_version.split(".")[0]) if ctx.runtime_version else d["feature"]
        self._install_jre(out / "runtime", feature, ctx, javafx=d.get("javafx", False))

        def win(path: str) -> str:
            return "{app}\\" + path.replace("/", "\\")

        args: List[str] = []
        subs_app = {str(app_root): "{app}\\app"}
        for o in d.get("jvm_options", []):
            if o.startswith(MAC_ONLY_JVM_OPTS):
                ctx.note(f"Dropped macOS-only JVM option {o}")
                continue
            for k, v in subs_app.items():
                o = o.replace(k, v)
            args.extend(o.split(" ") if o.startswith("--add-") and " " in o else [o])
        if d.get("kind") == "jpackage":
            args.append(f"-Djpackage.app-path={{app}}\\{ctx.exe_name}.exe")
        if d.get("main_class"):
            cp = ";".join(win(mapping[j]) for j in d["jars"] if j in mapping)
            if cp:
                args += ["-cp", cp]
            args.append(d["main_class"])
        elif d.get("main_jar"):
            args += ["-jar", win(mapping[d["main_jar"]])]
        else:
            raise MacLayerError("Could not determine the Java main class")
        args += d.get("arguments", [])
        java = "runtime\\bin\\java.exe" if ctx.console else "runtime\\bin\\javaw.exe"
        cfg = launch_config(java, args, cwd="{app}\\app", wait=True)
        exe = out / f"{ctx.exe_name}.exe"
        make_launcher(exe, cfg, console=ctx.console, icon_entries=ctx.icon_entries,
                      version=self.version_info(bundle, ctx, exe.name))
        return ConvertResult(exe, f"Java {feature} JRE ({ctx.arch})", {"java_feature": feature})

    # ---------------------------------------------------------------- helpers
    def _install_jre(self, dest: Path, feature: int, ctx: ConvertContext, javafx: bool) -> None:
        arch = {"x64": "x64", "arm64": "aarch64", "ia32": "x86"}[ctx.arch]
        candidates = [feature] + [v for v in LTS if v > feature]
        pkg = None
        if javafx:
            pkg = self._zulu_fx(feature, arch)
            if pkg:
                ctx.note(f"Using Azul Zulu JRE {pkg[2]} with JavaFX (the app uses JavaFX)")
            else:
                ctx.warn("App uses JavaFX but no JavaFX-enabled Windows JRE was found; using a plain JRE")
        if not pkg:
            for feat in candidates:
                pkg = self._adoptium(feat, arch)
                if pkg:
                    if feat != feature:
                        ctx.note(f"No Java {feature} JRE available for Windows {arch}; using Java {feat}")
                    break
        if not pkg:
            raise MacLayerError(f"No Windows JRE found for Java {feature} ({arch})")
        url, sha, label = pkg
        archive = download(url, sha256=sha, subdir="jre")
        tmp = dest.parent / "_jre"
        with zipfile.ZipFile(archive) as zf:
            safe_extract_zip(zf, tmp)
        roots = [p for p in tmp.iterdir() if p.is_dir()]
        root = roots[0] if len(roots) == 1 else tmp
        shutil.move(str(root), dest)
        shutil.rmtree(tmp, ignore_errors=True)
        Log.info(f"Bundled Windows runtime: {label}")

    @staticmethod
    def _adoptium(feature: int, arch: str) -> Optional[Tuple[str, str, str]]:
        for image in ("jre", "jdk"):
            url = (f"https://api.adoptium.net/v3/assets/latest/{feature}/hotspot?architecture={arch}"
                   f"&image_type={image}&os=windows&vendor=eclipse")
            try:
                data = fetch_json(url, cache_name=f"adoptium-{feature}-{arch}-{image}.json")
            except Exception as e:  # noqa: BLE001
                Log.debug(f"adoptium {feature} {image}: {e}")
                continue
            for asset in data or []:
                pk = asset.get("binary", {}).get("package", {})
                if pk.get("link", "").endswith(".zip"):
                    return pk["link"], pk.get("checksum"), f"Eclipse Temurin {asset.get('version', {}).get('openjdk_version', feature)} {image.upper()}"
        return None

    @staticmethod
    def _zulu_fx(feature: int, arch: str) -> Optional[Tuple[str, str, str]]:
        zarch = {"x64": "x64", "aarch64": "aarch64", "x86": "i686"}[arch]
        url = (f"https://api.azul.com/metadata/v1/zulu/packages/?java_version={feature}&os=windows&arch={zarch}"
               f"&archive_type=zip&java_package_type=jre&javafx_bundled=true&latest=true&release_status=ga"
               f"&availability_types=CA&page_size=1")
        try:
            data = fetch_json(url, cache_name=f"zulu-fx-{feature}-{zarch}.json")
        except Exception:  # noqa: BLE001
            return None
        if data:
            pkg = data[0]
            return pkg["download_url"], pkg.get("sha256_hash"), pkg.get("name", "Zulu FX")
        return None

    def _swap_native_jars(self, out: Path, mapping: Dict[str, str], ctx: ConvertContext) -> Dict[str, str]:
        new_map = dict(mapping)
        for src, rel in mapping.items():
            name = Path(rel).name
            m = NATIVE_CLASSIFIER.match(name)
            if not m:
                continue
            artifact, version, classifier = m.group("artifact"), m.group("version"), m.group("classifier")
            if classifier.startswith("natives-"):
                win_cls = "natives-windows-arm64" if ctx.arch == "arm64" else (
                    "natives-windows-x86" if ctx.arch == "ia32" else "natives-windows")
            else:
                win_cls = "win"
            group = self._group_for(Path(src), artifact, version)
            if not group:
                ctx.warn(f"Could not identify Maven coordinates for {name}; it stays macOS-only")
                continue
            url = (f"https://repo1.maven.org/maven2/{group.replace('.', '/')}/{artifact}/{version}/"
                   f"{artifact}-{version}-{win_cls}.jar")
            try:
                jar = download(url, subdir="maven")
            except MacLayerError as e:
                ctx.warn(f"No Windows variant of {name} found on Maven Central ({e})")
                continue
            target = out / Path(rel).with_name(jar.name)
            shutil.copy2(jar, target)
            (out / rel).unlink(missing_ok=True)
            new_map[src] = str(Path(rel).with_name(jar.name))
            ctx.note(f"Swapped {name} -> {jar.name}")
        return new_map

    @staticmethod
    def _group_for(jar: Path, artifact: str, version: str) -> Optional[str]:
        try:
            with zipfile.ZipFile(jar) as zf:
                for n in zf.namelist():
                    if n.startswith("META-INF/maven/") and n.endswith("/pom.properties"):
                        props = zf.read(n).decode("utf-8", "replace")
                        m = re.search(r"^groupId=(.+)$", props, re.M)
                        if m:
                            return m.group(1).strip()
        except (zipfile.BadZipFile, OSError):
            pass
        for prefix, group in KNOWN_GROUPS.items():
            if artifact.startswith(prefix):
                return group
        try:
            data = fetch_json(f"https://search.maven.org/solrsearch/select?q=a:{artifact}+AND+v:{version}&rows=5&wt=json",
                              cache_name=f"maven-{artifact}-{version}.json", max_age=None)
            docs = data.get("response", {}).get("docs", [])
            if docs:
                return docs[0]["g"]
        except Exception:  # noqa: BLE001
            pass
        return None
