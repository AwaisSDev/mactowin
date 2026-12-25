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
        self.comparison = None               # (left, right, operator, options, modifier) of a comparison


CONSTANT, EVALUATED, VARIABLE, KEY_PATH, FUNCTION, AGGREGATE, BLOCK = 0, 1, 2, 3, 4, 14, 19       # NSExpressionType


class Expression(tuple):
    """(value(object, variables), its text), and what it is made of."""

    def __new__(cls, value, text: str, kind: int, what=None):
        e = super().__new__(cls, (value, text))
        e.kind, e.what = kind, what          # a constant's object, a variable's or key path's name, a list's items
        return e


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
        left = self.expression()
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
        right = self.expression()
        return comparison(self.R, left, right, op, (1 if "c" in mods else 0) | (128 if "d" in mods else 0), quant, negate,
                          mods)


    def expression(self):
        """(value(object, variables), its text)"""
        if self.i >= len(self.tokens):
            raise ParseError(self.fmt)
        R, (kind, t) = self.R, self.tokens[self.i]
        self.i += 1
        if kind == "string":
            text = re.sub(r"\\(.)", r"\1", t[1:-1])
            s = new_string(R, text)
            return Expression(lambda o, v: s, f'"{text}"', CONSTANT, s)
        if kind == "number":
            n = int(t, 16) if "x" in t.lower() else float(t) if re.search("[.eE]", t) else int(t)
            return self.constant(new_number(R, n, "d" if isinstance(n, float) else "q"), t)
        if kind == "arg":
            if t == "%K":
                return self.key_path(py_str(R, self.take("@")))
            v = self.take(t[1:])
            if t == "%@":
                text = "nil" if not v else py_str(R, R.send(v, "description"))
                return Expression(lambda o, _v: v, f'"{text}"' if v and R.is_kind(v, "NSString") else text, CONSTANT, v)
            return self.constant(new_number(R, v, "d" if isinstance(v, float) else "q"), str(v))
        if t == "{":
            items: List[Expression] = []
            while not self.peek("}"):
                items.append(self.expression())
                if not self.eat(","):
                    break
            self.need("}")
            return aggregate(R, items)
        if t == "(":
            e = self.expression()
            self.need(")")
            return e
        if kind != "word":
            raise ParseError(self.fmt)
        up = t.upper()
        if up in ("NIL", "NULL"):
            return Expression(lambda o, v: 0, "nil", CONSTANT, 0)
        if up in ("YES", "TRUE", "NO", "FALSE"):
            return self.constant(bool_number(R, up in ("YES", "TRUE")), "1" if up in ("YES", "TRUE") else "0")
        if t.startswith("$"):
            return variable(R, t[1:])
        if up in _WORDS or up in ("AND", "OR", "NOT"):
            raise ParseError(self.fmt)
        return self.key_path(t[1:] if t.startswith("#") else t)

    @staticmethod
    def constant(obj: int, text: str):
        return Expression(lambda o, v: obj, text, CONSTANT, obj)

    def key_path(self, path: str):
        return key_path(self.R, path)


def variable(R: Runtime, name: str) -> Expression:
    key = new_string(R, name)
    return Expression(lambda o, v: R.send(v, "objectForKey:", key) if v else 0, "$" + name, VARIABLE, name)


def key_path(R: Runtime, path: str) -> Expression:
    if path.upper() == "SELF":
        return Expression(lambda o, v: o, "SELF", EVALUATED)
    name = path[5:] if path.upper().startswith("SELF.") else path
    key = new_string(R, name)
    return Expression(lambda o, v: R.send(o, "valueForKeyPath:", key) if o else 0, path, KEY_PATH, name)


def aggregate(R: Runtime, items: List[Expression]) -> Expression:
    return Expression(lambda o, v: new_array(R, [e[0](o, v) for e in items]), "{" + ", ".join(e[1] for e in items) + "}",
                      AGGREGATE, items)


def comparison(R: Runtime, left: Expression, right: Expression, op: str, opts: int = 0, quant: str = "",
               negate: bool = False, mods: str = "") -> Predicate:
    mods = mods or ("c" if opts & 1 else "") + ("d" if opts & 128 or opts & 2 else "")

    def test(obj, variables):
        a, b = left[0](obj, variables), right[0](obj, variables)
        if quant:
            hits = [holds(R, op, x, b, opts) for x in _items(R, a)]
            return any(hits) if quant in ("ANY", "SOME") else all(hits) if quant == "ALL" else not any(hits)
        return holds(R, op, a, b, opts) != negate
    text = f"{quant + ' ' if quant else ''}{left[1]} {op}{'[' + mods + ']' if mods else ''} {right[1]}"
    p = Predicate(test, f"NOT {text}" if negate else text)
    if not negate and quant in ("", "ANY", "ALL"):
        p.comparison = (left, right, op, opts, {"": 0, "ALL": 1, "ANY": 2}[quant])
    return p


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
    obj = R.alloc(R.host("NSCompoundPredicate" if p.kind >= 0 else "NSComparisonPredicate" if p.comparison else
                         "NSPredicate"))
    R.state[obj] = p
    return obj


def _parse(R: Runtime, fmt: str, take) -> None:
    try:
        R.ret(new_predicate(R, Parser(R, fmt, take).parse()))
    except (ParseError, StopIteration):
        _raise(R, "NSInvalidArgumentException", f'Unable to parse the format string "{fmt}"')


def _arguments(R: Runtime, fmt: str, va: int) -> int:
    if R.m.ARCH == "arm64":
        return va
    from .x86_64 import format_kinds

    return R.m.variadic(va, format_kinds(fmt))


@_cls_new("NSPredicate", "predicateWithFormat:", "predicateWithFormat:arguments:")
def _with_format(R, cls, sel):
    pos = [_arguments(R, py_str(R, R.x(2)), R.x(3) if sel.endswith("arguments:") else R.m.sp)]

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


# ======================================================================= NSExpression, NSComparisonPredicate

# NSPredicateOperatorType, in order; 11 calls a selector of the program's
OPERATORS = ["<", "<=", ">", ">=", "==", "!=", "MATCHES", "LIKE", "BEGINSWITH", "ENDSWITH", "IN", ""]     # (99: CONTAINS,
#                                                                                                    100: BETWEEN)


def new_expression(R: Runtime, e: Expression) -> int:
    obj = R.alloc(R.host("NSExpression"))
    R.state[obj] = e
    return obj


def _expr(R: Runtime, obj: int) -> Expression:
    st = R.state.get(obj) if obj else None
    return st if isinstance(st, Expression) else Expression(lambda o, v: 0, "nil", CONSTANT, 0)


def _constant_expression(R: Runtime, value: int) -> Expression:
    if value and R.is_kind(value, "NSArray"):
        return Expression(lambda o, v: value, "{" + ", ".join(_constant_expression(R, i)[1] for i in _items(R, value)) + "}",
                          CONSTANT, value)
    text = "nil" if not value else py_str(R, R.send(value, "description"))
    return Expression(lambda o, v: value, f'"{text}"' if value and R.is_kind(value, "NSString") else text, CONSTANT, value)


@_cls_new("NSExpression", "expressionForConstantValue:")
def _ex_constant(R, cls, sel):
    R.ret(new_expression(R, _constant_expression(R, R.x(2))))


@_cls_new("NSExpression", "expressionForKeyPath:")
def _ex_key_path(R, cls, sel):
    R.ret(new_expression(R, key_path(R, py_str(R, R.x(2)))))


@_cls_new("NSExpression", "expressionForVariable:")
def _ex_variable(R, cls, sel):
    R.ret(new_expression(R, variable(R, py_str(R, R.x(2)))))


@_cls_new("NSExpression", "expressionForEvaluatedObject")
def _ex_self(R, cls, sel):
    R.ret(new_expression(R, key_path(R, "SELF")))


@_cls_new("NSExpression", "expressionForAggregate:")
def _ex_aggregate(R, cls, sel):
    R.ret(new_expression(R, aggregate(R, [_expr(R, i) for i in _items(R, R.x(2))])))


@_cls_new("NSExpression", "expressionForBlock:arguments:")
def _ex_block(R, cls, sel):
    block, args = R.send(R.x(2), "copy") or R.x(2), [_expr(R, i) for i in _items(R, R.x(3))]
    R.ret(new_expression(R, Expression(
        lambda o, v: call_block(R, block, o, new_array(R, [a[0](o, v) for a in args]), v), "BLOCK", BLOCK, block)))


_FUNCTIONS = {
    "sum:": sum, "count:": len, "min:": min, "max:": max, "average:": lambda n: sum(n) / len(n),
    "add:to:": lambda n: n[0] + n[1], "from:subtract:": lambda n: n[0] - n[1], "multiply:by:": lambda n: n[0] * n[1],
    "divide:by:": lambda n: n[0] / n[1], "modulus:by:": lambda n: n[0] % n[1], "abs:": lambda n: abs(n[0]),
    "sqrt:": lambda n: n[0] ** 0.5, "floor:": lambda n: float(n[0] // 1), "ceiling:": lambda n: float(-(-n[0] // 1)),
    "raise:toPower:": lambda n: n[0] ** n[1],
}


@_cls_new("NSExpression", "expressionForFunction:arguments:")
def _ex_function(R, cls, sel):
    name, args = py_str(R, R.x(2)), [_expr(R, i) for i in _items(R, R.x(3))]
    if name in ("uppercase:", "lowercase:"):
        change = str.upper if name[0] == "u" else str.lower
        value = lambda o, v: new_string(R, change(py_str(R, args[0][0](o, v))))  # noqa: E731
    elif name == "now":
        value = lambda o, v: R.send(R.host("NSDate").addr, "date")  # noqa: E731
    elif name in _FUNCTIONS:
        def value(o, v):
            given = [a[0](o, v) for a in args]
            if len(given) == 1 and given[0] and R.is_kind(given[0], "NSArray"):
                given = _items(R, given[0])
            got = _FUNCTIONS[name]([R.send(g, "doubleValue", float_result=True) if g else 0.0 for g in given])
            return new_number(R, got, "d" if isinstance(got, float) and got != int(got) else "q")
    else:
        return _raise(R, "NSInvalidArgumentException", f"{name} is not a supported method.")
    R.ret(new_expression(R, Expression(value, f"{name.partition(':')[0]}({', '.join(a[1] for a in args)})", FUNCTION,
                                       (name, args))))


@_cls_new("NSExpression", "expressionWithFormat:", "expressionWithFormat:argumentArray:")
def _ex_format(R, cls, sel):
    fmt = py_str(R, R.x(2))
    args = iter(_items(R, R.x(3))) if sel.endswith("Array:") else None
    pos = [0 if args is not None else _arguments(R, fmt, R.m.sp)]

    def take(spec: str):
        if args is not None:
            v = next(args)
            return v if spec == "@" else R.state[v][0]
        pos[0] += 8
        return R.m.u64(pos[0] - 8)
    try:
        p = Parser(R, fmt, take)
        e = p.expression()
        if p.i != len(p.tokens):
            raise ParseError(fmt)
    except (ParseError, StopIteration):
        return _raise(R, "NSInvalidArgumentException", f'Unable to parse the format string "{fmt}"')
    R.ret(new_expression(R, e))


@_new("NSExpression", "expressionType")
def _ex_type(R, obj, sel):
    R.ret(_expr(R, obj).kind)


@_new("NSExpression", "constantValue", "keyPath", "variable", "collection", "arguments", "function")
def _ex_parts(R, obj, sel):
    e = _expr(R, obj)
    if sel in ("keyPath", "variable"):
        return R.ret(new_string(R, e.what) if isinstance(e.what, str) else 0)
    if sel == "function":
        return R.ret(new_string(R, e.what[0]) if e.kind == FUNCTION else 0)
    if sel in ("collection", "arguments"):
        parts = e.what if e.kind == AGGREGATE else e.what[1] if e.kind == FUNCTION else []
        return R.ret(new_array(R, [new_expression(R, i) for i in parts]))
    R.ret(e.what if e.kind == CONSTANT else 0)


@_new("NSExpression", "expressionValueWithObject:context:")
def _ex_value(R, obj, sel):
    o, context = R.x(2), R.x(3)
    R.ret(_expr(R, obj)[0](o, context))


@_new("NSExpression", "description")
def _ex_description(R, obj, sel):
    R.ret(new_string(R, _expr(R, obj)[1]))


@_new("NSExpression", "copy", "copyWithZone:")
def _ex_copy(R, obj, sel):
    R.ret(obj)


@_new("NSExpression", "isEqual:")
def _ex_equal(R, obj, sel):
    other = R.x(2)
    R.ret(int(obj == other or isinstance(R.state.get(other), Expression) and _expr(R, obj)[1] == _expr(R, other)[1]))


def _compared(R: Runtime, left: int, right: int, modifier: int, kind: int, options: int) -> Predicate:
    op = OPERATORS[kind] if kind < len(OPERATORS) else {99: "CONTAINS", 100: "BETWEEN"}.get(kind, "")
    opts = (1 if options & 1 else 0) | (128 if options & 2 else 0)
    return comparison(R, _expr(R, left), _expr(R, right), op or "==", opts, {1: "ALL", 2: "ANY"}.get(modifier, ""))


@_cls_new("NSComparisonPredicate", "predicateWithLeftExpression:rightExpression:modifier:type:options:")
def _cmp_with(R, cls, sel):
    R.ret(new_predicate(R, _compared(R, *(R.x(i) for i in range(2, 7)))))


@_new("NSComparisonPredicate", "initWithLeftExpression:rightExpression:modifier:type:options:")
def _cmp_init(R, obj, sel):
    R.state[obj] = _compared(R, *(R.x(i) for i in range(2, 7)))
    R.ret(obj)


@_cls_new("NSComparisonPredicate", "predicateWithLeftExpression:rightExpression:customSelector:")
@_new("NSComparisonPredicate", "initWithLeftExpression:rightExpression:customSelector:")
def _cmp_custom(R, obj, sel):
    left, right, name = _expr(R, R.x(2)), _expr(R, R.x(3)), R.sel_name(R.x(4))
    p = Predicate(lambda o, v: bool(R.send(left[0](o, v), name, right[0](o, v)) & 0xFF), f"{left[1]} {name} {right[1]}")
    p.comparison = (left, right, "", 0, 0)
    if sel.startswith("init"):
        R.state[obj] = p
        return R.ret(obj)
    R.ret(new_predicate(R, p))


@_new("NSComparisonPredicate", "leftExpression", "rightExpression")
def _cmp_sides(R, obj, sel):
    c = _pred(R, obj).comparison
    R.ret(new_expression(R, c[0 if sel == "leftExpression" else 1]) if c else 0)


@_new("NSComparisonPredicate", "predicateOperatorType", "options", "comparisonPredicateModifier")
def _cmp_numbers(R, obj, sel):
    c = _pred(R, obj).comparison
    if not c:
        return R.ret(0)
    kind = {"CONTAINS": 99, "BETWEEN": 100}.get(c[2]) or (OPERATORS.index(c[2]) if c[2] else 11)
    R.ret({"predicateOperatorType": kind, "options": c[3] & 1 | (2 if c[3] & 128 else 0)}.get(sel, c[4]))


# ----------------------------------------------------------------------- comparisons any object answers (scripting's)

@_new("NSObject", "isEqualTo:", "isNotEqualTo:", "isLessThan:", "isLessThanOrEqualTo:", "isGreaterThan:",
      "isGreaterThanOrEqualTo:")
def _object_compared(R, obj, sel):
    op = {"isEqualTo:": "==", "isNotEqualTo:": "!=", "isLessThan:": "<", "isLessThanOrEqualTo:": "<=",
          "isGreaterThan:": ">"}.get(sel, ">=")
    R.ret(int(holds(R, op, obj, R.x(2), 0)))


@_new("NSObject", "isLike:", "isCaseInsensitiveLike:")
def _object_like(R, obj, sel):
    R.ret(int(holds(R, "LIKE", obj, R.x(2), 1 if sel.startswith("isCase") else 0)))


@_new("NSObject", "doesContain:")
def _object_contains(R, obj, sel):
    R.ret(int(holds(R, "CONTAINS", obj, R.x(2), 0)))
