"""WebKit: web views that show documents.

There is no browser engine here. A page's HTML is laid out by mactowin's rich text reader and shown in a text
view, which is enough for the release notes, help pages and previews programs put in web views. Scripts do not
run: asking for a script's result gives an error, as a page whose script fails does.
"""

from __future__ import annotations

import urllib.parse
from contextlib import contextmanager
from typing import List, Optional

from .appkit import view
from .appkit_extras import APPKIT_MODULES
from .foundation import new_array, new_string, py_str
from .foundation_collections import _cls_new, _new
from .foundation_extras import data_bytes, new_url, url_text
from .libsystem import host_path_str
from .objc import Runtime, call_block, host_block, host_class, method

APPKIT_MODULES.add("webkit")

for _name, _super in (
        ("WKWebView", "NSView"), ("WebView", "NSView"), ("WKWebViewConfiguration", "NSObject"),
        ("WKPreferences", "NSObject"), ("WKWebpagePreferences", "NSObject"), ("WKUserContentController", "NSObject"),
        ("WKUserScript", "NSObject"), ("WKNavigation", "NSObject"), ("WKNavigationAction", "NSObject"),
        ("WKNavigationResponse", "NSObject"), ("WKFrameInfo", "NSObject"), ("WKScriptMessage", "NSObject"),
        ("WKProcessPool", "NSObject"), ("WKWebsiteDataStore", "NSObject"), ("WKHTTPCookieStore", "NSObject"),
        ("WKFindConfiguration", "NSObject"), ("WKFindResult", "NSObject"), ("WKWindowFeatures", "NSObject"),
        ("WKBackForwardList", "NSObject"), ("WKBackForwardListItem", "NSObject"), ("WKPDFConfiguration", "NSObject"),
        ("WKSnapshotConfiguration", "NSObject"), ("WKContentWorld", "NSObject"), ("WebFrame", "NSObject"),
        ("WebFrameView", "NSView"), ("WebPreferences", "NSObject"), ("WebDataSource", "NSObject"),
        ("WebScriptObject", "NSObject"), ("WebHistory", "NSObject"), ("WebHistoryItem", "NSObject"),
        ("WebBackForwardList", "NSObject"), ("WebResource", "NSObject"), ("WebArchive", "NSObject"),
        ("WebUndefined", "NSObject"), ("_MTWWebHelper", "NSObject"), ("_MTWSchemeTask", "NSObject"), ("WKDownload", "NSObject"),
        ("WKSecurityOrigin", "NSObject")):
    host_class(_name, _super)


class Page:
    def __init__(self):
        self.url = ""
        self.title = ""
        self.html = ""
        self.loading = False
        self.turn = 0                                         # a newer load makes an older one stop
        self.history: List["Entry"] = []
        self.at = -1
        self.text = 0                                         # the text view
        self.scroll = 0
        self.zoom = 1.0
        self.agent = 0


def page(R: Runtime, web: int) -> Page:
    p = R.state.get(("page", web))
    if p is None:
        p = R.state[("page", web)] = Page()
    return p


def _pieces(R: Runtime, web: int) -> Page:
    """The page with its views: a text view in a scroll view."""
    p = page(R, web)
    v = view(R, web)
    if not p.text:
        size = (0.0, 0.0, max(v.frame[2], 1.0), max(v.frame[3], 1.0))
        p.scroll = R.send(R.send(R.host("NSScrollView").addr, "alloc"), "initWithFrame:", fargs=size)
        R.send(p.scroll, "setHasVerticalScroller:", 1)
        R.send(p.scroll, "setAutoresizingMask:", 18)
        p.text = R.send(R.send(R.host("NSTextView").addr, "alloc"), "initWithFrame:", fargs=size)
        R.send(p.text, "setEditable:", 0)
        R.send(p.text, "setAutoresizingMask:", 2)
        R.send(p.text, "setTextContainerInset:", fargs=(8.0, 8.0))
        helper = R.alloc(R.host("_MTWWebHelper"))
        R.state[helper] = web
        R.send(p.text, "setDelegate:", helper)
        R.send(p.scroll, "setDocumentView:", p.text)
        R.send(web, "addSubview:", p.scroll)
    return p


def _show(R: Runtime, web: int, html: str) -> None:
    from .attributed import new_attributed
    from .richtext import parse_html

    p = _pieces(R, web)
    text, title = parse_html(R, html)
    p.html, p.title = html, title
    R.send(R.send(p.text, "textStorage"), "setAttributedString:", new_attributed(R, text))
    R.send(p.text, "scrollRangeToVisible:", 0, 0)
    R.send(web, "setNeedsDisplay:", 1)


@method("_MTWWebHelper", "textView:clickedOnLink:atIndex:")
def _link(R, obj, sel):
    web, link = R.state.get(obj, 0), R.x(3)
    p = page(R, web)
    target = url_text(R, link) if R.is_kind(link, "NSURL") else py_str(R, link)
    navigate(R, web, urllib.parse.urljoin(p.url, target), None, link=True)
    R.ret(1)


# ======================================================================= loading

def _soon(R: Runtime, fn) -> None:
    from .dispatch import later

    later(R, 0.0, fn)


class Entry:
    """A page that was shown, for going back and forward."""

    def __init__(self, url: str, html: Optional[str]):
        self.url, self.html, self.title, self.obj = url, html, "", 0            # (html None: it is read again)


@contextmanager
def changing(R: Runtime, web: int, *keys: str):
    """While these properties change: their observers hear of it."""
    names = [new_string(R, k) for k in keys] if R.is_kind(web, "WKWebView") else []
    for n in names:
        R.send(web, "willChangeValueForKey:", n)
    try:
        yield
    finally:
        for n in reversed(names):
            R.send(web, "didChangeValueForKey:", n)


def navigate(R: Runtime, web: int, url: str, html: Optional[str], link: bool = False, step: int = 0,
             request: int = 0, again: bool = False) -> int:
    """Load a page: its text, or what is at the address. The delegate decides first, as in WebKit."""
    from .foundation_net import Response, _req, fetch_later, new_request, new_response

    p = page(R, web)
    p.turn += 1
    turn = p.turn
    navigation = R.alloc(R.host("WKNavigation"))
    request = request or new_request(R, url)

    def stopped() -> None:
        if p.turn == turn and p.loading:
            with changing(R, web, "loading", "estimatedProgress"):
                p.loading = False

    def go() -> None:
        if p.turn != turn:
            return
        _tell(R, web, "webView:didStartProvisionalNavigation:", navigation)
        _tell_old(R, web, "webView:didStartProvisionalLoadForFrame:")
        handler = _handlers(R, web).get(urllib.parse.urlsplit(url).scheme.lower(), 0)
        if html is not None:
            arrived(html, 0)
        elif url in ("", "about:blank"):
            arrived("", 0)
        elif url.startswith("data:"):
            arrived(_as_page(*_from_data_url(url), url), 0)
        elif handler:
            _ask_handler(R, web, handler, request, answered)
        else:
            fetch_later(R, _req(R, request), answered)

    def answered(data: bytes, response, error: int) -> None:
        if p.turn != turn:
            return
        if error:
            return arrived(None, error)
        obj = response if isinstance(response, int) else new_response(R, response or Response(url, 200, {}))
        mime = py_str(R, R.send(obj, "MIMEType") or new_string(R, "")) if isinstance(response, int) else \
            response.mime if response and "Content-Type" in response.headers else ""
        _decide_answer(R, web, obj, mime, data, lambda: arrived(_as_page(data, mime, url), 0), lambda: arrived(None, interrupted()))

    def interrupted() -> int:
        return _error(R, "WebKitErrorDomain", 102, "Frame load interrupted")

    def arrived(text: Optional[str], error: int) -> None:
        if p.turn != turn:
            return
        if error:
            stopped()
            _tell(R, web, "webView:didFailProvisionalNavigation:withError:", navigation, error)
            _tell_old(R, web, "webView:didFailProvisionalLoadWithError:forFrame:", error)
            return
        with changing(R, web, "URL", "title", "canGoBack", "canGoForward", "hasOnlySecureContent"):
            p.url = url
            if step:
                p.at += step
            elif not again or not p.history:
                p.history[p.at + 1:] = [Entry(url, html)]
                p.at += 1
            _show(R, web, text or "")
            p.history[p.at].title = p.title
        _tell(R, web, "webView:didCommitNavigation:", navigation)
        _tell_old(R, web, "webView:didCommitLoadForFrame:")
        if p.title:
            _tell_old(R, web, "webView:didReceiveTitle:forFrame:", new_string(R, p.title))
        stopped()
        _tell(R, web, "webView:didFinishNavigation:", navigation)
        _tell_old(R, web, "webView:didFinishLoadForFrame:")

    with changing(R, web, "loading", "estimatedProgress"):
        p.loading = True
    _soon(R, lambda: _decide(R, web, request, 0 if link else 2 if step else 3 if again else None, go, stopped))
    return navigation


def _error(R: Runtime, domain: str, code: int, message: str) -> int:
    from .foundation import fill_error, from_python

    error = R.alloc(R.host("NSError"))
    fill_error(R, error, new_string(R, domain), code, from_python(R, {"NSLocalizedDescription": message}))
    return error


def _handlers(R: Runtime, web: int) -> dict:
    """The program's own schemes: name -> the object that answers."""
    return R.state.get(("schemes", R.state.get(("wk-configuration", web), 0)), {})


def _ask_handler(R: Runtime, web: int, handler: int, request: int, answered) -> None:
    """Let the program make the page."""
    task = R.alloc(R.host("_MTWSchemeTask"))
    R.state[task] = {"request": request, "response": 0, "data": bytearray(), "done": answered}
    R.send(handler, "webView:startURLSchemeTask:", web, task)


@method("_MTWSchemeTask", "request", "didReceiveResponse:", "didReceiveData:", "didFinish", "didFailWithError:")
def _scheme_task(R, obj, sel):
    t = R.state[obj]
    if sel == "request":
        R.ret(t["request"])
    elif sel == "didReceiveResponse:":
        t["response"] = R.x(2)
    elif sel == "didReceiveData:":
        t["data"] += data_bytes(R, R.x(2))
    else:
        data, response, error, done = bytes(t["data"]), t["response"], R.x(2) if sel.endswith("Error:") else 0, t.pop("done", None)
        if done:                                           # (from whatever thread, the page comes in the main one)
            _soon(R, lambda: done(data, response, error))


def _decide_answer(R: Runtime, web: int, response: int, mime: str, data: bytes, show, stop) -> None:
    """The delegate sees what the server answers before it is shown; it may want it as a file."""
    d = R.state.get(("props", web), {}).get("navigationDelegate", (0,))[0]
    sel = "webView:decidePolicyForNavigationResponse:decisionHandler:"
    if not (d and R.responds(d, sel) and R.is_kind(web, "WKWebView")):
        return show()
    answer = R.alloc(R.host("WKNavigationResponse"))
    can = not mime or mime.startswith(("text/", "image/")) or mime in ("application/json", "application/xml", "application/xhtml+xml",
                                                                    "application/javascript", "application/pdf")
    R.state[answer] = {"response": response, "canShowMIMEType": int(can), "isForMainFrame": 1}

    def decided(L) -> None:
        policy = L.arg(1) & 0xFFFFFFFF
        if policy == 2:
            stop()
            _download(R, web, d, "webView:navigationResponse:didBecomeDownload:", answer, response, data)
        else:
            show() if policy else stop()
    R.send(d, sel, web, answer, host_block(R, decided))


@method("WKNavigationResponse", "response", "canShowMIMEType", "isForMainFrame")
def _answer(R, obj, sel):
    R.ret(R.state[obj][sel])


def _download(R: Runtime, web: int, d: int, sel: str, about: int, response: int, data: bytes) -> None:
    """Data that came as a file: the download's delegate says where it goes."""
    if not R.responds(d, sel):
        return
    load = R.alloc(R.host("WKDownload"))
    R.state[load] = {"web": web, "request": 0}
    R.send(d, sel, web, about, load)
    to = R.state.get(("props", load), {}).get("delegate", (0,))[0]
    ask = "download:decideDestinationUsingResponse:suggestedFilename:completionHandler:"
    if not to or not R.responds(to, ask):
        return

    def chosen(L) -> None:
        where = L.arg(1)
        if not where:
            return
        try:
            with open(host_path_str(urllib.parse.unquote(urllib.parse.urlsplit(url_text(R, where)).path)), "xb") as f:
                f.write(data)
        except OSError as e:
            if R.responds(to, "download:didFailWithError:resumeData:"):
                R.send(to, "download:didFailWithError:resumeData:", load, _error(R, "NSCocoaErrorDomain", 512, e.strerror or str(e)), 0)
            return
        if R.responds(to, "downloadDidFinish:"):
            R.send(to, "downloadDidFinish:", load)
    R.send(to, ask, load, response, R.send(response, "suggestedFilename"), host_block(R, chosen))


@method("WKDownload", "webView", "originalRequest", "cancel:")
def _download_get(R, obj, sel):
    R.ret(R.state[obj]["web"] if sel == "webView" else 0)


def _tell(R: Runtime, web: int, sel: str, *args) -> None:
    d = R.state.get(("props", web), {}).get("navigationDelegate", (0,))[0]
    if d and R.responds(d, sel):
        R.send(d, sel, web, *args)


def _tell_old(R: Runtime, web: int, sel: str, *args) -> None:
    d = R.state.get(("props", web), {}).get("frameLoadDelegate", (0,))[0]
    if d and R.is_kind(web, "WebView") and R.responds(d, sel):
        R.send(d, sel, web, *args, main_frame(R, web))


def _decide(R: Runtime, web: int, request: int, kind: Optional[int], go, stop) -> None:
    """Ask the delegate. kind: 0 a link, 2 back or forward, None something else."""
    props = R.state.get(("props", web), {})
    if R.is_kind(web, "WebView"):
        d = props.get("policyDelegate", (0,))[0]
        sel = "webView:decidePolicyForNavigationAction:request:frame:decisionListener:"
        if d and R.responds(d, sel):
            from .foundation import new_number
            from .foundation_collections import new_dictionary

            listener = R.alloc(R.host("_MTWWebHelper"))
            R.state[("listener", listener)] = (go, stop)
            info = new_dictionary(R, [
                (new_string(R, "WebActionNavigationTypeKey"), new_number(R, 5 if kind is None else kind)),
                (new_string(R, "WebActionOriginalURLKey"), R.send(request, "URL"))])
            R.send(d, sel, web, info, request, main_frame(R, web), listener)
            return
        return go()
    d = props.get("navigationDelegate", (0,))[0]
    for sel in ("webView:decidePolicyForNavigationAction:preferences:decisionHandler:",
                "webView:decidePolicyForNavigationAction:decisionHandler:"):
        if d and R.responds(d, sel):
            action = R.alloc(R.host("WKNavigationAction"))
            R.state[action] = {"web": web, "request": request, "kind": kind}
            # (1 allow, 3 the same without asking whether an app wants the link; 0 cancel, 2 download)
            block = host_block(R, lambda L: go() if L.arg(1) & 0xFFFFFFFF in (1, 3) else stop())
            if "preferences" in sel:
                R.send(d, sel, web, action, R.send(R.host("WKWebpagePreferences").addr, "new"), block)
            else:
                R.send(d, sel, web, action, block)
            return
    go()


@method("_MTWWebHelper", "use", "ignore", "download")
def _listener(R, obj, sel):
    go, stop = R.state.pop(("listener", obj), (None, None))
    if go:
        (go if sel == "use" else stop)()


def _from_data_url(url: str):
    import base64

    head, _, body = url[5:].partition(",")
    raw = urllib.parse.unquote_to_bytes(body)
    return base64.b64decode(raw) if head.endswith("base64") else raw, head.split(";")[0] or "text/plain"


def _as_page(data: bytes, mime: str, url: str) -> str:
    import html
    import re

    name = urllib.parse.urlsplit(url).path.lower()
    charset = re.search(rb"charset=[\"']?([-\w]+)", data[:2048])
    try:
        text = data.decode(charset.group(1).decode() if charset else "utf-8")
    except (LookupError, UnicodeDecodeError):
        text = data.decode("latin-1")
    if "html" in mime or (not mime and (name.endswith((".html", ".htm", "/")) or text.lstrip()[:1] == "<")):
        return text
    if mime.startswith("image/") or b"\0" in data[:1024]:
        return ""
    return "<pre>" + html.escape(text) + "</pre>"


# ======================================================================= WKWebView and WebView

@method("WKWebView", "initWithFrame:configuration:")
def _wk_init(R, obj, sel):
    configuration = R.x(2)
    R.send(obj, "initWithFrame:", cls=R.host("NSView"), fargs=tuple(R.d(i) for i in range(4)))
    if configuration:
        R.state[("wk-configuration", obj)] = configuration
    R.ret(obj)


@method("WKWebView", "initWithFrame:")
def _wk_init_plain(R, obj, sel):
    frame = tuple(R.d(i) for i in range(4))
    made = R.send(R.send(R.host("WKWebViewConfiguration").addr, "alloc"), "init")
    R.ret(R.send(obj, "initWithFrame:configuration:", made, fargs=frame))


@method("WebView", "initWithFrame:frameName:groupName:")
def _web_init(R, obj, sel):
    R.ret(R.send(obj, "initWithFrame:", cls=R.host("NSView"), fargs=tuple(R.d(i) for i in range(4))))


@method("WKWebView", "configuration")
def _wk_configuration(R, obj, sel):
    key = ("wk-configuration", obj)
    if key not in R.state:
        R.state[key] = R.send(R.host("WKWebViewConfiguration").addr, "new")
    R.ret(R.state[key])


@method("WKWebView", "loadHTMLString:baseURL:")
def _wk_html(R, obj, sel):
    url = url_text(R, R.x(3)) if R.x(3) else "about:blank"
    R.ret(navigate(R, obj, url, py_str(R, R.x(2)) if R.x(2) else ""))


@method("WKWebView", "loadRequest:", "loadFileURL:allowingReadAccessToURL:", "loadFileRequest:allowingReadAccessToURL:")
def _wk_request(R, obj, sel):
    if "URL:allowing" in sel:
        return R.ret(navigate(R, obj, url_text(R, R.x(2)), None))
    R.ret(navigate(R, obj, url_text(R, R.send(R.x(2), "URL")), None, request=R.x(2)))


@method("WKWebView", "loadData:MIMEType:characterEncodingName:baseURL:")
def _wk_data(R, obj, sel):
    url = url_text(R, R.x(5)) if R.x(5) else "about:blank"
    mime = py_str(R, R.x(3)) if R.x(3) else ""
    R.ret(navigate(R, obj, url, _as_page(data_bytes(R, R.x(2)), mime, url)))


@method("WKWebView", "evaluateJavaScript:completionHandler:",
        "evaluateJavaScript:inFrame:inContentWorld:completionHandler:",
        "callAsyncJavaScript:arguments:inFrame:inContentWorld:completionHandler:")
def _wk_script(R, obj, sel):
    from .foundation import fill_error

    block = R.x({"evaluateJavaScript:completionHandler:": 3}.get(sel, 6 if "Async" in sel else 5))
    if not block:
        return
    block = R.m.call(R.m.stub_for("__Block_copy"), block)
    error = R.alloc(R.host("NSError"))
    fill_error(R, error, new_string(R, "WKErrorDomain"), 4, 0)                  # WKErrorJavaScriptExceptionOccurred
    _soon(R, lambda: call_block(R, block, 0, error))


@method("WebView", "stringByEvaluatingJavaScriptFromString:")
def _web_script(R, obj, sel):
    R.ret(new_string(R, ""))


@method("WebView", "windowScriptObject")
def _web_script_object(R, obj, sel):
    key = ("script-object", obj)
    if key not in R.state:
        R.state[key] = R.alloc(R.host("WebScriptObject"))
    R.ret(R.state[key])


@method("WebScriptObject", "callWebScriptMethod:withArguments:", "evaluateWebScript:", "removeWebScriptKey:",
        "setException:", "webScriptValueAtIndex:", "setWebScriptValueAtIndex:value:")
def _script_object(R, obj, sel):
    R.ret(0)


@method("WebScriptObject", "valueForKey:", "setValue:forKey:")
def _script_value(R, obj, sel):
    values = R.state.setdefault(("script-values", obj), {})
    if sel == "valueForKey:":
        return R.ret(values.get(py_str(R, R.x(2)), 0))
    values[py_str(R, R.x(3))] = R.x(2)


def go_to(R: Runtime, web: int, step: int) -> int:
    p = page(R, web)
    if not step or not 0 <= p.at + step < len(p.history):
        return 0
    entry = p.history[p.at + step]
    return navigate(R, web, entry.url, entry.html, step=step)


for _cls in ("WKWebView", "WebView"):
    @method(_cls, "reload", "reloadFromOrigin", "reload:", "reloadFromOrigin:")
    def _reload(R, obj, sel):
        p = page(R, obj)
        n = navigate(R, obj, p.history[p.at].url, p.history[p.at].html, again=True) if p.history else 0
        if ":" not in sel:
            R.ret(n)

    @method(_cls, "goBack", "goForward", "goBack:", "goForward:")
    def _go(R, obj, sel):
        n = go_to(R, obj, -1 if "Back" in sel else 1)
        if ":" not in sel:
            R.ret(n if obj and R.is_kind(obj, "WKWebView") else int(bool(n)))

    @method(_cls, "canGoBack", "canGoForward")
    def _can_go(R, obj, sel):
        p = page(R, obj)
        R.ret(1 if 0 <= p.at + (-1 if "Back" in sel else 1) < len(p.history) else 0)

    @method(_cls, "stopLoading", "stopLoading:")
    def _stop(R, obj, sel):
        p = page(R, obj)
        p.turn += 1
        if p.loading:
            with changing(R, obj, "loading", "estimatedProgress"):
                p.loading = False

    @method(_cls, "isLoading")
    def _is_loading(R, obj, sel):
        R.ret(int(page(R, obj).loading))

    @method(_cls, "estimatedProgress")
    def _progress(R, obj, sel):
        p = page(R, obj)
        R.ret_d(0.1 if p.loading else 1.0 if p.history else 0.0)

    @method(_cls, "customUserAgent", "applicationNameForUserAgent", "mainFrameTitle", "title")
    def _text(R, obj, sel):
        from .appkit_extras import bag_value

        R.ret(new_string(R, page(R, obj).title) if "itle" in sel else bag_value(R, obj, sel))


@method("WKWebView", "URL")
def _wk_url(R, obj, sel):
    p = page(R, obj)
    R.ret(new_url(R, p.url) if p.url else 0)


@method("WebView", "mainFrameURL")
def _web_url(R, obj, sel):
    R.ret(new_string(R, page(R, obj).url))


@method("WebView", "setMainFrameURL:", "takeStringURLFrom:")
def _web_set_url(R, obj, sel):
    text = R.x(2) if sel.startswith("set") else R.send(R.x(2), "stringValue")
    navigate(R, obj, py_str(R, text), None)


@method("WKWebView", "pageZoom", "magnification")
def _wk_zoom(R, obj, sel):
    R.ret_d(page(R, obj).zoom)


@method("WKWebView", "setPageZoom:", "setMagnification:")
def _wk_set_zoom(R, obj, sel):
    page(R, obj).zoom = R.d(0)


@method("WKWebView", "findString:withConfiguration:completionHandler:")
def _wk_find(R, obj, sel):
    want, block = py_str(R, R.x(2)) if R.x(2) else "", R.m.call(R.m.stub_for("__Block_copy"), R.x(4))
    p = page(R, obj)
    result = R.alloc(R.host("WKFindResult"))
    shown = py_str(R, R.send(p.text, "string")) if p.text else ""
    R.state[result] = want.lower() in shown.lower() if want else False
    if R.state[result]:
        R.send(p.text, "scrollRangeToVisible:", shown.lower().index(want.lower()), len(want))
        R.send(p.text, "setSelectedRange:", shown.lower().index(want.lower()), len(want))
    _soon(R, lambda: call_block(R, block, result))


@method("WKFindResult", "matchFound")
def _found(R, obj, sel):
    R.ret(int(bool(R.state.get(obj))))


@_cls_new("WKWebView", "handlesURLScheme:")
def _wk_handles(R, cls, sel):
    R.ret(1 if py_str(R, R.x(2)).lower() in ("http", "https", "file", "about", "data") else 0)


@_cls_new("WebView", "registerURLSchemeAsLocal:", "registerViewClass:representationClass:forMIMEType:")
def _web_register(R, cls, sel):
    pass


@_cls_new("WebView", "canShowMIMEType:", "canShowMIMETypeAsHTML:", "canInitWithRequest:")
def _web_can_show(R, cls, sel):
    R.ret(1 if "Request" in sel or py_str(R, R.x(2)).startswith("text/") else 0)


# ======================================================================= legacy frames

def main_frame(R: Runtime, web: int) -> int:
    key = ("web-frame", web)
    if key not in R.state:
        R.state[key] = R.alloc(R.host("WebFrame"))
        R.state[R.state[key]] = web
    return R.state[key]


@method("WebView", "mainFrame", "selectedFrame")
def _web_main_frame(R, obj, sel):
    R.ret(main_frame(R, obj))


@method("WebFrame", "loadHTMLString:baseURL:")
def _frame_html(R, obj, sel):
    navigate(R, R.state[obj], url_text(R, R.x(3)) if R.x(3) else "about:blank", py_str(R, R.x(2)) if R.x(2) else "")


@method("WebFrame", "loadRequest:")
def _frame_request(R, obj, sel):
    navigate(R, R.state[obj], url_text(R, R.send(R.x(2), "URL")), None, request=R.x(2))


@method("WebFrame", "loadData:MIMEType:textEncodingName:baseURL:")
def _frame_data(R, obj, sel):
    url = url_text(R, R.x(5)) if R.x(5) else "about:blank"
    navigate(R, R.state[obj], url, _as_page(data_bytes(R, R.x(2)), py_str(R, R.x(3)) if R.x(3) else "", url))


@method("WebFrame", "stopLoading", "reload")
def _frame_simple(R, obj, sel):
    R.send(R.state[obj], sel + ":", 0)


@method("WebFrame", "parentFrame", "DOMDocument", "provisionalDataSource")
def _frame_none(R, obj, sel):
    R.ret(0)


@method("WebFrame", "childFrames")
def _frame_children(R, obj, sel):
    R.ret(new_array(R, []))


@method("WebFrame", "webView", "frameView")
def _frame_view(R, obj, sel):
    R.ret(R.state[obj])


@method("WebView", "documentView")
def _web_document_view(R, obj, sel):
    R.ret(_pieces(R, obj).text)


@method("WebFrame", "javaScriptContext")
def _frame_script(R, obj, sel):
    """A context of its own: pages are shown as text, so there is no document in it."""
    key = ("frame-context", obj)
    if key not in R.state:
        R.state[key] = R.send(R.send(R.host("JSContext").addr, "alloc"), "init")
    R.ret(R.state[key])


@method("WebFrame", "globalContext")
def _frame_script_ref(R, obj, sel):
    R.ret(R.send(R.send(obj, "javaScriptContext"), "JSGlobalContextRef"))


@method("WebFrame", "name")
def _frame_name(R, obj, sel):
    R.ret(new_string(R, ""))


@method("WebFrame", "findFrameNamed:")
def _frame_find(R, obj, sel):
    R.ret(obj)


@method("WebFrame", "dataSource")
def _frame_source(R, obj, sel):
    source = R.alloc(R.host("WebDataSource"))
    R.state[source] = R.state[obj]
    R.ret(source)


@method("WebDataSource", "request", "initialRequest", "pageTitle", "data", "isLoading")
def _source(R, obj, sel):
    from .foundation_extras import new_data
    from .foundation_net import new_request

    p = page(R, R.state[obj])
    R.ret({"pageTitle": lambda: new_string(R, p.title), "data": lambda: new_data(R, p.html.encode()),
           "isLoading": lambda: int(p.loading)}.get(sel, lambda: new_request(R, p.url))())


# ======================================================================= events: a web view gets those of all in it itself

@method("WKWebView", "hitTest:")
def _wk_hit(R, obj, sel):
    hit = R.send(obj, "hitTest:", cls=R.host("NSView"), fargs=(R.d(0), R.d(1)))
    p = page(R, obj)
    R.ret(obj if hit and hit in (p.text, p.scroll, R.send(p.scroll, "contentView") if p.scroll else 0) else hit)


@method("WKWebView", "acceptsFirstResponder", "becomeFirstResponder", "resignFirstResponder")
def _wk_responds(R, obj, sel):
    R.ret(1)


def _pass_on(name: str) -> None:
    @method("WKWebView", name)
    def handle(R, obj, sel):
        p = page(R, obj)
        if p.text:
            R.send(p.scroll if sel == "scrollWheel:" else p.text, sel, R.x(2))


for _name in ("mouseDown:", "mouseDragged:", "mouseUp:", "rightMouseDown:", "scrollWheel:", "keyDown:", "copy:", "selectAll:", "moveUp:", "moveDown:",
              "scrollPageUp:", "scrollPageDown:", "scrollToBeginningOfDocument:", "scrollToEndOfDocument:"):
    _pass_on(_name)


# ======================================================================= the objects around them

@method("WKNavigationAction", "request", "navigationType", "targetFrame", "sourceFrame", "buttonNumber",
        "modifierFlags", "shouldPerformDownload")
def _action(R, obj, sel):
    st = R.state[obj]
    if sel.endswith("Frame"):
        frame = R.alloc(R.host("WKFrameInfo"))
        R.state[frame] = st
        return R.ret(frame)
    R.ret({"request": st["request"], "navigationType": 0xFFFFFFFFFFFFFFFF if st["kind"] is None else st["kind"],
           "buttonNumber": int(st["kind"] == 0)}.get(sel, 0))


@method("WKFrameInfo", "securityOrigin")
@method("WKScriptMessage", "securityOrigin")
def _frame_origin(R, obj, sel):
    origin = R.alloc(R.host("WKSecurityOrigin"))
    R.state[origin] = urllib.parse.urlsplit(page(R, R.state[obj]["web"]).url)
    R.ret(origin)


@method("WKSecurityOrigin", "protocol", "host", "port")
def _origin(R, obj, sel):
    parts = R.state[obj]
    R.ret((parts.port or 0) if sel == "port" else new_string(R, parts.scheme if sel == "protocol" else parts.hostname or ""))


@method("WKFrameInfo", "isMainFrame", "request", "webView")
def _frame_info(R, obj, sel):
    st = R.state[obj]
    R.ret({"isMainFrame": 1, "request": st["request"], "webView": st["web"]}[sel])


def _part(cls: str, sel: str, made: str) -> None:
    """A getter whose object is made when it is first asked for."""
    def get(R, obj, _sel):
        bag = R.state.setdefault(("props", obj), {})
        if sel not in bag:
            bag[sel] = (R.send(R.host(made).addr, "new"), 0.0)
        R.ret(bag[sel][0])
    _new(cls, sel)(get)


_part("WKWebViewConfiguration", "userContentController", "WKUserContentController")
_part("WKWebViewConfiguration", "preferences", "WKPreferences")
_part("WKWebViewConfiguration", "defaultWebpagePreferences", "WKWebpagePreferences")
_part("WKWebViewConfiguration", "websiteDataStore", "WKWebsiteDataStore")
_part("WKWebViewConfiguration", "processPool", "WKProcessPool")
_part("WKWebsiteDataStore", "httpCookieStore", "WKHTTPCookieStore")
_part("WebView", "preferences", "WebPreferences")
_part("WebView", "backForwardList", "WebBackForwardList")


@_new("WKWebViewConfiguration", "copyWithZone:")
def _configuration_copy(R, obj, sel):
    copy = R.alloc(R.host("WKWebViewConfiguration"))
    R.state[("props", copy)] = dict(R.state.get(("props", obj), {}))
    R.state[("schemes", copy)] = dict(R.state.get(("schemes", obj), {}))
    R.ret(copy)


@method("WKWebView", "backForwardList")
def _wk_history(R, obj, sel):
    key = ("wk-history", obj)
    if key not in R.state:
        R.state[key] = made = R.alloc(R.host("WKBackForwardList"))
        R.state[made] = obj
    R.ret(R.state[key])


def _entry(R: Runtime, web: int, at: int) -> int:
    p = page(R, web)
    if not 0 <= at < len(p.history):
        return 0
    entry = p.history[at]
    if not entry.obj:
        entry.obj = R.alloc(R.host("WKBackForwardListItem"))
        R.state[entry.obj] = entry
    return entry.obj


@method("WKBackForwardList", "currentItem", "backItem", "forwardItem", "itemAtIndex:", "backList", "forwardList")
def _history(R, obj, sel):
    web = R.state[obj]
    p = page(R, web)
    if sel == "backList":
        return R.ret(new_array(R, [_entry(R, web, i) for i in range(max(p.at, 0))]))
    if sel == "forwardList":
        return R.ret(new_array(R, [_entry(R, web, i) for i in range(p.at + 1, len(p.history))]))
    step = {"currentItem": 0, "backItem": -1, "forwardItem": 1}.get(sel)
    if step is None:
        step = R.x(2) - (1 << 64) if R.x(2) >> 63 else R.x(2)
    R.ret(_entry(R, web, p.at + step))


@method("WKBackForwardListItem", "URL", "initialURL", "title")
def _history_item(R, obj, sel):
    entry = R.state[obj]
    R.ret(new_string(R, entry.title) if sel == "title" else new_url(R, entry.url))


@method("WKWebView", "goToBackForwardListItem:")
def _go_to_item(R, obj, sel):
    p, entry = page(R, obj), R.state.get(R.x(2))
    R.ret(go_to(R, obj, p.history.index(entry) - p.at) if entry in p.history else 0)


# ======================================================================= what a page does not do here: play, record, fill the screen

@_new("WKWebView", "cameraCaptureState", "microphoneCaptureState", "fullscreenState", "serverTrust", "themeColor", "underPageBackgroundColor")
def _wk_no_state(R, obj, sel):
    R.ret(0)


@_new("WKWebView", "interactionState")
def _wk_interaction(R, obj, sel):
    p = page(R, obj)
    R.ret(new_string(R, p.url) if p.history else 0)


@_new("WKWebView", "setInteractionState:")
def _wk_set_interaction(R, obj, sel):
    if R.x(2) and R.is_kind(R.x(2), "NSString") and py_str(R, R.x(2)):
        navigate(R, obj, py_str(R, R.x(2)), None)


@_new("WKWebView", "pauseAllMediaPlaybackWithCompletionHandler:", "closeAllMediaPresentationsWithCompletionHandler:",
      "setAllMediaPlaybackSuspended:completionHandler:", "requestMediaPlaybackStateWithCompletionHandler:",
      "setCameraCaptureState:completionHandler:", "setMicrophoneCaptureState:completionHandler:")
def _wk_media(R, obj, sel):
    _call_soon(R, R.x(3) if sel.count(":") > 1 else R.x(2), 0)


@_new("WKWebView", "takeSnapshotWithConfiguration:completionHandler:")
def _wk_snapshot(R, obj, sel):
    x, y, w, h = R.send(obj, "bounds", full=True)[2]
    rep = R.send(obj, "bitmapImageRepForCachingDisplayInRect:", fargs=(x, y, w, h))
    image = 0
    if rep:
        R.send(obj, "cacheDisplayInRect:toBitmapImageRep:", rep, fargs=(x, y, w, h))
        image = R.send(R.send(R.host("NSImage").addr, "alloc"), "initWithSize:", fargs=(w, h))
        R.send(image, "addRepresentation:", rep)
    _call_soon(R, R.x(3), image, 0)


def _call_soon(R: Runtime, block: int, *args) -> None:
    if block:
        block = R.m.call(R.m.stub_for("__Block_copy"), block)
        _soon(R, lambda: call_block(R, block, *args))


# ======================================================================= cookies: those of the program's other connections

@_new("WKHTTPCookieStore", "getAllCookies:")
def _wk_cookies(R, obj, sel):
    from .cookies import jar, new_cookie

    _call_soon(R, R.x(2), new_array(R, [new_cookie(R, c) for c in jar(R).cookies.values()]))


@_new("WKHTTPCookieStore", "setCookie:completionHandler:", "setCookies:completionHandler:", "deleteCookie:completionHandler:")
def _wk_set_cookies(R, obj, sel):
    from .cookies import _objects, jar

    for c in _objects(R, R.x(2)) if sel.startswith("setCookies") else [R.x(2)]:
        cookie = R.state.get(c)
        if cookie is None:
            continue
        if sel.startswith("set"):
            jar(R).add(cookie)
        else:
            jar(R).cookies.pop((cookie.name, cookie.domain.lower(), cookie.path), None)
    _call_soon(R, R.x(3))
    for o in R.state.get(("observers", obj), []):
        if R.responds(o, "cookiesDidChangeInCookieStore:"):
            R.send(o, "cookiesDidChangeInCookieStore:", obj)


@_new("WKHTTPCookieStore", "addObserver:", "removeObserver:")
def _wk_cookie_observers(R, obj, sel):
    every = R.state.setdefault(("observers", obj), [])
    if sel.startswith("add"):
        every.append(R.x(2))
    elif R.x(2) in every:
        every.remove(R.x(2))


@_new("WKWebViewConfiguration", "setURLSchemeHandler:forURLScheme:")
def _scheme_handler(R, obj, sel):
    R.state.setdefault(("schemes", obj), {})[py_str(R, R.x(3)).lower()] = R.x(2)


@_new("WKWebViewConfiguration", "urlSchemeHandlerForURLScheme:")
def _scheme_handler_for(R, obj, sel):
    R.ret(R.state.get(("schemes", obj), {}).get(py_str(R, R.x(2)).lower(), 0))


@_new("WKUserContentController", "addUserScript:", "removeAllUserScripts", "userScripts")
def _user_scripts(R, obj, sel):
    scripts = R.state.setdefault(("scripts", obj), [])
    if sel == "userScripts":
        R.ret(new_array(R, scripts))
    elif sel == "addUserScript:":
        scripts.append(R.x(2))
    else:
        scripts.clear()


@_new("WKUserContentController", "addScriptMessageHandler:name:", "removeScriptMessageHandlerForName:",
      "removeScriptMessageHandlerForName:contentWorld:", "removeAllScriptMessageHandlersFromContentWorld:",
      "addScriptMessageHandler:contentWorld:name:", "addScriptMessageHandlerWithReply:contentWorld:name:",
      "removeAllScriptMessageHandlers", "addContentRuleList:", "removeContentRuleList:", "removeAllContentRuleLists")
def _message_handlers(R, obj, sel):
    pass                                                      # no script is there to post messages


@_new("WKUserScript", "initWithSource:injectionTime:forMainFrameOnly:",
      "initWithSource:injectionTime:forMainFrameOnly:inContentWorld:")
def _script_init(R, obj, sel):
    R.state[obj] = {"source": R.x(2), "injectionTime": R.x(3), "isForMainFrameOnly": R.x(4) & 1}
    R.ret(obj)


@_new("WKUserScript", "source", "injectionTime", "isForMainFrameOnly")
def _script_get(R, obj, sel):
    R.ret(R.state.get(obj, {}).get(sel, 0))


@_cls_new("WKWebsiteDataStore", "defaultDataStore", "nonPersistentDataStore")
def _data_store(R, cls, sel):
    cell = R.data_cells.setdefault("wk-stores", {})
    if sel not in cell:
        cell[sel] = R.send(cls, "new")
    R.ret(cell[sel])


@_cls_new("WKWebsiteDataStore", "allWebsiteDataTypes")
def _data_types(R, cls, sel):
    R.ret(R.send(R.host("NSSet").addr, "set"))


@_new("WKWebsiteDataStore", "removeDataOfTypes:modifiedSince:completionHandler:",
      "removeDataOfTypes:forDataRecords:completionHandler:", "fetchDataRecordsOfTypes:completionHandler:")
def _data_remove(R, obj, sel):
    block = R.x(3) if sel.startswith("fetch") else R.x(4)
    if block:
        block = R.m.call(R.m.stub_for("__Block_copy"), block)
        _soon(R, lambda: call_block(R, block, new_array(R, [])))


@_cls_new("WKContentWorld", "pageWorld", "defaultClientWorld", "worldWithName:")
def _content_world(R, cls, sel):
    R.ret(R.send(cls, "new"))


@_cls_new("WebPreferences", "standardPreferences")
def _web_preferences(R, cls, sel):
    if "web-preferences" not in R.data_cells:
        R.data_cells["web-preferences"] = R.send(cls, "new")
    R.ret(R.data_cells["web-preferences"])


@_new("WebPreferences", "initWithIdentifier:")
def _web_preferences_init(R, obj, sel):
    R.ret(R.send(obj, "init"))


@_cls_new("WebUndefined", "undefined")
def _web_undefined(R, cls, sel):
    if "web-undefined" not in R.data_cells:
        R.data_cells["web-undefined"] = R.send(cls, "new")
    R.ret(R.data_cells["web-undefined"])


# ======================================================================= printing

@method("WKWebView", "printOperationWithPrintInfo:")
@method("WebView", "printOperationWithPrintInfo:")
@method("WebFrameView", "printOperationWithPrintInfo:")
def _web_print(R, obj, sel):
    """The page, laid out as wide as the paper."""
    text, title = page(R, obj).text, page(R, obj).title
    made = R.send(R.host("NSPrintOperation").addr, "printOperationWithView:printInfo:", text or obj, R.x(2))
    if text:
        R.state[("print-op", made)].wrap = True
    if title:
        R.send(made, "setJobTitle:", new_string(R, title))
    R.ret(made)
