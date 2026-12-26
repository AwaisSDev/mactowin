"""Core Data's data: models (from compiled .mom files or made by the program) and the stores that keep objects, without anything of
Objective-C. SQLite stores have the tables that Apple's have (ZENTITY with Z_PK, Z_ENT, Z_OPT; Z_PRIMARYKEY; Z_METADATA), so that a
program's files can go to a Mac and come from one.

A row is a dictionary: attributes as Python values (dates as seconds since 2001), to-one relationships as an ObjectID or None, to-many
ones as a list of ObjectIDs.
"""

from __future__ import annotations

import hashlib
import os
import plistlib
import re
import sqlite3
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

INT16, INT32, INT64, DECIMAL, DOUBLE, FLOAT, STRING, BOOL, DATE, DATA, UUID, URI, TRANSFORMABLE, OBJECT_ID = (
    100, 200, 300, 400, 500, 600, 700, 800, 900, 1000, 1100, 1200, 1800, 2000)
WHOLE = (INT16, INT32, INT64, BOOL)
NO_ACTION, NULLIFY, CASCADE, DENY = range(4)
_COLUMN = {DECIMAL: "DECIMAL", DOUBLE: "FLOAT", FLOAT: "FLOAT", STRING: "VARCHAR", DATE: "TIMESTAMP", URI: "VARCHAR",
           DATA: "BLOB", UUID: "BLOB", TRANSFORMABLE: "BLOB"}


class Property:
    def __init__(self, name: str = ""):
        self.name, self.optional, self.transient = name, True, False
        self.entity: Optional["Entity"] = None
        self.renaming = ""
        self.info: Dict[str, Any] = {}

    def copy(self) -> "Property":
        new = type(self)()
        new.__dict__.update(self.__dict__)
        return new


class Attribute(Property):
    def __init__(self, name: str = "", type: int = 0):
        super().__init__(name)
        self.type, self.default, self.transformer, self.value_class = type, None, "", ""


class Relationship(Property):
    def __init__(self, name: str = ""):
        super().__init__(name)
        self.to_name = self.inverse_name = ""
        self.least, self.most, self.ordered, self.rule = 0, 1, False, NULLIFY

    @property
    def many(self) -> bool:
        return self.most != 1

    @property
    def to(self) -> Optional["Entity"]:
        return self.entity.model.entities.get(self.to_name) if self.entity is not None and self.entity.model is not None else None

    @property
    def inverse(self) -> Optional["Relationship"]:
        found = self.to.all.get(self.inverse_name) if self.to is not None and self.inverse_name else None
        return found if isinstance(found, Relationship) else None


class Entity:
    def __init__(self, name: str = ""):
        self.name, self.class_name, self.abstract = name, "NSManagedObject", False
        self.own: Dict[str, Property] = {}
        self.parent_name = ""
        self.model: Optional["Model"] = None
        self.info: Dict[str, Any] = {}
        self.unique: List[List[str]] = []
        self._all: Optional[Dict[str, Property]] = None

    @property
    def parent(self) -> Optional["Entity"]:
        return self.model.entities.get(self.parent_name) if self.model is not None and self.parent_name else None

    @property
    def root(self) -> "Entity":
        e = self
        while e.parent is not None:
            e = e.parent
        return e

    @property
    def all(self) -> Dict[str, Property]:
        """Its properties and those it inherits."""
        if self._all is None:
            self._all = {**(self.parent.all if self.parent is not None else {}), **self.own}
        return self._all

    def is_kind(self, other: "Entity") -> bool:
        e: Optional[Entity] = self
        while e is not None:
            if e.name == other.name:
                return True
            e = e.parent
        return False

    def family(self) -> List["Entity"]:
        """It and all that descend from it."""
        return [e for e in self.model.entities.values() if e.is_kind(self)] if self.model is not None else [self]

    def add(self, p: Property) -> None:
        p.entity, self._all = self, None
        self.own[p.name] = p

    def digest(self) -> bytes:
        said = [self.name, self.parent_name, str(self.abstract)]
        for name in sorted(self.all):
            p = self.all[name]
            said.append(f"{name}:{p.type}:{p.optional}" if isinstance(p, Attribute) else
                        f"{name}>{p.to_name}:{p.inverse_name}:{p.many}:{p.ordered}" if isinstance(p, Relationship) else name)
        return hashlib.sha256("|".join(said).encode()).digest()


class Model:
    def __init__(self):
        self.entities: Dict[str, Entity] = {}
        self.requests: Dict[str, Any] = {}
        self.versions: List[str] = []

    def add(self, e: Entity) -> None:
        e.model = self
        self.entities[e.name] = e
        for other in self.entities.values():
            other._all = None

    def numbers(self) -> Dict[str, int]:
        """Each entity's number in a store: in the order of their names."""
        return {name: i for i, name in enumerate(sorted(self.entities, key=str.lower), 1)}


# ======================================================================= compiled models

def model_file(path: str) -> str:
    """The .mom to read for a .mom or .momd (a folder with one for each version)."""
    if not os.path.isdir(path):
        return path
    try:
        with open(os.path.join(path, "VersionInfo.plist"), "rb") as f:
            now = plistlib.load(f).get("NSManagedObjectModel_CurrentVersionName")
        if now and os.path.exists(os.path.join(path, now + ".mom")):
            return os.path.join(path, now + ".mom")
    except (OSError, plistlib.InvalidFileException):
        pass
    found = sorted(Path(path).glob("*.mom"))
    return str(found[-1]) if found else path


def read_model(path: str) -> Model:
    with open(model_file(path), "rb") as f:
        archive = plistlib.load(f)
    objects = archive["$objects"]

    def at(ref) -> Any:
        return objects[ref.data] if isinstance(ref, plistlib.UID) else ref

    def kind(o) -> str:
        return at(o["$class"])["$classname"] if isinstance(o, dict) and "$class" in o else ""

    def text(ref) -> str:
        o = at(ref)
        if isinstance(o, dict):
            o = at(o.get("NS.string", ""))
        return o if isinstance(o, str) and o != "$null" else ""

    def table(ref) -> List[Tuple[str, Any]]:
        o = at(ref)
        return [(text(k), at(v)) for k, v in zip(o["NS.keys"], o["NS.objects"])] if isinstance(o, dict) and "NS.keys" in o else []

    def plain(ref) -> Any:
        """A default value."""
        o = at(ref)
        k = kind(o)
        if o == "$null":
            return None
        if k in ("NSDate",):
            return float(o["NS.time"])
        if "String" in k:
            return text(ref)
        if k in ("NSData", "NSMutableData"):
            return bytes(at(o.get("NS.data", b"")))
        if k in ("NSDecimalNumber", "NSDecimalNumberPlaceholder"):
            digits = bytes(at(o.get("NS.mantissa", b"")))[:2 * int(o.get("NS.length", 0))]
            pairs = [digits[i:i + 2] for i in range(0, len(digits), 2)]
            number = sum(int.from_bytes(p, "big" if o.get("NS.mantissa.bo", 1) == 0 else "little") << 16 * i for i, p in enumerate(pairs))
            return Decimal(-number if o.get("NS.negative") else number).scaleb(int(o.get("NS.exponent", 0)))
        return None if isinstance(o, dict) else o
    model, root = Model(), at(archive["$top"]["root"])
    if kind(root) != "NSManagedObjectModel":
        raise ValueError(f"{path} is no data model")
    versions = at(root.get("NSVersionIdentifiers", "$null"))
    model.versions = [text(v) for v in versions.get("NS.objects", [])] if isinstance(versions, dict) else []
    for name, o in table(root["NSEntities"]):
        e = Entity(name)
        e.class_name, e.abstract = text(o.get("NSClassNameForEntity", "")) or "NSManagedObject", bool(o.get("NSIsAbstract", False))
        above = at(o.get("NSSuperentity", "$null"))
        e.parent_name = text(above["NSEntityName"]) if isinstance(above, dict) else ""
        inherited = {n for n, _ in table(above["NSProperties"])} if isinstance(above, dict) else set()
        for prop, p in table(o["NSProperties"]):
            if prop in inherited:
                continue
            new: Property
            if "Relationship" in kind(p):
                new = Relationship(prop)
                to = at(p.get("NSDestinationEntity", "$null"))
                new.to_name = text(to["NSEntityName"]) if isinstance(to, dict) else text(p.get("_NSDestinationEntityName", ""))
                back = at(p.get("NSInverseRelationship", "$null"))
                new.inverse_name = text(back["NSPropertyName"]) if isinstance(back, dict) else text(p.get("_NSInverseRelationshipName", ""))
                new.least, new.most = int(at(p.get("NSMinCount", 0)) or 0), int(at(p.get("NSMaxCount", 1)) or 0)
                new.ordered, new.rule = bool(p.get("NSIsOrdered", p.get("NSOrdered", False))), int(p.get("NSDeleteRule", NULLIFY))
            elif "Attribute" in kind(p) or "NSAttributeType" in p:
                new = Attribute(prop, int(p.get("NSAttributeType", 0)))
                new.default, new.transformer = plain(p.get("NSDefaultValue", "$null")), text(p.get("NSValueTransformerName", ""))
                new.value_class = text(p.get("NSAttributeValueClassName", ""))
                if new.type == BOOL and new.default is not None:
                    new.default = bool(new.default)
            else:
                new = Property(prop)                          # (a fetched property)
            new.optional, new.transient = bool(p.get("NSIsOptional", False)), bool(p.get("NSIsTransient", False))
            new.renaming = text(p.get("NSRenamingIdentifier", ""))
            e.add(new)
        rules = at(o.get("NSUniquenessConstraints", "$null"))
        for rule in rules.get("NS.objects", []) if isinstance(rules, dict) else []:
            names = at(rule)
            e.unique.append([text(n) for n in names.get("NS.objects", [])] if isinstance(names, dict) else [text(rule)])
        model.add(e)
    return model


# ======================================================================= objects' names

class ObjectID:
    """Which object: in a store (a number there) or not saved yet. There is one of these for each object, so they compare by
    themselves; when an object is saved for the first time, its ObjectID becomes a lasting one."""
    __slots__ = ("store", "entity", "pk", "obj")

    def __init__(self, entity: Entity, store: Optional["Store"] = None, pk: Any = None):
        self.entity, self.store, self.pk, self.obj = entity, store, pk if pk is not None else f"t{uuid.uuid4()}", 0

    @property
    def temporary(self) -> bool:
        return self.store is None

    def uri(self) -> str:
        return f"x-coredata://{self.store.uuid if self.store else ''}/{self.entity.name}/{'' if self.temporary else 'p'}{self.pk}"


Row = Dict[str, Any]


class Store:
    """Rows in memory; the kinds of stores say how they get there and where they are kept."""
    kind = "InMemory"

    def __init__(self, model: Model, path: str = "", options: Optional[dict] = None):
        self.model, self.path, self.options = model, path, options or {}
        self.uuid = str(uuid.uuid4()).upper()
        self.metadata: Dict[str, Any] = {}
        self.rows: Dict[ObjectID, Row] = {}
        self.ids: Dict[Tuple[str, Any], ObjectID] = {}          # (root entity, number)
        self.last: Dict[str, int] = {}
        self.obj = 0
        self.read_only = bool(self.options.get("NSReadOnlyPersistentStoreOption"))

    def described(self) -> dict:
        """The metadata that Core Data itself keeps."""
        return {"NSStoreType": self.kind, "NSStoreUUID": self.uuid, "NSPersistenceFrameworkVersion": 1500,
                "NSStoreModelVersionHashesVersion": 3, "NSStoreModelVersionIdentifiers": self.model.versions or [""],
                "NSStoreModelVersionHashes": {n: e.digest() for n, e in self.model.entities.items()}, **self.metadata}

    def id(self, entity: Entity, pk: Any) -> ObjectID:
        key = (entity.root.name, pk)
        if key not in self.ids:
            self.ids[key] = ObjectID(entity, self, pk)
        return self.ids[key]

    def of(self, entity: Entity, family: bool = True) -> List[ObjectID]:
        names = {e.name for e in entity.family()} if family else {entity.name}
        return [i for i in self.rows if i.entity.name in names]

    def permanent(self, i: ObjectID) -> None:
        """An object to be saved gets its number."""
        if i.store is None:
            root = i.entity.root.name
            self.last[root] = self.last.get(root, 0) + 1
            i.store, i.pk = self, self.last[root]
            self.ids[(root, i.pk)] = i

    def apply(self, new: Dict[ObjectID, Row], changed: Dict[ObjectID, Row], gone: Iterable[ObjectID]) -> None:
        for i in new:
            self.permanent(i)
        gone = list(gone)
        before = {i: self.rows.get(i) for i in (*changed, *gone)}
        self.rows.update({**new, **changed})
        for i in gone:
            self.rows.pop(i, None)
        try:
            self.keep(new, changed, gone)
        except BaseException:                                       # (nothing was written: nothing changed)
            for i in new:
                self.rows.pop(i, None)
            self.rows.update({i: row for i, row in before.items() if row is not None})
            raise

    def keep(self, new: Dict[ObjectID, Row], changed: Dict[ObjectID, Row], gone: List[ObjectID]) -> None:
        pass

    def close(self) -> None:
        pass


class FileStore(Store):
    """Binary and XML stores: everything in one file, written again at each save."""
    kind = "Binary"

    def __init__(self, model: Model, path: str = "", options: Optional[dict] = None):
        super().__init__(model, path, options)
        if path and os.path.exists(path):
            with open(path, "rb") as f:
                held = plistlib.load(f)
            self.uuid, self.metadata, self.last = held["uuid"], held["metadata"], dict(held["last"])
            for name, pk, _row in held["rows"]:
                if name in model.entities:
                    self.rows[self.id(model.entities[name], pk)] = {}
            for name, pk, row in held["rows"]:
                if name in model.entities:
                    e = model.entities[name]
                    self.rows[self.id(e, pk)] = {k: self._back(e.all[k], v) for k, v in row.items() if k in e.all}

    def _back(self, p: Property, v: Any) -> Any:
        if isinstance(p, Relationship):
            def one(x):
                return self.ids.get((p.to.root.name, x)) if p.to is not None else None
            return [i for i in map(one, v) if i is not None] if p.many else one(v)
        return Decimal(v) if isinstance(p, Attribute) and p.type == DECIMAL else v

    def keep(self, new, changed, gone) -> None:
        def plain(v):
            if isinstance(v, ObjectID):
                return v.pk
            if isinstance(v, list):
                return [i.pk for i in v]
            return str(v) if isinstance(v, Decimal) else v
        held = {"uuid": self.uuid, "metadata": self.metadata, "last": self.last,
                "rows": [[i.entity.name, i.pk, {k: plain(v) for k, v in row.items() if v is not None}] for i, row in self.rows.items()]}
        tmp = self.path + ".new"
        with open(tmp, "wb") as f:
            plistlib.dump(held, f, fmt=plistlib.FMT_BINARY if self.kind == "Binary" else plistlib.FMT_XML)
        os.replace(tmp, self.path)


class XMLStore(FileStore):
    kind = "XML"


class SQLiteStore(Store):
    kind = "SQLite"

    def __init__(self, model: Model, path: str = "", options: Optional[dict] = None):
        super().__init__(model, path, options)
        there = os.path.exists(path) and os.path.getsize(path) > 0
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.numbers = model.numbers()
        self.joins: Dict[Tuple[str, str], Tuple[str, str, str, str]] = {}       # (entity, relationship): table, its columns, order
        try:
            if there and self._tables():
                self._open()
            else:
                self._create()
        except sqlite3.DatabaseError:
            self.db.close()
            raise

    # ---------------------------------------------------------------- the tables
    def _tables(self) -> set:
        return {r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    @staticmethod
    def _table(e: Entity) -> str:
        return "Z" + e.root.name.upper()

    @staticmethod
    def _column(p: Property) -> str:
        return "Z" + p.name.upper()

    def _roots(self) -> List[Entity]:
        return [e for e in self.model.entities.values() if e.parent is None]

    def _columns(self, root: Entity) -> Dict[str, str]:
        """What the table of a root entity and its descendants has: column, type."""
        out = {"Z_PK": "INTEGER PRIMARY KEY", "Z_ENT": "INTEGER", "Z_OPT": "INTEGER"}
        for e in root.family():
            for p in e.all.values():
                if isinstance(p, Attribute) and not p.transient:
                    out.setdefault(self._column(p), _COLUMN.get(p.type, "INTEGER"))
                elif isinstance(p, Relationship) and not p.many:
                    out.setdefault(self._column(p), "INTEGER")
                    if p.inverse is not None and p.inverse.ordered:
                        out.setdefault("Z_FOK_" + p.name.upper(), "INTEGER")
        return out

    def _join(self, p: Relationship) -> Optional[Tuple[str, str, str, str]]:
        """The table for a to-many relationship whose other side is not a to-one: (table, this side's column, the other's, order)."""
        back = p.inverse
        if not p.many or back is not None and not back.many:
            return None
        e = p.entity
        key = (e.name, p.name)
        if key not in self.joins:
            mine, theirs = self.numbers[e.name], self.numbers.get(p.to_name, 0)
            first = p if back is None or (mine, p.name) <= (theirs, back.name) else back
            n = self.numbers[first.entity.name]
            table = f"Z_{n}{first.name.upper()}"
            other = back.name.upper() if back is not None else "OWNER"
            a, b = f"Z_{mine}{other}", f"Z_{theirs}{p.name.upper()}"
            if a == b:
                b += "1"
            if first is not p and back is not None:                     # (as the other side names them)
                _t, b, a, _o = self._join(back)                         # type: ignore[misc]
            self.joins[key] = (table, a, b, "Z_FOK_" + b[2:])                  # (where the other one stands in this one's line)
        return self.joins[key]

    def _create(self) -> None:
        run = self.db.execute
        run("BEGIN")
        run("CREATE TABLE Z_PRIMARYKEY (Z_ENT INTEGER PRIMARY KEY, Z_NAME VARCHAR, Z_SUPER INTEGER, Z_MAX INTEGER)")
        run("CREATE TABLE Z_METADATA (Z_VERSION INTEGER PRIMARY KEY, Z_UUID VARCHAR(255), Z_PLIST BLOB)")
        run("CREATE TABLE Z_MODELCACHE (Z_CONTENT BLOB)")
        self._complete(set())
        run("INSERT INTO Z_METADATA VALUES (1, ?, ?)", (self.uuid, plistlib.dumps(self._plist(), fmt=plistlib.FMT_BINARY)))
        run("COMMIT")

    def _plist(self) -> dict:
        return {k: v for k, v in self.described().items() if k not in ("NSStoreType", "NSStoreUUID")}

    def _complete(self, there: set) -> None:
        """Tables, columns and names for what the model has and the file has not (yet)."""
        run = self.db.execute
        for root in self._roots():
            table, columns = self._table(root), self._columns(root)
            if table not in there:
                run(f"CREATE TABLE {table} ({', '.join(f'{c} {t}' for c, t in columns.items())})")
                continue
            has = self._names(table)
            old = {self._column(p): "Z" + p.renaming.upper() for e in root.family() for p in e.all.values() if p.renaming and p.renaming != p.name}
            for c, t in columns.items():
                if c not in has and old.get(c) in has:
                    run(f"ALTER TABLE {table} RENAME COLUMN {old[c]} TO {c}")
                elif c not in has:
                    run(f"ALTER TABLE {table} ADD COLUMN {c} {t}")
                    for e in root.family():                             # (light migration: new attributes have their defaults)
                        p = next((p for p in e.all.values() if isinstance(p, Attribute) and self._column(p) == c), None)
                        if p is not None and p.default is not None and not p.optional:
                            run(f"UPDATE {table} SET {c} = ? WHERE Z_ENT = ?", (self._sql(p, p.default), self.numbers[e.name]))
        for e in self.model.entities.values():
            for p in e.own.values():
                join = self._join(p) if isinstance(p, Relationship) else None
                if join and join[0] not in there and join[0] not in self._tables():
                    run(f"CREATE TABLE {join[0]} ({join[1]} INTEGER, {join[2]} INTEGER, Z_FOK_{join[1][2:]} INTEGER, "
                        f"Z_FOK_{join[2][2:]} INTEGER, PRIMARY KEY ({join[1]}, {join[2]}))")
        known = {r[0] for r in run("SELECT Z_NAME FROM Z_PRIMARYKEY")}
        for name, n in self.numbers.items():
            if name not in known:
                e = self.model.entities[name]
                run("INSERT INTO Z_PRIMARYKEY VALUES (?, ?, ?, 0)", (n, name, self.numbers.get(e.parent_name, 0)))

    def _names(self, table: str) -> set:
        return {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}

    def _open(self) -> None:
        run, there = self.db.execute, self._tables()
        if "Z_METADATA" not in there or "Z_PRIMARYKEY" not in there:
            raise sqlite3.DatabaseError("this file is no Core Data store")
        for name, blob in run("SELECT Z_UUID, Z_PLIST FROM Z_METADATA"):
            self.uuid = name
            try:
                self.metadata = {k: v for k, v in plistlib.loads(blob).items() if not k.startswith(("NSStoreModel", "NSPersistence"))}
            except (plistlib.InvalidFileException, ValueError, TypeError):
                pass
        numbered = {name: (n, most) for n, name, most in run("SELECT Z_ENT, Z_NAME, Z_MAX FROM Z_PRIMARYKEY")}
        used = {n for n, _m in numbered.values()}
        for name in self.numbers:                                       # the file's numbers count; new entities get free ones
            if name in numbered:
                self.numbers[name] = numbered[name][0]
            else:
                self.numbers[name] = max(used, default=0) + 1
                used.add(self.numbers[name])
        for root in self._roots():
            self.last[root.name] = max((numbered[e.name][1] or 0 for e in root.family() if e.name in numbered), default=0)
        if not self.read_only:
            run("BEGIN")
            self._complete(there)
            run("COMMIT")
        self._load()

    def _load(self) -> None:
        by_number = {n: self.model.entities[name] for name, n in self.numbers.items()}
        waiting = []
        for root in self._roots():
            cur = self.db.execute(f"SELECT * FROM {self._table(root)}")
            names = [d[0] for d in cur.description]
            for values in cur:
                raw = dict(zip(names, values))
                e = by_number.get(raw["Z_ENT"], root)
                i, row = self.id(e, raw["Z_PK"]), {}
                self.last[root.name] = max(self.last.get(root.name, 0), raw["Z_PK"])
                for p in e.all.values():
                    if isinstance(p, Attribute) and not p.transient:
                        row[p.name] = self._python(p, raw.get(self._column(p)))
                    elif isinstance(p, Relationship):
                        row[p.name] = [] if p.many else None
                        if not p.many and raw.get(self._column(p)) is not None:
                            waiting.append((i, p, raw[self._column(p)], raw.get("Z_FOK_" + p.name.upper()) or 0))
                self.rows[i] = row
        for i, p, pk, order in sorted(waiting, key=lambda w: w[3]):
            to = self.ids.get((p.to.root.name, pk)) if p.to is not None else None
            if to is None or to not in self.rows:
                continue
            self.rows[i][p.name] = to
            back = p.inverse
            if back is not None and back.many:
                self.rows[to][back.name].append(i)
            elif back is not None and self.rows[to].get(back.name) is None:
                self.rows[to][back.name] = i
        for e in self.model.entities.values():
            for p in e.own.values():
                join = self._join(p) if isinstance(p, Relationship) else None
                if not join:
                    continue
                table, mine, theirs, order = join
                has = self._names(table)
                if not {mine, theirs} <= has:
                    continue
                for a, b in self.db.execute(f"SELECT {mine}, {theirs} FROM {table}" + (f" ORDER BY {order}" if order in has else "")):
                    i, to = self.ids.get((e.root.name, a)), self.ids.get((p.to.root.name, b)) if p.to is not None else None
                    if i in self.rows and to in self.rows and to not in self.rows[i][p.name]:
                        self.rows[i][p.name].append(to)

    # ---------------------------------------------------------------- values
    @staticmethod
    def _sql(p: Attribute, v: Any) -> Any:
        if v is None:
            return None
        if p.type == UUID and isinstance(v, str):
            return uuid.UUID(v).bytes
        return str(v) if isinstance(v, Decimal) else int(v) if p.type in WHOLE else v

    @staticmethod
    def _python(p: Attribute, v: Any) -> Any:
        if v is None:
            return None
        if p.type == BOOL:
            return bool(v)
        if p.type == DECIMAL:
            return Decimal(str(v))
        if p.type == UUID and isinstance(v, bytes) and len(v) == 16:
            return str(uuid.UUID(bytes=v)).upper()
        if p.type in (DOUBLE, FLOAT, DATE) and isinstance(v, (int, float)):
            return float(v)
        return v

    def keep(self, new, changed, gone) -> None:
        run = self.db.execute
        run("BEGIN IMMEDIATE")
        try:
            for i, row in [*new.items(), *changed.items()]:
                table, values = self._table(i.entity), {}
                for p in i.entity.all.values():
                    if isinstance(p, Attribute) and not p.transient:
                        values[self._column(p)] = self._sql(p, row.get(p.name))
                    elif isinstance(p, Relationship) and not p.many:
                        to = row.get(p.name)
                        values[self._column(p)] = to.pk if to is not None else None
                        if p.inverse is not None and p.inverse.ordered:
                            line = self.rows.get(to, {}).get(p.inverse.name, []) if to is not None else []
                            values["Z_FOK_" + p.name.upper()] = (line.index(i) + 1) * 1024 if i in line else None
                if i in new:
                    names = ["Z_PK", "Z_ENT", "Z_OPT", *values]
                    run(f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",
                        (i.pk, self.numbers[i.entity.name], 1, *values.values()))
                else:
                    sets = ", ".join(f"{c} = ?" for c in values)
                    run(f"UPDATE {table} SET Z_OPT = Z_OPT + 1{', ' + sets if sets else ''} WHERE Z_PK = ?", (*values.values(), i.pk))
                for p in i.entity.all.values():
                    join = self._join(p) if isinstance(p, Relationship) else None
                    if join:
                        t, mine, theirs, order = join
                        now = {to.pk: (k + 1) * 1024 for k, to in enumerate(row.get(p.name) or [])}
                        there = {b for b, in run(f"SELECT {theirs} FROM {t} WHERE {mine} = ?", (i.pk,)).fetchall()}
                        self.db.executemany(f"DELETE FROM {t} WHERE {mine} = ? AND {theirs} = ?", [(i.pk, b) for b in there - set(now)])
                        ordered = order in self._names(t)                          # (a Mac's file has the column only for ordered ones)
                        for b, place in now.items():
                            if b not in there:
                                run(f"INSERT INTO {t} ({mine}, {theirs}) VALUES (?, ?)", (i.pk, b))
                            if ordered:
                                run(f"UPDATE {t} SET {order} = ? WHERE {mine} = ? AND {theirs} = ?", (place, i.pk, b))
            for i in gone:
                run(f"DELETE FROM {self._table(i.entity)} WHERE Z_PK = ?", (i.pk,))
                for p in i.entity.all.values():
                    join = self._join(p) if isinstance(p, Relationship) else None
                    if join:
                        run(f"DELETE FROM {join[0]} WHERE {join[1]} = ?", (i.pk,))
            for root in {i.entity.root.name for i in new}:
                for e in self.model.entities[root].family():
                    run("UPDATE Z_PRIMARYKEY SET Z_MAX = ? WHERE Z_ENT = ?", (self.last[root], self.numbers[e.name]))
            run("COMMIT")
        except BaseException:
            run("ROLLBACK")
            raise

    def keep_metadata(self) -> None:
        self.db.execute("UPDATE Z_METADATA SET Z_PLIST = ?", (plistlib.dumps(self._plist(), fmt=plistlib.FMT_BINARY),))

    def close(self) -> None:
        self.db.close()


KINDS = {"SQLite": SQLiteStore, "InMemory": Store, "Binary": FileStore, "XML": XMLStore}


def metadata_of(path: str) -> Optional[dict]:
    """The metadata of a store that is not open."""
    try:
        with open(path, "rb") as f:
            head = f.read(16)
        if head.startswith(b"SQLite format 3"):
            db = sqlite3.connect(path)
            try:
                name, blob = db.execute("SELECT Z_UUID, Z_PLIST FROM Z_METADATA").fetchone()
            finally:
                db.close()
            return {"NSStoreType": "SQLite", "NSStoreUUID": name, **plistlib.loads(blob)}
        with open(path, "rb") as f:
            held = plistlib.load(f)
        return {"NSStoreType": "XML" if head.startswith(b"<?xml") else "Binary", "NSStoreUUID": held["uuid"], **held["metadata"]}
    except (OSError, sqlite3.Error, TypeError, KeyError, ValueError, plistlib.InvalidFileException):
        return None


def class_name(said: str) -> str:
    """The class an entity names; ".Item" and "Module.Item": in the program's module."""
    return re.sub(r"^\.", "", said)
