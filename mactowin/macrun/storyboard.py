"""Storyboards: compiled .storyboardc bundles, NSStoryboard and archived window/view controllers.

A compiled storyboard is a directory::

    Main.storyboardc/
        Info.plist          NSStoryboardMainMenu, NSViewControllerIdentifiersToNibNames,
                            NSStoryboardDesignatedEntryPointIdentifier (the initial controller)
        MainMenu.nib        the menu bar, the app delegate
        <Identifier>.nib    one per controller scene: the controller (an NSClassSwapper for the
                            program's own class), its window template, segues
        <xxx-view-yyy>.nib  a view controller's view, loaded lazily with the controller as owner

Scene nibs refer to objects outside themselves through NSNibExternalObjectPlaceholder: the storyboard
("NSStoryboardPlaceholder") and, in view nibs, objects of the controller's scene ("UpstreamPlaceholder-N",
listed in the controller's NSExternalObjectsTableForViewLoading). The scene's controller reaches the
loader through the "sceneController" outlet of the File's Owner.
"""

from __future__ import annotations

import plistlib
import sys
from pathlib import Path
from typing import Dict, Optional

from .foundation import bundle_dir, new_string, py_str
from .nib import _arch, _vc, _wc, load_nib_at
from .nibarchive import ObjectRef
from .objc import Runtime, classmethod_, method


class StoryboardState:
    def __init__(self, path: Path):
        self.path = path
        with open(path / "Info.plist", "rb") as f:
            self.info: dict = plistlib.load(f)

    @property
    def nibs(self) -> Dict[str, str]:
        return self.info.get("NSViewControllerIdentifiersToNibNames") or {}

    @property
    def entry_point(self) -> Optional[str]:
        for k, v in self.info.items():
            if k.endswith("DesignatedEntryPointIdentifier"):
                return v
        return None


def find_storyboard(R: Runtime, name: str, bundle: Optional[str] = None) -> Optional[Path]:
    base = Path(bundle or bundle_dir(R) or ".")
    res = base / "Contents" / "Resources" if (base / "Contents").is_dir() else base
    dirs = [res] + [res / d for d in ("Base.lproj", "en.lproj", "English.lproj")] + sorted(res.glob("*.lproj"))
    for d in dirs:
        p = d / f"{name}.storyboardc"
        if (p / "Info.plist").is_file():
            return p
    return None


def _sb(R: Runtime, obj: int) -> StoryboardState:
    return R.state[obj]


def new_storyboard(R: Runtime, path: Path) -> int:
    obj = R.alloc(R.host("NSStoryboard"))
    R.state[obj] = StoryboardState(path)
    return obj


def instantiate(R: Runtime, storyboard: int, identifier: str) -> int:
    st = _sb(R, storyboard)
    nib = st.nibs.get(identifier, identifier)
    path = st.path / f"{nib}.nib"
    if not path.exists():
        sys.stderr.write(f"[storyboard] no scene {identifier!r} in {st.path.name}\n")
        return 0
    owner = R.alloc(R.host("NSObject"))
    load_nib_at(R, path, owner, {"NSStoryboardPlaceholder": storyboard})
    controller = R.state.get(("outlets", owner), {}).get("sceneController", 0)
    if controller:
        _finish_controller(R, controller, storyboard)
    return controller


def _finish_controller(R: Runtime, controller: int, storyboard: int) -> None:
    R.state[("storyboard-of", controller)] = storyboard
    if R.is_kind(controller, "NSWindowController"):
        wc = _wc(R, controller)
        win = wc.get("window")
        vc = wc.get("content_vc")
        R.send(controller, "windowWillLoad")
        if win and vc:
            R.state[("storyboard-of", vc)] = storyboard
            R.send(win, "setContentViewController:", vc)
        if win:
            R.state[("window-controller", win)] = controller
        R.send(controller, "windowDidLoad")


# ======================================================================= NSStoryboard

@classmethod_("NSStoryboard", "storyboardWithName:bundle:")
def _sb_named(R, cls, sel):
    name = py_str(R, R.x(2))
    path = find_storyboard(R, name)   # the main bundle (the only one a program has here)
    R.ret(new_storyboard(R, path) if path else 0)


@classmethod_("NSStoryboard", "mainStoryboard")
def _sb_main(R, cls, sel):
    R.ret(R.data_cells.get("main_storyboard", 0))


@method("NSStoryboard", "instantiateInitialController", "instantiateInitialControllerWithCreator:")
def _sb_initial(R, obj, sel):
    ident = _sb(R, obj).entry_point
    R.ret(instantiate(R, obj, ident) if ident else 0)


@method("NSStoryboard", "instantiateControllerWithIdentifier:", "instantiateControllerWithIdentifier:creator:")
def _sb_identifier(R, obj, sel):
    R.ret(instantiate(R, obj, py_str(R, R.x(2))))


# ======================================================================= archived controllers

@method("NSWindowController", "initWithCoder:")
def _wc_init_coder(R, obj, sel):
    st = _arch(R, R.x(2))
    a = st.arch
    wc = _wc(R, obj)
    wc["loaded"] = True
    tmpl = a.get("IBWindowTemplate")
    if isinstance(tmpl, ObjectRef):
        wc["window"] = st.loader.value(tmpl)
    cvc = a.get("IBWindowTemplateContentViewController")
    if isinstance(cvc, ObjectRef):
        wc["content_vc"] = st.loader.value(cvc)
    R.ret(obj)


@method("NSViewController", "initWithCoder:")
def _vc_init_coder(R, obj, sel):
    st = _arch(R, R.x(2))
    a = st.arch
    vc = _vc(R, obj)
    nib = st.loader.text(a.get("NSNibName")) if a.get("NSNibName") is not None else ""
    vc["nib"] = nib or None
    vc["nib_dir"] = st.loader.nib_dir
    vc["title"] = st.loader.text(a.get("NSTitle")) if a.get("NSTitle") is not None else ""
    table = a.get("NSExternalObjectsTableForViewLoading")
    externals: Dict[str, int] = {}
    if isinstance(table, ObjectRef):
        d = st.loader.value(table)
        for key, (_k, val) in (R.state.get(d) or {}).items():
            externals[str(key)] = val
    vc["externals"] = externals
    R.ret(obj)


@method("NSViewController", "loadView")
def _vc_load_view(R, obj, sel):
    from .nib import find_nib, load_nib

    st = _vc(R, obj)
    asked = R.send(obj, "nibName")                            # (the program's class may answer it itself)
    nib, where = py_str(R, asked) if asked else "", st.get("nib_dir")
    c = R.class_of(obj)
    while not nib and c is not None and c.guest:              # none given: one named like the class, or its superclass
        nib = next((n for n in (c.public, c.public.rpartition(".")[2]) if find_nib(R, n)), "")
        c = c.superclass
    if nib and where and (Path(where) / f"{nib}.nib").exists():
        load_nib_at(R, Path(where) / f"{nib}.nib", obj, st.get("externals"))
    elif nib and find_nib(R, nib):
        load_nib(R, nib, obj)
    if not st["view"]:
        st["view"] = R.send(R.send(R.host("NSView").addr, "alloc"), "initWithFrame:", fargs=(0.0, 0.0, 480.0, 270.0))


@method("NSViewController", "nibName")
def _vc_nib_name(R, obj, sel):
    nib = _vc(R, obj)["nib"]
    R.ret(new_string(R, nib) if nib else 0)


@method("NSViewController", "nibBundle")
def _vc_nib_bundle(R, obj, sel):
    R.ret(R.send(R.host("NSBundle").addr, "bundleForClass:", R.class_of(obj).addr))


@method("NSViewController", "storyboard")
@method("NSWindowController", "storyboard")
def _controller_storyboard(R, obj, sel):
    R.ret(R.state.get(("storyboard-of", obj), 0))


@method("NSViewController", "setStoryboard:")
@method("NSWindowController", "setStoryboard:")
def _controller_set_storyboard(R, obj, sel):
    R.state[("storyboard-of", obj)] = R.x(2)


@method("NSWindow", "setContentViewController:")
def _win_set_cvc(R, obj, sel):
    from .appkit import view as view_state, window as window_state

    vc = R.x(2)
    R.state[("content-vc", obj)] = vc
    if not vc:
        return
    v = R.send(vc, "view")
    if v:
        w = window_state(R, obj)
        view_state(R, v).frame = (0.0, 0.0, w.frame[2], w.frame[3])
        R.send(obj, "setContentView:", v)
    title = _vc(R, vc).get("title")
    if title:
        R.send(obj, "setTitle:", new_string(R, title))


@method("NSWindow", "contentViewController")
def _win_cvc(R, obj, sel):
    R.ret(R.state.get(("content-vc", obj), 0))


@method("NSWindow", "windowController")
def _win_wc(R, obj, sel):
    R.ret(R.state.get(("window-controller", obj), 0))


@method("NSWindow", "setWindowController:")
def _win_set_wc(R, obj, sel):
    R.state[("window-controller", obj)] = R.x(2)


@classmethod_("NSWindow", "windowWithContentViewController:")
def _win_with_vc(R, cls, sel):
    vc = R.x(2)
    v = R.send(vc, "view")
    from .appkit import view as view_state

    frame = view_state(R, v).frame if v else (0.0, 0.0, 480.0, 270.0)
    win = R.send(R.send(cls, "alloc"), "initWithContentRect:styleMask:backing:defer:", 15, 2, 0,
                 fargs=(200.0, 200.0, max(frame[2], 100.0), max(frame[3], 60.0)))
    R.send(win, "setContentViewController:", vc)
    R.ret(win)


# ======================================================================= launching

def load_main_storyboard(R: Runtime, name: str, app: int) -> bool:
    """NSApplicationMain with NSMainStoryboardFile: the menu bar, then the initial controller."""
    path = find_storyboard(R, name)
    if path is None:
        sys.stderr.write(f"[storyboard] {name}.storyboardc not found\n")
        return False
    sb = new_storyboard(R, path)
    R.data_cells["main_storyboard"] = sb
    st = _sb(R, sb)
    menu = st.info.get("NSStoryboardMainMenu")
    if menu and (path / f"{st.nibs.get(menu, menu)}.nib").exists():
        load_nib_at(R, path / f"{st.nibs.get(menu, menu)}.nib", app, {"NSStoryboardPlaceholder": sb})
    ident = st.entry_point
    if ident:
        controller = instantiate(R, sb, ident)
        if controller and R.is_kind(controller, "NSWindowController"):
            R.send(controller, "showWindow:", 0)
        elif controller and R.is_kind(controller, "NSViewController"):
            win = R.send(R.host("NSWindow").addr, "windowWithContentViewController:", controller)
            R.send(win, "makeKeyAndOrderFront:", 0)
    return True
