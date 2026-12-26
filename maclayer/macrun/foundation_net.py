"""URL loading: NSURLRequest, NSHTTPURLResponse, NSURLSession and its data and download tasks, and
NSURLConnection's synchronous call.

A task runs when it is resumed: the request goes out through Python's urllib (with the host's proxy
settings), then the session delivers the result on its delegate queue (the main queue when it has none)
the way macOS does: the completion handler, or the delegate's didReceiveResponse / didReceiveData /
didCompleteWithError (didFinishDownloadingToURL for a download). Failures become NSURLErrorDomain errors
with Apple's codes.
"""

from __future__ import annotations

import http.client
import os
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, Optional

from .foundation import fill_error, from_python, new_string, py_str
from .foundation_collections import _cls_new, _new
from .libsystem import guest_path_str
from .foundation_extras import data_bytes, file_url, new_data, new_url, url_text
from .objc import Runtime, call_block, host_class

for _n, _s in (("NSURLRequest", "NSObject"), ("NSMutableURLRequest", "NSURLRequest"),
               ("NSURLResponse", "NSObject"), ("NSHTTPURLResponse", "NSURLResponse"),
               ("NSURLSession", "NSObject"), ("NSURLSessionConfiguration", "NSObject"),
               ("NSURLSessionTask", "NSObject"), ("NSURLSessionDataTask", "NSURLSessionTask"),
               ("NSURLSessionDownloadTask", "NSURLSessionTask"), ("NSURLSessionUploadTask", "NSURLSessionDataTask"),
               ("NSURLConnection", "NSObject"), ("NSURLCache", "NSObject"), ("NSHTTPCookieStorage", "NSObject")):
    host_class(_n, _s)

NSURLErrorDomain = "NSURLErrorDomain"
ERR_UNKNOWN, ERR_CANCELLED, ERR_BAD_URL, ERR_TIMED_OUT = -1, -999, -1000, -1001
ERR_CANNOT_FIND_HOST, ERR_CANNOT_CONNECT, ERR_CONNECTION_LOST, ERR_NOT_CONNECTED = -1003, -1004, -1005, -1009
TIMEOUT = 30.0


# ======================================================================= requests

class Request:
    def __init__(self, url: str):
        self.url = url
        self.method = "GET"
        self.headers: dict = {}
        self.body: Optional[bytes] = None
        self.timeout = 60.0
        self.cache_policy = 0


def _req(R: Runtime, obj: int) -> Request:
    st = R.state.get(obj)
    if not isinstance(st, Request):
        st = R.state[obj] = Request("")
    return st


def new_request(R: Runtime, url: str, mutable: bool = False) -> int:
    obj = R.alloc(R.host("NSMutableURLRequest" if mutable else "NSURLRequest"))
    R.state[obj] = Request(url)
    return obj


@_cls_new("NSURLRequest", "requestWithURL:", "requestWithURL:cachePolicy:timeoutInterval:")
def _request_with_url(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    r = R.state[obj] = Request(url_text(R, R.x(2)) if R.x(2) else "")
    if sel.endswith("timeoutInterval:"):
        r.cache_policy, r.timeout = R.x(3), R.d(0)
    R.ret(obj)


@_new("NSURLRequest", "initWithURL:", "initWithURL:cachePolicy:timeoutInterval:")
def _request_init(R, obj, sel):
    r = R.state[obj] = Request(url_text(R, R.x(2)) if R.x(2) else "")
    if sel.endswith("timeoutInterval:"):
        r.cache_policy, r.timeout = R.x(3), R.d(0)
    R.ret(obj)


@_new("NSURLRequest", "URL")
def _request_url(R, obj, sel):
    u = _req(R, obj).url
    R.ret(new_url(R, u) if u else 0)


@_new("NSMutableURLRequest", "setURL:")
def _request_set_url(R, obj, sel):
    _req(R, obj).url = url_text(R, R.x(2)) if R.x(2) else ""


@_new("NSURLRequest", "HTTPMethod")
def _request_method(R, obj, sel):
    R.ret(new_string(R, _req(R, obj).method))


@_new("NSMutableURLRequest", "setHTTPMethod:")
def _request_set_method(R, obj, sel):
    _req(R, obj).method = py_str(R, R.x(2)).upper() if R.x(2) else "GET"


@_new("NSURLRequest", "HTTPBody")
def _request_body(R, obj, sel):
    b = _req(R, obj).body
    R.ret(new_data(R, b) if b is not None else 0)


@_new("NSMutableURLRequest", "setHTTPBody:")
def _request_set_body(R, obj, sel):
    _req(R, obj).body = data_bytes(R, R.x(2)) if R.x(2) else None


@_new("NSURLRequest", "allHTTPHeaderFields")
def _request_headers(R, obj, sel):
    R.ret(from_python(R, dict(_req(R, obj).headers)))


@_new("NSURLRequest", "valueForHTTPHeaderField:")
def _request_header(R, obj, sel):
    want = py_str(R, R.x(2)).lower() if R.x(2) else ""
    for k, v in _req(R, obj).headers.items():
        if k.lower() == want:
            return R.ret(new_string(R, v))
    R.ret(0)


@_new("NSMutableURLRequest", "setValue:forHTTPHeaderField:", "addValue:forHTTPHeaderField:")
def _request_set_header(R, obj, sel):
    r = _req(R, obj)
    name = py_str(R, R.x(3)) if R.x(3) else ""
    if not name:
        return
    value = py_str(R, R.x(2)) if R.x(2) else None
    if value is None:
        r.headers.pop(name, None)
    elif sel.startswith("add") and name in r.headers:
        r.headers[name] += "," + value
    else:
        r.headers[name] = value


@_new("NSMutableURLRequest", "setAllHTTPHeaderFields:")
def _request_set_headers(R, obj, sel):
    from .foundation import to_python
    v = to_python(R, R.x(2)) if R.x(2) else {}
    _req(R, obj).headers = {str(k): str(x) for k, x in (v or {}).items()}


@_new("NSURLRequest", "timeoutInterval")
def _request_timeout(R, obj, sel):
    R.ret_d(_req(R, obj).timeout)


@_new("NSMutableURLRequest", "setTimeoutInterval:")
def _request_set_timeout(R, obj, sel):
    _req(R, obj).timeout = R.d(0)


@_new("NSURLRequest", "cachePolicy")
def _request_cache_policy(R, obj, sel):
    R.ret(_req(R, obj).cache_policy)


@_new("NSMutableURLRequest", "setCachePolicy:", "setHTTPShouldHandleCookies:", "setNetworkServiceType:",
      "setAllowsCellularAccess:", "setHTTPShouldUsePipelining:", "setMainDocumentURL:")
def _request_set_misc(R, obj, sel):
    if sel == "setCachePolicy:":
        _req(R, obj).cache_policy = R.x(2)


@_new("NSURLRequest", "networkServiceType", "HTTPBodyStream", "mainDocumentURL", "HTTPShouldUsePipelining")
def _request_none(R, obj, sel):
    R.ret(0)


@_new("NSURLRequest", "HTTPShouldHandleCookies", "allowsCellularAccess")
def _request_yes(R, obj, sel):
    R.ret(1)


@_new("NSURLRequest", "copy", "copyWithZone:", "mutableCopy", "mutableCopyWithZone:")
def _request_copy(R, obj, sel):
    src = _req(R, obj)
    out = new_request(R, src.url, sel.startswith("mutable") or R.is_kind(obj, "NSMutableURLRequest"))
    dst = R.state[out]
    dst.method, dst.headers, dst.body = src.method, dict(src.headers), src.body
    dst.timeout, dst.cache_policy = src.timeout, src.cache_policy
    R.ret(out)


# ======================================================================= responses

# names a server may write in any case, as macOS gives them to programs
KNOWN_HEADERS = {name.lower(): name for name in (
    "Accept-Ranges Access-Control-Allow-Origin Age Allow Authorization Cache-Control Connection Content-Disposition Content-Encoding "
    "Content-Language Content-Length Content-Location Content-MD5 Content-Range Content-Security-Policy Content-Type Date Etag Expires "
    "Keep-Alive Last-Modified Link Location P3P Pragma Proxy-Authenticate Referer Refresh Retry-After Server Set-Cookie "
    "Strict-Transport-Security Trailer Transfer-Encoding Upgrade Vary Via Warning Www-Authenticate").split()}


class Response:
    def __init__(self, url: str, status: int, headers: dict):
        self.url, self.status, self.headers = url, status, {KNOWN_HEADERS.get(k.lower(), k): v for k, v in headers.items()}

    @property
    def mime(self) -> str:
        return self.headers.get("Content-Type", "application/octet-stream").split(";")[0].strip()

    @property
    def encoding(self) -> Optional[str]:
        ct = self.headers.get("Content-Type", "")
        for part in ct.split(";")[1:]:
            k, _, v = part.strip().partition("=")
            if k.lower() == "charset":
                return v.strip('"')
        return None


def _resp(R: Runtime, obj: int) -> Optional[Response]:
    st = R.state.get(obj)
    return st if isinstance(st, Response) else None


def new_response(R: Runtime, resp: Response) -> int:
    from .cookies import note_answer

    note_answer(R, resp.url, resp.headers)
    http = resp.url.lower().startswith(("http:", "https:"))
    obj = R.alloc(R.host("NSHTTPURLResponse" if http else "NSURLResponse"))
    R.state[obj] = resp
    return obj


@_new("NSURLResponse", "URL")
def _response_url(R, obj, sel):
    r = _resp(R, obj)
    R.ret(new_url(R, r.url) if r else 0)


@_new("NSHTTPURLResponse", "statusCode")
def _response_status(R, obj, sel):
    r = _resp(R, obj)
    R.ret(r.status if r else 0)


@_new("NSHTTPURLResponse", "allHeaderFields")
def _response_headers(R, obj, sel):
    r = _resp(R, obj)
    R.ret(from_python(R, dict(r.headers) if r else {}))


@_new("NSHTTPURLResponse", "valueForHTTPHeaderField:")
def _response_header(R, obj, sel):
    r = _resp(R, obj)
    want = py_str(R, R.x(2)).lower() if R.x(2) else ""
    for k, v in (r.headers.items() if r else ()):
        if k.lower() == want:
            return R.ret(new_string(R, v))
    R.ret(0)


@_new("NSURLResponse", "MIMEType")
def _response_mime(R, obj, sel):
    r = _resp(R, obj)
    R.ret(new_string(R, r.mime) if r else 0)


@_new("NSURLResponse", "textEncodingName")
def _response_encoding(R, obj, sel):
    r = _resp(R, obj)
    R.ret(new_string(R, r.encoding) if r and r.encoding else 0)


@_new("NSURLResponse", "expectedContentLength")
def _response_length(R, obj, sel):
    r = _resp(R, obj)
    n = r.headers.get("Content-Length") if r else None
    R.ret(int(n) if n and n.isdigit() else 0xFFFFFFFFFFFFFFFF)


@_new("NSURLResponse", "suggestedFilename")
def _response_filename(R, obj, sel):
    r = _resp(R, obj)
    name = os.path.basename(urllib.parse.urlparse(r.url).path) if r else ""
    R.ret(new_string(R, name or "Unknown"))


@_cls_new("NSHTTPURLResponse", "localizedStringForStatusCode:")
def _response_status_text(R, cls, sel):
    import http.client
    R.ret(new_string(R, http.client.responses.get(R.x(2), "unknown").lower()))


# ======================================================================= fetching

def _url_error(R: Runtime, code: int, message: str, url: str) -> int:
    err = R.alloc(R.host("NSError"))
    info = from_python(R, {"NSLocalizedDescription": message, "NSErrorFailingURLStringKey": url})
    fill_error(R, err, new_string(R, NSURLErrorDomain), code, info)
    return err


def _headers(message) -> Dict[str, str]:
    """A header given several times is one, its values joined."""
    out: Dict[str, str] = {}
    for k, v in message.items():
        same = next((x for x in out if x.lower() == k.lower()), k)
        out[same] = f"{out[same]}, {v}" if same in out else v
    return out


def _load(req: Request, piece=None):
    """(data bytes, Response or None, 0 or what _url_error takes); touches nothing of the program, so any thread can do it.

    With `piece` the answer goes there as it comes in: first the Response, then bytes; false from it ends the loading."""
    url = req.url
    if url.startswith("file:"):
        from .libsystem import host_path_str
        try:
            with open(host_path_str(urllib.parse.unquote(urllib.parse.urlsplit(url).path)), "rb") as f:
                body = f.read()
            return body, Response(url, 200, {"Content-Length": str(len(body))}), 0
        except OSError as e:
            return b"", None, (-1100, f"The file couldn't be opened. ({e.strerror})", url)
    if not url.lower().startswith(("http:", "https:")):
        return b"", None, (ERR_BAD_URL, "unsupported URL", url)
    headers = {"User-Agent": "maclayer URL loading"}
    headers.update(req.headers)
    r = urllib.request.Request(url, data=req.body, headers=headers, method=req.method)
    try:
        with urllib.request.urlopen(r, timeout=min(req.timeout or TIMEOUT, TIMEOUT)) as h:
            answer = Response(h.geturl(), h.status, _headers(h.headers))
            if piece is None:
                return h.read(), answer, 0
            going = piece(answer)
            while going:
                body = h.read1(65536)
                if not body:
                    if h.length:                          # (how much is still to come: the connection broke off)
                        raise http.client.IncompleteRead(b"", h.length)
                    break
                going = piece(body)
            return b"", answer, 0
    except urllib.error.HTTPError as e:
        body = e.read() if hasattr(e, "read") else b""
        return body, Response(url, e.code, _headers(e.headers) if e.headers else {}), 0
    except urllib.error.URLError as e:
        reason = str(e.reason)
        code = ERR_CANNOT_FIND_HOST if "Name or service" in reason or "getaddrinfo" in reason else ERR_CANNOT_CONNECT
        return b"", None, (code, f"A server with the specified hostname could not be found. ({reason})"
                                     if code == ERR_CANNOT_FIND_HOST else f"Could not connect to the server. ({reason})",
                                     url)
    except TimeoutError:
        return b"", None, (ERR_TIMED_OUT, "The request timed out.", url)
    except (http.client.IncompleteRead, ConnectionError):
        return b"", None, (ERR_CONNECTION_LOST, "The network connection was lost.", url)
    except Exception as e:  # noqa: BLE001
        return b"", None, (ERR_UNKNOWN, f"An unknown error occurred. ({e})", url)


# ======================================================================= sessions

class Session:
    def __init__(self, config: int, delegate: int, queue: int):
        self.config, self.delegate, self.queue = config, delegate, queue
        self.tasks = []
        self.invalid = False
        self.next_id = 1


def fetch(R: Runtime, req: Request):
    """(data bytes, Response or None, NSError or 0)."""
    body, resp, err = _load(req)
    return body, resp, _url_error(R, *err) if err else 0


def fetch_later(R: Runtime, req: Request, done) -> None:
    """Loads while the program goes on, then done(data, Response or None, NSError or 0) from its run loop."""
    import threading

    from .appkit import app_state

    b = app_state(R).backend
    if b is None or not b.waits():                    # (nothing to wait with, or time that only runs when asked)
        return done(*fetch(R, req))
    result: list = []

    def load():
        try:
            result.append(_load(req))
        except Exception as e:  # noqa: BLE001 - the program hears of it as of any other failure
            result.append((b"", None, (-1, str(e), req.url)))
    threading.Thread(target=load, daemon=True).start()

    def look():
        if not result:
            return b.after(0.02, look)
        body, resp, err = result[0]
        done(body, resp, _url_error(R, *err) if err else 0)
    b.after(0.005, look)


def fetch_in_pieces(R: Runtime, req: Request, piece, done) -> None:
    """Like fetch_later, but piece(Response or bytes) hears of the answer as it comes in, from the run loop too."""
    import queue
    import threading

    from .appkit import app_state

    b = app_state(R).backend
    if b is None or not b.waits():
        body, resp, err = _load(req)
        if resp is not None:
            piece(resp)
        if body:
            piece(body)
        return done(resp, _url_error(R, *err) if err else 0)
    came: "queue.Queue" = queue.Queue(64)
    state = {"going": True, "began": False}

    def take(x):
        state["began"] = True
        came.put(("piece", x))
        return state["going"]

    def load():
        try:
            body, resp, err = _load(req, take)
        except Exception as e:  # noqa: BLE001 - the program hears of it as of any other failure
            body, resp, err = b"", None, (-1, str(e), req.url)
        if resp is not None and not state["began"]:       # (a file, or an answer that is an error)
            came.put(("piece", resp))
            if body:
                came.put(("piece", body))
        came.put(("end", (resp, err)))
    threading.Thread(target=load, daemon=True).start()

    def look():
        while True:
            try:
                kind, x = came.get_nowait()
            except queue.Empty:
                return b.after(0.02, look)
            if kind == "end":
                resp, err = x
                return done(resp, _url_error(R, *err) if err else 0)
            state["going"] = piece(x) is not False and state["going"]
    b.after(0.005, look)


class Task:
    def __init__(self, session: int, request: int, handler: int, download: bool):
        self.session, self.request, self.handler, self.download = session, request, handler, download
        self.state = 1          # NSURLSessionTaskStateSuspended
        self.id = 0
        self.response = 0
        self.error = 0
        self.received = 0
        self.expected = -1
        self.description = ""
        self.delegate = 0                                 # its own, asked before the session's


def _session(R: Runtime, obj: int) -> Session:
    st = R.state.get(obj)
    if not isinstance(st, Session):
        st = R.state[obj] = Session(0, 0, 0)
    return st


@_cls_new("NSURLSessionConfiguration", "defaultSessionConfiguration", "ephemeralSessionConfiguration",
          "backgroundSessionConfigurationWithIdentifier:", "backgroundSessionConfiguration:")
def _config(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = {"timeoutIntervalForRequest": 60.0, "timeoutIntervalForResource": 604800.0, "headers": 0}
    R.ret(obj)


def _cfg(R: Runtime, obj: int) -> dict:
    st = R.state.get(obj)
    if not isinstance(st, dict):
        st = R.state[obj] = {"timeoutIntervalForRequest": 60.0, "timeoutIntervalForResource": 604800.0, "headers": 0}
    return st


@_new("NSURLSessionConfiguration", "setTimeoutIntervalForRequest:", "setTimeoutIntervalForResource:")
def _config_set_timeout(R, obj, sel):
    _cfg(R, obj)[sel[3].lower() + sel[4:-1]] = R.d(0)


@_new("NSURLSessionConfiguration", "timeoutIntervalForRequest", "timeoutIntervalForResource")
def _config_timeout(R, obj, sel):
    R.ret_d(_cfg(R, obj).get(sel, 60.0))


@_new("NSURLSessionConfiguration", "setHTTPAdditionalHeaders:")
def _config_set_headers(R, obj, sel):
    _cfg(R, obj)["headers"] = R.x(2)


@_new("NSURLSessionConfiguration", "setRequestCachePolicy:", "setHTTPShouldSetCookies:", "setHTTPCookieAcceptPolicy:",
      "setHTTPMaximumConnectionsPerHost:", "setAllowsCellularAccess:", "setURLCache:", "setHTTPCookieStorage:",
      "setWaitsForConnectivity:", "setDiscretionary:", "setSessionSendsLaunchEvents:", "setNetworkServiceType:",
      "setConnectionProxyDictionary:", "setTLSMinimumSupportedProtocolVersion:", "setHTTPShouldUsePipelining:",
      "setURLCredentialStorage:", "setSharedContainerIdentifier:", "setAllowsExpensiveNetworkAccess:",
      "setAllowsConstrainedNetworkAccess:")
def _config_set_misc(R, obj, sel):
    _cfg(R, obj)[sel[3].lower() + sel[4:-1]] = R.x(2)


@_new("NSURLSessionConfiguration", "requestCachePolicy", "HTTPShouldSetCookies", "HTTPMaximumConnectionsPerHost",
      "allowsCellularAccess", "URLCache", "HTTPCookieStorage", "waitsForConnectivity")
def _config_get_misc(R, obj, sel):
    R.ret(_cfg(R, obj).get(sel[0].lower() + sel[1:] if not sel.startswith("HTTP") and not sel.startswith("URL")
                           else sel, 0))


@_new("NSURLSessionConfiguration", "HTTPAdditionalHeaders")
def _config_headers(R, obj, sel):
    R.ret(_cfg(R, obj).get("headers", 0))


@_new("NSURLSessionConfiguration", "copy", "copyWithZone:")
def _config_copy(R, obj, sel):
    out = R.alloc(R.class_of(obj))
    R.state[out] = dict(_cfg(R, obj))
    R.ret(out)


@_cls_new("NSURLSession", "sharedSession")
def _shared_session(R, cls, sel):
    if "url-shared-session" not in R.data_cells:
        obj = R.alloc(R.by_addr[cls])
        R.state[obj] = Session(0, 0, 0)
        R.data_cells["url-shared-session"] = obj
    R.ret(R.data_cells["url-shared-session"])


@_cls_new("NSURLSession", "sessionWithConfiguration:", "sessionWithConfiguration:delegate:delegateQueue:")
def _session_with(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    delegate = R.x(3) if sel.endswith("delegateQueue:") else 0
    queue = R.x(4) if sel.endswith("delegateQueue:") else 0
    R.state[obj] = Session(R.x(2), delegate, queue)
    R.ret(obj)


@_new("NSURLSession", "configuration")
def _session_config(R, obj, sel):
    R.ret(_session(R, obj).config)


@_new("NSURLSession", "delegate")
def _session_delegate(R, obj, sel):
    R.ret(_session(R, obj).delegate)


@_new("NSURLSession", "delegateQueue")
def _session_queue(R, obj, sel):
    q = _session(R, obj).queue
    R.ret(q or R.send(R.host("NSOperationQueue").addr, "mainQueue"))


def _new_task(R: Runtime, session: int, request: int, handler: int, download: bool, upload_body=None) -> int:
    s = _session(R, session)
    obj = R.alloc(R.host("NSURLSessionDownloadTask" if download else "NSURLSessionDataTask"))
    if upload_body is not None:
        _req(R, request).body = upload_body
    t = Task(session, request, R.send(handler, "copy") if handler else 0, download)
    t.id = s.next_id
    s.next_id += 1
    R.state[obj] = t
    s.tasks.append(obj)
    return obj


def _request_arg(R: Runtime, arg: int) -> int:
    if arg and R.is_kind(arg, "NSURLRequest"):
        return arg
    return new_request(R, url_text(R, arg) if arg else "")


for _kind in ("data", "download"):
    for _form in ("URL", "Request"):
        def _make_task(R, obj, sel, _k=_kind):
            handler = R.x(3) if sel.endswith("completionHandler:") else 0
            R.ret(_new_task(R, obj, _request_arg(R, R.x(2)), handler, _k == "download"))
        _new("NSURLSession", f"{_kind}TaskWith{_form}:", f"{_kind}TaskWith{_form}:completionHandler:")(_make_task)


@_new("NSURLSession", "uploadTaskWithRequest:fromData:", "uploadTaskWithRequest:fromData:completionHandler:")
def _upload_task(R, obj, sel):
    handler = R.x(4) if sel.endswith("completionHandler:") else 0
    body = data_bytes(R, R.x(3)) if R.x(3) else b""
    R.ret(_new_task(R, obj, _request_arg(R, R.x(2)), handler, False, body))


@_new("NSURLSession", "invalidateAndCancel", "finishTasksAndInvalidate")
def _session_invalidate(R, obj, sel):
    s = _session(R, obj)
    s.invalid = True
    if sel == "invalidateAndCancel":
        for t in list(s.tasks):
            R.send(t, "cancel")


@_new("NSURLSession", "getAllTasksWithCompletionHandler:", "getTasksWithCompletionHandler:")
def _session_get_tasks(R, obj, sel):
    from .foundation import new_array
    live = [t for t in _session(R, obj).tasks if R.state[t].state in (0, 1)]
    if sel.startswith("getAll"):
        call_block(R, R.x(2), new_array(R, live))
    else:
        call_block(R, R.x(2), new_array(R, [t for t in live if not R.state[t].download]), new_array(R, []),
                   new_array(R, [t for t in live if R.state[t].download]))


def _deliver(R: Runtime, session: int, fn) -> None:
    """Run fn on the session's delegate queue (the main queue when it has none or it is the main one)."""
    from .appkit import app_state
    backend = app_state(R).backend
    if backend is not None:
        backend.after(0.0, fn)
    else:
        fn()


def _apply_config(R: Runtime, task: Task) -> Request:
    req = _req(R, task.request)
    s = _session(R, task.session)
    if s.config:
        cfg = _cfg(R, s.config)
        if cfg.get("headers"):
            from .foundation import to_python
            extra = to_python(R, cfg["headers"]) or {}
            for k, v in extra.items():
                req.headers.setdefault(str(k), str(v))
        req.timeout = min(req.timeout, cfg.get("timeoutIntervalForRequest", req.timeout))
    from .cookies import header_for

    if not any(k.lower() == "cookie" for k in req.headers):
        cookies = header_for(R, req.url)
        if cookies:
            req.headers["Cookie"] = cookies
    return req


def _listener(R: Runtime, t: Task, sel: str) -> int:
    """Who of the task's delegate and the session's wants to hear it."""
    return next((d for d in (t.delegate, _session(R, t.session).delegate) if d and R.responds(d, sel)), 0)


def _run_task(R: Runtime, obj: int) -> None:
    t: Task = R.state[obj]
    if t.state != 0:
        return
    if t.handler or t.download:
        fetch_later(R, _apply_config(R, t), lambda body, resp, err: _task_done(R, obj, body, resp, err))
    else:
        fetch_in_pieces(R, _apply_config(R, t), lambda x: _task_piece(R, obj, x), lambda resp, err: _task_ended(R, obj, resp, err))


def _task_piece(R: Runtime, obj: int, x) -> bool:
    t: Task = R.state[obj]
    if t.state != 0:                     # cancelled meanwhile
        return False
    if isinstance(x, Response):
        t.response = new_response(R, x)
        length = next((v for k, v in x.headers.items() if k.lower() == "content-length"), "")
        t.expected = int(length) if str(length).isdigit() else -1
        sel = "URLSession:dataTask:didReceiveResponse:completionHandler:"
        d = _listener(R, t, sel)
        if d:
            from .appkit_controls import noop_block
            R.send(d, sel, t.session, obj, t.response, noop_block(R))
    else:
        t.received += len(x)
        d = _listener(R, t, "URLSession:dataTask:didReceiveData:")
        if d:
            R.send(d, "URLSession:dataTask:didReceiveData:", t.session, obj, new_data(R, x))
    return t.state == 0


def _task_ended(R: Runtime, obj: int, _resp, err: int) -> None:
    t: Task = R.state[obj]
    if t.state != 0:
        return
    t.error, t.state = err, 3
    d = _listener(R, t, "URLSession:task:didCompleteWithError:")
    if d:
        R.send(d, "URLSession:task:didCompleteWithError:", t.session, obj, err)


@_new("NSURLSessionTask", "setDelegate:")
def _task_set_delegate(R, obj, sel):
    t = R.state.get(obj)
    if isinstance(t, Task):
        t.delegate = R.send(R.x(2), "retain") if R.x(2) else 0


@_new("NSURLSessionTask", "delegate")
def _task_delegate(R, obj, sel):
    t = R.state.get(obj)
    R.ret(t.delegate if isinstance(t, Task) else 0)


def _task_done(R: Runtime, obj: int, body: bytes, resp, err: int) -> None:
    t: Task = R.state[obj]
    if t.state != 0:                     # cancelled meanwhile
        return
    t.response = new_response(R, resp) if resp else 0
    t.error = err
    t.received = len(body)
    t.state = 3                          # completed
    s = _session(R, t.session)
    if t.download:
        location = 0
        if not err:
            fd, path = tempfile.mkstemp(prefix="CFNetworkDownload_", suffix=".tmp")
            with os.fdopen(fd, "wb") as f:
                f.write(body)
            location = new_url(R, file_url(guest_path_str(path)))
        if t.handler:
            call_block(R, t.handler, location, t.response, err)
        elif s.delegate:
            if location and R.responds(s.delegate, "URLSession:downloadTask:didFinishDownloadingToURL:"):
                R.send(s.delegate, "URLSession:downloadTask:didFinishDownloadingToURL:", t.session, obj, location)
            if R.responds(s.delegate, "URLSession:task:didCompleteWithError:"):
                R.send(s.delegate, "URLSession:task:didCompleteWithError:", t.session, obj, err)
        return
    data = new_data(R, body) if not err else 0
    call_block(R, t.handler, data, t.response, err)


@_new("NSURLSessionTask", "resume")
def _task_resume(R, obj, sel):
    t = R.state.get(obj)
    if isinstance(t, Task) and t.state == 1:
        t.state = 0                      # running
        _deliver(R, t.session, lambda: _run_task(R, obj))


@_new("NSURLSessionTask", "suspend")
def _task_suspend(R, obj, sel):
    pass


@_new("NSURLSessionTask", "cancel")
def _task_cancel(R, obj, sel):
    t = R.state.get(obj)
    if not isinstance(t, Task) or t.state == 3:
        return
    was_running = t.state == 0
    t.state = 3
    t.error = _url_error(R, ERR_CANCELLED, "cancelled", _req(R, t.request).url)

    def report():
        if t.handler:
            call_block(R, t.handler, 0, 0, t.error)
            return
        d = _listener(R, t, "URLSession:task:didCompleteWithError:")
        if d:
            R.send(d, "URLSession:task:didCompleteWithError:", t.session, obj, t.error)
    if was_running or t.handler:
        _deliver(R, t.session, report)


@_new("NSURLSessionTask", "state")
def _task_state(R, obj, sel):
    t = R.state.get(obj)
    R.ret(t.state if isinstance(t, Task) else 3)


@_new("NSURLSessionTask", "taskIdentifier")
def _task_id(R, obj, sel):
    t = R.state.get(obj)
    R.ret(t.id if isinstance(t, Task) else 0)


@_new("NSURLSessionTask", "originalRequest", "currentRequest")
def _task_request(R, obj, sel):
    t = R.state.get(obj)
    R.ret(t.request if isinstance(t, Task) else 0)


@_new("NSURLSessionTask", "response")
def _task_response(R, obj, sel):
    t = R.state.get(obj)
    R.ret(t.response if isinstance(t, Task) else 0)


@_new("NSURLSessionTask", "error")
def _task_error(R, obj, sel):
    t = R.state.get(obj)
    R.ret(t.error if isinstance(t, Task) else 0)


@_new("NSURLSessionTask", "countOfBytesReceived", "countOfBytesExpectedToReceive", "countOfBytesSent",
      "countOfBytesExpectedToSend")
def _task_counts(R, obj, sel):
    t = R.state.get(obj)
    v = t.received if isinstance(t, Task) and sel == "countOfBytesReceived" else 0
    R.ret(v)


@_new("NSURLSessionTask", "setTaskDescription:")
def _task_set_description(R, obj, sel):
    t = R.state.get(obj)
    if isinstance(t, Task):
        t.description = py_str(R, R.x(2)) if R.x(2) else ""


@_new("NSURLSessionTask", "taskDescription")
def _task_description(R, obj, sel):
    t = R.state.get(obj)
    R.ret(new_string(R, t.description) if isinstance(t, Task) and t.description else 0)


@_new("NSURLSessionTask", "setPriority:", "setEarliestBeginDate:", "setCountOfBytesClientExpectsToSend:",
      "setCountOfBytesClientExpectsToReceive:", "setPrefersIncrementalDelivery:")
def _task_noop(R, obj, sel):
    pass


@_new("NSURLSessionTask", "progress")
def _task_progress(R, obj, sel):
    p = R.send(R.host("NSProgress").addr, "progressWithTotalUnitCount:", 1)
    t = R.state.get(obj)
    if isinstance(t, Task) and t.state == 3 and p:
        R.send(p, "setCompletedUnitCount:", 1)
    R.ret(p)


# ======================================================================= NSURLConnection, caches, cookies

@_cls_new("NSURLConnection", "sendSynchronousRequest:returningResponse:error:")
def _connection_sync(R, cls, sel):
    req = _req(R, R.x(2))
    body, resp, err = fetch(R, req)
    if R.x(3):
        R.m.put_u64(R.x(3), new_response(R, resp) if resp else 0)
    if err:
        if R.x(4):
            R.m.put_u64(R.x(4), err)
        return R.ret(0)
    R.ret(new_data(R, body))


@_cls_new("NSURLConnection", "sendAsynchronousRequest:queue:completionHandler:")
def _connection_async(R, cls, sel):
    req_obj, handler = R.x(2), R.send(R.x(4), "copy") or R.x(4)

    def done(body, resp, err):
        call_block(R, handler, new_response(R, resp) if resp else 0, new_data(R, body) if not err else 0, err)
    _deliver(R, 0, lambda: fetch_later(R, _req(R, req_obj), done))


# ---- with a delegate; and NSURLDownload, which writes a file

class Load:
    def __init__(self, request: int, delegate: int):
        self.request, self.delegate = request, delegate
        self.over = self.started = False
        self.path, self.replaces = "", True


def _tell(R: Runtime, obj: int, sel: str, *args) -> int:
    d = R.state[obj].delegate
    return R.send(d, sel, obj, *args) if d and R.responds(d, sel) else 0


def _start_load(R: Runtime, obj: int) -> None:
    ld: Load = R.state[obj]
    if ld.started or ld.over:
        return
    ld.started = True
    download = R.is_kind(obj, "NSURLDownload")

    def done(body, resp, err):
        if ld.over:                                       # cancelled
            return
        ld.over = True
        if err:
            return _tell(R, obj, "download:didFailWithError:" if download else "connection:didFailWithError:", err)
        answer = new_response(R, resp) if resp else 0
        if not download:
            _tell(R, obj, "connection:didReceiveResponse:", answer)
            if body:
                _tell(R, obj, "connection:didReceiveData:", new_data(R, body))
            return _tell(R, obj, "connectionDidFinishLoading:")
        _tell(R, obj, "download:didReceiveResponse:", answer)
        name = R.send(answer, "suggestedFilename") if answer else new_string(R, "Unknown")
        if not ld.path:
            _tell(R, obj, "download:decideDestinationWithSuggestedFilename:", name)
        path = ld.path or f"{guest_path_str(tempfile.gettempdir())}/{py_str(R, name)}"
        try:
            host = R.m.map_path(path)
            stem, ext = os.path.splitext(host)
            n = 1
            while not ld.replaces and os.path.exists(host):
                host, n = f"{stem}-{n}{ext}", n + 1
            with open(host, "wb") as f:
                f.write(body)
        except OSError as e:
            return _tell(R, obj, "download:didFailWithError:", _url_error(R, -3000, e.strerror or str(e), _req(R, ld.request).url))
        _tell(R, obj, "download:didCreateDestination:", new_string(R, path))
        _tell(R, obj, "download:didReceiveDataOfLength:", len(body))
        _tell(R, obj, "downloadDidFinish:")

    def begin():
        if download:
            _tell(R, obj, "downloadDidBegin:")
        fetch_later(R, _req(R, ld.request), done)
    _deliver(R, 0, begin)


host_class("NSURLDownload", "NSObject")


@_new("NSURLConnection", "initWithRequest:delegate:", "initWithRequest:delegate:startImmediately:")
@_new("NSURLDownload", "initWithRequest:delegate:")
def _load_init(R, obj, sel):
    now = R.x(4) & 0xFF if sel.endswith("startImmediately:") else 1
    R.state[obj] = Load(R.send(R.x(2), "copy") or R.x(2), R.x(3))
    if now:
        _start_load(R, obj)
    R.ret(obj)


@_cls_new("NSURLConnection", "connectionWithRequest:delegate:")
def _connection_new(R, cls, sel):
    R.ret(R.send(R.send(cls, "alloc"), "initWithRequest:delegate:", R.x(2), R.x(3)))


@_cls_new("NSURLConnection", "canHandleRequest:")
def _connection_can(R, cls, sel):
    R.ret(int(_req(R, R.x(2)).url.lower().startswith(("http:", "https:", "file:"))))


@_new("NSURLConnection", "start")
def _connection_start(R, obj, sel):
    _start_load(R, obj)


@_new("NSURLConnection", "cancel")
@_new("NSURLDownload", "cancel")
def _load_cancel(R, obj, sel):
    R.state[obj].over = True


@_new("NSURLConnection", "originalRequest", "currentRequest")
@_new("NSURLDownload", "request")
def _load_request(R, obj, sel):
    R.ret(R.state[obj].request)


@_new("NSURLConnection", "scheduleInRunLoop:forMode:", "unscheduleFromRunLoop:forMode:", "setDelegateQueue:")
@_new("NSURLDownload", "setDeletesFileUponFailure:")
def _load_nothing(R, obj, sel):
    pass


@_new("NSURLDownload", "deletesFileUponFailure")
def _load_deletes(R, obj, sel):
    R.ret(1)


@_new("NSURLDownload", "setDestination:allowOverwrite:")
def _load_destination(R, obj, sel):
    R.state[obj].path, R.state[obj].replaces = py_str(R, R.x(2)), bool(R.x(3) & 0xFF)


@_cls_new("NSURLCache", "sharedURLCache")
def _shared_cache(R, cls, sel):
    if "url-cache" not in R.data_cells:
        R.data_cells["url-cache"] = R.alloc(R.by_addr[cls])
    R.ret(R.data_cells["url-cache"])


@_new("NSURLCache", "removeAllCachedResponses", "removeCachedResponseForRequest:", "setMemoryCapacity:",
      "setDiskCapacity:", "storeCachedResponse:forRequest:")
def _cache_noop(R, obj, sel):
    pass


@_new("NSURLCache", "cachedResponseForRequest:", "currentMemoryUsage", "currentDiskUsage")
def _cache_zero(R, obj, sel):
    R.ret(0)


@_cls_new("NSHTTPCookieStorage", "sharedHTTPCookieStorage")
def _cookie_storage(R, cls, sel):
    if "cookie-storage" not in R.data_cells:
        R.data_cells["cookie-storage"] = R.alloc(R.by_addr[cls])
    R.ret(R.data_cells["cookie-storage"])

