"""AVFoundation's players. There is no decoder for video here: a recording is known by its address, and loading what is in it ends with the
error macOS gives for a format it cannot read. Programs see that in the item's status and show what they show then."""

from __future__ import annotations

from .appkit_extras import bag_value
from .dispatch import later
from .foundation import fill_error, from_python, new_array, new_string
from .foundation_extras import SCALARS_OF
from .foundation_collections import _cls_new, _new
from .objc import KNOWN_STRING_CONSTANTS, Runtime, call_block, host_class
from .pixelbuffers import Time, give_time

for _name, _super in (("AVAsset", "NSObject"), ("AVURLAsset", "AVAsset"), ("AVComposition", "AVAsset"), ("AVMutableComposition", "AVComposition"),
                      ("AVAssetTrack", "NSObject"), ("AVMetadataItem", "NSObject"), ("AVPlayerItem", "NSObject"), ("AVPlayer", "NSObject"),
                      ("AVQueuePlayer", "AVPlayer"), ("AVPlayerLooper", "NSObject"), ("AVPlayerLayer", "CALayer"), ("AVPlayerView", "NSView"),
                      ("AVAssetReader", "NSObject"), ("AVAssetReaderOutput", "NSObject"), ("AVAssetReaderTrackOutput", "AVAssetReaderOutput"),
                      ("AVAssetWriter", "NSObject"), ("AVAssetWriterInput", "NSObject"), ("AVAssetWriterInputPixelBufferAdaptor", "NSObject"),
                      ("AVAssetImageGenerator", "NSObject"), ("AVCaptureDevice", "NSObject"), ("AVCaptureDeviceDiscoverySession", "NSObject"),
                      ("AVCaptureInput", "NSObject"), ("AVCaptureDeviceInput", "AVCaptureInput"), ("AVCaptureOutput", "NSObject"),
                      ("AVCaptureVideoDataOutput", "AVCaptureOutput"), ("AVCaptureAudioDataOutput", "AVCaptureOutput"),
                      ("AVCapturePhotoOutput", "AVCaptureOutput"), ("AVCaptureSession", "NSObject"), ("AVCaptureVideoPreviewLayer", "CALayer")):
    host_class(_name, _super)
KNOWN_STRING_CONSTANTS.update({"_AVFoundationErrorDomain": "AVFoundationErrorDomain", "_AVLayerVideoGravityResizeAspect": "AVLayerVideoGravityResizeAspect",
                               "_AVMediaTypeVideo": "vide", "_AVMediaTypeAudio": "soun", "_AVMediaTypeText": "text", "_AVFileTypeMPEG4": "public.mpeg-4",
                               "_AVFileTypeQuickTimeMovie": "com.apple.quicktime-movie"})
UNREADABLE = -11828                                       # AVErrorFileFormatNotRecognized
LOADED, FAILED = 2, 3


def _error(R: Runtime) -> int:
    if "video-error" not in R.data_cells:
        err = R.alloc(R.host("NSError"))
        R.data_cells["video-error"] = fill_error(R, err, new_string(R, "AVFoundationErrorDomain"), UNREADABLE,
                                                 from_python(R, {"NSLocalizedDescription": "This media format is not supported."}))
    return R.data_cells["video-error"]


def _bag(R: Runtime, obj: int) -> dict:
    return R.state.setdefault(("props", obj), {})


def _change(R: Runtime, obj: int, key: str, value: int) -> None:
    """Set something a program may watch."""
    text = new_string(R, key)
    R.send(obj, "willChangeValueForKey:", text)
    _bag(R, obj)[key] = (value, 0.0)
    R.send(obj, "didChangeValueForKey:", text)


def _give_time(R: Runtime, t: Time) -> None:
    give_time(R.m.libc, t)


def kept(cls: str, **defaults) -> None:
    """Properties of a class that keep what they are given: name=default, a number or "@" for an object."""
    for name, default in defaults.items():
        if default != "@":
            SCALARS_OF[(cls, name)] = "q"

        def read(R, obj, sel, k=name, d=default):
            R.ret(bag_value(R, obj, k, 0 if d == "@" else int(d)))

        def write(R, obj, sel, k=name, d=default):
            v = R.x(2)
            _bag(R, obj)[k] = ((R.send(v, "retain") if v else 0) if d == "@" else v, 0.0)
        _new(cls, name, "is" + name[0].upper() + name[1:])(read)
        _new(cls, f"set{name[0].upper()}{name[1:]}:")(write)


def kept_float(cls: str, **defaults) -> None:
    for name, default in defaults.items():
        SCALARS_OF[(cls, name)] = "f"

        def read(R, obj, sel, k=name, d=default):
            R.ret_f(_bag(R, obj).get(k, (0, d))[1])

        def write(R, obj, sel, k=name):
            _bag(R, obj)[k] = (0, R.f(0))
        _new(cls, name)(read)
        _new(cls, f"set{name[0].upper()}{name[1:]}:")(write)


SCALARS_OF.update({(c, name): t for c, names in {
    "AVPlayer": {"status": "q", "timeControlStatus": "q", "rate": "f"}, "AVPlayerLooper": {"status": "q", "loopCount": "q"},
    "AVPlayerItem": {"status": "q", "playbackLikelyToKeepUp": "B", "isPlaybackLikelyToKeepUp": "B", "isPlaybackBufferEmpty": "B",
                     "isPlaybackBufferFull": "B"},
    "AVPlayerLayer": {"isReadyForDisplay": "B", "readyForDisplay": "B"},
}.items() for name, t in names.items()})


# ======================================================================= recordings

@_cls_new("AVAsset", "assetWithURL:")
def _asset(R, cls, sel):
    R.ret(R.send(R.send(R.host("AVURLAsset").addr, "alloc"), "initWithURL:options:", R.x(2), 0))


@_cls_new("AVURLAsset", "URLAssetWithURL:options:", "assetWithURL:")
def _url_asset(R, cls, sel):
    R.ret(R.send(R.send(cls, "alloc"), "initWithURL:options:", R.x(2), 0))


@_new("AVURLAsset", "initWithURL:options:")
def _asset_init(R, obj, sel):
    _bag(R, obj)["URL"] = (R.send(R.x(2), "retain") if R.x(2) else 0, 0.0)
    R.ret(obj)


@_new("AVURLAsset", "URL")
def _asset_url(R, obj, sel):
    R.ret(bag_value(R, obj, "URL"))


@_new("AVAsset", "tracks", "metadata", "commonMetadata", "availableMediaCharacteristicsWithMediaSelectionOptions", "availableChapterLocales",
      "tracksWithMediaType:", "tracksWithMediaCharacteristic:", "metadataForFormat:", "availableMetadataFormats")
def _nothing_in_it(R, obj, sel):
    R.ret(new_array(R, []))


@_new("AVAsset", "isPlayable", "playable", "isReadable", "isExportable", "isComposable", "hasProtectedContent", "providesPreciseDurationAndTiming")
def _not_playable(R, obj, sel):
    R.ret(0)


@_new("AVAsset", "statusOfValueForKey:error:")
@_new("AVAssetTrack", "statusOfValueForKey:error:")
def _status_of(R, obj, sel):
    if R.x(3):
        R.m.put_u64(R.x(3), _error(R))
    R.ret(FAILED)


@_new("AVAsset", "loadValuesAsynchronouslyForKeys:completionHandler:")
@_new("AVAssetTrack", "loadValuesAsynchronouslyForKeys:completionHandler:")
def _load(R, obj, sel):
    if R.x(3):
        block = R.send(R.x(3), "copy")
        later(R, 0.0, lambda: call_block(R, block))


@_new("AVAsset", "loadTracksWithMediaType:completionHandler:", "loadTracksWithMediaCharacteristic:completionHandler:",
      "loadMediaSelectionGroupForMediaCharacteristic:completionHandler:")
def _load_one(R, obj, sel):
    block = R.send(R.x(3), "copy")
    later(R, 0.0, lambda: call_block(R, block, 0, _error(R)))


@_new("AVAsset", "cancelLoading")
def _cancel(R, obj, sel):
    pass


@_new("AVAsset", "duration")
def _asset_duration(R, obj, sel):
    _give_time(R, Time(0, 0, 17))                         # (indefinite)


# ======================================================================= players

@_cls_new("AVPlayerItem", "playerItemWithURL:", "playerItemWithAsset:", "playerItemWithAsset:automaticallyLoadedAssetKeys:")
def _item(R, cls, sel):
    asset = R.send(R.host("AVURLAsset").addr, "URLAssetWithURL:options:", R.x(2), 0) if "URL" in sel else R.x(2)
    R.ret(R.send(R.send(cls, "alloc"), "initWithAsset:", asset))


@_new("AVPlayerItem", "initWithURL:", "initWithAsset:", "initWithAsset:automaticallyLoadedAssetKeys:")
def _item_init(R, obj, sel):
    asset = R.send(R.host("AVURLAsset").addr, "URLAssetWithURL:options:", R.x(2), 0) if "URL" in sel else R.x(2)
    _bag(R, obj)["asset"] = (R.send(asset, "retain") if asset else 0, 0.0)
    R.ret(obj)


kept("AVPlayerItem", status=0, asset="@", error="@", playbackLikelyToKeepUp=0, playbackBufferEmpty=1, playbackBufferFull=0, audioTimePitchAlgorithm="@",
     canUseNetworkResourcesForLiveStreamingWhilePaused=0)


@_new("AVPlayerItem", "copy", "copyWithZone:")
def _item_copy(R, obj, sel):
    R.ret(R.send(R.send(R.host("AVPlayerItem").addr, "alloc"), "initWithAsset:", bag_value(R, obj, "asset")))


@_new("AVPlayerItem", "duration", "currentTime", "forwardPlaybackEndTime", "reversePlaybackEndTime")
@_new("AVPlayer", "currentTime")
def _no_time(R, obj, sel):
    _give_time(R, Time(0, 1, 1) if sel == "currentTime" else Time(0, 0, 17))


@_new("AVPlayerItem", "presentationSize")
def _no_size(R, obj, sel):
    R.ret_d(0.0, 0.0)


@_new("AVPlayerItem", "loadedTimeRanges", "seekableTimeRanges", "tracks", "outputs")
def _no_ranges(R, obj, sel):
    R.ret(new_array(R, []))


@_new("AVPlayerItem", "addOutput:", "removeOutput:", "cancelPendingSeeks", "selectMediaOption:inMediaSelectionGroup:")
def _item_nothing(R, obj, sel):
    pass


@_new("AVPlayerItem", "currentMediaSelection", "selectedMediaOptionInMediaSelectionGroup:")
def _no_selection(R, obj, sel):
    R.ret(0)


@_cls_new("AVPlayer", "playerWithURL:", "playerWithPlayerItem:")
def _player(R, cls, sel):
    R.ret(R.send(R.send(cls, "alloc"), "initWithURL:" if "URL" in sel else "initWithPlayerItem:", R.x(2)))


@_cls_new("AVQueuePlayer", "queuePlayerWithItems:")
def _queue_player(R, cls, sel):
    R.ret(R.send(R.send(cls, "alloc"), "initWithItems:", R.x(2)))


@_new("AVPlayer", "initWithURL:", "initWithPlayerItem:")
@_new("AVQueuePlayer", "initWithItems:")
def _player_init(R, obj, sel):
    item = R.x(2)
    if sel == "initWithURL:":
        item = R.send(R.host("AVPlayerItem").addr, "playerItemWithURL:", item)
    elif sel == "initWithItems:":
        items = [R.send(item, "objectAtIndex:", i) for i in range(R.send(item, "count"))] if item else []
        R.state[("queue", obj)] = [R.send(i, "retain") for i in items]
        item = items[0] if items else 0
    _take(R, obj, item)
    R.ret(obj)


def _take(R: Runtime, obj: int, item: int) -> None:
    """An item to play: it is soon known that it cannot be."""
    _change(R, obj, "currentItem", R.send(item, "retain") if item else 0)
    if item:
        def fail():
            if not bag_value(R, item, "status"):
                _bag(R, item)["error"] = (_error(R), 0.0)
                _change(R, item, "status", 2)             # AVPlayerItemStatusFailed
        later(R, 0.0, fail)


kept("AVPlayer", muted=0, allowsExternalPlayback=1, actionAtItemEnd=1, automaticallyWaitsToMinimizeStalling=1, preventsDisplaySleepDuringVideoPlayback=1,
     appliesMediaSelectionCriteriaAutomatically=1, audioOutputDeviceUniqueID="@", currentItem="@", audiovisualBackgroundPlaybackPolicy=1, error="@")
kept_float("AVPlayer", volume=1.0, defaultRate=1.0)


@_new("AVPlayer", "status")
def _player_status(R, obj, sel):
    R.ret(1)


@_new("AVPlayer", "timeControlStatus")
def _time_control(R, obj, sel):
    R.ret(0)                                              # paused


@_new("AVPlayer", "reasonForWaitingToPlay")
def _no_reason(R, obj, sel):
    R.ret(0)


@_new("AVPlayer", "rate")
def _rate(R, obj, sel):
    R.ret_f(0.0)


@_new("AVPlayer", "play", "pause", "setRate:", "playImmediatelyAtRate:", "cancelPendingPrerolls", "seekToTime:",
      "seekToTime:toleranceBefore:toleranceAfter:", "removeTimeObserver:", "seekToDate:")
def _player_nothing(R, obj, sel):
    pass


@_new("AVPlayer", "seekToTime:completionHandler:", "seekToTime:toleranceBefore:toleranceAfter:completionHandler:")
@_new("AVPlayerItem", "seekToTime:completionHandler:", "seekToTime:toleranceBefore:toleranceAfter:completionHandler:")
def _seek(R, obj, sel):
    block = R.x(5 if "tolerance" in sel else 3)
    if block:
        block = R.send(block, "copy")
        later(R, 0.0, lambda: call_block(R, block, 0))


@_new("AVPlayer", "addPeriodicTimeObserverForInterval:queue:usingBlock:", "addBoundaryTimeObserverForTimes:queue:usingBlock:")
def _observer(R, obj, sel):
    R.ret(R.send(R.host("NSObject").addr, "new"))


@_new("AVPlayer", "replaceCurrentItemWithPlayerItem:")
def _replace(R, obj, sel):
    _take(R, obj, R.x(2))


@_new("AVQueuePlayer", "items")
def _queue_items(R, obj, sel):
    R.ret(new_array(R, R.state.get(("queue", obj), [])))


@_new("AVQueuePlayer", "insertItem:afterItem:", "removeItem:", "removeAllItems", "advanceToNextItem", "canInsertItem:afterItem:")
def _queue_change(R, obj, sel):
    items = R.state.setdefault(("queue", obj), [])
    if sel.startswith("canInsert"):
        return R.ret(1)
    if sel.startswith("insert"):
        after = R.x(3)
        items.insert(items.index(after) + 1 if after in items else len(items), R.send(R.x(2), "retain"))
        if len(items) == 1:
            _take(R, obj, items[0])
    elif sel == "removeAllItems":
        items.clear()
        _take(R, obj, 0)
    elif sel == "removeItem:":
        if R.x(2) in items:
            items.remove(R.x(2))
    elif items:
        items.pop(0)
        _take(R, obj, items[0] if items else 0)


@_cls_new("AVPlayerLooper", "playerLooperWithPlayer:templateItem:", "playerLooperWithPlayer:templateItem:timeRange:")
def _looper(R, cls, sel):
    R.ret(R.send(R.send(cls, "alloc"), "initWithPlayer:templateItem:timeRange:", R.x(2), R.x(3)))


@_new("AVPlayerLooper", "initWithPlayer:templateItem:timeRange:", "initWithPlayer:templateItem:timeRange:existingItemsOrdering:")
def _looper_init(R, obj, sel):
    player, item = R.x(2), R.x(3)
    if player and item:
        R.send(player, "insertItem:afterItem:", item, 0)
    R.ret(obj)


@_new("AVPlayerLooper", "status", "loopCount", "error", "disableLooping")
def _looper_status(R, obj, sel):
    R.ret({"status": 1}.get(sel, 0))


@_new("AVPlayerLooper", "loopingPlayerItems")
def _looper_items(R, obj, sel):
    R.ret(new_array(R, []))


kept("AVPlayerLayer", player="@", videoGravity="@", pixelBufferAttributes="@")
kept("AVPlayerView", player="@", videoGravity="@", controlsStyle=1, showsFullScreenToggleButton=0, showsSharingServiceButton=0, showsFrameSteppingButtons=0,
     allowsPictureInPicturePlayback=0, updatesNowPlayingInfoCenter=1, delegate="@", allowsVideoFrameAnalysis=0)


@_cls_new("AVPlayerLayer", "playerLayerWithPlayer:")
def _player_layer(R, cls, sel):
    player = R.x(2)
    obj = R.send(R.send(cls, "alloc"), "init")
    _bag(R, obj)["player"] = (R.send(player, "retain") if player else 0, 0.0)
    R.ret(obj)


@_new("AVPlayerLayer", "isReadyForDisplay", "readyForDisplay")
@_new("AVPlayerView", "isReadyForDisplay", "readyForDisplay")
def _not_ready(R, obj, sel):
    R.ret(0)


@_new("AVPlayerLayer", "videoRect")
@_new("AVPlayerView", "videoBounds")
def _no_picture(R, obj, sel):
    R.ret_d(0.0, 0.0, 0.0, 0.0)


# ======================================================================= cameras: there are none

@_cls_new("AVCaptureDevice", "devices", "devicesWithMediaType:")
def _devices(R, cls, sel):
    R.ret(new_array(R, []))


@_cls_new("AVCaptureDevice", "defaultDeviceWithMediaType:", "defaultDeviceWithDeviceType:mediaType:position:", "deviceWithUniqueID:")
def _no_device(R, cls, sel):
    R.ret(0)


@_cls_new("AVCaptureDevice", "authorizationStatusForMediaType:")
def _camera_status(R, cls, sel):
    R.ret(2)                                              # denied


@_cls_new("AVCaptureDevice", "requestAccessForMediaType:completionHandler:")
def _camera_ask(R, cls, sel):
    block = R.send(R.x(3), "copy")
    later(R, 0.0, lambda: call_block(R, block, 0))


@_cls_new("AVCaptureDeviceDiscoverySession", "discoverySessionWithDeviceTypes:mediaType:position:")
def _discovery(R, cls, sel):
    R.ret(R.send(R.send(cls, "alloc"), "init"))


@_new("AVCaptureDeviceDiscoverySession", "devices")
def _discovered(R, obj, sel):
    R.ret(new_array(R, []))


@_new("AVCaptureSession", "canAddInput:", "canAddOutput:", "canSetSessionPreset:", "isRunning", "isInterrupted")
def _session_no(R, obj, sel):
    R.ret(0)


@_new("AVCaptureSession", "addInput:", "addOutput:", "removeInput:", "removeOutput:", "beginConfiguration", "commitConfiguration", "startRunning",
      "stopRunning")
def _session_nothing(R, obj, sel):
    pass


@_new("AVCaptureSession", "inputs", "outputs", "connections")
def _session_lists(R, obj, sel):
    R.ret(new_array(R, []))


kept("AVCaptureSession", sessionPreset="@")
