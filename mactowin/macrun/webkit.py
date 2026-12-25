"""WebKit: web views that show documents.

There is no browser engine here. A page's HTML is laid out by mactowin's rich text reader and shown in a text
view, which is enough for the release notes, help pages and previews programs put in web views. Scripts do not
run: asking for a script's result gives an error, as a page whose script fails does.
"""

from __future__ import annotations

import urllib.parse
from typing import List, Optional

from .appkit import view
from .appkit_extras import APPKIT_MODULES
from .foundation import new_array, new_string, py_str
from .foundation_collections import _cls_new, _new
from .foundation_extras import data_bytes, new_url, url_text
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
        ("WebUndefined", "NSObject"), ("_MTWWebHelper", "NSObject")):
    host_class(_name, _super)


class Page:
    def __init__(self):
        self.url = ""
        self.title = ""
        self.html = ""
        self.loading = False
        self.turn = 0                                         # a newer load makes an older one stop
        self.history: List[tuple] = []                        # (url, html or None: read it again)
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


def navigate(R: Runtime, web: int, url: str, html: Optional[str], link: bool = False, step: int = 0,
             request: int = 0) -> int:
    """Load a page: its text, or what is at the address. The delegate decides first, as in WebKit."""
    from .foundation_net import new_request

    p = page(R, web)
    p.turn += 1
    turn, p.loading = p.turn, True
    navigation = R.alloc(R.host("WKNavigation"))
    request = request or new_request(R, url)

    def go():
        if p.turn != turn:
            return
        _tell(R, web, "webView:didStartProvisionalNavigation:", navigation)
        _tell_old(R, web, "webView:didStartProvisionalLoadForFrame:")
        if html is not None:
            return arrived(html, 0)
        data, mime, error = _read(R, request, url)
        arrived(None if error else _as_page(data, mime, url), error)

    def arrived(text, error):
        if p.turn != turn:
            return
        p.loading = False
        if error:
            _tell(R, web, "webView:didFailProvisionalNavigation:withError:", navigation, error)
            _tell_old(R, web, "webView:didFailProvisionalLoadWithError:forFrame:", error)
            return
        p.url = url
        if step:
            p.at += step
        else:
            p.history[p.at + 1:] = [(url, html)]
            p.at += 1
        _show(R, web, text)
        _tell(R, web, "webView:didCommitNavigation:", navigation)
        _tell_old(R, web, "webView:didCommitLoadForFrame:")
        if p.title:
            _tell_old(R, web, "webView:didReceiveTitle:forFrame:", new_string(R, p.title))
        _tell(R, web, "webView:didFinishNavigation:", navigation)
        _tell_old(R, web, "webView:didFinishLoadForFrame:")

    _soon(R, lambda: _decide(R, web, request, 0 if link else 2 if step else None, go, lambda: setattr(p, "loading", False)))
    return navigation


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
            block = host_block(R, lambda L: go() if L.arg(1) & 0xFFFFFFFF == 1 else stop())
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


def _read(R: Runtime, request: int, url: str):
    from .foundation_net import _req, fetch

    if url in ("", "about:blank"):
        return b"", "text/html", 0
    if url.startswith("data:"):
        import base64

        head, _, body = url[5:].partition(",")
        raw = urllib.parse.unquote_to_bytes(body)
        return base64.b64decode(raw) if head.endswith("base64") else raw, head.split(";")[0] or "text/plain", 0
    data, response, error = fetch(R, _req(R, request))
    mime = response.mime if response and "Content-Type" in response.headers else ""
    return data, mime, error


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


for _cls in ("WKWebView", "WebView"):
    @method(_cls, "reload", "reloadFromOrigin", "reload:", "reloadFromOrigin:")
    def _reload(R, obj, sel):
        p = page(R, obj)
        n = navigate(R, obj, *p.history[p.at], step=0) if p.history else 0
        if p.history:
            p.history.pop(p.at)
            p.at -= 1
        if ":" not in sel:
            R.ret(n)

    @method(_cls, "goBack", "goForward", "goBack:", "goForward:")
    def _go(R, obj, sel):
        p, step = page(R, obj), -1 if "Back" in sel else 1
        ok = 0 <= p.at + step < len(p.history)
        n = navigate(R, obj, *p.history[p.at + step], step=step) if ok else 0
        if ":" not in sel:
            R.ret(n if obj and R.is_kind(obj, "WKWebView") else int(ok))

    @method(_cls, "canGoBack", "canGoForward")
    def _can_go(R, obj, sel):
        p = page(R, obj)
        R.ret(1 if 0 <= p.at + (-1 if "Back" in sel else 1) < len(p.history) else 0)

    @method(_cls, "stopLoading", "stopLoading:")
    def _stop(R, obj, sel):
        p = page(R, obj)
        p.turn += 1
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
_part("WKWebView", "backForwardList", "WKBackForwardList")
_part("WebView", "backForwardList", "WebBackForwardList")


@_new("WKWebViewConfiguration", "copyWithZone:")
def _configuration_copy(R, obj, sel):
    copy = R.alloc(R.host("WKWebViewConfiguration"))
    R.state[("props", copy)] = dict(R.state.get(("props", obj), {}))
    R.ret(copy)


@_new("WKWebViewConfiguration", "setURLSchemeHandler:forURLScheme:")
def _scheme_handler(R, obj, sel):
    pass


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
