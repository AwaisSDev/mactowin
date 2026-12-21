"""NSPredicate: the predicate format language, parsed and evaluated against the program's objects.

Supported: comparisons (= == != <> < > <= >= BEGINSWITH ENDSWITH CONTAINS LIKE MATCHES IN BETWEEN, with the
[c] and [d] modifiers), AND/OR/NOT (&& || !), ANY/ALL/NONE, TRUEPREDICATE/FALSEPREDICATE, SELF, key paths
(through KVC, with @count and the other operators), $VARIABLES, %@ %K and numeric arguments, literals and
{ lists }; compound predicates and block predicates. Anything else in a format raises
NSInvalidArgumentException, as Foundation does for a format it cannot parse.
"""

from __future__ import annotations

import re
from typing import Callable, List

from .foundation import _signed, bool_number, new_array, new_number, new_string, py_str
from .foundation_collections import _cls_new, _items, _new, _raise, compare
from .foundation_misc import Regex, _folded
from .objc import Runtime, call_block, host_class

for _n, _s in (("NSPredicate", "NSObject"), ("NSCompoundPredicate", "NSPredicate"),
               ("NSComparisonPredicate", "NSPredicate"), ("NSExpression", "NSObject")):
    host_class(_n, _s)


class Predicate:
    """test(object, variables) -> bool, and the format that describes it."""

    def __init__(self, test: Callable[[int, int], bool], text: str, kind: int = -1, parts=()):
        self.test, self.text, self.kind, self.parts = test, text, kind, list(parts)


class ParseError(ValueError):
    pass


_TOKEN = re.compile(r"""\s*(?:
    (?P<string>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')
  | (?P<number>-?(?:0[xX][0-9a-fA-F]+|\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+))
  | (?P<arg>%(?:@|K|(?:ll|l|h|q|z)?[diuxX]|l?f|g))
  | (?P<op>==|=<|=>|!=|<>|<=|>=|&&|\|\||[=<>!(){},\[\]])
  | (?P<word>[$@#]?[A-Za-z_][A-Za-z0-9_]*(?:\.[@A-Za-z_][A-Za-z0-9_]*)*)
)""", re.X)
_COMPARE = {"=": "==", "==": "==", "!=": "!=", "<>": "!=", "<": "<", ">": ">", "<=": "<=", "=<": "<=",
            ">=": ">=", "=>": ">="}
_WORDS = ("BEGINSWITH", "ENDSWITH", "CONTAINS", "LIKE", "MATCHES", "IN", "BETWEEN")


class Parser:
    def __init__(self, R: Runtime, fmt: str, take: Callable[[str], object]):
        self.R, self.take = R, take
        self.tokens, pos = [], 0
        while fmt[pos:].strip():
            m = _TOKEN.match(fmt, pos)
            if not m:
                raise ParseError(fmt)
            self.tokens.append((m.lastgroup, m.group(m.lastgroup)))
            pos = m.end()
        self.fmt, self.i = fmt, 0

    # ---------------------------------------------------------------- tokens
    def peek(self, *ops) -> bool:
        if self.i >= len(self.tokens):
            return False
        kind, t = self.tokens[self.i]
        return kind in ("op", "word") and t.upper() in ops

    def eat(self, *ops) -> bool:
        if self.peek(*ops):
            self.i += 1
            return True
        return False

    def need(self, op: str) -> None:
        if not self.eat(op):
            raise ParseError(self.fmt)

    # ---------------------------------------------------------------- grammar
    def parse(self) -> Predicate:
        p = self.either()
        if self.i != len(self.tokens):
            raise ParseError(self.fmt)
        return p

    def either(self) -> Predicate:
        parts = [self.both()]
        while self.eat("OR", "||"):
            parts.append(self.both())
        return parts[0] if len(parts) == 1 else compound(2, parts)

    def both(self) -> Predicate:
        parts = [self.negated()]
        while self.eat("AND", "&&"):
            parts.append(self.negated())
        return parts[0] if len(parts) == 1 else compound(1, parts)

    def negated(self) -> Predicate:
        if self.eat("NOT", "!"):
            return compound(0, [self.negated()])
        if self.peek("("):                       # a parenthesized predicate, or an expression in parentheses
            start = self.i
            self.i += 1
            try:
                p = self.either()
                self.need(")")
                return p
            except ParseError:
                self.i = start
        return self.comparison()

    def comparison(self) -> Predicate:
        if self.eat("TRUEPREDICATE"):
            return Predicate(lambda o, v: True, "TRUEPREDICATE")
        if self.eat("FALSEPREDICATE"):
            return Predicate(lambda o, v: False, "FALSEPREDICATE")
        quant = next((q for q in ("ANY", "SOME", "ALL", "NONE") if self.eat(q)), "")
        left, lt = self.expression()
        negate = self.eat("NOT")
        kind, tok = self.tokens[self.i] if self.i < len(self.tokens) else ("", "")
        op = _COMPARE.get(tok) if kind == "op" else tok.upper() if tok.upper() in _WORDS else None
        if op is None:
            raise ParseError(self.fmt)
        self.i += 1
        mods = ""
        if self.eat("["):
            kind, mods = self.tokens[self.i]
            self.i += 1
            self.need("]")
            if not re.fullmatch("[cdnl]+", mods):
                raise ParseError(self.fmt)
        right, rt = self.expression()
        R, opts = self.R, (1 if "c" in mods else 0) | (128 if "d" in mods else 0)

        def test(obj, variables):
            a, b = left(obj, variables), right(obj, variables)
            if quant:
                hits = [holds(R, op, x, b, opts) for x in _items(R, a)]
                return any(hits) if quant in ("ANY", "SOME") else all(hits) if quant == "ALL" else not any(hits)
            return holds(R, op, a, b, opts) != negate
        text = f"{quant + ' ' if quant else ''}{lt} {op}{'[' + mods + ']' if mods else ''} {rt}"
        return Predicate(test, f"NOT {text}" if negate else text)

    def expression(self):
        """(value(object, variables), its text)"""
        if self.i >= len(self.tokens):
            raise ParseError(self.fmt)
        R, (kind, t) = self.R, self.tokens[self.i]
        self.i += 1
        if kind == "string":
            text = re.sub(r"\\(.)", r"\1", t[1:-1])
            s = new_string(R, text)
            return (lambda o, v: s), f'"{text}"'
        if kind == "number":
            n = int(t, 16) if "x" in t.lower() else float(t) if re.search("[.eE]", t) else int(t)
            return self.constant(new_number(R, n, "d" if isinstance(n, float) else "q"), t)
        if kind == "arg":
            if t == "%K":
                return self.key_path(py_str(R, self.take("@")))
            v = self.take(t[1:])
            if t == "%@":
                text = "nil" if not v else py_str(R, R.send(v, "description"))
                return (lambda o, _v: v), f'"{text}"' if v and R.is_kind(v, "NSString") else text
            return self.constant(new_number(R, v, "d" if isinstance(v, float) else "q"), str(v))
        if t == "{":
            items, texts = [], []
            while not self.peek("}"):
                e, et = self.expression()
                items.append(e)
                texts.append(et)
                if not self.eat(","):
                    break
            self.need("}")
            return (lambda o, v: new_array(R, [e(o, v) for e in items])), "{" + ", ".join(texts) + "}"
        if t == "(":
            e = self.expression()
            self.need(")")
            return e
        if kind != "word":
            raise ParseError(self.fmt)
        up = t.upper()
        if up in ("NIL", "NULL"):
            return (lambda o, v: 0), "nil"
        if up in ("YES", "TRUE", "NO", "FALSE"):
            return self.constant(bool_number(R, up in ("YES", "TRUE")), "1" if up in ("YES", "TRUE") else "0")
        if t.startswith("$"):
            key = new_string(R, t[1:])
            return (lambda o, v: R.send(v, "objectForKey:", key) if v else 0), t
        if up in _WORDS or up in ("AND", "OR", "NOT"):
            raise ParseError(self.fmt)
        return self.key_path(t[1:] if t.startswith("#") else t)

    @staticmethod
    def constant(obj: int, text: str):
        return (lambda o, v: obj), text

    def key_path(self, path: str):
        R = self.R
        if path.upper() == "SELF":
            return (lambda o, v: o), "SELF"
        key = new_string(R, path[5:] if path.upper().startswith("SELF.") else path)
        return (lambda o, v: R.send(o, "valueForKeyPath:", key) if o else 0), path


def compound(kind: int, parts: List[Predicate]) -> Predicate:
    """kind: NSNotPredicateType 0, NSAndPredicateType 1, NSOrPredicateType 2."""
    if kind == 0:
        return Predicate(lambda o, v: not parts[0].test(o, v), f"NOT {_wrap(parts[0])}", 0, parts)
    text = (" AND " if kind == 1 else " OR ").join(_wrap(p) for p in parts) or \
        ("TRUEPREDICATE" if kind == 1 else "FALSEPREDICATE")
    combine = all if kind == 1 else any
    return Predicate(lambda o, v: combine(p.test(o, v) for p in parts), text, kind, parts)


def _wrap(p: Predicate) -> str:
    return f"({p.text})" if p.kind in (1, 2) else p.text


def holds(R: Runtime, op: str, a: int, b: int, opts: int) -> bool:
    def is_text(o):
        return bool(o) and R.is_kind(o, "NSString")

    def fold(o):
        return _folded(py_str(R, o), opts)[0]
    if op in ("==", "!="):
        same = a == b or bool(a and b and (fold(a) == fold(b) if is_text(a) and is_text(b)
                                           else R.send(a, "isEqual:", b) & 0xFF))
        return same == (op == "==")
    if op == "IN":
        a, b, op = b, a, "CONTAINS"
    if not a or not b:
        return False
    if op in ("<", ">", "<=", ">="):
        c = (lambda x, y: (x > y) - (x < y))(fold(a), fold(b)) if is_text(a) and is_text(b) else compare(R, a, b)
        return {"<": c < 0, ">": c > 0, "<=": c <= 0, ">=": c >= 0}[op]
    if op == "BETWEEN":
        lo, hi = (_items(R, b) + [0, 0])[:2]
        return holds(R, ">=", a, lo, opts) and holds(R, "<=", a, hi, opts)
    if op == "CONTAINS" and not is_text(a):
        if R.is_kind(a, "NSDictionary"):
            a = R.send(a, "allValues")
        return any(holds(R, "==", x, b, opts) for x in _items(R, a))
    if not (is_text(a) and is_text(b)):
        return False
    if op == "MATCHES":
        return Regex(py_str(R, b), 1 if opts & 1 else 0).compiled.fullmatch(py_str(R, a)) is not None
    x, y = fold(a), fold(b)
    if op == "LIKE":                             # * and ? are wildcards; a backslash quotes them
        rx = re.sub(r"\\(.)|([*?])|(.)", lambda m: re.escape(m[1]) if m[1] else {"*": ".*", "?": "."}[m[2]] if m[2]
                    else re.escape(m[3]), y, flags=re.S)
        return re.fullmatch(rx, x, re.S) is not None
    return x.startswith(y) if op == "BEGINSWITH" else x.endswith(y) if op == "ENDSWITH" else y in x


# ======================================================================= the classes

def _pred(R: Runtime, obj: int) -> Predicate:
    st = R.state.get(obj) if obj else None
    if isinstance(st, Predicate):
        return st
    # a program's own NSPredicate subclass
    return Predicate(lambda o, v: bool(R.send(obj, "evaluateWithObject:", o) & 0xFF), "CUSTOM")


def new_predicate(R: Runtime, p: Predicate) -> int:
    obj = R.alloc(R.host("NSCompoundPredicate" if p.kind >= 0 else "NSPredicate"))
    R.state[obj] = p
    return obj


def _parse(R: Runtime, fmt: str, take) -> None:
    try:
        R.ret(new_predicate(R, Parser(R, fmt, take).parse()))
    except (ParseError, StopIteration):
        _raise(R, "NSInvalidArgumentException", f'Unable to parse the format string "{fmt}"')


@_cls_new("NSPredicate", "predicateWithFormat:", "predicateWithFormat:arguments:")
def _with_format(R, cls, sel):
    pos = [R.x(3) if sel.endswith("arguments:") else R.m.sp]

    def take(spec: str):
        raw = R.m.u64(pos[0])
        if spec[-1] in "fg":
            import struct
            raw = struct.unpack("<d", R.m.read(pos[0], 8))[0]
        elif spec[-1] in "di":
            raw = _signed(raw, 64 if spec[0] in "lqz" else 32)
        elif spec[-1] in "uxX" and spec[0] not in "lqz":
            raw &= 0xFFFFFFFF
        pos[0] += 8
        return raw
    _parse(R, py_str(R, R.x(2)), take)


@_cls_new("NSPredicate", "predicateWithFormat:argumentArray:")
def _with_format_array(R, cls, sel):
    args = iter(_items(R, R.x(3)))

    def take(spec: str):
        v = next(args)
        return v if spec == "@" else R.state[v][0]
    _parse(R, py_str(R, R.x(2)), take)


@_cls_new("NSPredicate", "predicateWithValue:")
def _with_value(R, cls, sel):
    value = bool(R.x(2) & 0xFF)
    R.ret(new_predicate(R, Predicate(lambda o, v: value, "TRUEPREDICATE" if value else "FALSEPREDICATE")))


@_cls_new("NSPredicate", "predicateWithBlock:")
def _with_block(R, cls, sel):
    block = R.send(R.x(2), "copy") or R.x(2)
    R.ret(new_predicate(R, Predicate(lambda o, v: bool(call_block(R, block, o, v) & 0xFF),
                                     f"BLOCKPREDICATE({block:#x})")))


@_new("NSPredicate", "evaluateWithObject:", "evaluateWithObject:substitutionVariables:")
def _evaluate(R, obj, sel):
    R.ret(1 if _pred(R, obj).test(R.x(2), R.x(3) if sel.endswith("Variables:") else 0) else 0)


@_new("NSPredicate", "predicateWithSubstitutionVariables:")
def _substitute(R, obj, sel):
    p, bound = _pred(R, obj), R.x(2)
    R.ret(new_predicate(R, Predicate(lambda o, v: p.test(o, bound), p.text, p.kind, p.parts)))


@_new("NSPredicate", "predicateFormat", "description")
def _format(R, obj, sel):
    R.ret(new_string(R, _pred(R, obj).text))


@_new("NSPredicate", "copy", "copyWithZone:")
def _copy(R, obj, sel):
    R.ret(obj)


@_new("NSPredicate", "allowEvaluation")
def _allow(R, obj, sel):
    pass


def _compound(R: Runtime, kind: int, subs: int, one: bool = False) -> Predicate:
    return compound(kind, [_pred(R, o) for o in ([subs] if one else _items(R, subs))])


for _sel, _kind in (("andPredicateWithSubpredicates:", 1), ("orPredicateWithSubpredicates:", 2),
                    ("notPredicateWithSubpredicate:", 0)):
    _cls_new("NSCompoundPredicate", _sel)(
        lambda R, cls, sel, k=_kind: R.ret(new_predicate(R, _compound(R, k, R.x(2), k == 0))))


@_new("NSCompoundPredicate", "initWithType:subpredicates:")
def _compound_init(R, obj, sel):
    R.state[obj] = _compound(R, R.x(2), R.x(3))
    R.ret(obj)


@_new("NSCompoundPredicate", "compoundPredicateType")
def _compound_type(R, obj, sel):
    R.ret(max(_pred(R, obj).kind, 0))


@_new("NSCompoundPredicate", "subpredicates")
def _compound_parts(R, obj, sel):
    R.ret(new_array(R, [new_predicate(R, p) for p in _pred(R, obj).parts]))


@_new("NSSet", "filteredSetUsingPredicate:")
def _set_filtered(R, obj, sel):
    p = _pred(R, R.x(2))
    R.ret(R.send(R.host("NSSet").addr, "setWithArray:", new_array(R, [o for o in _items(R, obj) if p.test(o, 0)])))
