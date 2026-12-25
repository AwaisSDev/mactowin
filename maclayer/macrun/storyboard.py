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
from .objc import Runtime, classmethod_, host_class, method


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
    elsewhere = (st.info.get("NSViewControllerIdentifiersToExternalStoryboardReferences") or {}).get(identifier)
    if elsewhere:                                             # a scene of another storyboard
        path = find_storyboard(R, elsewhere.get("NSReferencedStoryboardName", ""))
        if path is None:
            return 0
        other = new_storyboard(R, path)
        wanted = elsewhere.get("NSReferencedControllerIdentifier") or _sb(R, other).entry_point
        return instantiate(R, other, wanted) if wanted else 0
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
    _own_segues(R, obj, st)
    R.ret(obj)


def _own_segues(R: Runtime, obj: int, st) -> None:
    held = st.arch.get("NSStoryboardSegueTemplates")
    if held is not None:
        templates = [t for t in st.loader.items(held) if t]
        R.state[("segue-templates", obj)] = templates
        for t in templates:
            if ("segue", t) in R.state:
                R.state[("segue", t)]["source"] = obj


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
        for key, val in (R.state.get(d) or {}).values():
            externals[py_str(R, key)] = val
    vc["externals"] = externals
    _own_segues(R, obj, st)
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
        x, y, ow, oh = w.frame
        size = R.state.get(("preferred-size", vc)) or view_state(R, v).frame[2:]
        if size[0] >= 1 and size[1] >= 1:                     # the window takes the view's size
            w.frame = (x, y + oh - size[1], size[0], size[1])
        R.send(obj, "setContentView:", v)
        if w.native is not None:
            from .appkit import gui

            gui(R).update_window(w)
    title = _vc(R, vc).get("title")
    if title:
        R.send(obj, "setTitle:", new_string(R, title))
    if R.is_kind(vc, "NSTabViewController"):
        from .appkit_containers import tabs_in_toolbar

        tabs_in_toolbar(R, vc, obj)


@method("NSWindowController", "setContentViewController:")
def _wc_set_cvc(R, obj, sel):
    wc = _wc(R, obj)
    wc["content_vc"] = R.x(2)
    if wc.get("window"):                                      # (else once its nib has given it one)
        R.send(wc["window"], "setContentViewController:", wc["content_vc"])


@method("NSWindowController", "contentViewController")
def _wc_cvc(R, obj, sel):
    wc = _wc(R, obj)
    held = R.state.get(("content-vc", wc["window"]), 0) if wc.get("window") else 0
    R.ret(held or wc.get("content_vc") or 0)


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

    size = view_state(R, v).frame[2:] if v else (480.0, 270.0)
    if min(size) <= 0:                                        # (a view that only says how large it would like to be)
        size = R.send(vc, "preferredContentSize", full=True)[2][:2]
        if min(size) <= 0:
            size = R.send(v, "fittingSize", full=True)[2][:2]
    win = R.send(R.send(cls, "alloc"), "initWithContentRect:styleMask:backing:defer:", 15, 2, 0,
                 fargs=(200.0, 200.0, max(size[0], 100.0), max(size[1], 60.0)))
    R.send(win, "setContentViewController:", vc)
    R.ret(win)


# ======================================================================= segues

for _kind in ("Show", "Modal", "Sheet", "Popover", "Embed", "Custom"):
    host_class(f"NSStoryboard{_kind}SegueTemplate", "NSObject")

    @method(f"NSStoryboard{_kind}SegueTemplate", "initWithCoder:")
    def _segue_coder(R, obj, sel, _k=_kind):
        st = _arch(R, R.x(2))
        a, load = st.arch, st.loader

        def text(key):
            return load.text(a.get(key)) if isinstance(a.get(key), ObjectRef) else ""
        externals = getattr(load, "externals", None) or {}
        R.state[("segue", obj)] = {
            "kind": _k, "identifier": text("NSIdentifier"), "to": text("NSDestinationControllerIdentifier"),
            "class": text("NSStoryboardSegueClassName"), "storyboard": externals.get("NSStoryboardPlaceholder", 0),
            "edge": int(a.get("NSPreferredEdge") or 1), "behavior": int(a.get("NSPopoverBehavior") or 1),
            "anchor": load.value(a.get("NSAnchorView")) if isinstance(a.get("NSAnchorView"), ObjectRef) else 0,
            "source": 0, "made": 0}
        R.ret(obj)

    @method(f"NSStoryboard{_kind}SegueTemplate", "perform:")
    def _segue_perform(R, obj, sel):
        perform_segue(R, obj, R.x(2))

host_class("NSStoryboardSegue", "NSObject")


def _segue_source(R: Runtime, sender: int) -> int:
    """The controller whose scene the sender is in."""
    from .appkit import view as view_state

    cur = sender if sender and R.is_kind(sender, "NSView") else 0
    while cur:
        owner = R.data_cells.get(("controller-of", cur), 0)
        if owner:
            return owner
        cur = view_state(R, cur).superview or 0
    return 0


def perform_segue(R: Runtime, template: int, sender: int, source: int = 0) -> None:
    from .appkit import view as view_state

    t = R.state[("segue", template)]
    source = source or t["source"] or _segue_source(R, sender)
    name = new_string(R, t["identifier"]) if t["identifier"] else 0
    if source and R.responds(source, "shouldPerformSegueWithIdentifier:sender:") and \
            not R.send(source, "shouldPerformSegueWithIdentifier:sender:", name, sender) & 0xFF:
        return
    to = t["made"]                                            # a window that is there already comes to the front
    if not to or t["kind"] != "Show" or not R.is_kind(to, "NSWindowController"):
        to = instantiate(R, t["storyboard"], t["to"]) if t["storyboard"] else 0
    if not to:
        return
    t["made"] = to
    cls = R.by_name.get(t["class"]) if t["class"] else None
    segue = R.send(R.send(cls.addr if cls else R.host("NSStoryboardSegue").addr, "alloc"),
                   "initWithIdentifier:source:destination:", name, source, to)
    if source and R.responds(source, "prepareForSegue:sender:"):
        R.send(source, "prepareForSegue:sender:", segue, sender)
    if cls is not None:
        return R.send(segue, "perform")
    if R.is_kind(to, "NSWindowController"):
        R.send(to, "showWindow:", sender)
        if t["kind"] == "Modal":
            app = R.send(R.host("NSApplication").addr, "sharedApplication")
            R.send(app, "runModalForWindow:", R.send(to, "window"))
        return
    if t["kind"] == "Sheet" and source:
        return R.send(source, "presentViewControllerAsSheet:", to)
    if t["kind"] == "Popover" and source:
        anchor = t["anchor"] or (sender if sender and R.is_kind(sender, "NSView") else 0)
        if anchor:
            return R.send(source, "presentViewController:asPopoverRelativeToRect:ofView:preferredEdge:behavior:", to, anchor,
                          t["edge"], t["behavior"], fargs=(0.0, 0.0, *view_state(R, anchor).frame[2:]))
    if t["kind"] == "Modal" and source:
        return R.send(source, "presentViewControllerAsModalWindow:", to)
    win = R.send(R.host("NSWindow").addr, "windowWithContentViewController:", to)
    R.send(win, "makeKeyAndOrderFront:", sender)


@method("NSStoryboardSegue", "initWithIdentifier:source:destination:")
def _segue_init(R, obj, sel):
    R.state[("segue-parts", obj)] = (R.x(2), R.x(3), R.x(4))
    R.ret(obj)


@method("NSStoryboardSegue", "identifier", "sourceController", "destinationController")
def _segue_parts(R, obj, sel):
    R.ret(R.state[("segue-parts", obj)][("identifier", "sourceController", "destinationController").index(sel)])


@method("NSStoryboardSegue", "perform")
def _segue_default(R, obj, sel):
    pass


@method("NSViewController", "prepareForSegue:sender:")
@method("NSWindowController", "prepareForSegue:sender:")
def _prepare(R, obj, sel):
    pass


@method("NSViewController", "shouldPerformSegueWithIdentifier:sender:")
@method("NSWindowController", "shouldPerformSegueWithIdentifier:sender:")
def _should_perform(R, obj, sel):
    R.ret(1)


@method("NSViewController", "performSegueWithIdentifier:sender:")
@method("NSWindowController", "performSegueWithIdentifier:sender:")
def _perform_named(R, obj, sel):
    wanted, sender = py_str(R, R.x(2)) if R.x(2) else "", R.x(3)
    for template in R.state.get(("segue-templates", obj), []):
        if R.state.get(("segue", template), {}).get("identifier") == wanted:
            return perform_segue(R, template, sender, obj)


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
