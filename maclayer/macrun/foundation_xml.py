"""XML in Foundation: NSXMLNode, NSXMLElement and NSXMLDocument (a tree to read, search with XPath, change
and write) and NSXMLParser (which tells its delegate what it meets). Parsing is Python's expat, which
fetches nothing from outside the document."""

from __future__ import annotations

from typing import Dict, List, Optional
from xml.parsers import expat

from . import xpath
from .foundation import fill_error, new_array, new_number, new_string, py_str
from .foundation_collections import _items, new_dictionary
from .foundation_extras import data_bytes, new_data
from .objc import _HOST_CLASSES, Runtime, classmethod_, data_provider, host_class, method
from .xpath import ATTRIBUTE, COMMENT, ELEMENT, INSTRUCTION, TEXT

DOCUMENT, NAMESPACE, DTD = 1, 4, 8                        # NSXMLNodeKind (the others: xpath)
IS_CDATA, EXPAND_EMPTY, COMPACT_EMPTY, SINGLE_QUOTES = 1 << 0, 1 << 1, 1 << 2, 1 << 3      # NSXMLNodeOptions
TIDY_HTML, PRETTY, KEEP_CDATA, KEEP_WHITESPACE = 1 << 9, 1 << 17, 1 << 24, 1 << 25

for _name, _super in (("NSXMLNode", "NSObject"), ("NSXMLElement", "NSXMLNode"), ("NSXMLDocument", "NSXMLNode"),
                      ("NSXMLDTD", "NSXMLNode"), ("NSXMLDTDNode", "NSXMLNode"), ("NSXMLParser", "NSObject")):
    if _name not in _HOST_CLASSES or _HOST_CLASSES[_name].get("missing"):
        host_class(_name, _super)

_PREDEFINED = {"xml": "http://www.w3.org/XML/1998/namespace", "xs": "http://www.w3.org/2001/XMLSchema",
               "xsi": "http://www.w3.org/2001/XMLSchema-instance"}


class Node:
    """One node; `obj` is its Objective-C object, made when the program first sees it."""

    def __init__(self, kind: int, name: str = "", value: str = ""):
        self.kind, self.name, self.value = kind, name, value
        self.parent: Optional[Node] = None
        self.children: List[Node] = []
        self.attributes: List[Node] = []
        self.namespaces: List[Node] = []
        self.own_uri: Optional[str] = None
        self.options = 0
        self.obj = 0
        self.object_value = 0
        # documents
        self.version = self.encoding = ""
        self.standalone = False
        self.content_kind = 0
        self.mime = ""
        self.dtd = 0

    def text(self) -> str:
        if self.kind in (ELEMENT, DOCUMENT):
            return "".join(c.text() for c in self.children if c.kind in (ELEMENT, TEXT))
        return self.value

    def add(self, child: "Node", index: Optional[int] = None) -> None:
        child.detach()
        child.parent = self
        self.children.insert(len(self.children) if index is None else index, child)

    def detach(self) -> None:
        if self.parent is not None:
            for held in (self.parent.children, self.parent.attributes, self.parent.namespaces):
                held[:] = [c for c in held if c is not self]
            self.parent = None

    def prefix(self) -> str:
        return self.name.rpartition(":")[0]

    def uri(self) -> str:
        if self.own_uri is not None:
            return self.own_uri
        prefix = self.prefix()
        return "" if self.kind == ATTRIBUTE and not prefix else self.resolve(prefix)

    def resolve(self, prefix: str) -> str:
        n: Optional[Node] = self
        while n is not None:
            for ns in n.namespaces:
                if ns.name == prefix:
                    return ns.value
            n = n.parent
        return _PREDEFINED.get(prefix, "") if prefix == "xml" else ""

    def copy(self) -> "Node":
        new = Node(self.kind, self.name, self.value)
        for key in ("own_uri", "options", "object_value", "version", "encoding", "standalone", "content_kind", "mime",
                    "dtd"):
            setattr(new, key, getattr(self, key))
        for held in ("children", "attributes", "namespaces"):
            for c in getattr(self, held):
                c = c.copy()
                c.parent = new
                getattr(new, held).append(c)
        return new


# ======================================================================= parsing and writing

def parse(data: bytes, options: int = 0) -> Node:
    """The document in some bytes (raises expat.ExpatError)."""
    doc = Node(DOCUMENT)
    at = [doc]
    run: List[str] = []
    cdata = [False]
    p = expat.ParserCreate()
    p.ordered_attributes = True
    p.buffer_text = True

    def flush(kind: int = 0) -> None:
        text = "".join(run)
        run.clear()
        if text and len(at) > 1 and (options & KEEP_WHITESPACE or kind or text.strip()):
            n = Node(TEXT, "", text)
            n.options = kind
            at[-1].add(n)

    def start(name, attributes):
        flush()
        n = Node(ELEMENT, name)
        for key, value in zip(attributes[::2], attributes[1::2]):
            if key == "xmlns" or key.startswith("xmlns:"):
                a = Node(NAMESPACE, key[6:], value)
                n.namespaces.append(a)
            else:
                a = Node(ATTRIBUTE, key, value)
                n.attributes.append(a)
            a.parent = n
        at[-1].add(n)
        at.append(n)

    def end(_name):
        flush()
        at.pop()

    def cdata_start():
        if options & KEEP_CDATA:
            flush()
            cdata[0] = True

    def cdata_end():
        if cdata[0]:
            flush(IS_CDATA)
            cdata[0] = False

    def comment(text):
        flush()
        at[-1].add(Node(COMMENT, "", text))

    def instruction(target, text):
        flush()
        at[-1].add(Node(INSTRUCTION, target, text))

    def declaration(version, encoding, standalone):
        doc.version, doc.encoding, doc.standalone = version or "", encoding or "", standalone == 1

    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = start, end, run.append
    p.StartCdataSectionHandler, p.EndCdataSectionHandler = cdata_start, cdata_end
    p.CommentHandler, p.ProcessingInstructionHandler, p.XmlDeclHandler = comment, instruction, declaration
    p.Parse(data, True)
    return doc


def _escape(text: str, quote: str = "") -> str:
    text = text.replace("&", "&amp;").replace("<", "&lt;")
    if quote:
        return text.replace(quote, "&quot;" if quote == '"' else "&apos;")
    return text.replace(">", "&gt;")


def write(n: Node, options: int = 0, level: int = 0) -> str:
    q = "'" if options & SINGLE_QUOTES else '"'
    pretty = options & PRETTY
    if n.kind == TEXT:
        if n.options & IS_CDATA:
            return "<![CDATA[" + n.value.replace("]]>", "]]]]><![CDATA[>") + "]]>"
        return _escape(n.value)
    if n.kind == COMMENT:
        return f"<!--{n.value}-->"
    if n.kind == INSTRUCTION:
        return f"<?{n.name}{' ' if n.value else ''}{n.value}?>"
    if n.kind == ATTRIBUTE:
        return f"{n.name}={q}{_escape(n.value, q)}{q}"
    if n.kind == NAMESPACE:
        return f"xmlns{':' if n.name else ''}{n.name}={q}{_escape(n.value, q)}{q}"
    if n.kind == DOCUMENT:
        head = ""
        if n.version or n.encoding:
            head = f'<?xml version="{n.version or "1.0"}"' + (f' encoding="{n.encoding}"' if n.encoding else "") + (
                ' standalone="yes"' if n.standalone else "") + "?>"
        parts = [write(c, options, level) for c in n.children]
        return (head + ("\n" if head and pretty else "") + ("\n" if pretty else "").join(parts))
    inside = "".join(" " + write(a, options) for a in n.namespaces + n.attributes)
    if not n.children:
        return f"<{n.name}{inside}/>" if (options | n.options) & COMPACT_EMPTY else f"<{n.name}{inside}></{n.name}>"
    if pretty and all(c.kind != TEXT for c in n.children):
        pad = "\n" + "    " * (level + 1)
        body = "".join(pad + write(c, options, level + 1) for c in n.children) + "\n" + "    " * level
    else:
        body = "".join(write(c, options & ~PRETTY, level + 1) for c in n.children)
    return f"<{n.name}{inside}>{body}</{n.name}>"


def encoded(n: Node, options: int = 0) -> bytes:
    text = write(n, options)
    try:
        return text.encode(n.encoding or "utf-8", "xmlcharrefreplace")
    except LookupError:
        return text.encode("utf-8")


# ======================================================================= nodes as objects

def node(R: Runtime, obj: int) -> Node:
    n = R.state.get(("xml", obj)) if obj else None
    if n is None:
        kind = DOCUMENT if obj and R.is_kind(obj, "NSXMLDocument") else ELEMENT if obj and \
            R.is_kind(obj, "NSXMLElement") else DTD if obj and R.is_kind(obj, "NSXMLDTD") else 0
        n = Node(kind)
        if obj:
            _keep(R, obj, n)
    return n


def _keep(R: Runtime, obj: int, n: Node) -> int:
    R.state[("xml", obj)], n.obj = n, obj
    return obj


def object_for(R: Runtime, n: Optional[Node]) -> int:
    if n is None:
        return 0
    if not n.obj:
        name = {DOCUMENT: "NSXMLDocument", ELEMENT: "NSXMLElement", DTD: "NSXMLDTD"}.get(n.kind, "NSXMLNode")
        _keep(R, R.alloc(R.host(name)), n)
    return n.obj


def _array(R: Runtime, nodes) -> int:
    return new_array(R, [object_for(R, n) for n in nodes])


def _str(R: Runtime, obj: int) -> str:
    return py_str(R, obj) if obj else ""


def _maybe(R: Runtime, text: str) -> int:
    return new_string(R, text) if text else 0


def _error(R: Runtime, cell: int, message: str, code: int, info: Optional[Dict[str, int]] = None) -> int:
    err = R.alloc(R.host("NSError"))
    pairs = [(new_string(R, "NSLocalizedDescription"), new_string(R, message))]
    pairs += [(new_string(R, k), new_number(R, v)) for k, v in (info or {}).items()]
    fill_error(R, err, new_string(R, "NSXMLParserErrorDomain"), code, new_dictionary(R, pairs))
    if cell:
        R.m.put_u64(cell, err)
    return err


@data_provider("_NSXMLParserErrorDomain")
def _error_domain(R):
    cell = R.m.alloc_data(8)
    R.m.put_u64(cell, new_string(R, "NSXMLParserErrorDomain"))
    return cell


def _read(R: Runtime, obj: int, data: Optional[bytes], options: int, cell: int) -> int:
    if data is None:
        _error(R, cell, "The document could not be opened.", 1)
        return 0
    try:
        doc = parse(data, options)
    except (expat.ExpatError, ValueError, LookupError) as e:
        _error(R, cell, f"Line {getattr(e, 'lineno', 1)}: {e}", getattr(e, "code", 1))
        return 0
    return _keep(R, obj, doc)


@method("NSXMLDocument", "initWithData:options:error:")
def _doc_data(R, obj, sel):
    data, options, cell = R.x(2), R.x(3), R.x(4)
    R.ret(_read(R, obj, data_bytes(R, data) if data else None, options, cell))


@method("NSXMLDocument", "initWithXMLString:options:error:")
def _doc_string(R, obj, sel):
    text, options, cell = _str(R, R.x(2)), R.x(3), R.x(4)
    import re

    # the text is Unicode whatever its declaration says
    text = re.sub(r"""^(\s*<\?xml[^>]*?encoding=)(["'])[^"']*\2""", r"\1\2utf-8\2", text)
    R.ret(_read(R, obj, text.encode("utf-8", "surrogatepass"), options, cell))


@method("NSXMLDocument", "initWithContentsOfURL:options:error:")
def _doc_url(R, obj, sel):
    url, options, cell = R.x(2), R.x(3), R.x(4)
    data = R.send(R.host("NSData").addr, "dataWithContentsOfURL:", url) if url else 0
    R.ret(_read(R, obj, data_bytes(R, data) if data else None, options, cell))


@method("NSXMLDocument", "initWithRootElement:")
def _doc_root_init(R, obj, sel):
    root = R.x(2)
    n = node(R, obj)
    if root:
        n.add(node(R, root))
    R.ret(obj)


@classmethod_("NSXMLDocument", "replacementClassForClass:")
def _replacement(R, cls, sel):
    R.ret(R.x(2))


@method("NSXMLDocument", "rootElement")
def _root(R, obj, sel):
    R.ret(object_for(R, next((c for c in node(R, obj).children if c.kind == ELEMENT), None)))


@method("NSXMLDocument", "setRootElement:")
def _set_root(R, obj, sel):
    n, root = node(R, obj), node(R, R.x(2))
    for c in list(n.children):
        c.detach()
    n.add(root)


@method("NSXMLDocument", "XMLData", "XMLDataWithOptions:")
def _doc_bytes(R, obj, sel):
    R.ret(new_data(R, encoded(node(R, obj), R.x(2) if sel.endswith(":") else 0)))


@method("NSXMLDocument", "version", "characterEncoding", "MIMEType")
def _doc_texts(R, obj, sel):
    n = node(R, obj)
    R.ret(_maybe(R, {"version": n.version, "characterEncoding": n.encoding, "MIMEType": n.mime}[sel]))


@method("NSXMLDocument", "setVersion:", "setCharacterEncoding:", "setMIMEType:")
def _doc_set_texts(R, obj, sel):
    setattr(node(R, obj), {"setVersion:": "version", "setCharacterEncoding:": "encoding", "setMIMEType:": "mime"}[sel],
            _str(R, R.x(2)))


@method("NSXMLDocument", "isStandalone", "documentContentKind")
def _doc_flags(R, obj, sel):
    n = node(R, obj)
    R.ret(int(n.standalone) if sel == "isStandalone" else n.content_kind)


@method("NSXMLDocument", "setStandalone:")
def _doc_set_standalone(R, obj, sel):
    node(R, obj).standalone = bool(R.x(2) & 0xFF)


@method("NSXMLDocument", "setDocumentContentKind:")
def _doc_set_kind(R, obj, sel):
    node(R, obj).content_kind = R.x(2)


@method("NSXMLDocument", "DTD")
def _doc_dtd(R, obj, sel):
    R.ret(node(R, obj).dtd)


@method("NSXMLDocument", "setDTD:")
def _doc_set_dtd(R, obj, sel):
    node(R, obj).dtd = R.x(2)


@method("NSXMLDocument", "validateAndReturnError:")
def _doc_validate(R, obj, sel):
    R.ret(1)


# ----------------------------------------------------------------------- making nodes

def _made(R: Runtime, kind: int, name: str = "", value: str = "") -> int:
    return object_for(R, Node(kind, name, value))


@classmethod_("NSXMLNode", "document", "documentWithRootElement:")
def _make_document(R, cls, sel):
    root = R.x(2) if sel.endswith(":") else 0
    doc = Node(DOCUMENT)
    if root:
        doc.add(node(R, root))
    R.ret(object_for(R, doc))


@classmethod_("NSXMLNode", "elementWithName:", "elementWithName:stringValue:", "elementWithName:URI:",
              "elementWithName:children:attributes:")
def _make_element(R, cls, sel):
    n = Node(ELEMENT, _str(R, R.x(2)))
    if sel.endswith("stringValue:"):
        text = _str(R, R.x(3))
        if text:
            n.add(Node(TEXT, "", text))
    elif sel.endswith("URI:"):
        n.own_uri = _str(R, R.x(3))
    elif sel.endswith("attributes:"):
        children, attributes = _items(R, R.x(3)), _items(R, R.x(4))
        for c in children:
            n.add(node(R, c))
        for a in attributes:
            _set_attribute(n, node(R, a))
    R.ret(object_for(R, n))


@classmethod_("NSXMLNode", "attributeWithName:stringValue:", "attributeWithName:URI:stringValue:",
              "namespaceWithName:stringValue:", "processingInstructionWithName:stringValue:")
def _make_named(R, cls, sel):
    kind = ATTRIBUTE if sel.startswith("a") else NAMESPACE if sel.startswith("n") else INSTRUCTION
    n = Node(kind, _str(R, R.x(2)), _str(R, R.x(4 if ":URI:" in sel else 3)))
    if ":URI:" in sel:
        n.own_uri = _str(R, R.x(3))
    R.ret(object_for(R, n))


@classmethod_("NSXMLNode", "commentWithStringValue:", "textWithStringValue:")
def _make_text(R, cls, sel):
    R.ret(_made(R, COMMENT if sel.startswith("c") else TEXT, "", _str(R, R.x(2))))


@method("NSXMLNode", "init")
def _node_init(R, obj, sel):
    node(R, obj)
    R.ret(obj)


@method("NSXMLNode", "initWithKind:", "initWithKind:options:")
def _node_init_kind(R, obj, sel):
    kind, options = R.x(2), R.x(3) if sel.endswith("options:") else 0
    n = Node(kind)
    n.options = options
    if kind in (DOCUMENT, ELEMENT, DTD):
        return R.ret(object_for(R, n))                    # a class of its own
    R.ret(_keep(R, obj, n))


@method("NSXMLElement", "initWithName:", "initWithName:URI:", "initWithName:stringValue:")
def _element_init(R, obj, sel):
    n, name, extra = node(R, obj), _str(R, R.x(2)), _str(R, R.x(3)) if sel != "initWithName:" else ""
    n.name = name
    if sel.endswith("URI:"):
        n.own_uri = extra
    elif extra:
        n.add(Node(TEXT, "", extra))
    R.ret(obj)


@method("NSXMLElement", "initWithXMLString:error:")
def _element_from_text(R, obj, sel):
    text, cell = _str(R, R.x(2)), R.x(3)
    try:
        root = next(c for c in parse(text.encode("utf-8", "surrogatepass")).children if c.kind == ELEMENT)
    except (expat.ExpatError, StopIteration) as e:
        _error(R, cell, str(e), getattr(e, "code", 1))
        return R.ret(0)
    root.detach()
    R.ret(_keep(R, obj, root))


# ----------------------------------------------------------------------- what a node is

@method("NSXMLNode", "kind", "index", "level", "childCount")
def _node_numbers(R, obj, sel):
    n = node(R, obj)
    if sel == "index":
        held = [] if n.parent is None else n.parent.attributes if n.kind == ATTRIBUTE else n.parent.children
        return R.ret(next((i for i, c in enumerate(held) if c is n), 0))
    if sel == "level":
        level, p = 0, n.parent
        while p is not None:
            level, p = level + 1, p.parent
        return R.ret(level)
    R.ret(n.kind if sel == "kind" else len(n.children))


@method("NSXMLNode", "name", "localName", "prefix", "URI")
def _node_names(R, obj, sel):
    n = node(R, obj)
    if n.kind not in (ELEMENT, ATTRIBUTE, NAMESPACE, INSTRUCTION, DTD):
        return R.ret(0)
    if sel == "URI":
        return R.ret(_maybe(R, n.uri()))
    R.ret(new_string(R, {"name": n.name, "localName": n.name.rpartition(":")[2], "prefix": n.prefix()}[sel]))


@method("NSXMLNode", "setName:")
def _node_set_name(R, obj, sel):
    node(R, obj).name = _str(R, R.x(2))


@method("NSXMLNode", "setURI:")
def _node_set_uri(R, obj, sel):
    node(R, obj).own_uri = _str(R, R.x(2)) if R.x(2) else None


@method("NSXMLNode", "stringValue")
def _node_text(R, obj, sel):
    R.ret(new_string(R, node(R, obj).text()))


def _set_text(n: Node, text: str) -> None:
    if n.kind in (ELEMENT, DOCUMENT):
        for c in list(n.children):
            c.detach()
        if text:
            n.add(Node(TEXT, "", text))
    else:
        n.value = text


@method("NSXMLNode", "setStringValue:", "setStringValue:resolvingEntities:")
def _node_set_text(R, obj, sel):
    n = node(R, obj)
    text = _str(R, R.x(2))
    if sel.endswith("resolvingEntities:") and R.x(3) & 0xFF:
        from html import unescape

        text = unescape(text)
    n.object_value = 0
    _set_text(n, text)


@method("NSXMLNode", "objectValue")
def _node_object(R, obj, sel):
    R.ret(node(R, obj).object_value or R.send(obj, "stringValue"))


@method("NSXMLNode", "setObjectValue:")
def _node_set_object(R, obj, sel):
    n, value = node(R, obj), R.x(2)
    text = _str(R, value if not value or R.is_kind(value, "NSString") else
                R.send(value, "stringValue" if R.is_kind(value, "NSNumber") else "description"))
    _set_text(n, text)
    n.object_value = value


# ----------------------------------------------------------------------- the nodes around

@method("NSXMLNode", "parent", "rootDocument")
def _node_parent(R, obj, sel):
    n = node(R, obj)
    if sel == "parent":
        return R.ret(object_for(R, n.parent))
    top = xpath.Parser.root(n)
    R.ret(object_for(R, top) if top.kind == DOCUMENT else 0)


@method("NSXMLNode", "children")
def _node_children(R, obj, sel):
    children = node(R, obj).children
    R.ret(_array(R, children) if children else 0)


@method("NSXMLNode", "childAtIndex:")
def _node_child(R, obj, sel):
    children, i = node(R, obj).children, R.x(2)
    R.ret(object_for(R, children[i]) if i < len(children) else 0)


@method("NSXMLNode", "nextSibling", "previousSibling", "nextNode", "previousNode")
def _node_beside(R, obj, sel):
    n = node(R, obj)
    if sel == "nextNode":
        after = n.children[:1] or xpath.along("following", n)[:1]
    elif sel == "previousNode":
        before = xpath.along("preceding-sibling", n)[:1]
        while before and before[0].children:
            before = before[0].children[-1:]
        after = before or ([n.parent] if n.parent is not None else [])
    else:
        after = xpath.along("following-sibling" if sel == "nextSibling" else "preceding-sibling", n)[:1]
    R.ret(object_for(R, after[0]) if after else 0)


@method("NSXMLNode", "detach")
def _node_detach(R, obj, sel):
    node(R, obj).detach()


@method("NSXMLNode", "XPath")
def _node_path(R, obj, sel):
    n, parts = node(R, obj), []
    while n is not None and n.kind != DOCUMENT:
        if n.kind == ATTRIBUTE:
            parts.append("@" + n.name)
        else:
            name = {TEXT: "text()", COMMENT: "comment()", INSTRUCTION: f"processing-instruction('{n.name}')"}.get(
                n.kind, n.name)
            same = [c for c in n.parent.children if c.kind == n.kind and c.name == n.name] if n.parent else [n]
            at = next(i for i, c in enumerate(same) if c is n) + 1
            parts.append(name + (f"[{at}]" if len(same) > 1 else ""))
        n = n.parent
    R.ret(new_string(R, "/" * bool(parts) + "/".join(reversed(parts))))


@method("NSXMLNode", "XMLString", "XMLStringWithOptions:", "description", "canonicalXMLStringPreservingComments:")
def _node_xml(R, obj, sel):
    R.ret(new_string(R, write(node(R, obj), R.x(2) if sel == "XMLStringWithOptions:" else 0)))


@method("NSXMLNode", "copy", "copyWithZone:")
def _node_copy(R, obj, sel):
    new = R.alloc(R.class_of(obj))
    R.ret(_keep(R, new, node(R, obj).copy()))


@method("NSXMLNode", "isEqual:")
def _node_equal(R, obj, sel):
    other = R.x(2)
    R.ret(int(obj == other or bool(other) and bool(R.is_kind(other, "NSXMLNode")) and
              node(R, obj).kind == node(R, other).kind and write(node(R, obj)) == write(node(R, other))))


@method("NSXMLNode", "hash")
def _node_hash(R, obj, sel):
    n = node(R, obj)
    R.ret(hash((n.kind, n.name)) & 0x7FFFFFFFFFFFFFFF)


@method("NSXMLNode", "nodesForXPath:error:", "objectsForXQuery:error:", "objectsForXQuery:constants:error:")
def _node_search(R, obj, sel):
    query, cell = _str(R, R.x(2)), R.x(4 if "constants:" in sel else 3)
    try:
        found = xpath.evaluate(node(R, obj), query)
    except (xpath.XPathError, TypeError) as e:
        _error(R, cell, f"XPath query {query!r}: {e}", 1)
        return R.ret(0)
    if isinstance(found, list):
        return R.ret(_array(R, found))
    if sel.startswith("nodes"):
        return R.ret(new_array(R, []))
    R.ret(new_array(R, [new_string(R, found) if isinstance(found, str) else
                        new_number(R, found, "c" if isinstance(found, bool) else "d")]))


@classmethod_("NSXMLNode", "localNameForName:", "prefixForName:")
def _split_name(R, cls, sel):
    prefix, _, local = _str(R, R.x(2)).rpartition(":")
    R.ret(new_string(R, local) if sel == "localNameForName:" else _maybe(R, prefix))


@classmethod_("NSXMLNode", "predefinedNamespaceForPrefix:")
def _predefined(R, cls, sel):
    name = _str(R, R.x(2))
    R.ret(_made(R, NAMESPACE, name, _PREDEFINED[name]) if name in _PREDEFINED else 0)


# ----------------------------------------------------------------------- changing children

for _cls in ("NSXMLElement", "NSXMLDocument"):
    @method(_cls, "addChild:", "insertChild:atIndex:")
    def _add_child(R, obj, sel):
        node(R, obj).add(node(R, R.x(2)), R.x(3) if sel != "addChild:" else None)

    @method(_cls, "insertChildren:atIndex:")
    def _insert_children(R, obj, sel):
        n, new, at = node(R, obj), _items(R, R.x(2)), R.x(3)
        for i, c in enumerate(new):
            n.add(node(R, c), at + i)

    @method(_cls, "setChildren:")
    def _set_children(R, obj, sel):
        n, new = node(R, obj), [node(R, c) for c in _items(R, R.x(2))]
        for c in list(n.children):
            c.detach()
        for c in new:
            n.add(c)

    @method(_cls, "removeChildAtIndex:")
    def _remove_child(R, obj, sel):
        n = node(R, obj)
        if R.x(2) < len(n.children):
            n.children[R.x(2)].detach()

    @method(_cls, "replaceChildAtIndex:withNode:")
    def _replace_child(R, obj, sel):
        n, at, new = node(R, obj), R.x(2), node(R, R.x(3))
        if at < len(n.children):
            n.children[at].detach()
            n.add(new, at)


@method("NSXMLElement", "normalizeAdjacentTextNodesPreservingCDATA:")
def _normalize(R, obj, sel):
    keep = R.x(2) & 0xFF

    def join(n: Node) -> None:
        last = None
        for c in list(n.children):
            if c.kind == TEXT and last is not None and not (keep and (c.options | last.options) & IS_CDATA):
                last.value += c.value
                c.detach()
            else:
                last = c if c.kind == TEXT else None
                join(c)
    join(node(R, obj))


# ----------------------------------------------------------------------- elements

@method("NSXMLElement", "elementsForName:", "elementsForLocalName:URI:")
def _elements_for(R, obj, sel):
    n, name = node(R, obj), _str(R, R.x(2))
    uri = _str(R, R.x(3)) if sel.endswith("URI:") else ""
    R.ret(_array(R, [c for c in n.children if c.kind == ELEMENT and
                     (c.name == name if sel == "elementsForName:" else
                      c.name.rpartition(":")[2] == name and c.uri() == uri)]))


def _set_attribute(n: Node, a: Node) -> None:
    for old in [o for o in n.attributes if o.name == a.name]:
        old.detach()
    a.detach()
    a.parent = n
    n.attributes.append(a)


@method("NSXMLElement", "attributes", "namespaces")
def _element_lists(R, obj, sel):
    held = getattr(node(R, obj), sel)
    R.ret(_array(R, held) if held else 0)


@method("NSXMLElement", "attributeForName:", "attributeForLocalName:URI:")
def _attribute_for(R, obj, sel):
    n, name = node(R, obj), _str(R, R.x(2))
    uri = _str(R, R.x(3)) if sel.endswith("URI:") else ""
    R.ret(object_for(R, next((a for a in n.attributes if (
        a.name == name if sel == "attributeForName:" else
        a.name.rpartition(":")[2] == name and a.uri() == uri)), None)))


@method("NSXMLElement", "addAttribute:")
def _add_attribute(R, obj, sel):
    n, a = node(R, obj), node(R, R.x(2))
    if not any(o.name == a.name for o in n.attributes):   # one of that name already there stays
        _set_attribute(n, a)


@method("NSXMLElement", "removeAttributeForName:")
def _remove_attribute(R, obj, sel):
    name = _str(R, R.x(2))
    for a in [a for a in node(R, obj).attributes if a.name == name]:
        a.detach()


@method("NSXMLElement", "setAttributes:")
def _set_attributes(R, obj, sel):
    n, new = node(R, obj), [node(R, a) for a in _items(R, R.x(2))]
    for a in list(n.attributes):
        a.detach()
    for a in new:
        _set_attribute(n, a)


@method("NSXMLElement", "setAttributesWithDictionary:", "setAttributesAsDictionary:")
def _set_attribute_dictionary(R, obj, sel):
    n, given = node(R, obj), list((R.state.get(R.x(2)) or {}).values())
    for a in list(n.attributes):
        a.detach()
    for key, value in given:
        _set_attribute(n, Node(ATTRIBUTE, _str(R, key), _str(R, value if R.is_kind(value, "NSString") else
                                                             R.send(value, "description"))))


def _set_namespace(n: Node, ns: Node) -> None:
    for old in [o for o in n.namespaces if o.name == ns.name]:
        old.detach()
    ns.detach()
    ns.parent = n
    n.namespaces.append(ns)


@method("NSXMLElement", "addNamespace:")
def _add_namespace(R, obj, sel):
    _set_namespace(node(R, obj), node(R, R.x(2)))


@method("NSXMLElement", "setNamespaces:")
def _set_namespaces(R, obj, sel):
    n, new = node(R, obj), [node(R, a) for a in _items(R, R.x(2))]
    for a in list(n.namespaces):
        a.detach()
    for a in new:
        _set_namespace(n, a)


@method("NSXMLElement", "removeNamespaceForPrefix:")
def _remove_namespace(R, obj, sel):
    name = _str(R, R.x(2))
    for a in [a for a in node(R, obj).namespaces if a.name == name]:
        a.detach()


@method("NSXMLElement", "namespaceForPrefix:")
def _namespace_for(R, obj, sel):
    name = _str(R, R.x(2))
    R.ret(object_for(R, next((a for a in node(R, obj).namespaces if a.name == name), None)))


@method("NSXMLElement", "resolveNamespaceForName:")
def _resolve_namespace(R, obj, sel):
    prefix = _str(R, R.x(2)).rpartition(":")[0]
    uri = node(R, obj).resolve(prefix)
    R.ret(_made(R, NAMESPACE, prefix, uri) if uri else 0)


@method("NSXMLElement", "resolvePrefixForNamespaceURI:")
def _resolve_prefix(R, obj, sel):
    uri, n = _str(R, R.x(2)), node(R, obj)
    while n is not None:
        for a in n.namespaces:
            if a.value == uri:
                return R.ret(new_string(R, a.name))
        n = n.parent
    R.ret(0)


# ======================================================================= NSXMLParser

class ParserState:
    def __init__(self, data: Optional[bytes]):
        self.data, self.delegate, self.error = data, 0, 0
        self.namespaces = self.prefixes = self.external = False
        self.stopped = False
        self.expat = None


class _Stopped(Exception):
    pass


def _parser(R: Runtime, obj: int) -> ParserState:
    p = R.state.get(("xml-parser", obj))
    if p is None:
        p = R.state[("xml-parser", obj)] = ParserState(None)
    return p


@method("NSXMLParser", "initWithData:", "initWithContentsOfURL:", "initWithStream:")
def _parser_init(R, obj, sel):
    source = R.x(2)
    if sel == "initWithContentsOfURL:":
        source = R.send(R.host("NSData").addr, "dataWithContentsOfURL:", source) if source else 0
        if not source:
            return R.ret(0)
    if sel == "initWithStream:":
        chunks, buffer = [], R.m.libc.malloc_(65536)
        R.send(source, "open")
        while True:
            n = R.send(source, "read:maxLength:", buffer, 65536)
            if not 0 < n <= 65536:
                break
            chunks.append(bytes(R.m.read(buffer, n)))
        R.m.libc.free_(buffer)
        _parser(R, obj).data = b"".join(chunks)
    else:
        _parser(R, obj).data = data_bytes(R, source) if source else None
    R.ret(obj)


@method("NSXMLParser", "delegate", "parserError")
def _parser_get(R, obj, sel):
    p = _parser(R, obj)
    R.ret(p.delegate if sel == "delegate" else p.error)


@method("NSXMLParser", "setDelegate:")
def _parser_set_delegate(R, obj, sel):
    _parser(R, obj).delegate = R.x(2)


for _key, _attr in (("shouldProcessNamespaces", "namespaces"), ("shouldReportNamespacePrefixes", "prefixes"),
                    ("shouldResolveExternalEntities", "external")):
    def _flag(R, obj, sel, _a=_attr):
        R.ret(int(getattr(_parser(R, obj), _a)))

    def _set_flag(R, obj, sel, _a=_attr):
        setattr(_parser(R, obj), _a, bool(R.x(2) & 0xFF))
    method("NSXMLParser", _key)(_flag)
    method("NSXMLParser", f"set{_key[0].upper()}{_key[1:]}:")(_set_flag)


@method("NSXMLParser", "externalEntityResolvingPolicy", "publicID", "systemID")
def _parser_zero(R, obj, sel):
    R.ret(0)


@method("NSXMLParser", "setExternalEntityResolvingPolicy:", "setAllowedExternalEntityURLs:")
def _parser_policy(R, obj, sel):
    pass


@method("NSXMLParser", "lineNumber", "columnNumber")
def _parser_place(R, obj, sel):
    e = _parser(R, obj).expat
    R.ret(0 if e is None else e.CurrentLineNumber if sel == "lineNumber" else e.CurrentColumnNumber + 1)


@method("NSXMLParser", "abortParsing")
def _parser_abort(R, obj, sel):
    _parser(R, obj).stopped = True


@method("NSXMLParser", "parse")
def _parser_parse(R, obj, sel):
    st = _parser(R, obj)
    st.error, st.stopped = 0, False
    p = st.expat = expat.ParserCreate()
    p.ordered_attributes = p.buffer_text = True
    spaces: List[Dict[str, str]] = [{}]                   # prefix -> URI, by depth

    def tell(name: str, *args) -> None:
        if st.delegate and R.responds(st.delegate, name):
            R.send(st.delegate, name, obj, *args)
        if st.stopped:
            raise _Stopped

    def s(text: str) -> int:
        return new_string(R, text)

    def names(name: str):
        """(name, URI, qualified name) as the delegate gets them."""
        if not st.namespaces:
            return s(name), 0, 0
        prefix, _, local = name.rpartition(":")
        return s(local), s(spaces[-1].get(prefix, "")), s(name)

    def start(name, attributes):
        pairs, declared = [], {}
        for key, value in zip(attributes[::2], attributes[1::2]):
            if st.namespaces and (key == "xmlns" or key.startswith("xmlns:")):
                declared[key[6:]] = value
            else:
                pairs.append((s(key), s(value)))
        spaces.append({**spaces[-1], **declared} if declared else spaces[-1])
        if st.prefixes:
            for prefix, uri in declared.items():
                tell("parser:didStartMappingPrefix:toURI:", s(prefix), s(uri))
        tell("parser:didStartElement:namespaceURI:qualifiedName:attributes:", *names(name), new_dictionary(R, pairs))

    def end(name):
        tell("parser:didEndElement:namespaceURI:qualifiedName:", *names(name))
        gone, now = spaces.pop(), spaces[-1]
        if st.prefixes and gone is not now:
            for prefix in gone:
                if gone[prefix] != now.get(prefix):
                    tell("parser:didEndMappingPrefix:", s(prefix))

    cdata: List[str] = []
    inside = [False]

    def characters(text):
        cdata.append(text) if inside[0] else tell("parser:foundCharacters:", s(text))

    def cdata_start():
        inside[0] = bool(st.delegate) and R.responds(st.delegate, "parser:foundCDATA:")

    def cdata_end():
        if inside[0]:
            inside[0] = False
            block = "".join(cdata).encode("utf-8")
            cdata.clear()
            tell("parser:foundCDATA:", new_data(R, block))

    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = start, end, characters
    p.StartCdataSectionHandler, p.EndCdataSectionHandler = cdata_start, cdata_end
    p.CommentHandler = lambda text: tell("parser:foundComment:", s(text))
    p.ProcessingInstructionHandler = lambda target, text: tell(
        "parser:foundProcessingInstructionWithTarget:data:", s(target), s(text))
    try:
        tell("parserDidStartDocument:")
        p.Parse(st.data or b"", True)
        tell("parserDidEndDocument:")
    except _Stopped:
        st.error = _error(R, 0, "The parser was stopped.", 512)          # NSXMLParserDelegateAbortedParseError
    except expat.ExpatError as e:
        code = {3: 5 if not st.data else 77, 7: 76}.get(e.code, 111 if e.code == 1 else 4)
        st.error = _error(R, 0, str(e), code, {"NSXMLParserErrorLineNumber": e.lineno,
                                               "NSXMLParserErrorColumn": e.offset + 1})
        st.stopped = False
        if st.delegate and R.responds(st.delegate, "parser:parseErrorOccurred:"):
            R.send(st.delegate, "parser:parseErrorOccurred:", obj, st.error)
    R.ret(int(not st.error))
