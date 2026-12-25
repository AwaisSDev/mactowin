"""Write Tally's compiled storyboard (Main.storyboardc) the way Xcode's ibtool lays one out.

Interface Builder only runs on macOS, so the test app's storyboard is produced with maclayer's own
NIBArchive encoder. The object graph follows what ibtool emits for real apps (checked against the
compiled storyboards and nibs of shipping apps): class swappers for the program's classes, external
placeholders between scenes, NSWindowTemplate, archived cells and constraints.

    python3 make_storyboard.py Tally.app/Contents/Resources/Base.lproj/Main.storyboardc
"""

import importlib.util
import plistlib
import sys
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "nibarchive", Path(__file__).resolve().parents[4] / "maclayer" / "macrun" / "nibarchive.py")
nibarchive = importlib.util.module_from_spec(_spec)
sys.modules["nibarchive"] = nibarchive
_spec.loader.exec_module(nibarchive)
NibBuilder = nibarchive.NibBuilder

TOP, BOTTOM, LEADING, TRAILING, CENTER_Y = 3, 4, 5, 6, 10


def font(b, size, bold=False):
    return b.add("NSFont", NSName=".AppleSystemUIFontBold" if bold else ".AppleSystemUIFont", NSSize=float(size),
                 NSfFlags=1044)


def outlet(b, source, dest, label):
    return b.add("NSNibOutletConnector", NSSource=source, NSDestination=dest, NSLabel=label)


def action(b, source, dest, label):
    return b.add("NSNibControlConnector", NSSource=source, NSDestination=dest, NSLabel=label)


def constraint(b, first, a1, second, a2, constant):
    return b.add("NSLayoutConstraint", NSFirstItem=first, NSFirstAttribute=a1, NSFirstAttributeV2=a1,
                 NSSecondItem=second, NSSecondAttribute=a2, NSSecondAttributeV2=a2, NSConstant=float(constant),
                 NSConstantV2=float(constant), NSShouldBeArchived=True)


def main_menu_nib():
    b = NibBuilder()
    owner = b.add("NSCustomObject", NSClassName="NSObject")
    first_responder = b.add("NSCustomObject", NSClassName="FirstResponder")
    app = b.add("NSCustomObject", NSClassName="NSApplication")
    delegate = b.add("NSClassSwapper", NSClassName="AppDelegate", NSOriginalClassName="NSObject",
                     NSInitializeWithInit=True)
    quit_item = b.add("NSMenuItem", NSTitle="Quit Tally", NSKeyEquiv="q", NSKeyEquivModMask=1048576)
    app_menu = b.add("NSMenu", NSTitle="Tally", NSMenuItems=[quit_item], NSName="_NSAppleMenu")
    add_item = b.add("NSMenuItem", NSTitle="Add Item", NSKeyEquiv="n", NSKeyEquivModMask=1048576)
    items_menu = b.add("NSMenu", NSTitle="Items", NSMenuItems=[add_item])
    bar_app = b.add("NSMenuItem", NSTitle="Tally", NSSubmenu=app_menu)
    bar_items = b.add("NSMenuItem", NSTitle="Items", NSSubmenu=items_menu)
    menubar = b.add("NSMenu", NSTitle="Main Menu", NSMenuItems=[bar_app, bar_items], NSName="_NSMainMenu")
    b.set(app, IBMainMenu=menubar)
    storyboard = b.add("NSNibExternalObjectPlaceholder", NSExternalObjectPlaceholderIdentifier="NSStoryboardPlaceholder")
    conns = [outlet(b, app, delegate, "delegate"),
             action(b, quit_item, app, "terminate:"),
             action(b, add_item, first_responder, "addItem:")]     # nil target: the responder chain
    return b.finish(owner, [first_responder, app, delegate, menubar, storyboard], conns)


def window_controller_nib():
    b = NibBuilder()
    owner = b.add("NSCustomObject", NSClassName="NSObject")
    storyboard = b.add("NSNibExternalObjectPlaceholder", NSExternalObjectPlaceholderIdentifier="NSStoryboardPlaceholder")
    placeholder_view = b.add("NSView", NSFrameSize="{420, 300}", NSvFlags=256)
    window = b.add("NSWindowTemplate", NSWindowRect="{{196, 240}, {420, 300}}", NSWindowStyleMask=15,
                   NSWindowBacking=2, NSWindowTitle="Tally", NSWindowClass="NSWindow", NSWindowView=placeholder_view,
                   NSWTFlags=1886912512, NSWindowIsRestorable=True)
    content = b.add("NSClassSwapper", NSClassName="ViewController", NSOriginalClassName="NSViewController",
                    NSNibName="XfG-lQ-9wD-view-m2S-Jp-Qdl", NSStoryboardIdentifier="", NSExternalObjectsTableForViewLoading={})
    controller = b.add("NSClassSwapper", NSClassName="NSWindowController", NSOriginalClassName="IBNSWindowController",
                       IBWindowTemplate=window, IBWindowTemplateContentViewController=content,
                       explicitStoryboardIdentifier="MainWindow", showSeguePresentationStyle=0)
    conns = [outlet(b, owner, controller, "sceneController"),
             outlet(b, controller, storyboard, "storyboard"),
             outlet(b, controller, window, "window"),
             outlet(b, content, storyboard, "storyboard"),
             outlet(b, window, controller, "delegate")]
    return b.finish(owner, [storyboard, controller], conns)


def view_nib():
    b = NibBuilder()
    owner = b.add("NSCustomObject", NSClassName="NSObject")            # the ViewController
    app = b.add("NSCustomObject", NSClassName="NSApplication")
    view = b.add("NSView", NSFrameSize="{420, 300}", NSvFlags=274)
    heading_cell = b.add("NSTextFieldCell", NSContents="No items yet", NSSupport=font(b, 18, bold=True),
                         NSCellFlags=68157504, NSCellFlags2=272630784)
    heading = b.add("NSTextField", NSFrame="{{22, 254}, {200, 26}}", NSSuperview=view, NSvFlags=268,
                    NSCell=heading_cell, NSEnabled=True, NSDoNotTranslateAutoresizingMask=True,
                    NSHuggingPriority="{251, 750}")
    button_cell = b.add("NSButtonCell", NSContents="Add item", NSSupport=font(b, 13), NSBezelStyle=1,
                        NSButtonFlags=-2038284288, NSButtonFlags2=129, NSKeyEquivalent="")
    button = b.add("NSButton", NSFrame="{{18, 210}, {96, 32}}", NSSuperview=view, NSvFlags=268, NSCell=button_cell,
                   NSEnabled=True, NSDoNotTranslateAutoresizingMask=True)
    oldest = b.add("NSMenuItem", NSTitle="Newest last", NSKeyEquiv="", NSState=1)
    newest = b.add("NSMenuItem", NSTitle="Newest first", NSKeyEquiv="", NSTag=1)
    order_menu = b.add("NSMenu", NSTitle="OtherViews", NSMenuItems=[oldest, newest])
    popup_cell = b.add("NSPopUpButtonCell", NSContents="Newest last", NSSupport=font(b, 13), NSMenu=order_menu,
                       NSMenuItem=oldest, NSBezelStyle=1, NSButtonFlags=-2076049856, NSButtonFlags2=129,
                       NSPreferredEdge=1, NSUsesItemFromMenu=True, NSAltersState=True, NSArrowPosition=2)
    popup = b.add("NSPopUpButton", NSFrame="{{126, 213}, {130, 25}}", NSSuperview=view, NSvFlags=268,
                  NSCell=popup_cell, NSEnabled=True, NSDoNotTranslateAutoresizingMask=True)
    b.set(view, NSSubviews=[heading, button, popup],
          NSViewConstraints=[constraint(b, heading, TOP, view, TOP, 20),
                             constraint(b, heading, LEADING, view, LEADING, 24),
                             constraint(b, button, TOP, heading, BOTTOM, 12),
                             constraint(b, button, LEADING, heading, LEADING, 0),
                             constraint(b, popup, LEADING, button, TRAILING, 12),
                             constraint(b, popup, CENTER_Y, button, CENTER_Y, 0)])
    conns = [outlet(b, owner, view, "view"),
             outlet(b, owner, heading, "heading"),
             action(b, button, owner, "addItem:"),
             action(b, popup, owner, "orderChanged:")]
    return b.finish(owner, [app, view], conns)


def main(dest: str) -> None:
    out = Path(dest)
    out.mkdir(parents=True, exist_ok=True)
    (out / "MainMenu.nib").write_bytes(main_menu_nib())
    (out / "MainWindow.nib").write_bytes(window_controller_nib())
    (out / "XfG-lQ-9wD-view-m2S-Jp-Qdl.nib").write_bytes(view_nib())
    with open(out / "Info.plist", "wb") as f:
        plistlib.dump({"NSStoryboardMainMenu": "MainMenu",
                       "NSStoryboardDesignatedEntryPointIdentifier": "MainWindow",
                       "NSViewControllerIdentifiersToNibNames": {"MainMenu": "MainMenu", "MainWindow": "MainWindow"},
                       "NSStoryboardVersion": 1}, f, fmt=plistlib.FMT_BINARY)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "Tally.app/Contents/Resources/Base.lproj/Main.storyboardc")
