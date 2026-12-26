"""ScreenCaptureKit: pictures and films of other programs' windows. Nobody may take them here: programs hear that the user said no."""

from __future__ import annotations

from .dispatch import later
from .foundation import fill_error, new_string
from .foundation_collections import _cls_new, _new, new_dictionary
from .objc import Runtime, call_block, host_class

for _name in ("SCShareableContent", "SCContentFilter", "SCStreamConfiguration", "SCStream", "SCScreenshotManager", "SCScreenshotConfiguration", "SCWindow",
              "SCDisplay", "SCRunningApplication", "SCContentSharingPicker", "SCContentSharingPickerConfiguration", "SCRecordingOutput",
              "SCRecordingOutputConfiguration"):
    host_class(_name, "NSObject")
DOMAIN, DECLINED = "com.apple.ScreenCaptureKit.SCStreamErrorDomain", -3801              # SCStreamErrorUserDeclined


def _error(R: Runtime) -> int:
    text = "The user declined TCCs for application, window, display capture"
    info = new_dictionary(R, [(new_string(R, "NSLocalizedDescription"), new_string(R, text))])
    return fill_error(R, R.alloc(R.host("NSError")), new_string(R, DOMAIN), DECLINED, info)


def _no(R: Runtime, block: int, *before: int) -> None:
    if block:
        block = R.send(block, "copy")
        later(R, 0.0, lambda: (call_block(R, block, *before, _error(R)), R.send(block, "release")))


@_cls_new("SCShareableContent", "getShareableContentWithCompletionHandler:", "getCurrentProcessShareableContentWithCompletionHandler:",
          "getShareableContentExcludingDesktopWindows:onScreenWindowsOnly:completionHandler:",
          "getShareableContentExcludingDesktopWindows:onScreenWindowsOnlyBelowWindow:completionHandler:",
          "getShareableContentExcludingDesktopWindows:onScreenWindowsOnlyAboveWindow:completionHandler:")
def _content(R, cls, sel):
    _no(R, R.x(1 + sel.count(":")), 0)


@_cls_new("SCScreenshotManager", "captureImageWithFilter:configuration:completionHandler:", "captureSampleBufferWithFilter:configuration:completionHandler:",
          "captureImageInRect:completionHandler:", "captureScreenshotWithFilter:configuration:completionHandler:",
          "captureScreenshotWithRect:configuration:completionHandler:")
def _picture(R, cls, sel):
    _no(R, R.x({"captureImageInRect:completionHandler:": 2, "captureScreenshotWithRect:configuration:completionHandler:": 3}.get(sel, 4)), 0)


@_new("SCStream", "initWithFilter:configuration:delegate:", "initWithFilter:configuration:")
@_new("SCContentFilter", "initWithDesktopIndependentWindow:", "initWithDisplay:excludingWindows:", "initWithDisplay:includingWindows:",
      "initWithDisplay:excludingApplications:exceptingWindows:", "initWithDisplay:includingApplications:exceptingWindows:")
def _made(R, obj, sel):
    R.ret(obj)


@_new("SCStream", "startCaptureWithCompletionHandler:", "stopCaptureWithCompletionHandler:", "updateContentFilter:completionHandler:",
      "updateConfiguration:completionHandler:")
def _start(R, obj, sel):
    _no(R, R.x(1 + sel.count(":")))


@_new("SCStream", "addStreamOutput:type:sampleHandlerQueue:error:", "removeStreamOutput:type:error:", "addRecordingOutput:error:", "removeRecordingOutput:error:")
def _output(R, obj, sel):
    cell = R.x(1 + sel.count(":"))
    if cell:
        R.m.put_u64(cell, _error(R))
    R.ret(0)


@_cls_new("SCContentSharingPicker", "sharedPicker")
def _picker(R, cls, sel):
    R.ret(R.data_cells.get("sharing-picker") or R.data_cells.setdefault("sharing-picker", R.alloc(R.by_addr[cls])))


@_new("SCContentSharingPicker", "addObserver:", "removeObserver:", "present", "presentPickerUsingContentStyle:", "presentPickerForStream:")
def _nothing(R, obj, sel):
    pass
