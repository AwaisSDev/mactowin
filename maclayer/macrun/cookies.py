"""Cookies (NSHTTPCookie, NSHTTPCookieStorage): what servers set goes along with the next requests, for as long as the program runs."""

from __future__ import annotations

import re
import time
import urllib.parse
from email.utils import parsedate_to_datetime
from typing import Dict, List, NamedTuple, Optional, Tuple

from .foundation import new_array, new_string, py_str, to_python
from .foundation_collections import _cls_new, _new, new_dictionary
from .objc import KNOWN_STRING_CONSTANTS, Runtime, host_class

host_class("NSHTTPCookie", "NSObject")

for _word, _value in (("Name", "Name"), ("Value", "Value"), ("OriginURL", "OriginURL"), ("Version", "Version"), ("Domain", "Domain"),
                      ("Path", "Path"), ("Secure", "Secure"), ("Expires", "Expires"), ("Comment", "Comment"), ("CommentURL", "CommentURL"),
                      ("Discard", "Discard"), ("MaximumAge", "Max-Age"), ("Port", "Port"), ("SameSitePolicy", "SameSite"),
                      ("SameSiteLax", "lax"), ("SameSiteStrict", "strict")):
    KNOWN_STRING_CONSTANTS[f"_NSHTTPCookie{_word}"] = _value


class Cookie(NamedTuple):
    name: str
    value: str
    domain: str                                           # with a dot in front when it is for the names below too
    path: str = "/"
    expires: Optional[float] = None                       # in seconds since 1970; none: until the program ends
    secure: bool = False
    http_only: bool = False
    same_site: str = ""

    def suits(self, url: str) -> bool:
        u = urllib.parse.urlsplit(url)
        host, path = (u.hostname or "").lower(), u.path or "/"
        domain = self.domain.lower()
        if host != domain.lstrip(".") and not (domain.startswith(".") and host.endswith(domain)):
            return False
        if path != self.path and not path.startswith(self.path.rstrip("/") + "/"):
            return False
        return (u.scheme == "https" or not self.secure) and (self.expires is None or self.expires > time.time())


def parse(header: str, url: str) -> List[Cookie]:
    """The cookies in Set-Cookie headers joined by commas (dates have commas too)."""
    out, u = [], urllib.parse.urlsplit(url)
    for text in re.split(r",(?=\s*[^;,=\s]+=)", header):
        first, *rest = text.split(";")
        name, eq, value = first.strip().partition("=")
        if not eq or not name:
            continue
        marks = {k.strip().lower(): v.strip() for k, _, v in (r.partition("=") for r in rest)}
        expires = None
        if re.fullmatch(r"-?\d+", marks.get("max-age", "")):
            expires = time.time() + int(marks["max-age"])
        elif marks.get("expires"):
            try:
                expires = parsedate_to_datetime(marks["expires"].replace("-", " ")).timestamp()
            except (TypeError, ValueError):
                pass
        domain = marks.get("domain", "").lstrip(".")
        host = u.hostname or ""
        if domain and host != domain and not host.endswith("." + domain):
            continue                                      # not its to set
        path = marks.get("path", "")
        if not path.startswith("/"):
            path = u.path.rpartition("/")[0] or "/"
        out.append(Cookie(name, value.strip().strip('"'), "." + domain if domain else host, path, expires,
                          "secure" in marks, "httponly" in marks, marks.get("samesite", "").lower()))
    return out


class Jar:
    def __init__(self):
        self.cookies: Dict[Tuple[str, str, str], Cookie] = {}
        self.policy = 0                                   # NSHTTPCookieAcceptPolicyAlways

    def add(self, c: Cookie) -> None:
        key = (c.name, c.domain.lower(), c.path)
        if c.expires is not None and c.expires <= time.time():
            self.cookies.pop(key, None)
        else:
            self.cookies[key] = c

    def suiting(self, url: str) -> List[Cookie]:
        return sorted((c for c in self.cookies.values() if c.suits(url)), key=lambda c: -len(c.path))


def jar(R: Runtime) -> Jar:
    return R.data_cells.setdefault("cookies", Jar())


def header_for(R: Runtime, url: str) -> str:
    return "; ".join(f"{c.name}={c.value}" for c in jar(R).suiting(url))


def note_answer(R: Runtime, url: str, headers: Dict[str, str]) -> None:
    """Keep what a server's answer sets."""
    if jar(R).policy == 1:
        return
    for k, v in headers.items():
        if k.lower() == "set-cookie":
            for c in parse(v, url):
                jar(R).add(c)


# ======================================================================= as objects

def new_cookie(R: Runtime, c: Cookie) -> int:
    obj = R.alloc(R.host("NSHTTPCookie"))
    R.state[obj] = c
    return obj


def _objects(R: Runtime, arr: int) -> List[int]:
    return [R.send(arr, "objectAtIndex:", i) for i in range(R.send(arr, "count"))] if arr else []


@_cls_new("NSHTTPCookie", "cookieWithProperties:")
def _made(R, cls, sel):
    R.ret(R.send(R.send(cls, "alloc"), "initWithProperties:", R.x(2)))


@_new("NSHTTPCookie", "initWithProperties:")
def _init(R, obj, sel):
    given = R.x(2)

    def text(key: str) -> str:
        v = R.send(given, "objectForKey:", new_string(R, key))
        return "" if not v else py_str(R, v if R.is_kind(v, "NSString") else R.send(v, "absoluteString" if R.is_kind(v, "NSURL") else "description"))
    name, origin = text("Name"), urllib.parse.urlsplit(text("OriginURL"))
    domain, path = text("Domain") or origin.hostname or "", text("Path") or origin.path or ""
    if not name or not domain or not path:
        return R.ret(0)
    expires, date = None, R.send(given, "objectForKey:", new_string(R, "Expires"))
    if text("Max-Age"):
        expires = time.time() + float(text("Max-Age"))
    elif date and R.is_kind(date, "NSDate"):
        expires = R.send(date, "timeIntervalSince1970", float_result=True)
    R.state[obj] = Cookie(name, text("Value"), domain, path, expires, text("Secure").upper() in ("TRUE", "YES", "1"), False, text("SameSite"))
    R.ret(obj)


@_cls_new("NSHTTPCookie", "cookiesWithResponseHeaderFields:forURL:")
def _from_answer(R, cls, sel):
    url = py_str(R, R.send(R.x(3), "absoluteString"))
    headers = to_python(R, R.x(2)) or {}
    R.ret(new_array(R, [new_cookie(R, c) for k, v in headers.items() if str(k).lower() == "set-cookie" for c in parse(str(v), url)]))


@_cls_new("NSHTTPCookie", "requestHeaderFieldsWithCookies:")
def _to_request(R, cls, sel):
    cookies = [R.state[c] for c in _objects(R, R.x(2))]
    R.ret(new_dictionary(R, [(new_string(R, "Cookie"), new_string(R, "; ".join(f"{c.name}={c.value}" for c in cookies)))] if cookies else []))


@_new("NSHTTPCookie", "name", "value", "domain", "path", "sameSitePolicy", "comment", "commentURL", "portList")
def _text(R, obj, sel):
    c = R.state[obj]
    v = {"name": c.name, "value": c.value, "domain": c.domain, "path": c.path, "sameSitePolicy": c.same_site or None}.get(sel)
    R.ret(new_string(R, v) if v is not None else 0)


@_new("NSHTTPCookie", "isSecure", "isHTTPOnly", "isSessionOnly", "version")
def _marks(R, obj, sel):
    c = R.state[obj]
    R.ret(int({"isSecure": c.secure, "isHTTPOnly": c.http_only, "isSessionOnly": c.expires is None}.get(sel, 0)))


@_new("NSHTTPCookie", "expiresDate")
def _expires(R, obj, sel):
    at = R.state[obj].expires
    R.ret(R.send(R.host("NSDate").addr, "dateWithTimeIntervalSince1970:", fargs=(at,)) if at is not None else 0)


@_new("NSHTTPCookie", "properties")
def _properties(R, obj, sel):
    c = R.state[obj]
    entries = [("Name", c.name), ("Value", c.value), ("Domain", c.domain), ("Path", c.path)]
    if c.secure:
        entries.append(("Secure", "TRUE"))
    if c.same_site:
        entries.append(("SameSite", c.same_site))
    out = [(new_string(R, k), new_string(R, v)) for k, v in entries]
    if c.expires is not None:
        out.append((new_string(R, "Expires"), R.send(obj, "expiresDate")))
    R.ret(new_dictionary(R, out))


@_new("NSHTTPCookie", "isEqual:")
def _equal(R, obj, sel):
    R.ret(int(R.state.get(R.x(2)) == R.state[obj]))


@_new("NSHTTPCookie", "hash")
def _hash(R, obj, sel):
    R.ret(hash(R.state[obj]) & 0x7FFFFFFFFFFFFFFF)


@_new("NSHTTPCookieStorage", "cookies", "cookiesForURL:")
def _stored(R, obj, sel):
    found = jar(R).suiting(py_str(R, R.send(R.x(2), "absoluteString"))) if ":" in sel else list(jar(R).cookies.values())
    R.ret(new_array(R, [new_cookie(R, c) for c in found]))


@_new("NSHTTPCookieStorage", "setCookie:", "deleteCookie:")
def _store(R, obj, sel):
    c = R.state.get(R.x(2))
    if isinstance(c, Cookie):
        if sel == "setCookie:":
            jar(R).add(c)
        else:
            jar(R).cookies.pop((c.name, c.domain.lower(), c.path), None)


@_new("NSHTTPCookieStorage", "setCookies:forURL:mainDocumentURL:")
def _store_all(R, obj, sel):
    for o in _objects(R, R.x(2)):
        jar(R).add(R.state[o])


@_new("NSHTTPCookieStorage", "removeCookiesSinceDate:")
def _forget(R, obj, sel):
    jar(R).cookies.clear()


@_new("NSHTTPCookieStorage", "cookieAcceptPolicy")
def _policy(R, obj, sel):
    R.ret(jar(R).policy)


@_new("NSHTTPCookieStorage", "setCookieAcceptPolicy:")
def _set_policy(R, obj, sel):
    jar(R).policy = R.x(2)
