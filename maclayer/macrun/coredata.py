"""Core Data as programs see it: models and their entities, coordinators, contexts, managed objects with the properties of their
entity, fetch requests, and controllers of fetched results. The data itself is in coredata_store.

A context has one object for each ObjectID it met. An object's values come from its row when they are asked for; what the program
changes is kept in the object until the context is saved: into the store, or into the context it is a child of.
"""

from __future__ import annotations

import os
import sqlite3
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from .coredata_store import (BOOL, CASCADE, DATA, DATE, DECIMAL, DENY, DOUBLE, FLOAT, KINDS, NO_ACTION, OBJECT_ID, STRING, TRANSFORMABLE,
                             URI, UUID, WHOLE, Attribute, Entity, Model, ObjectID, Property, Relationship, Row, Store, metadata_of,
                             read_model)
from .foundation import fill_error, new_array, new_number, new_set, new_string, post_notification, py_str
from .foundation_collections import _descriptor_cmp, _items, _sorted, new_dictionary, new_ordered_set
from .foundation_extras import box_scalar, data_bytes, new_data, new_url, url_text
from .foundation_time import date_value, new_date
from .objc import KNOWN_STRING_CONSTANTS, RESPONDERS, Runtime, call_block, classmethod_, data_provider, host_class, message_fallback, method

for _n, _s in (("NSManagedObjectModel", "NSObject"), ("NSPropertyDescription", "NSObject"), ("NSAttributeDescription", "NSPropertyDescription"),
               ("NSDerivedAttributeDescription", "NSAttributeDescription"), ("NSRelationshipDescription", "NSPropertyDescription"),
               ("NSExpressionDescription", "NSPropertyDescription"), ("NSFetchedPropertyDescription", "NSPropertyDescription"),
               ("NSFetchIndexDescription", "NSObject"), ("NSFetchIndexElementDescription", "NSObject"),
               ("NSEntityDescription", "NSObject"), ("NSPersistentStoreCoordinator", "NSObject"), ("NSPersistentStore", "NSObject"),
               ("NSPersistentStoreDescription", "NSObject"), ("NSPersistentContainer", "NSObject"),
               ("NSPersistentCloudKitContainer", "NSPersistentContainer"), ("NSManagedObjectContext", "NSObject"), ("NSManagedObject", "NSObject"),
               ("NSManagedObjectID", "NSObject"), ("NSPersistentStoreRequest", "NSObject"), ("NSFetchRequest", "NSPersistentStoreRequest"),
               ("NSBatchDeleteRequest", "NSPersistentStoreRequest"), ("NSBatchUpdateRequest", "NSPersistentStoreRequest"),
               ("NSBatchInsertRequest", "NSPersistentStoreRequest"), ("NSAsynchronousFetchRequest", "NSPersistentStoreRequest"),
               ("NSPersistentStoreResult", "NSObject"), ("NSBatchDeleteResult", "NSPersistentStoreResult"),
               ("NSBatchUpdateResult", "NSPersistentStoreResult"), ("NSBatchInsertResult", "NSPersistentStoreResult"),
               ("NSPersistentStoreAsynchronousResult", "NSPersistentStoreResult"),
               ("NSAsynchronousFetchResult", "NSPersistentStoreAsynchronousResult"), ("NSMergePolicy", "NSObject"),
               ("NSFetchedResultsController", "NSObject"), ("_NSDefaultSectionInfo", "NSObject"), ("NSKeyValueMutableSet", "NSMutableSet"),
               ("NSKeyValueMutableOrderedSet", "NSMutableOrderedSet"), ("NSMappingModel", "NSObject"), ("NSMigrationManager", "NSObject"),
               ("NSPersistentHistoryToken", "NSObject"), ("NSQueryGenerationToken", "NSObject")):
    host_class(_n, _s)

DID_CHANGE, WILL_SAVE, DID_SAVE = ("NSObjectsChangedInManagingContextNotification", "NSManagingContextWillSaveChangesNotification",
                                   "NSManagingContextDidSaveChangesNotification")
KNOWN_STRING_CONSTANTS.update({
    "_NSSQLiteStoreType": "SQLite", "_NSInMemoryStoreType": "InMemory", "_NSBinaryStoreType": "Binary", "_NSXMLStoreType": "XML",
    "_NSManagedObjectContextObjectsDidChangeNotification": DID_CHANGE, "_NSManagedObjectContextWillSaveNotification": WILL_SAVE,
    "_NSManagedObjectContextDidSaveNotification": DID_SAVE,
    "_NSManagedObjectContextDidSaveObjectIDsNotification": "NSManagedObjectContextDidSaveObjectIDsNotification",
    "_NSManagedObjectContextDidMergeChangesObjectIDsNotification": "NSManagedObjectContextDidMergeChangesObjectIDsNotification",
    "_NSInsertedObjectsKey": "inserted", "_NSUpdatedObjectsKey": "updated", "_NSDeletedObjectsKey": "deleted",
    "_NSRefreshedObjectsKey": "refreshed", "_NSInvalidatedObjectsKey": "invalidated", "_NSInvalidatedAllObjectsKey": "invalidatedAll",
    "_NSInsertedObjectIDsKey": "inserted_objectIDs", "_NSUpdatedObjectIDsKey": "updated_objectIDs", "_NSDeletedObjectIDsKey": "deleted_objectIDs",
    "_NSRefreshedObjectIDsKey": "refreshed_objectIDs", "_NSInvalidatedObjectIDsKey": "invalidated_objectIDs",
    "_NSManagedObjectContextQueryGenerationKey": "newQueryGeneration",
    "_NSStoreTypeKey": "NSStoreType", "_NSStoreUUIDKey": "NSStoreUUID", "_NSStoreModelVersionHashesKey": "NSStoreModelVersionHashes",
    "_NSStoreModelVersionIdentifiersKey": "NSStoreModelVersionIdentifiers",
    "_NSAffectedStoresErrorKey": "NSAffectedStoresErrorKey", "_NSAffectedObjectsErrorKey": "NSAffectedObjectsErrorKey",
    "_NSPersistentStoreSaveConflictsErrorKey": "conflictList", "_NSSQLiteErrorDomain": "NSSQLiteErrorDomain",
    "_NSDetailedErrorsKey": "NSDetailedErrors", "_NSValidationObjectErrorKey": "NSValidationErrorObject",
    "_NSValidationKeyErrorKey": "NSValidationErrorKey", "_NSValidationPredicateErrorKey": "NSValidationErrorPredicate",
    "_NSValidationValueErrorKey": "NSValidationErrorValue", "_NSErrorMergePolicyName": "error",
    "_NSPersistentStoreRemoteChangeNotification": "NSPersistentStoreRemoteChangeNotification",
    "_NSAddedPersistentStoresKey": "added", "_NSRemovedPersistentStoresKey": "removed", "_NSUUIDChangedPersistentStoresKey": "changed"})
for _o in ("NSReadOnlyPersistentStoreOption", "NSMigratePersistentStoresAutomaticallyOption", "NSInferMappingModelAutomaticallyOption",
           "NSSQLitePragmasOption", "NSSQLiteAnalyzeOption", "NSSQLiteManualVacuumOption", "NSIgnorePersistentStoreVersioningOption",
           "NSPersistentHistoryTrackingKey", "NSPersistentStoreRemoteChangeNotificationPostOptionKey", "NSPersistentStoreForceDestroyOption",
           "NSPersistentStoreFileProtectionKey", "NSPersistentStoreTimeoutOption", "NSValidateXMLStoreOption", "NSBinaryStoreSecureDecodingClasses",
           "NSPersistentStoreCoordinatorStoresWillChangeNotification", "NSPersistentStoreCoordinatorStoresDidChangeNotification",
           "NSPersistentStoreCoordinatorWillRemoveStoreNotification", "NSPersistentStoreDeferredLightweightMigrationOptionKey"):
    KNOWN_STRING_CONSTANTS["_" + _o] = _o
REFERENCE = 978307200.0


def _i(n: int) -> int:
    return n - (1 << 64) if n >> 63 else n


def _strings(R: Runtime, names) -> int:
    return new_array(R, [new_string(R, n) for n in names])


def error(R: Runtime, cell: int, code: int, text: str, extra: Tuple[Tuple[str, int], ...] = (), domain: str = "NSCocoaErrorDomain") -> int:
    info = new_dictionary(R, [(new_string(R, "NSLocalizedDescription"), new_string(R, text)), *((new_string(R, k), v) for k, v in extra if v)])
    e = fill_error(R, R.alloc(R.host("NSError")), new_string(R, domain), code, info)
    if cell:
        R.m.put_u64(cell, e)
    return e


# ======================================================================= the parts of a model as objects

def wrap(R: Runtime, thing) -> int:
    """The Objective-C object for a model, an entity or a property."""
    if thing is None:
        return 0
    known = R.data_cells.setdefault("cd-objects", {})
    if id(thing) not in known:
        name = {Model: "NSManagedObjectModel", Entity: "NSEntityDescription", Attribute: "NSAttributeDescription",
                Relationship: "NSRelationshipDescription"}.get(type(thing), "NSPropertyDescription")
        obj = R.alloc(R.host(name))
        R.state[obj] = thing
        known[id(thing)] = (R.send(obj, "retain"), thing)
        if isinstance(thing, Entity):
            _class_of(R, thing)
    return known[id(thing)][0]


def _thing(R: Runtime, obj: int, kind):
    """The model, entity or property that an object is; made when the program made the object."""
    t = R.state.get(obj)
    if not isinstance(t, kind):
        t = R.state[obj] = kind()
        R.data_cells.setdefault("cd-objects", {})[id(t)] = (R.send(obj, "retain"), t)
    return t


def _class_of(R: Runtime, e: Entity) -> int:
    """The class for an entity's objects. (Swift's are named with their module.)"""
    cells = R.data_cells.setdefault("cd-classes", {})
    name = e.class_name.lstrip(".")
    c = R.by_name.get(name)
    if c is None:
        c = next((k for full, k in R.by_name.items() if full.endswith("." + name)), None)
    if c is None:
        c = R.host("NSManagedObject")
    if c.name != "NSManagedObject":
        cells.setdefault(c.addr, e)
    return c.addr


def entity_of_class(R: Runtime, c) -> Optional[Entity]:
    cells = R.data_cells.get("cd-classes", {})
    while c is not None and c.name != "NSManagedObject":
        if c.addr in cells:
            return cells[c.addr]
        c = c.superclass
    return None


@method("NSManagedObjectModel", "initWithContentsOfURL:")
def _model_from(R, obj, sel):
    from .foundation_extras import url_path

    path = R.m.map_path(url_path(R, R.x(2))) if R.x(2) else ""
    try:
        model = read_model(path)
    except (OSError, ValueError, KeyError):
        return R.ret(0)
    _adopt(R, obj, model)
    R.ret(obj)


def _adopt(R: Runtime, obj: int, model: Model) -> None:
    R.state[obj] = model
    R.data_cells.setdefault("cd-objects", {})[id(model)] = (R.send(obj, "retain"), model)
    R.data_cells.setdefault("cd-models", []).append(model)
    for e in model.entities.values():
        _class_of(R, e)


@method("NSManagedObjectModel", "init")
def _model_init(R, obj, sel):
    _adopt(R, obj, Model())
    R.ret(obj)


def _merged(R: Runtime, models: List[Model]) -> int:
    obj, model = R.alloc(R.host("NSManagedObjectModel")), Model()
    for m in models:
        for e in m.entities.values():
            model.add(e)
        model.requests.update(m.requests)
        model.versions += m.versions
    _adopt(R, obj, model)
    return obj


@classmethod_("NSManagedObjectModel", "mergedModelFromBundles:", "modelByMergingModels:", "mergedModelFromBundles:forStoreMetadata:",
              "modelByMergingModels:forStoreMetadata:")
def _model_merge(R, cls, sel):
    if "Merging" in sel:
        return R.ret(_merged(R, [_thing(R, m, Model) for m in _items(R, R.x(2))]))
    from .foundation_extras import bundle_root

    bundles = _items(R, R.x(2)) if R.x(2) else [R.send(R.host("NSBundle").addr, "mainBundle")]
    found = []
    for b in bundles:
        top = os.path.join(bundle_root(R, b), "Contents", "Resources")
        for name in sorted(os.listdir(top)) if os.path.isdir(top) else ():
            if name.endswith((".momd", ".mom")):
                found.append(read_model(os.path.join(top, name)))
    R.ret(_merged(R, found) if found else 0)


@method("NSManagedObjectModel", "entities", "entitiesByName", "versionIdentifiers", "configurations", "entityVersionHashesByName",
        "fetchRequestTemplatesByName", "isEditable", "localizationDictionary")
def _model_get(R, obj, sel):
    m = _thing(R, obj, Model)
    if sel == "entities":
        return R.ret(new_array(R, [wrap(R, e) for e in m.entities.values()]))
    if sel == "entitiesByName":
        return R.ret(new_dictionary(R, [(new_string(R, n), wrap(R, e)) for n, e in m.entities.items()]))
    if sel == "versionIdentifiers":
        return R.ret(new_set(R, [new_string(R, v) for v in m.versions]))
    if sel == "entityVersionHashesByName":
        return R.ret(new_dictionary(R, [(new_string(R, n), new_data(R, e.digest())) for n, e in m.entities.items()]))
    if sel == "fetchRequestTemplatesByName":
        return R.ret(new_dictionary(R, [(new_string(R, n), r) for n, r in m.requests.items()]))
    R.ret(new_array(R, []) if sel == "configurations" else 0)


@method("NSManagedObjectModel", "setEntities:")
def _model_set(R, obj, sel):
    m = _thing(R, obj, Model)
    m.entities.clear()
    for e in _items(R, R.x(2)):
        m.add(_thing(R, e, Entity))
        _class_of(R, _thing(R, e, Entity))
    for e in m.entities.values():                                 # (made by the program: they name each other by the objects themselves)
        for p in e.own.values():
            if isinstance(p, Relationship):
                p.to_name = p.to_name or (p.info["to"].name if "to" in p.info else "")
                p.inverse_name = p.inverse_name or (p.info["inverse"].name if "inverse" in p.info else "")


@method("NSManagedObjectModel", "setVersionIdentifiers:", "setFetchRequestTemplate:forName:", "setEntities:forConfiguration:",
        "setLocalizationDictionary:")
def _model_note(R, obj, sel):
    if sel == "setFetchRequestTemplate:forName:":
        _thing(R, obj, Model).requests[py_str(R, R.x(3))] = R.send(R.x(2), "retain")


@method("NSManagedObjectModel", "entitiesForConfiguration:")
def _model_configured(R, obj, sel):
    R.ret(R.send(obj, "entities"))


@method("NSManagedObjectModel", "fetchRequestTemplateForName:", "fetchRequestFromTemplateWithName:substitutionVariables:")
def _model_request(R, obj, sel):
    r, bound = _thing(R, obj, Model).requests.get(py_str(R, R.x(2)), 0), R.x(3)
    if r and sel.startswith("fetchRequestFrom"):
        r = R.send(r, "copy")
        p = R.send(r, "predicate")
        if p and bound:
            R.send(r, "setPredicate:", R.send(p, "predicateWithSubstitutionVariables:", bound))
    R.ret(r)


@method("NSManagedObjectModel", "isConfiguration:compatibleWithStoreMetadata:")
def _model_fits(R, obj, sel):
    m, held = _thing(R, obj, Model), R.x(3)
    hashes = R.send(held, "objectForKey:", new_string(R, "NSStoreModelVersionHashes")) if held else 0
    if not hashes:
        return R.ret(0)
    names = {py_str(R, k): data_bytes(R, v) for k, v in (R.state.get(hashes) or {}).values()}
    R.ret(int(names == {n: e.digest() for n, e in m.entities.items()}))


@method("NSManagedObjectModel", "copy", "copyWithZone:", "mutableCopy")
def _model_copy(R, obj, sel):
    R.ret(_merged(R, [_thing(R, obj, Model)]))


# ---------------------------------------------------------------- entities

@classmethod_("NSEntityDescription", "entityForName:inManagedObjectContext:", "insertNewObjectForEntityForName:inManagedObjectContext:")
def _entity_named(R, cls, sel):
    name, ctx = py_str(R, R.x(2)), R.x(3)
    model = context(R, ctx).model(R) if ctx else None
    e = model.entities.get(name) if model is not None else None
    if sel.startswith("entity"):
        return R.ret(wrap(R, e))
    if e is None:
        from .exceptions import throw

        throw(R, "NSInternalInconsistencyException", f"+entityForName: could not locate an NSManagedObjectModel for entity name '{name}'"
              if model is None else f"+entityForName:inManagedObjectContext: could not find an entity named '{name}' in this model.")
        return
    new = R.send(R.send(_class_of(R, e), "alloc"), "initWithEntity:insertIntoManagedObjectContext:", wrap(R, e), ctx)
    R.ret(new)


def _by_name(R: Runtime, props) -> int:
    return new_dictionary(R, [(new_string(R, p.name), wrap(R, p)) for p in props])


@method("NSEntityDescription", "name", "managedObjectClassName", "managedObjectModel", "superentity", "subentities", "subentitiesByName",
        "isAbstract", "propertiesByName", "attributesByName", "relationshipsByName", "properties", "userInfo", "versionHash",
        "uniquenessConstraints", "renamingIdentifier", "indexes", "coreSpotlightDisplayNameExpression")
def _entity_get(R, obj, sel):
    e = _thing(R, obj, Entity)
    if sel in ("name", "managedObjectClassName", "renamingIdentifier"):
        return R.ret(new_string(R, e.name if sel != "managedObjectClassName" else e.class_name))
    if sel in ("managedObjectModel", "superentity"):
        return R.ret(wrap(R, e.model if sel == "managedObjectModel" else e.parent))
    if sel.startswith("subentities"):
        below = [k for k in (e.model.entities.values() if e.model else []) if k.parent_name == e.name]
        return R.ret(_by_name(R, below) if sel.endswith("ByName") else new_array(R, [wrap(R, k) for k in below]))
    if sel == "isAbstract":
        return R.ret(int(e.abstract))
    if sel == "properties":
        return R.ret(new_array(R, [wrap(R, p) for p in e.all.values()]))
    if sel == "versionHash":
        return R.ret(new_data(R, e.digest()))
    if sel == "uniquenessConstraints":
        return R.ret(new_array(R, [_strings(R, names) for names in e.unique]))
    if sel == "userInfo":
        return R.ret(e.info.get("user", 0) or new_dictionary(R, []))
    if sel in ("indexes", "coreSpotlightDisplayNameExpression"):
        return R.ret(new_array(R, []) if sel == "indexes" else 0)
    kind = {"propertiesByName": Property, "attributesByName": Attribute, "relationshipsByName": Relationship}[sel]
    R.ret(_by_name(R, [p for p in e.all.values() if isinstance(p, kind)]))


@method("NSEntityDescription", "setName:", "setManagedObjectClassName:", "setAbstract:", "setProperties:", "setSubentities:", "setUserInfo:",
        "setUniquenessConstraints:", "setIndexes:", "setRenamingIdentifier:", "setVersionHashModifier:")
def _entity_set(R, obj, sel):
    e, x = _thing(R, obj, Entity), R.x(2)
    if sel == "setName:":
        e.name = py_str(R, x)
    elif sel == "setManagedObjectClassName:":
        e.class_name = py_str(R, x) if x else "NSManagedObject"
        _class_of(R, e)
    elif sel == "setAbstract:":
        e.abstract = bool(x & 0xFF)
    elif sel == "setProperties:":
        e.own = {}
        for p in _items(R, x):
            e.add(_thing(R, p, _kind(R, p)))
    elif sel == "setSubentities:":
        for k in _items(R, x):
            _thing(R, k, Entity).parent_name = e.name
    elif sel == "setUserInfo:":
        e.info["user"] = R.send(x, "retain") if x else 0
    elif sel == "setUniquenessConstraints:":
        e.unique = [[py_str(R, n) if R.is_kind(n, "NSString") else _thing(R, n, _kind(R, n)).name for n in _items(R, names)] for names in _items(R, x)]


@method("NSEntityDescription", "isKindOfEntity:")
def _entity_kind(R, obj, sel):
    R.ret(int(_thing(R, obj, Entity).is_kind(_thing(R, R.x(2), Entity))))


@method("NSEntityDescription", "relationshipsWithDestinationEntity:")
def _entity_to(R, obj, sel):
    to = _thing(R, R.x(2), Entity)
    R.ret(new_array(R, [wrap(R, p) for p in _thing(R, obj, Entity).all.values() if isinstance(p, Relationship) and p.to is to]))


# ---------------------------------------------------------------- properties

def _kind(R: Runtime, obj: int):
    return Attribute if R.is_kind(obj, "NSAttributeDescription") else Relationship if R.is_kind(obj, "NSRelationshipDescription") else Property


@method("NSPropertyDescription", "name", "isOptional", "isTransient", "entity", "userInfo", "renamingIdentifier", "versionHash", "isIndexed",
        "attributeType", "defaultValue", "valueTransformerName", "attributeValueClassName", "allowsExternalBinaryDataStorage",
        "preservesValueInHistoryOnDeletion", "destinationEntity", "inverseRelationship", "minCount", "maxCount", "deleteRule", "isToMany",
        "isOrdered", "validationPredicates", "validationWarnings", "isIndexedBySpotlight", "isStoredInExternalRecord", "expression",
        "expressionResultType")
def _property_get(R, obj, sel):
    p = _thing(R, obj, _kind(R, obj))
    if sel in ("name", "renamingIdentifier"):
        return R.ret(new_string(R, p.name if sel == "name" else p.renaming or p.name))
    if sel == "entity":
        return R.ret(wrap(R, p.entity))
    if sel == "defaultValue":
        return R.ret(p.info.get("default", 0) or to_objc(R, p, p.default))
    if sel in ("valueTransformerName", "attributeValueClassName"):
        text = p.transformer if sel[0] == "v" else p.value_class or _CLASSES.get(p.type, "")
        return R.ret(new_string(R, text) if text else 0)
    if sel in ("destinationEntity", "inverseRelationship"):
        return R.ret(wrap(R, (p.to or p.info.get("to")) if sel[0] == "d" else p.inverse or p.info.get("inverse")))
    if sel == "userInfo":
        return R.ret(p.info.get("user", 0) or new_dictionary(R, []))
    if sel in ("validationPredicates", "validationWarnings"):
        return R.ret(new_array(R, []))
    if sel in ("expression", "expressionResultType"):
        return R.ret(p.info.get(sel, 0))
    R.ret(int({"isOptional": p.optional, "isTransient": p.transient, "attributeType": getattr(p, "type", 0), "minCount": getattr(p, "least", 0),
               "maxCount": getattr(p, "most", 0), "deleteRule": getattr(p, "rule", 0), "isToMany": isinstance(p, Relationship) and p.many,
               "isOrdered": getattr(p, "ordered", False)}.get(sel, 0)))


_CLASSES = {STRING: "NSString", DATE: "NSDate", DATA: "NSData", DECIMAL: "NSDecimalNumber", UUID: "NSUUID", URI: "NSURL",
            **dict.fromkeys((*WHOLE, DOUBLE, FLOAT), "NSNumber")}


@method("NSPropertyDescription", "setName:", "setOptional:", "setTransient:", "setUserInfo:", "setRenamingIdentifier:", "setIndexed:",
        "setAttributeType:", "setDefaultValue:", "setValueTransformerName:", "setAttributeValueClassName:",
        "setAllowsExternalBinaryDataStorage:", "setPreservesValueInHistoryOnDeletion:", "setDestinationEntity:", "setInverseRelationship:",
        "setMinCount:", "setMaxCount:", "setDeleteRule:", "setOrdered:", "setVersionHashModifier:", "setIndexedBySpotlight:",
        "setStoredInExternalRecord:", "setValidationPredicates:withValidationWarnings:", "setExpression:", "setExpressionResultType:",
        "setDerivationExpression:")
def _property_set(R, obj, sel):
    p, x = _thing(R, obj, _kind(R, obj)), R.x(2)
    if sel == "setName:":
        p.name = py_str(R, x)
    elif sel in ("setOptional:", "setTransient:", "setOrdered:"):
        setattr(p, sel[3:-1].lower(), bool(x & 0xFF))
    elif sel in ("setRenamingIdentifier:", "setValueTransformerName:", "setAttributeValueClassName:"):
        setattr(p, {"setR": "renaming", "setV": "transformer", "setA": "value_class"}[sel[:4]], py_str(R, x) if x else "")
    elif sel in ("setAttributeType:", "setMinCount:", "setMaxCount:", "setDeleteRule:"):
        setattr(p, {"setAt": "type", "setMi": "least", "setMa": "most", "setDe": "rule"}[sel[:5]], x)
    elif sel == "setDefaultValue:":
        p.info["default"] = R.send(x, "retain") if x else 0
        p.default = to_python(R, p, x) if x else None
    elif sel == "setDestinationEntity:":
        p.info["to"] = _thing(R, x, Entity)
        p.to_name = p.info["to"].name
    elif sel == "setInverseRelationship:":
        p.info["inverse"] = _thing(R, x, Relationship)
        p.inverse_name = p.info["inverse"].name
    elif sel in ("setExpression:", "setExpressionResultType:"):
        p.info[sel[3].lower() + sel[4:-1]] = R.send(x, "retain") if sel == "setExpression:" and x else x
    elif sel == "setUserInfo:":
        p.info["user"] = R.send(x, "retain") if x else 0


# ---------------------------------------------------------------- values

def to_objc(R: Runtime, p: Attribute, v: Any) -> int:
    if v is None:
        return 0
    t = p.type
    if t in WHOLE:
        return new_number(R, bool(v) if t == BOOL else int(v), "c" if t == BOOL else "q")
    if t in (DOUBLE, FLOAT):
        return new_number(R, float(v), "d" if t == DOUBLE else "f")
    if t == DECIMAL:
        return R.send(R.host("NSDecimalNumber").addr, "decimalNumberWithString:", new_string(R, str(v)))
    if t == STRING:
        return new_string(R, v)
    if t == DATE:
        return new_date(R, float(v) + REFERENCE)
    if t == DATA:
        return new_data(R, bytes(v))
    if t == UUID:
        return R.send(R.send(R.host("NSUUID").addr, "alloc"), "initWithUUIDString:", new_string(R, v))
    if t == URI:
        return new_url(R, v)
    if t == TRANSFORMABLE:
        data, other = new_data(R, bytes(v)), _transformer(R, p)
        return R.send(other, "reverseTransformedValue:", data) if other else \
            R.send(R.host("NSKeyedUnarchiver").addr, "unarchiveObjectWithData:", data)
    return 0


def to_python(R: Runtime, p: Attribute, obj: int) -> Any:
    if not obj or R.is_kind(obj, "NSNull"):
        return None
    t = p.type
    if t in WHOLE:
        return _i(R.send(obj, "longLongValue")) if t != BOOL else bool(R.send(obj, "boolValue") & 0xFF)
    if t in (DOUBLE, FLOAT):
        return R.send(obj, "doubleValue", float_result=True)
    if t == DECIMAL:
        return Decimal(py_str(R, R.send(obj, "stringValue")))
    if t == STRING:
        return py_str(R, obj)
    if t == DATE:
        return date_value(R, obj) - REFERENCE
    if t == DATA:
        return data_bytes(R, obj)
    if t == UUID:
        return py_str(R, R.send(obj, "UUIDString"))
    if t == URI:
        return url_text(R, obj)
    if t == TRANSFORMABLE:
        other = _transformer(R, p)
        return data_bytes(R, R.send(other, "transformedValue:", obj) if other else
                          R.send(R.host("NSKeyedArchiver").addr, "archivedDataWithRootObject:", obj))
    return None


def _transformer(R: Runtime, p: Attribute) -> int:
    if not p.transformer or p.transformer in ("NSKeyedUnarchiveFromData", "NSKeyedUnarchiveFromDataTransformerName", "NSSecureUnarchiveFromData",
                                              "NSSecureUnarchiveFromDataTransformer"):
        return 0
    return R.send(R.host("NSValueTransformer").addr, "valueTransformerForName:", new_string(R, p.transformer))


# ======================================================================= NSManagedObjectID

def id_object(R: Runtime, i: Optional[ObjectID]) -> int:
    if i is None:
        return 0
    if not i.obj:
        i.obj = R.send(R.alloc(R.host("NSManagedObjectID")), "retain")
        R.state[i.obj] = i
        R.data_cells.setdefault("cd-ids", {})[i.obj] = i
    return i.obj


@method("NSManagedObjectID", "URIRepresentation", "entity", "isTemporaryID", "persistentStore", "description", "hash", "copy", "copyWithZone:")
def _id_get(R, obj, sel):
    i: ObjectID = R.state[obj]
    if sel in ("URIRepresentation", "description"):
        return R.ret(new_url(R, i.uri()) if sel[0] == "U" else new_string(R, f"{obj:#x} <{i.uri()}>"))
    if sel == "entity":
        return R.ret(wrap(R, i.entity))
    if sel == "persistentStore":
        return R.ret(store_object(R, i.store) if i.store is not None else 0)
    R.ret(int(i.temporary) if sel == "isTemporaryID" else obj if sel.startswith("copy") else obj >> 4)


@method("NSManagedObjectID", "isEqual:")
def _id_equal(R, obj, sel):
    R.ret(int(R.state.get(R.x(2)) is R.state[obj]))


# ======================================================================= stores and their coordinator

class Coordinator:
    def __init__(self, model: Optional[Model]):
        self.model, self.stores, self.name = model, [], ""         # type: Optional[Model], List[Store], str
        self.contexts: List[int] = []

    def rows_of(self, e: Entity, family: bool) -> List[ObjectID]:
        return [i for s in self.stores for i in s.of(e, family)]


def coordinator(R: Runtime, obj: int) -> Coordinator:
    c = R.state.get(obj)
    if not isinstance(c, Coordinator):
        c = R.state[obj] = Coordinator(None)
    return c


def store_object(R: Runtime, s: Store) -> int:
    if not s.obj:
        s.obj = R.send(R.alloc(R.host("NSPersistentStore")), "retain")
        R.state[s.obj] = s
    return s.obj


@method("NSPersistentStoreCoordinator", "initWithManagedObjectModel:")
def _psc_init(R, obj, sel):
    R.state[obj] = Coordinator(_thing(R, R.x(2), Model) if R.x(2) else None)
    R.ret(obj)


def _options(R: Runtime, d: int) -> dict:
    out = {}
    for k, v in (R.state.get(d) or {}).values() if d else ():
        out[py_str(R, k)] = bool(R.send(v, "boolValue") & 0xFF) if R.is_kind(v, "NSNumber") else True
    return out


def _path_of(R: Runtime, url: int) -> str:
    from .foundation_extras import url_path

    path = url_path(R, url) if url else ""
    return "" if path in ("", "/dev/null") else R.m.map_path(path)


def add_store(R: Runtime, obj: int, kind: str, url: int, options: dict, cell: int) -> int:
    c, path = coordinator(R, obj), _path_of(R, url)
    make = KINDS.get(kind, Store) if path or kind == "InMemory" else Store
    try:
        if path and make is not Store:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        s = make(c.model, path, options)
    except (OSError, sqlite3.Error, ValueError, KeyError) as e:
        error(R, cell, 259 if isinstance(e, sqlite3.DatabaseError) else 134080, f"The file couldn’t be opened. ({e})",
              (("NSFilePath", new_string(R, path)),))
        return 0
    c.stores.append(s)
    new = store_object(R, s)
    R.state[("store-url", new)] = R.send(url, "retain") if url else 0
    R.state[("store-coordinator", new)] = obj
    post_notification(R, "NSPersistentStoreCoordinatorStoresDidChangeNotification", obj,
                      new_dictionary(R, [(new_string(R, "added"), new_array(R, [new]))]))
    return new


@method("NSPersistentStoreCoordinator", "addPersistentStoreWithType:configuration:URL:options:error:")
def _psc_add(R, obj, sel):
    kind, url, options, cell = py_str(R, R.x(2)), R.x(4), R.x(5), R.x(6)
    R.ret(add_store(R, obj, kind, url, _options(R, options), cell))


@method("NSPersistentStoreCoordinator", "addPersistentStoreWithDescription:completionHandler:")
def _psc_describe(R, obj, sel):
    d, block = R.x(2), R.x(3)
    e = _load_described(R, obj, d)
    if block:
        call_block(R, block, d, e)


def _load_described(R: Runtime, psc: int, d: int) -> int:
    """Open a store as an NSPersistentStoreDescription says; the error, or 0."""
    said, cell = _description(R, d), R.m.libc.malloc_(8)
    R.m.put_u64(cell, 0)
    add_store(R, psc, said["type"], said["url"], said["options"], cell)
    return R.m.u64(cell)


@method("NSPersistentStoreCoordinator", "persistentStores", "managedObjectModel", "name")
def _psc_get(R, obj, sel):
    c = coordinator(R, obj)
    R.ret(new_array(R, [store_object(R, s) for s in c.stores]) if sel == "persistentStores" else wrap(R, c.model) if sel[0] == "m" else
          new_string(R, c.name) if c.name else 0)


@method("NSPersistentStoreCoordinator", "setName:")
def _psc_name(R, obj, sel):
    coordinator(R, obj).name = py_str(R, R.x(2)) if R.x(2) else ""


@method("NSPersistentStoreCoordinator", "persistentStoreForURL:")
def _psc_for(R, obj, sel):
    path = _path_of(R, R.x(2))
    R.ret(next((store_object(R, s) for s in coordinator(R, obj).stores if s.path == path), 0))


@method("NSPersistentStoreCoordinator", "URLForPersistentStore:")
def _psc_url(R, obj, sel):
    R.ret(R.state.get(("store-url", R.x(2)), 0))


@method("NSPersistentStoreCoordinator", "removePersistentStore:error:")
def _psc_remove(R, obj, sel):
    c, s = coordinator(R, obj), R.state.get(R.x(2))
    if s in c.stores:
        c.stores.remove(s)
        s.close()
    R.ret(1)


@method("NSPersistentStoreCoordinator", "migratePersistentStore:toURL:options:withType:error:")
def _psc_migrate(R, obj, sel):
    """The same rows in another store; the old one is taken away."""
    old, url, options, kind, cell = R.state[R.x(2)], R.x(3), R.x(4), py_str(R, R.x(5)), R.x(6)
    new = add_store(R, obj, kind, url, _options(R, options), cell)
    if new:
        s, c = R.state[new], coordinator(R, obj)
        same = {i: s.id(i.entity, i.pk) for i in old.rows}

        def moved(v):
            return same.get(v) if isinstance(v, ObjectID) else [same[x] for x in v if x in same] if isinstance(v, list) else v
        s.last = dict(old.last)
        rows = {same[i]: {k: moved(v) for k, v in row.items()} for i, row in old.rows.items()}
        s.rows.update(rows)
        s.keep(rows, {}, [])
        c.stores.remove(old)
        old.close()
    R.ret(new)


@method("NSPersistentStoreCoordinator", "metadataForPersistentStore:")
def _psc_metadata(R, obj, sel):
    from .foundation import from_python

    R.ret(from_python(R, R.state[R.x(2)].described()))


@method("NSPersistentStoreCoordinator", "setMetadata:forPersistentStore:")
def _psc_set_metadata(R, obj, sel):
    _keep_metadata(R, R.state[R.x(3)], R.x(2))


def _keep_metadata(R: Runtime, s: Store, d: int) -> None:
    from .foundation_plist import to_plist

    s.metadata = {k: v for k, v in (to_plist(R, d) or {}).items() if not k.startswith(("NSStoreModel", "NSStoreType", "NSStoreUUID", "NSPersist"))}
    if hasattr(s, "keep_metadata"):
        s.keep_metadata()


@classmethod_("NSPersistentStoreCoordinator", "metadataForPersistentStoreOfType:URL:options:error:", "metadataForPersistentStoreOfType:URL:error:",
              "metadataForPersistentStoreWithURL:error:")
def _psc_metadata_at(R, cls, sel):
    from .foundation import from_python

    url, cell = (R.x(2), R.x(3)) if "WithURL" in sel else (R.x(3), R.x(5) if "options" in sel else R.x(4))
    found = metadata_of(_path_of(R, url))
    if found is None:
        error(R, cell, 260, "The file couldn’t be opened because there is no such file.")
    R.ret(from_python(R, found) if found is not None else 0)


@classmethod_("NSPersistentStoreCoordinator", "setMetadata:forPersistentStoreOfType:URL:options:error:", "registeredStoreTypes",
              "registerStoreClass:forStoreType:")
def _psc_nothing(R, cls, sel):
    R.ret(new_dictionary(R, []) if sel == "registeredStoreTypes" else 1)


@method("NSPersistentStoreCoordinator", "destroyPersistentStoreAtURL:withType:options:error:")
def _psc_destroy(R, obj, sel):
    path, c = _path_of(R, R.x(2)), coordinator(R, obj)
    for s in [s for s in c.stores if s.path == path]:
        c.stores.remove(s)
        s.close()
    for end in ("", "-wal", "-shm", "-journal"):
        if path and os.path.isfile(path + end):
            os.remove(path + end)
    R.ret(1)


@method("NSPersistentStoreCoordinator", "replacePersistentStoreAtURL:destinationOptions:withPersistentStoreFromURL:sourceOptions:storeType:error:")
def _psc_replace(R, obj, sel):
    import shutil

    to, source, cell = _path_of(R, R.x(2)), _path_of(R, R.x(4)), R.x(7)
    try:
        shutil.copyfile(source, to)
        R.ret(1)
    except OSError as e:
        error(R, cell, 260, str(e))
        R.ret(0)


@method("NSPersistentStoreCoordinator", "managedObjectIDForURIRepresentation:")
def _psc_id(R, obj, sel):
    import re

    m = re.fullmatch(r"x-coredata://([^/]*)/([^/]+)/p(\d+)", url_text(R, R.x(2)) if R.x(2) else "")
    c = coordinator(R, obj)
    s = next((s for s in c.stores if m and s.uuid == m[1]), None)
    e = c.model.entities.get(m[2]) if s is not None and m and c.model else None
    R.ret(id_object(R, s.id(e, int(m[3]))) if e is not None and m else 0)


@method("NSPersistentStoreCoordinator", "performBlockAndWait:", "performBlock:")
def _psc_perform(R, obj, sel):
    call_block(R, R.x(2))


@method("NSPersistentStoreCoordinator", "executeRequest:withContext:error:")
def _psc_execute(R, obj, sel):
    R.ret(R.send(R.x(3), "executeRequest:error:", R.x(2), R.x(4)))


@method("NSPersistentStoreCoordinator", "currentPersistentHistoryTokenFromStores:")
def _psc_history(R, obj, sel):
    R.ret(0)


@method("NSPersistentStore", "URL", "type", "identifier", "metadata", "options", "configurationName", "persistentStoreCoordinator", "isReadOnly")
def _store_get(R, obj, sel):
    from .foundation import from_python

    s: Store = R.state[obj]
    if sel == "URL":
        return R.ret(R.state.get(("store-url", obj), 0))
    if sel in ("type", "identifier"):
        return R.ret(new_string(R, s.kind if sel == "type" else s.uuid))
    if sel in ("metadata", "options"):
        return R.ret(from_python(R, s.described() if sel == "metadata" else s.options))
    if sel == "persistentStoreCoordinator":
        return R.ret(R.state.get(("store-coordinator", obj), 0))
    R.ret(int(s.read_only) if sel == "isReadOnly" else new_string(R, "PF_DEFAULT_CONFIGURATION_NAME"))


@method("NSPersistentStore", "setMetadata:")
def _store_metadata(R, obj, sel):
    _keep_metadata(R, R.state[obj], R.x(2))


# ---------------------------------------------------------------- NSPersistentStoreDescription and NSPersistentContainer

def _description(R: Runtime, obj: int) -> dict:
    d = R.state.get(obj)
    if not isinstance(d, dict) or "options" not in d:
        d = R.state[obj] = {"url": 0, "type": "SQLite", "options": {}, "async": False, "objects": {}}
    return d


@classmethod_("NSPersistentStoreDescription", "persistentStoreDescriptionWithURL:")
def _desc_with(R, cls, sel):
    url = R.x(2)
    R.ret(R.send(R.send(cls, "alloc"), "initWithURL:", url))


@method("NSPersistentStoreDescription", "initWithURL:")
def _desc_init(R, obj, sel):
    _description(R, obj)["url"] = R.send(R.x(2), "retain") if R.x(2) else 0
    R.ret(obj)


@method("NSPersistentStoreDescription", "URL", "type", "options", "configuration", "shouldAddStoreAsynchronously", "isReadOnly",
        "shouldMigrateStoreAutomatically", "shouldInferMappingModelAutomatically", "timeout", "cloudKitContainerOptions", "sqlitePragmas")
def _desc_get(R, obj, sel):
    d = _description(R, obj)
    if sel == "timeout":
        return R.ret_d(240.0)
    R.ret({"URL": d["url"], "type": 0, "shouldAddStoreAsynchronously": int(d["async"]), "shouldMigrateStoreAutomatically": 1,
           "isReadOnly": int(bool(d["options"].get("NSReadOnlyPersistentStoreOption"))), "shouldInferMappingModelAutomatically": 1}.get(sel, 0)
          if sel not in ("type", "options", "sqlitePragmas") else new_string(R, d["type"]) if sel == "type" else
          new_dictionary(R, [(new_string(R, k), v) for k, v in d["objects"].items()] if sel == "options" else []))


@method("NSPersistentStoreDescription", "setURL:", "setType:", "setShouldAddStoreAsynchronously:", "setReadOnly:", "setOption:forKey:",
        "setShouldMigrateStoreAutomatically:", "setShouldInferMappingModelAutomatically:", "setConfiguration:", "setTimeout:",
        "setValue:forPragmaNamed:", "setCloudKitContainerOptions:")
def _desc_set(R, obj, sel):
    d, x = _description(R, obj), R.x(2)
    if sel == "setURL:":
        d["url"] = R.send(x, "retain") if x else 0
    elif sel == "setType:":
        d["type"] = py_str(R, x)
    elif sel == "setShouldAddStoreAsynchronously:":
        d["async"] = bool(x & 0xFF)
    elif sel == "setReadOnly:":
        d["options"]["NSReadOnlyPersistentStoreOption"] = bool(x & 0xFF)
    elif sel == "setOption:forKey:" and x:
        d["objects"][py_str(R, R.x(3))] = R.send(x, "retain")


class Container:
    def __init__(self, name: str, model: int):
        self.name, self.model, self.coordinator, self.context = name, model, 0, 0
        self.descriptions: List[int] = []


def _container(R: Runtime, obj: int) -> Container:
    return R.state[obj]


@classmethod_("NSPersistentContainer", "persistentContainerWithName:", "persistentContainerWithName:managedObjectModel:")
def _container_with(R, cls, sel):
    args = (R.x(2),) if sel.count(":") == 1 else (R.x(2), R.x(3))
    R.ret(R.send(R.send(cls, "alloc"), "init" + sel[len("persistentContainer"):], *args))


@classmethod_("NSPersistentContainer", "defaultDirectoryURL")
def _container_place(R, cls, sel):
    urls = R.send(R.send(R.host("NSFileManager").addr, "defaultManager"), "URLsForDirectory:inDomains:", 14, 1)      # Application Support
    name = R.send(R.send(R.host("NSProcessInfo").addr, "processInfo"), "processName")
    R.ret(R.send(R.send(urls, "firstObject"), "URLByAppendingPathComponent:isDirectory:", name, 1))


@method("NSPersistentContainer", "initWithName:")
def _container_init(R, obj, sel):
    from .foundation_extras import file_url
    from .libsystem import guest_path_str

    name = R.x(2)
    bundle, model = R.send(R.host("NSBundle").addr, "mainBundle"), 0
    for ending in ("momd", "mom"):
        url = R.send(bundle, "URLForResource:withExtension:", name, new_string(R, ending))
        if url:
            model = R.send(R.send(R.host("NSManagedObjectModel").addr, "alloc"), "initWithContentsOfURL:", url)
            break
    if not model:                                                     # (Swift packages keep theirs in a bundle beside)
        import glob

        from .foundation import bundle_dir

        for path in glob.glob(os.path.join(str(bundle_dir(R) or "."), "Contents", "**", py_str(R, name) + ".mom*"), recursive=True)[:1]:
            model = R.send(R.send(R.host("NSManagedObjectModel").addr, "alloc"), "initWithContentsOfURL:",
                           new_url(R, file_url(guest_path_str(path))))
    R.ret(R.send(obj, "initWithName:managedObjectModel:", name, model or R.send(R.send(R.host("NSManagedObjectModel").addr, "alloc"), "init")))


@method("NSPersistentContainer", "initWithName:managedObjectModel:")
def _container_init_model(R, obj, sel):
    name, model = R.x(2), R.x(3)
    c = R.state[obj] = Container(py_str(R, name), R.send(model, "retain"))
    c.coordinator = R.send(R.send(R.host("NSPersistentStoreCoordinator").addr, "alloc"), "initWithManagedObjectModel:", model)
    c.context = R.send(R.send(R.host("NSManagedObjectContext").addr, "alloc"), "initWithConcurrencyType:", 2)
    R.send(c.context, "setPersistentStoreCoordinator:", c.coordinator)
    place = R.send(R.class_of(obj).addr, "defaultDirectoryURL")
    url = R.send(place, "URLByAppendingPathComponent:", new_string(R, c.name + ".sqlite"))
    c.descriptions = [R.send(R.send(R.host("NSPersistentStoreDescription").addr, "persistentStoreDescriptionWithURL:", url), "retain")]
    R.ret(obj)


@method("NSPersistentContainer", "name", "viewContext", "managedObjectModel", "persistentStoreCoordinator", "persistentStoreDescriptions")
def _container_get(R, obj, sel):
    c = _container(R, obj)
    R.ret({"viewContext": c.context, "managedObjectModel": c.model, "persistentStoreCoordinator": c.coordinator}.get(sel) or
          (new_string(R, c.name) if sel == "name" else new_array(R, c.descriptions)))


@method("NSPersistentContainer", "setPersistentStoreDescriptions:")
def _container_describe(R, obj, sel):
    _container(R, obj).descriptions = [R.send(d, "retain") for d in _items(R, R.x(2))]


@method("NSPersistentContainer", "loadPersistentStoresWithCompletionHandler:")
def _container_load(R, obj, sel):
    c, block = _container(R, obj), R.x(2)
    for d in c.descriptions:
        e = _load_described(R, c.coordinator, d)
        if block:
            call_block(R, block, d, e)


@method("NSPersistentContainer", "newBackgroundContext")
def _container_background(R, obj, sel):
    ctx = R.send(R.send(R.host("NSManagedObjectContext").addr, "alloc"), "initWithConcurrencyType:", 1)
    R.send(ctx, "setPersistentStoreCoordinator:", _container(R, obj).coordinator)
    R.ret(ctx)


@method("NSPersistentContainer", "performBackgroundTask:")
def _container_task(R, obj, sel):
    block = R.m.call(R.m.stub_for("__Block_copy"), R.x(2))
    ctx = R.send(obj, "newBackgroundContext")
    _on_queue(R, ctx, lambda: call_block(R, block, ctx))


# ======================================================================= NSManagedObject

class Managed:
    """One object in a context: the row it came with, and what was read from it or changed since."""
    __slots__ = ("id", "context", "row", "values", "changed", "sets", "inserted", "deleted", "quiet")

    def __init__(self, i: ObjectID, ctx: int, row: Row):
        self.id, self.context, self.row = i, ctx, row
        self.values: Dict[str, Any] = {}                 # attributes and to-one relationships: objects; to-many: lists of objects
        self.changed: set = set()
        self.sets: Dict[str, int] = {}                   # the NSSet or NSOrderedSet for a to-many relationship, until it changes
        self.inserted = self.deleted = self.quiet = False


def managed(R: Runtime, obj: int) -> Optional[Managed]:
    mo = R.state.get(obj)
    return mo if isinstance(mo, Managed) else None


def value(R: Runtime, obj: int, name: str) -> Any:
    """An attribute or to-one relationship: an object or 0; a to-many one: a list of objects."""
    mo = R.state[obj]
    if name in mo.values:
        return mo.values[name]
    p, held = mo.id.entity.all[name], mo.row.get(name)
    if isinstance(p, Relationship):
        ctx = context(R, mo.context) if mo.context else None
        got: Any = [o for o in (ctx.object(R, i) for i in held or []) if o] if p.many and ctx else [] if p.many else \
            ctx.object(R, held) if held is not None and ctx else 0
    else:
        got = to_objc(R, p, held) if isinstance(p, Attribute) else 0
        if got:
            R.hold(got)
    mo.values[name] = got
    return got


def objc_value(R: Runtime, obj: int, name: str) -> int:
    got = value(R, obj, name)
    if not isinstance(got, list):
        return got
    mo = R.state[obj]
    if name not in mo.sets:
        ordered = mo.id.entity.all[name].ordered
        mo.sets[name] = R.send((new_ordered_set if ordered else new_set)(R, list(got)), "retain")
    return mo.sets[name]


def _touch(R: Runtime, obj: int, name: str) -> None:
    """A value is about to be another one: the context has something to save."""
    mo = R.state[obj]
    mo.changed.add(name)
    mo.sets.pop(name, None)
    if mo.context and not mo.quiet:
        ctx = context(R, mo.context)
        if not mo.inserted and not mo.deleted:
            ctx.updated.setdefault(obj)
        ctx.news.setdefault(obj, "updated")
        ctx.tell_soon(R)


def _telling(R: Runtime, obj: int, name: str, change) -> None:
    key = new_string(R, name)
    R.send(obj, "willChangeValueForKey:", key)
    change()
    R.send(obj, "didChangeValueForKey:", key)


def put(R: Runtime, obj: int, name: str, new: Any, tell: bool = True, back: bool = True) -> None:
    """Set a value; the other side of a relationship follows."""
    mo = R.state[obj]
    p, old = mo.id.entity.all[name], value(R, obj, name)
    if isinstance(p, Relationship) and p.many:
        new = list(dict.fromkeys(new))
        if new == old:
            return
    elif isinstance(p, Relationship) and new == old:
        return

    def change():
        _touch(R, obj, name)
        mo.values[name] = new
        if not isinstance(new, list) and new:
            R.hold(new)
    if tell:
        _telling(R, obj, name, change)
    else:
        change()
    other = p.inverse if isinstance(p, Relationship) and back else None
    if other is None:
        return
    before, after = (old, new) if p.many else ([old] if old else [], [new] if new else [])
    for o in before:
        if o not in after:
            if other.many:
                put(R, o, other.name, [x for x in value(R, o, other.name) if x != obj], back=False)
            elif value(R, o, other.name) == obj:
                put(R, o, other.name, 0, back=False)
    for o in after:
        if o not in before:
            if other.many:
                put(R, o, other.name, [*value(R, o, other.name), obj], back=False)
            else:
                last = value(R, o, other.name)
                if last and last != obj and managed(R, last) is not None:        # (it leaves the one it was with)
                    if p.many:
                        put(R, last, name, [x for x in value(R, last, name) if x != o], back=False)
                    else:
                        put(R, last, name, 0, back=False)
                put(R, o, other.name, obj, back=False)


def _given(R: Runtime, p: Property, x: int) -> Any:
    """What a program gives as a property's value, as it is kept."""
    if isinstance(p, Relationship) and p.many:
        return list(_items(R, R.send(x, "allObjects") if R.is_kind(x, "NSSet") else R.send(x, "array") if R.is_kind(x, "NSOrderedSet") else x)) \
            if x else []
    if x and not isinstance(p, Relationship) and R.is_kind(x, "NSMutableString"):
        return R.send(x, "copy")
    return x


@method("NSManagedObject", "initWithEntity:insertIntoManagedObjectContext:")
def _mo_init(R, obj, sel):
    e, ctx = _thing(R, R.x(2), Entity), R.x(3)
    waiting = R.data_cells.get("cd-waking")
    if waiting is not None and waiting[0] is not None:                # (it comes from a store: see Context.object)
        i, home, row = waiting
        waiting[0] = None
        R.state[obj] = Managed(i, home, row)
        return R.ret(obj)
    row: Row = {p.name: [] if isinstance(p, Relationship) and p.many else p.default if isinstance(p, Attribute) else None for p in e.all.values()}
    mo = R.state[obj] = Managed(ObjectID(e), 0, row)
    mo.inserted = True
    if ctx:
        R.send(ctx, "insertObject:", obj)
    R.ret(obj)


@method("NSManagedObject", "initWithContext:")
def _mo_init_context(R, obj, sel):
    ctx = R.x(2)
    e = _entity_for(R, obj, ctx)
    if e is None:
        from .exceptions import throw

        throw(R, "NSInvalidArgumentException", f"An NSManagedObject of class '{R.class_of(obj).name}' must have a valid NSEntityDescription.")
        return
    R.ret(R.send(obj, "initWithEntity:insertIntoManagedObjectContext:", wrap(R, e), ctx))


def _entity_for(R: Runtime, obj: int, ctx: int) -> Optional[Entity]:
    e = entity_of_class(R, R.class_of(obj))
    model = context(R, ctx).model(R) if ctx else None
    if model is not None:
        if e is not None and e.name in model.entities:
            return model.entities[e.name]
        name = R.class_of(obj).name.rsplit(".", 1)[-1]
        return next((k for k in model.entities.values() if k.class_name.rsplit(".", 1)[-1] == name), None)
    return e


@classmethod_("NSManagedObject", "entity", "fetchRequest")
def _mo_class(R, cls, sel):
    c = R.by_addr[cls]
    e = entity_of_class(R, c)
    if e is None:                                                     # (named like its class, in a model that came later)
        name = c.name.rsplit(".", 1)[-1]
        e = next((k for m in R.data_cells.get("cd-models", []) for k in m.entities.values() if k.class_name.rsplit(".", 1)[-1] == name), None)
    if sel == "entity":
        return R.ret(wrap(R, e))
    R.ret(R.send(R.host("NSFetchRequest").addr, "fetchRequestWithEntityName:", new_string(R, e.name if e else c.name.rsplit(".", 1)[-1])))


@classmethod_("NSManagedObject", "contextShouldIgnoreUnmodeledPropertyChanges", "automaticallyNotifiesObserversForKey:")
def _mo_flags(R, cls, sel):
    R.ret(int(sel.startswith("context")))


@method("NSManagedObject", "objectID", "entity", "managedObjectContext", "isInserted", "isUpdated", "isDeleted", "isFault", "hasChanges",
        "hasPersistentChangedValues", "faultingState")
def _mo_get(R, obj, sel):
    mo = managed(R, obj)
    if mo is None:
        return R.ret(0)
    if sel == "objectID":
        return R.ret(id_object(R, mo.id))
    if sel == "entity":
        return R.ret(wrap(R, mo.id.entity))
    if sel == "managedObjectContext":
        return R.ret(mo.context)
    changed = bool(mo.changed)
    R.ret(int({"isInserted": mo.inserted and bool(mo.context), "isUpdated": changed and not mo.inserted, "isDeleted": mo.deleted,
               "hasChanges": changed or mo.inserted or mo.deleted, "hasPersistentChangedValues": changed}.get(sel, False)))


@method("NSManagedObject", "awakeFromInsert", "awakeFromFetch", "awakeFromSnapshotEvents:", "willSave", "didSave", "willTurnIntoFault",
        "didTurnIntoFault", "prepareForDeletion", "willAccessValueForKey:", "didAccessValueForKey:")
def _mo_hooks(R, obj, sel):
    pass


@method("NSManagedObject", "validateForInsert:", "validateForUpdate:", "validateForDelete:")
def _mo_validate(R, obj, sel):
    mo, cell = managed(R, obj), R.x(2)
    for p in mo.id.entity.all.values() if mo is not None and not sel.startswith("validateForDelete") else ():
        now = value(R, obj, p.name)
        if not p.optional and not p.transient and (not now if not (isinstance(p, Relationship) and p.many) else len(now) < max(1, p.least)):
            key = new_string(R, p.name)
            error(R, cell, 1570, f"{p.name} is a required value.", (("NSValidationErrorKey", key), ("NSValidationErrorObject", obj)))
            return R.ret(0)
        if isinstance(p, Attribute) and now:                          # (validateName:error: of the program's own)
            own = "validate" + p.name[:1].upper() + p.name[1:] + ":error:"
            if R.responds(obj, own):
                at = R.m.libc.malloc_(8)
                R.m.put_u64(at, now)
                if not R.send(obj, own, at, cell) & 0xFF:
                    return R.ret(0)
                if R.m.u64(at) != now:
                    put(R, obj, p.name, R.m.u64(at))
    R.ret(1)


@method("NSManagedObject", "primitiveValueForKey:", "setPrimitiveValue:forKey:")
def _mo_primitive(R, obj, sel):
    mo = managed(R, obj)
    name = py_str(R, R.x(2) if sel[0] == "p" else R.x(3))
    if mo is None or name not in mo.id.entity.all:
        return R.ret(0)
    if sel[0] == "p":
        return R.ret(objc_value(R, obj, name))
    new = _given(R, mo.id.entity.all[name], R.x(2))
    _touch(R, obj, name)
    mo.values[name] = new
    if new and not isinstance(new, list):
        R.hold(new)


@method("NSManagedObject", "valueForKey:")
def _mo_value(R, obj, sel):
    mo, key = managed(R, obj), R.x(2)
    name = py_str(R, key)
    if mo is not None and name in mo.id.entity.all:
        own = R.find(R.class_of(obj), name)
        if own is None or own[0] != "guest":
            return R.ret(objc_value(R, obj, name))
    R.ret(R.send(obj, "valueForKey:", key, cls=R.host("NSObject")))


@method("NSManagedObject", "setValue:forKey:")
def _mo_set_value(R, obj, sel):
    mo, new, key = managed(R, obj), R.x(2), R.x(3)
    name = py_str(R, key)
    if mo is not None and name in mo.id.entity.all:
        own = R.find(R.class_of(obj), f"set{name[:1].upper()}{name[1:]}:")
        if own is None or own[0] != "guest":
            return put(R, obj, name, _given(R, mo.id.entity.all[name], new))
    R.send(obj, "setValue:forKey:", new, key, cls=R.host("NSObject"))


@method("NSManagedObject", "mutableSetValueForKey:", "mutableOrderedSetValueForKey:")
def _mo_mutable(R, obj, sel):
    proxy = R.alloc(R.host("NSKeyValueMutableOrderedSet" if "Ordered" in sel else "NSKeyValueMutableSet"))
    R.state[("live-set", proxy)] = (obj, py_str(R, R.x(2)))
    R.ret(proxy)


@method("NSManagedObject", "changedValues", "changedValuesForCurrentEvent", "committedValuesForKeys:")
def _mo_changes(R, obj, sel):
    mo = managed(R, obj)
    if sel.startswith("changed"):
        return R.ret(new_dictionary(R, [(new_string(R, n), objc_value(R, obj, n) or R.send(R.host("NSNull").addr, "null")) for n in sorted(mo.changed)]))
    names = [py_str(R, k) for k in _items(R, R.x(2))] if R.x(2) else list(mo.id.entity.all)
    pairs, ctx = [], context(R, mo.context) if mo.context else None
    for n in names:
        p, held = mo.id.entity.all.get(n), mo.row.get(n)
        if isinstance(p, Attribute):
            got = to_objc(R, p, held)
        elif isinstance(p, Relationship) and ctx is not None:
            got = new_set(R, [ctx.object(R, i) for i in held or []]) if p.many else ctx.object(R, held) if held else 0
        else:
            got = 0
        pairs.append((new_string(R, n), got or R.send(R.host("NSNull").addr, "null")))
    R.ret(new_dictionary(R, pairs))


@method("NSManagedObject", "objectIDsForRelationshipNamed:")
def _mo_related(R, obj, sel):
    got = value(R, obj, py_str(R, R.x(2)))
    R.ret(new_array(R, [id_object(R, R.state[o].id) for o in (got if isinstance(got, list) else [got] if got else [])]))


@method("NSManagedObject", "hasFaultForRelationshipNamed:")
def _mo_fault(R, obj, sel):
    R.ret(int(py_str(R, R.x(2)) not in R.state[obj].values))


@method("NSManagedObject", "description", "debugDescription")
def _mo_description(R, obj, sel):
    mo = managed(R, obj)
    if mo is None:
        return R.ret(new_string(R, f"<{R.class_of(obj).name}: {obj:#x}>"))
    parts = []
    for name in sorted(mo.id.entity.all):
        got = value(R, obj, name)
        parts.append(f"    {name} = " + (f"({len(got)} objects)" if isinstance(got, list) else "nil" if not got else
                                         f"\"{R.state[got].id.uri()}\"" if managed(R, got) is not None else py_str(R, R.send(got, "description"))) + ";")
    R.ret(new_string(R, f"<{R.class_of(obj).name}: {obj:#x}> (entity: {mo.id.entity.name}; id: {mo.id.uri()}; data: {{\n" + "\n".join(parts) + "\n})"))


@method("NSManagedObject", "isEqual:", "hash")
def _mo_equal(R, obj, sel):
    R.ret(int(R.x(2) == obj) if sel == "isEqual:" else obj >> 4)


# ---------------------------------------------------------------- the properties of its entity as methods

_WAYS = (("add", "Object:"), ("remove", "Object:"), ("add", ":"), ("remove", ":"))


def _accessor(e: Entity, sel: str) -> Optional[Tuple[str, str]]:
    """(what, property) of a method that Core Data makes for an entity's properties."""
    if ":" not in sel:
        name = sel
        if name in e.all:
            return "get", name
        if sel.startswith("is") and sel[2:3].isupper() and sel[2].lower() + sel[3:] in e.all:
            return "get", sel[2].lower() + sel[3:]
        if sel.startswith("primitive") and sel[9:10].isupper():
            low = sel[9].lower() + sel[10:]
            return ("primitive", low if low in e.all else sel[9:]) if low in e.all or sel[9:] in e.all else None
        return None

    def named(text: str) -> str:
        return next((n for n in (text[:1].lower() + text[1:], text) if n in e.all), "")
    if sel.count(":") == 1 and sel.startswith("setPrimitive") and named(sel[12:-1]):
        return "set primitive", named(sel[12:-1])
    if sel.count(":") == 1 and sel.startswith("set") and named(sel[3:-1]):
        return "set", named(sel[3:-1])
    for verb, end in _WAYS if sel.count(":") == 1 else ():
        if sel.startswith(verb) and sel.endswith(end):
            name = named(sel[len(verb):-len(end)])
            if name and isinstance(e.all[name], Relationship) and e.all[name].many:
                return verb + (" one" if end == "Object:" else " all"), name
    for start, end, what in (("insertObject:in", "AtIndex:", "insert at"), ("removeObjectFrom", "AtIndex:", "remove at"),
                             ("replaceObjectIn", "AtIndex:withObject:", "replace at"), ("insert", ":atIndexes:", "insert many"),
                             ("remove", "AtIndexes:", "remove many")):
        if sel.startswith(start) and sel.endswith(end):
            name = named(sel[len(start):-len(end)])
            if name and isinstance(e.all[name], Relationship) and e.all[name].ordered:
                return what, name
    return None


def _entity_here(R: Runtime, obj: int, c) -> Optional[Entity]:
    mo = managed(R, obj) if obj else None
    return mo.id.entity if mo is not None else entity_of_class(R, c)


def _answers(R: Runtime, obj: int, c, sel: str) -> bool:
    if c.is_meta:
        return False
    e = _entity_here(R, obj, c)
    return e is not None and _accessor(e, sel) is not None


RESPONDERS.append(_answers)


def _declared(R: Runtime, c, name: str) -> str:
    """The type a class of the program declares a property as ("" if it does not)."""
    from .coreanimation import property_types

    while c is not None and c.guest:
        t = property_types(R, c).get(name)
        if t:
            return t
        c = c.superclass
    return ""


@message_fallback
def _dynamic(R: Runtime, obj: int, c, sel: str) -> bool:
    if c.is_meta or managed(R, obj) is None:
        return False
    e = R.state[obj].id.entity
    way = _accessor(e, sel)
    if way is None:
        return False
    what, name = way
    p, x = e.all[name], R.x(2)
    t = _declared(R, c, name)
    if what in ("get", "primitive"):
        got = objc_value(R, obj, name)
        if t[:1] in ("d", "f"):
            number = 0.0 if not got else date_value(R, got) - REFERENCE if getattr(p, "type", 0) == DATE else \
                R.send(got, "doubleValue", float_result=True)
            (R.ret_d if t[0] == "d" else R.ret_f)(number)
        elif t[:1] and t[0] in "cCsSiIlLqQB":
            R.ret(0 if not got else R.send(got, "boolValue") & 0xFF if t[0] in "cB" and getattr(p, "type", 0) == BOOL else R.send(got, "longLongValue"))
        else:
            R.ret(got)
        return True
    if what in ("set", "set primitive"):
        if t[:1] in ("d", "f"):
            number = R.d(0) if t[0] == "d" else R.f(0)
            x = new_date(R, number + REFERENCE) if getattr(p, "type", 0) == DATE else new_number(R, number, t[0])
        elif t[:1] and t[0] in "cCsSiIlLqQB":
            x = box_scalar(R, t[0], x)
        if what == "set":
            put(R, obj, name, _given(R, p, x))
        else:
            R.send(obj, "setPrimitiveValue:forKey:", x, new_string(R, name))
        R.ret(0)
        return True
    now, second = list(value(R, obj, name)), R.x(3)
    if what == "insert at":
        now = [o for o in now if o != x]
        now.insert(second, x)
    elif what == "remove at":
        del now[x]
    elif what == "replace at":
        now[x] = second
    elif what in ("insert many", "remove many"):
        from .foundation_collections import _indexes

        if what == "insert many":
            for at, o in zip(_indexes(R, second), _items(R, x)):
                now.insert(at, o)
        else:
            gone = set(_indexes(R, x))
            now = [o for k, o in enumerate(now) if k not in gone]
    else:
        those = [x] if what.endswith("one") else _given(R, p, x)
        now = now + [o for o in those if o not in now] if what.startswith("add") else [o for o in now if o not in those]
    put(R, obj, name, now)
    R.ret(0)
    return True


# ---------------------------------------------------------------- mutableSetValueForKey:

def _live(R: Runtime, proxy: int) -> Tuple[int, List[int]]:
    obj, name = R.state[("live-set", proxy)]
    if managed(R, obj) is not None:
        return obj, value(R, obj, name)
    now = R.send(obj, "valueForKey:", new_string(R, name))
    return obj, list(_items(R, R.send(now, "allObjects") if R.is_kind(now, "NSSet") else now)) if now else []


def _live_put(R: Runtime, proxy: int, new: List[int]) -> None:
    obj, name = R.state[("live-set", proxy)]
    if managed(R, obj) is not None:
        put(R, obj, name, new)
    else:
        make = new_ordered_set if R.is_kind(proxy, "NSMutableOrderedSet") else new_set
        R.send(obj, "setValue:forKey:", make(R, new, True), new_string(R, name))


def _listed(R: Runtime, x: int) -> List[int]:
    return list(_items(R, R.send(x, "allObjects") if R.is_kind(x, "NSSet") else R.send(x, "array") if R.is_kind(x, "NSOrderedSet") else x)) if x else []


for _c in ("NSKeyValueMutableSet", "NSKeyValueMutableOrderedSet"):
    @method(_c, "addObject:", "removeObject:", "removeAllObjects", "unionSet:", "minusSet:", "intersectSet:", "setSet:", "addObjectsFromArray:",
            "removeObjectsInArray:", "unionOrderedSet:", "minusOrderedSet:", "removeObjectAtIndex:", "insertObject:atIndex:")
    def _live_change(R, obj, sel):
        _owner, now = _live(R, obj)
        x, now = R.x(2), list(now)
        if sel == "addObject:":
            now += [x] if x not in now else []
        elif sel == "insertObject:atIndex:":
            now = [o for o in now if o != x]
            now.insert(R.x(3), x)
        elif sel in ("removeObject:", "removeObjectAtIndex:", "removeAllObjects"):
            now = [] if sel == "removeAllObjects" else [o for k, o in enumerate(now) if (o != x if sel == "removeObject:" else k != x)]
        else:
            those = _listed(R, x)
            now = now + [o for o in those if o not in now] if sel.startswith(("union", "addObjects")) else \
                [o for o in now if o in those] if sel.startswith("intersect") else those if sel == "setSet:" else [o for o in now if o not in those]
        _live_put(R, obj, now)

    @method(_c, "count", "allObjects", "anyObject", "objectEnumerator", "array", "firstObject", "lastObject", "set", "copy", "copyWithZone:",
            "mutableCopy", "mutableCopyWithZone:", "description", "reverseObjectEnumerator")
    def _live_read(R, obj, sel):
        ordered = R.is_kind(obj, "NSMutableOrderedSet")
        now = (new_ordered_set if ordered else new_set)(R, _live(R, obj)[1])
        R.ret(R.send(now, sel) if not sel.startswith("copy") else now)

    @method(_c, "containsObject:", "member:", "isSubsetOfSet:", "intersectsSet:", "isEqualToSet:", "isEqual:", "filteredSetUsingPredicate:",
            "valueForKey:", "valueForKeyPath:", "sortedArrayUsingDescriptors:", "enumerateObjectsUsingBlock:", "objectsPassingTest:",
            "objectAtIndex:", "indexOfObject:", "objectAtIndexedSubscript:", "makeObjectsPerformSelector:", "isKindOfEntity:")
    def _live_ask(R, obj, sel):
        x, ordered = R.x(2), R.is_kind(obj, "NSMutableOrderedSet")
        R.ret(R.send((new_ordered_set if ordered else new_set)(R, _live(R, obj)[1]), sel, x))

    @method(_c, "countByEnumeratingWithState:objects:count:")
    def _live_enumerate(R, obj, sel):
        state, room, n = R.x(2), R.x(3), R.x(4)
        if not R.m.u64(state):
            R.state[("live-list", obj)] = R.send(new_array(R, list(_live(R, obj)[1])), "retain")
        R.ret(R.send(R.state[("live-list", obj)], sel, state, room, n))


# ======================================================================= NSManagedObjectContext

class Context:
    def __init__(self, obj: int, kind: int = 0):
        self.obj, self.kind = obj, kind
        self.coordinator = self.parent = 0
        self.objects: Dict[ObjectID, int] = {}
        self.inserted: Dict[int, None] = {}
        self.updated: Dict[int, None] = {}
        self.deleted: Dict[int, None] = {}
        self.news: Dict[int, str] = {}                  # what the next "objects did change" tells
        self.told = False                               # that is under way
        self.policy = self.undo = self.info = self.queue = 0
        self.auto = False
        self.name = self.author = ""

    def home(self, R: Runtime) -> int:
        """The coordinator, its own or its parent's."""
        c = self
        while c.parent:
            c = context(R, c.parent)
        return c.coordinator

    def model(self, R: Runtime) -> Optional[Model]:
        at = self.home(R)
        return coordinator(R, at).model if at else None

    def row(self, R: Runtime, i: ObjectID) -> Optional[Row]:
        """An object's values, from the store or the context this is a child of."""
        if self.parent:
            above = context(R, self.parent)
            obj = above.object(R, i)
            return above.snapshot(R, obj) if obj and not R.state[obj].deleted else None
        return i.store.rows.get(i) if i.store is not None else None

    def object(self, R: Runtime, i: Optional[ObjectID]) -> int:
        """The object for an ObjectID in this context (0: there is none any more)."""
        if i is None:
            return 0
        obj = self.objects.get(i, 0)
        if not obj:
            row = self.row(R, i)
            if row is None:
                return 0
            R.data_cells["cd-waking"] = [i, self.obj, row]
            new = R.send(_class_of(R, i.entity), "alloc")
            obj = R.send(new, "initWithEntity:insertIntoManagedObjectContext:", wrap(R, i.entity), 0)
            if managed(R, obj) is None or R.state[obj].id is not i:       # (an initializer of the program's that did not call ours)
                R.state[obj] = Managed(i, self.obj, row)
            R.data_cells["cd-waking"] = None
            self.objects[i] = R.send(obj, "retain")
            R.send(obj, "awakeFromFetch")
        return obj

    def snapshot(self, R: Runtime, obj: int) -> Row:
        """An object's values as a row."""
        mo, out = R.state[obj], {}
        for p in mo.id.entity.all.values():
            if p.name not in mo.values:
                out[p.name] = mo.row.get(p.name)
            elif isinstance(p, Relationship):
                got = mo.values[p.name]
                out[p.name] = [R.state[o].id for o in got if managed(R, o)] if p.many else R.state[got].id if got and managed(R, got) else None
            elif isinstance(p, Attribute):
                out[p.name] = to_python(R, p, mo.values[p.name]) if p.name in mo.changed else mo.row.get(p.name)
        return out

    def ids(self, R: Runtime, e: Entity, family: bool) -> List[ObjectID]:
        """All objects of an entity that there are for this context, with what is not saved yet."""
        found = context(R, self.parent).ids(R, e, family) if self.parent else coordinator(R, self.coordinator).rows_of(e, family) \
            if self.coordinator else []
        gone = {R.state[o].id for o in self.deleted}
        out = [i for i in found if i not in gone]
        for o in self.inserted:
            mo = R.state[o]
            if mo.id.entity.is_kind(e) if family else mo.id.entity.name == e.name:
                out.append(mo.id)
        return out

    def tell_soon(self, R: Runtime) -> None:
        """"Objects did change" is told at the end of this turn of the run loop (or before a save)."""
        if self.told:
            return
        from .appkit import app_state

        backend = app_state(R).backend
        if backend is not None and self.kind != 1:
            self.told = True
            backend.after(0.0, lambda: self.tell(R))

    def tell(self, R: Runtime) -> None:
        self.told = False
        news, self.news = self.news, {}
        if not news:
            return
        by: Dict[str, List[int]] = {}
        for o, what in news.items():
            by.setdefault(what, []).append(o)
        post_notification(R, DID_CHANGE, self.obj, _sets(R, by))

    def changes(self) -> bool:
        return bool(self.inserted or self.updated or self.deleted)


def _sets(R: Runtime, by: Dict[str, List[int]]) -> int:
    return new_dictionary(R, [(new_string(R, k), new_set(R, v)) for k, v in by.items() if v])


def context(R: Runtime, obj: int) -> Context:
    c = R.state.get(obj)
    if not isinstance(c, Context):
        c = R.state[obj] = Context(obj)
    return c


@method("NSManagedObjectContext", "init", "initWithConcurrencyType:")
def _ctx_init(R, obj, sel):
    R.state[obj] = Context(obj, R.x(2) if sel != "init" else 0)
    R.ret(obj)


@method("NSManagedObjectContext", "persistentStoreCoordinator", "parentContext", "mergePolicy", "undoManager", "userInfo", "name",
        "transactionAuthor", "concurrencyType", "automaticallyMergesChangesFromParent", "hasChanges", "insertedObjects", "updatedObjects",
        "deletedObjects", "registeredObjects", "shouldDeleteInaccessibleFaults", "propagatesDeletesAtEndOfEvent", "retainsRegisteredObjects",
        "tracksDeletes", "queryGenerationToken")
def _ctx_get(R, obj, sel):
    c = context(R, obj)
    if sel in ("insertedObjects", "updatedObjects", "deletedObjects"):
        return R.ret(new_set(R, list(getattr(c, sel[:-7]))))
    if sel == "registeredObjects":
        return R.ret(new_set(R, list(c.objects.values())))
    if sel == "userInfo":
        c.info = c.info or R.send(new_dictionary(R, [], True), "retain")
        return R.ret(c.info)
    if sel in ("name", "transactionAuthor"):
        text = c.name if sel == "name" else c.author
        return R.ret(new_string(R, text) if text else 0)
    R.ret({"persistentStoreCoordinator": c.home(R), "parentContext": c.parent, "mergePolicy": c.policy or _policy(R, 0), "undoManager": c.undo,
           "concurrencyType": c.kind, "automaticallyMergesChangesFromParent": int(c.auto), "hasChanges": int(c.changes())}.get(sel, 1))


@method("NSManagedObjectContext", "setPersistentStoreCoordinator:", "setParentContext:", "setMergePolicy:", "setUndoManager:", "setName:",
        "setTransactionAuthor:", "setAutomaticallyMergesChangesFromParent:", "setShouldDeleteInaccessibleFaults:", "setStalenessInterval:",
        "setPropagatesDeletesAtEndOfEvent:", "setRetainsRegisteredObjects:", "setTracksDeletes:")
def _ctx_set(R, obj, sel):
    c, x = context(R, obj), R.x(2)
    if sel == "setPersistentStoreCoordinator:":
        c.coordinator = R.send(x, "retain") if x else 0
        if x and obj not in coordinator(R, x).contexts:
            coordinator(R, x).contexts.append(obj)
    elif sel == "setParentContext:":
        c.parent = R.send(x, "retain") if x else 0
    elif sel in ("setMergePolicy:", "setUndoManager:"):
        setattr(c, "policy" if "Policy" in sel else "undo", R.send(x, "retain") if x else 0)
    elif sel in ("setName:", "setTransactionAuthor:"):
        setattr(c, "name" if sel == "setName:" else "author", py_str(R, x) if x else "")
    elif sel == "setAutomaticallyMergesChangesFromParent:":
        c.auto = bool(x & 0xFF)


@method("NSManagedObjectContext", "stalenessInterval")
def _ctx_stale(R, obj, sel):
    R.ret_d(-1.0)


# ---------------------------------------------------------------- inserting and deleting

@method("NSManagedObjectContext", "insertObject:")
def _ctx_insert(R, obj, sel):
    c, o = context(R, obj), R.x(2)
    mo = managed(R, o)
    if mo is None or mo.context == obj:
        return
    mo.context, mo.inserted, mo.deleted = obj, True, False
    c.objects[mo.id] = R.send(o, "retain")
    c.inserted[o] = None
    c.news[o] = "inserted"
    c.tell_soon(R)
    mo.quiet = True
    R.send(o, "awakeFromInsert")
    mo.quiet = False


def delete(R: Runtime, obj: int) -> None:
    mo = managed(R, obj)
    if mo is None or mo.deleted or not mo.context:
        return
    c = context(R, mo.context)
    R.send(obj, "prepareForDeletion")
    mo.deleted = True
    was_new = obj in c.inserted
    c.inserted.pop(obj, None)
    c.updated.pop(obj, None)
    if not was_new:
        c.deleted[obj] = None
    c.news[obj] = "deleted"
    c.tell_soon(R)
    for p in mo.id.entity.all.values():
        if not isinstance(p, Relationship) or p.rule == NO_ACTION:
            continue
        got = value(R, obj, p.name)
        others = list(got) if isinstance(got, list) else [got] if got else []
        if p.rule == CASCADE:
            for o in others:
                delete(R, o)
        back = p.inverse
        for o in others:
            if back is not None and not R.state[o].deleted:
                put(R, o, back.name, [x for x in value(R, o, back.name) if x != obj] if back.many else 0, back=False)
    if was_new:
        c.objects.pop(mo.id, None)


@method("NSManagedObjectContext", "deleteObject:")
def _ctx_delete(R, obj, sel):
    delete(R, R.x(2))


@method("NSManagedObjectContext", "detectConflictsForObject:", "assignObject:toPersistentStore:", "setQueryGenerationFromToken:error:", "lock",
        "unlock", "undo", "redo")
def _ctx_nothing(R, obj, sel):
    c = context(R, obj)
    if sel in ("undo", "redo") and c.undo:
        R.send(c.undo, sel)
    R.ret(1)


@method("NSManagedObjectContext", "processPendingChanges")
def _ctx_process(R, obj, sel):
    context(R, obj).tell(R)


@method("NSManagedObjectContext", "rollback", "reset")
def _ctx_rollback(R, obj, sel):
    c = context(R, obj)
    if sel == "reset":
        for o in c.objects.values():
            R.state[o].context = 0
        c.objects.clear()
    for o in [*c.inserted, *c.updated, *c.deleted]:
        mo = R.state[o]
        if o in c.inserted:
            c.objects.pop(mo.id, None)
            mo.context = 0
        elif sel == "rollback":
            refresh(R, o)
        mo.deleted = False
    for held in (c.inserted, c.updated, c.deleted, c.news):
        held.clear()


def refresh(R: Runtime, obj: int, keep: bool = False) -> None:
    """The values anew from the row (keep: but for those the program changed)."""
    mo = R.state[obj]
    c = context(R, mo.context) if mo.context else None
    names = [n for n in {*mo.values, *mo.changed} if not (keep and n in mo.changed)]
    row = c.row(R, mo.id) if c is not None else None

    def change():
        for n in names:
            mo.values.pop(n, None)
            mo.sets.pop(n, None)
        if row is not None:
            mo.row = row
        if not keep:
            mo.changed.clear()
    for n in names:
        R.send(obj, "willChangeValueForKey:", new_string(R, n))
    change()
    for n in names:
        R.send(obj, "didChangeValueForKey:", new_string(R, n))
    if c is not None and not mo.changed:
        c.updated.pop(obj, None)


@method("NSManagedObjectContext", "refreshObject:mergeChanges:", "refreshAllObjects")
def _ctx_refresh(R, obj, sel):
    c = context(R, obj)
    if sel == "refreshAllObjects":
        for o in list(c.objects.values()):
            refresh(R, o, True)
    elif managed(R, R.x(2)) is not None and not R.state[R.x(2)].inserted:
        refresh(R, R.x(2), bool(R.x(3) & 0xFF))


# ---------------------------------------------------------------- finding

@method("NSManagedObjectContext", "objectWithID:", "objectRegisteredForID:", "existingObjectWithID:error:")
def _ctx_object(R, obj, sel):
    c, i, cell = context(R, obj), R.state.get(R.x(2)), R.x(3)
    if not isinstance(i, ObjectID):
        return R.ret(0)
    if sel == "objectRegisteredForID:":
        return R.ret(c.objects.get(i, 0))
    found = c.object(R, i)
    if not found and sel == "objectWithID:":                       # (promised, though it may not be there)
        found = R.send(R.send(_class_of(R, i.entity), "alloc"), "initWithEntity:insertIntoManagedObjectContext:", wrap(R, i.entity), 0)
        R.state[found] = Managed(i, obj, {})
    elif not found or R.state[found].deleted and sel.startswith("existing"):
        error(R, cell, 133000, "Attempt to access an object not found in store.")
        found = 0
    R.ret(found)


class Request:
    def __init__(self, name: str = ""):
        self.name, self.entity = name, None                                                # type: str, Optional[Entity]
        self.predicate = self.sort = self.columns = self.groups = self.having = self.stores = self.prefetch = 0
        self.limit = self.offset = self.batch = self.result = 0
        self.flags = {"includesSubentities": True, "includesPendingChanges": True, "includesPropertyValues": True, "returnsObjectsAsFaults": True,
                      "returnsDistinctResults": False, "shouldRefreshRefetchedObjects": False}


def request(R: Runtime, obj: int) -> Request:
    q = R.state.get(obj)
    if not isinstance(q, Request):
        q = R.state[obj] = Request()
    return q


@classmethod_("NSFetchRequest", "fetchRequestWithEntityName:")
def _fr_named(R, cls, sel):
    name = R.x(2)
    R.ret(R.send(R.send(cls, "alloc"), "initWithEntityName:", name))


@method("NSFetchRequest", "init", "initWithEntityName:")
def _fr_init(R, obj, sel):
    R.state[obj] = Request(py_str(R, R.x(2)) if sel != "init" else "")
    R.ret(obj)


_PARTS = {"predicate": "predicate", "sortDescriptors": "sort", "propertiesToFetch": "columns", "propertiesToGroupBy": "groups",
          "havingPredicate": "having", "affectedStores": "stores", "relationshipKeyPathsForPrefetching": "prefetch"}
_NUMBERS = {"fetchLimit": "limit", "fetchOffset": "offset", "fetchBatchSize": "batch", "resultType": "result"}


@method("NSFetchRequest", "entity", "entityName", "requestType", *_PARTS, *_NUMBERS, *Request().flags)
def _fr_get(R, obj, sel):
    q = request(R, obj)
    if sel == "entityName":
        return R.ret(new_string(R, q.name or (q.entity.name if q.entity else "")) if q.name or q.entity else 0)
    if sel == "entity":
        return R.ret(wrap(R, q.entity))
    R.ret(getattr(q, _PARTS.get(sel) or _NUMBERS[sel]) if sel in _PARTS or sel in _NUMBERS else int(q.flags[sel]) if sel in q.flags else 1)


@method("NSFetchRequest", "setEntity:", *(f"set{k[0].upper()}{k[1:]}:" for k in (*_PARTS, *_NUMBERS, *Request().flags)))
def _fr_set(R, obj, sel):
    q, name, x = request(R, obj), sel[3].lower() + sel[4:-1], R.x(2)
    if name == "entity":
        q.entity = _thing(R, x, Entity) if x else None
        q.name = q.entity.name if q.entity else ""
    elif name in _PARTS:
        setattr(q, _PARTS[name], R.send(x, "copy" if name not in ("predicate", "havingPredicate") else "retain") if x else 0)
    elif name in _NUMBERS:
        setattr(q, _NUMBERS[name], x)
    else:
        q.flags[name] = bool(x & 0xFF)


@method("NSFetchRequest", "copy", "copyWithZone:")
def _fr_copy(R, obj, sel):
    new, q = R.alloc(R.class_of(obj)), request(R, obj)
    n = R.state[new] = Request()
    n.__dict__.update({**q.__dict__, "flags": dict(q.flags)})
    R.ret(new)


@method("NSFetchRequest", "execute:")
def _fr_execute(R, obj, sel):
    cell = R.x(2)
    ctx = next((c for o in R.data_cells.get("cd-current", []) for c in (o,)), 0)
    R.ret(R.send(ctx, "executeFetchRequest:error:", obj, cell) if ctx else 0)


def _entity_wanted(R: Runtime, c: Context, q: Request) -> Optional[Entity]:
    model = c.model(R)
    return (model.entities.get(q.entity.name if q.entity else q.name) if model is not None else None) or q.entity


def fetch(R: Runtime, c: Context, q: Request) -> List[int]:
    """The objects a request is for, sorted and cut."""
    e = _entity_wanted(R, c, q)
    if e is None:
        from .exceptions import throw

        throw(R, "NSInternalInconsistencyException", "executeFetchRequest:error: A fetch request must have an entity.")
        return []
    family = q.flags["includesSubentities"]
    found, test = [], None
    if q.predicate:
        from .foundation_predicate import _pred

        test = _pred(R, q.predicate).test
    stand_ins: Dict[str, int] = {}                             # (rows are tried in one object for each entity, not made into one each)
    for i in c.ids(R, e, family):
        obj = c.objects.get(i, 0)
        if test is not None:
            if obj:
                if not test(obj, 0):
                    continue
            else:
                row = c.row(R, i)
                if row is None:
                    continue
                tried = stand_ins.get(i.entity.name)
                if tried is None:
                    tried = stand_ins[i.entity.name] = R.alloc(R.host("NSManagedObject"))
                R.state[tried] = Managed(i, c.obj, row)
                if not test(tried, 0):
                    continue
        obj = obj or c.object(R, i)
        if obj and not R.state[obj].deleted:
            found.append(obj)
    order = _items(R, q.sort) if q.sort else []
    if order:
        found = _sorted(found, _descriptor_cmp(R, order))
    if q.offset:
        found = found[q.offset:]
    return found[:q.limit] if q.limit else found


def _dictionaries(R: Runtime, c: Context, q: Request) -> List[int]:
    """NSDictionaryResultType: some properties of each object, or of groups of them."""
    limit, offset, q = q.limit, q.offset, _with(q, limit=0, offset=0)
    found = fetch(R, c, q)
    e = _entity_wanted(R, c, q)
    columns = [(_name_of(R, o), o) for o in _items(R, q.columns)] if q.columns else [(n, 0) for n, p in e.all.items() if isinstance(p, Attribute)]
    groups = [_name_of(R, o) for o in _items(R, q.groups)] if q.groups else []
    sums = [n for n, o in columns if o and R.is_kind(o, "NSExpressionDescription")]
    from .foundation import py_value

    def cell(objs, name, o):
        if name in sums:
            return R.send(_property_expression(R, o), "expressionValueWithObject:context:", new_array(R, objs), 0)
        return R.send(objs[0], "valueForKeyPath:", new_string(R, name)) if objs else 0
    if groups or sums:
        parts: Dict[tuple, List[int]] = {}
        for o in found:
            key = tuple(str(py_value(R, R.send(o, "valueForKeyPath:", new_string(R, g)))) if groups else "" for g in groups)
            parts.setdefault(key, []).append(o)
        rows = [[(new_string(R, n), cell(objs, n, o)) for n, o in columns] for objs in (parts.values() if parts or groups else [[]])]
    else:
        rows = [[(new_string(R, n), cell([o], n, k)) for n, k in columns] for o in found]
    if q.flags["returnsDistinctResults"]:
        seen, once = set(), []
        for row in rows:
            key = tuple(str(py_value(R, v)) if v else "" for _k, v in row)
            if key not in seen:
                seen.add(key)
                once.append(row)
        rows = once
    rows = rows[offset:]
    return [new_dictionary(R, row) for row in (rows[:limit] if limit else rows)]


def _with(q: Request, **parts) -> Request:
    n = Request()
    n.__dict__.update({**q.__dict__, **parts})
    return n


def _name_of(R: Runtime, o: int) -> str:
    return py_str(R, o) if R.is_kind(o, "NSString") else _thing(R, o, _kind(R, o)).name


def _property_expression(R: Runtime, o: int) -> int:
    """An expression over all objects of a group: sum:(price) is there @sum.price."""
    return R.state[o].info.get("expression", 0)


def execute(R: Runtime, ctx: int, r: int) -> int:
    c, q = context(R, ctx), request(R, r)
    if q.result == 1:
        return new_array(R, [id_object(R, R.state[o].id) for o in fetch(R, c, q)])
    if q.result == 2:
        return new_array(R, _dictionaries(R, c, q))
    if q.result == 4:
        return new_array(R, [new_number(R, len(fetch(R, c, q)), "q")])
    return new_array(R, fetch(R, c, q))


@method("NSManagedObjectContext", "executeFetchRequest:error:")
def _ctx_fetch(R, obj, sel):
    R.ret(execute(R, obj, R.x(2)))


@method("NSManagedObjectContext", "countForFetchRequest:error:")
def _ctx_count(R, obj, sel):
    c, q = context(R, obj), request(R, R.x(2))
    R.ret(len(fetch(R, c, _with(q, sort=0))))


# ---------------------------------------------------------------- saving

@method("NSManagedObjectContext", "save:")
def _ctx_save(R, obj, sel):
    R.ret(int(save(R, obj, R.x(2))))


def save(R: Runtime, obj: int, cell: int = 0) -> bool:
    c = context(R, obj)
    c.tell(R)
    if not c.changes():
        return True
    post_notification(R, WILL_SAVE, obj)
    done: set = set()
    for _round in range(20):                                       # (willSave may change more)
        more = [o for o in [*c.inserted, *c.updated, *c.deleted] if (o, len(R.state[o].changed)) not in done]
        if not more:
            break
        for o in more:
            before = len(R.state[o].changed)
            R.send(o, "willSave")
            done.add((o, before))
            done.add((o, len(R.state[o].changed)))
    for sel, objs in (("validateForInsert:", c.inserted), ("validateForUpdate:", c.updated), ("validateForDelete:", c.deleted)):
        for o in list(objs):
            at = cell or R.m.libc.malloc_(8)
            if not R.send(o, sel, at) & 0xFF:
                return False
    for o in c.deleted:
        for p in R.state[o].id.entity.all.values():
            if isinstance(p, Relationship) and p.rule == DENY and value(R, o, p.name):
                error(R, cell, 1600, f"Items cannot be deleted from {p.name}.", (("NSValidationErrorKey", new_string(R, p.name)),))
                return False
    clash = _not_unique(R, c)
    if clash is not None:
        error(R, cell, 133021, f"Could not merge changes: {clash} must be unique.")
        return False
    news = {"inserted": list(c.inserted), "updated": [o for o in c.updated if R.state[o].changed], "deleted": list(c.deleted)}
    if not _write(R, c, news, cell):
        return False
    for held in (c.inserted, c.updated, c.deleted):
        held.clear()
    for o in [*news["inserted"], *news["updated"]]:
        mo = R.state[o]
        mo.inserted = False
        mo.changed.clear()
        mo.row = c.row(R, mo.id) or mo.row
    for o in news["deleted"]:
        c.objects.pop(R.state[o].id, None)
    post_notification(R, DID_SAVE, obj, _sets(R, news))
    ids = {f"{k}_objectIDs": [id_object(R, R.state[o].id) for o in v] for k, v in news.items()}
    post_notification(R, "NSManagedObjectContextDidSaveObjectIDsNotification", obj, _sets(R, ids))
    for what in ("inserted", "updated", "deleted"):
        for o in news[what]:
            R.send(o, "didSave")
    for o in news["deleted"]:
        R.state[o].context = 0
    changed = {R.state[o].id for o in news["updated"]} | {R.state[o].id for o in news["inserted"]}
    if not c.parent and c.coordinator:
        for other in list(coordinator(R, c.coordinator).contexts):
            if other != obj and context(R, other).auto:
                merge(R, other, changed, {R.state[o].id for o in news["deleted"]}, {R.state[o].id for o in news["inserted"]})
    return True


def _not_unique(R: Runtime, c: Context) -> Optional[str]:
    """The constraint that two objects would break: the policy says whether the new one takes the old one's place."""
    new = [o for o in c.inserted if R.state[o].id.entity.unique]
    for o in new:
        mo = R.state[o]
        for names in mo.id.entity.unique:
            mine = [to_python(R, mo.id.entity.all[n], value(R, o, n)) for n in names if isinstance(mo.id.entity.all.get(n), Attribute)]
            for i in c.ids(R, mo.id.entity, True):
                if i is mo.id:
                    continue
                twin = c.objects.get(i)
                row = c.snapshot(R, twin) if twin else c.row(R, i)
                if row is not None and [row.get(n) for n in names] == mine:
                    kind = R.state.get(c.policy, ("", 0))[1] if c.policy else 0
                    if not kind:
                        return ", ".join(names)
                    old = c.object(R, i)
                    if kind in (2, 4):                                  # by property, the object's; or the newer one whole
                        for p in mo.id.entity.all.values():
                            if isinstance(p, Attribute) and p.name in mo.changed:
                                put(R, old, p.name, value(R, o, p.name))
                    delete(R, o)
                    break
    return None


def _write(R: Runtime, c: Context, news: Dict[str, List[int]], cell: int) -> bool:
    if c.parent:
        _into_parent(R, c, news)
        return True
    psc = coordinator(R, c.coordinator) if c.coordinator else None
    if psc is None or not psc.stores:
        from .exceptions import throw

        throw(R, "NSInternalInconsistencyException", "This NSPersistentStoreCoordinator has no persistent stores. It cannot perform a save operation.")
        return False
    by: Dict[Store, tuple] = {}
    for o in news["inserted"]:
        by.setdefault(psc.stores[0], ({}, {}, []))[0][R.state[o].id] = o
    for what, k in (("updated", 1), ("deleted", 2)):
        for o in news[what]:
            part = by.setdefault(R.state[o].id.store or psc.stores[0], ({}, {}, []))[k]
            if k == 1:
                part[R.state[o].id] = o
            else:
                part.append(R.state[o].id)
    try:
        for s, (new, changed, gone) in by.items():
            for i in new:                                               # (all have their numbers before any is written)
                s.permanent(i)
        for s, (new, changed, gone) in by.items():
            if s.read_only:
                error(R, cell, 513, "The store is read-only.")
                return False
            s.apply({i: c.snapshot(R, o) for i, o in new.items()}, {i: c.snapshot(R, o) for i, o in changed.items()}, gone)
    except (OSError, sqlite3.Error) as e:
        error(R, cell, 134030, f"An error occurred while saving. ({e})")
        return False
    return True


def _into_parent(R: Runtime, c: Context, news: Dict[str, List[int]]) -> None:
    """A child context's changes go into its parent, which has them to save."""
    above = context(R, c.parent)
    rows = {o: c.snapshot(R, o) for o in [*news["inserted"], *news["updated"]]}
    for o in news["inserted"]:
        i = R.state[o].id
        R.data_cells["cd-waking"] = [i, above.obj, {p.name: [] if isinstance(p, Relationship) and p.many else None for p in i.entity.all.values()}]
        twin = R.send(R.send(_class_of(R, i.entity), "alloc"), "initWithEntity:insertIntoManagedObjectContext:", wrap(R, i.entity), 0)
        R.data_cells["cd-waking"] = None
        R.state[twin].inserted = True
        above.objects[i] = R.send(twin, "retain")
        above.inserted[twin] = None
        above.news[twin] = "inserted"
    for o, row in rows.items():
        mo, twin = R.state[o], above.object(R, R.state[o].id)
        for name in (row if o in c.inserted else mo.changed):
            p = mo.id.entity.all[name]
            if isinstance(p, Relationship):
                new: Any = [above.object(R, i) for i in row[name] or []] if p.many else above.object(R, row[name])
                put(R, twin, name, new, back=False)
            elif isinstance(p, Attribute):
                put(R, twin, name, to_objc(R, p, row[name]))
    for o in news["deleted"]:
        twin = above.object(R, R.state[o].id)
        if twin:
            delete(R, twin)
    above.tell_soon(R)


def merge(R: Runtime, ctx: int, changed: set, gone: set, new: set) -> None:
    """Another context saved: what this one has of those objects is brought up to date."""
    c = context(R, ctx)
    for i in changed - new:
        o = c.objects.get(i)
        if o and not R.state[o].deleted:
            refresh(R, o, True)
            c.news.setdefault(o, "refreshed")
    for i in new:
        o = c.object(R, i)
        if o:
            c.news.setdefault(o, "inserted")
            for p in i.entity.all.values():                              # (those it belongs to know it now, too)
                held = R.state[o].row.get(p.name) if isinstance(p, Relationship) else None
                for j in held if isinstance(held, list) else [held] if held is not None else []:
                    k = c.objects.get(j)
                    if k and k != o:
                        refresh(R, k, True)
                        c.news.setdefault(k, "refreshed")
    for i in gone:
        o = c.objects.pop(i, 0)
        if o:
            R.state[o].deleted = True
            c.news[o] = "deleted"
            for held in (c.updated, c.inserted, c.deleted):
                held.pop(o, None)
            for p in i.entity.all.values():
                got = value(R, o, p.name) if isinstance(p, Relationship) else 0
                for k in got if isinstance(got, list) else [got] if got else []:
                    refresh(R, k, True)
    c.tell(R) if c.kind == 1 else c.tell_soon(R)


@method("NSManagedObjectContext", "mergeChangesFromContextDidSaveNotification:")
def _ctx_merge(R, obj, sel):
    info = R.send(R.x(2), "userInfo")
    ids: Dict[str, set] = {"inserted": set(), "updated": set(), "deleted": set()}
    for what in ids:
        those = R.send(info, "objectForKey:", new_string(R, what)) if info else 0
        ids[what] = {R.state[o].id for o in _listed(R, those) if managed(R, o) is not None}
    merge(R, obj, ids["updated"] | ids["inserted"], ids["deleted"], ids["inserted"])


@classmethod_("NSManagedObjectContext", "mergeChangesFromRemoteContextSave:intoContexts:")
def _ctx_merge_remote(R, cls, sel):
    info, contexts = R.x(2), _items(R, R.x(3))
    ids: Dict[str, set] = {"inserted": set(), "updated": set(), "deleted": set()}
    for what in ids:
        for key in (what, what + "_objectIDs"):
            those = R.send(info, "objectForKey:", new_string(R, key)) if info else 0
            ids[what] |= {R.state[o] if isinstance(R.state.get(o), ObjectID) else R.state[o].id for o in _listed(R, those)}
    for ctx in contexts:
        merge(R, ctx, ids["updated"] | ids["inserted"], ids["deleted"], ids["inserted"])


@method("NSManagedObjectContext", "obtainPermanentIDsForObjects:error:")
def _ctx_permanent(R, obj, sel):
    at = context(R, obj).home(R)
    stores = coordinator(R, at).stores if at else []
    for o in _items(R, R.x(2)) if stores else ():
        if managed(R, o) is not None:
            c, i = context(R, R.state[o].context), R.state[o].id
            stores[0].permanent(i)
            c.objects[i] = o
    R.ret(1)


# ---------------------------------------------------------------- queues

def _on_queue(R: Runtime, ctx: int, work) -> None:
    from .objc import host_block

    c = context(R, ctx)
    if c.kind == 1:
        from .dispatch import new_queue

        c.queue = c.queue or R.send(new_queue(R, "NSManagedObjectContext " + (c.name or f"{ctx:#x}"), False), "retain")
        R.m.call(R.m.stub_for("_dispatch_async"), c.queue, host_block(R, lambda *_a: work()))
    else:
        from .dispatch import main_queue

        R.m.call(R.m.stub_for("_dispatch_async"), main_queue(R), host_block(R, lambda *_a: work()))


def _inside(R: Runtime, ctx: int, block: int) -> None:
    now = R.data_cells.setdefault("cd-current", [])
    now.insert(0, ctx)
    try:
        call_block(R, block)
    finally:
        now.pop(0)


@method("NSManagedObjectContext", "performBlock:")
def _ctx_perform(R, obj, sel):
    block = R.m.call(R.m.stub_for("__Block_copy"), R.x(2))
    _on_queue(R, obj, lambda: _inside(R, obj, block))


@method("NSManagedObjectContext", "performBlockAndWait:")
def _ctx_perform_now(R, obj, sel):
    _inside(R, obj, R.x(2))


# ======================================================================= requests that work on the store alone

@method("NSBatchDeleteRequest", "initWithFetchRequest:", "initWithObjectIDs:")
def _batch_delete(R, obj, sel):
    R.state[obj] = {"what": "delete", "request": R.send(R.x(2), "retain") if "Fetch" in sel else 0,
                    "ids": [R.state[i] for i in _items(R, R.x(2))] if "IDs" in sel else [], "result": 0}
    R.ret(obj)


@method("NSBatchUpdateRequest", "initWithEntityName:", "initWithEntity:")
def _batch_update(R, obj, sel):
    name = py_str(R, R.x(2)) if "Name" in sel else _thing(R, R.x(2), Entity).name
    R.state[obj] = {"what": "update", "name": name, "predicate": 0, "values": 0, "result": 0, "family": 1}
    R.ret(obj)


@classmethod_("NSBatchUpdateRequest", "batchUpdateRequestWithEntityName:")
def _batch_update_with(R, cls, sel):
    name = R.x(2)
    R.ret(R.send(R.send(cls, "alloc"), "initWithEntityName:", name))


@method("NSBatchInsertRequest", "initWithEntityName:objects:", "initWithEntity:objects:")
def _batch_insert(R, obj, sel):
    name = py_str(R, R.x(2)) if "Name" in sel else _thing(R, R.x(2), Entity).name
    R.state[obj] = {"what": "insert", "name": name, "values": R.send(R.x(3), "retain"), "result": 0}
    R.ret(obj)


@method("NSBatchInsertRequest", "initWithEntityName:dictionaryHandler:", "initWithEntity:dictionaryHandler:", "initWithEntityName:managedObjectHandler:",
        "initWithEntity:managedObjectHandler:")
def _batch_insert_with(R, obj, sel):
    name = py_str(R, R.x(2)) if "Name" in sel else _thing(R, R.x(2), Entity).name
    R.state[obj] = {"what": "insert", "name": name, "values": 0, "result": 0, "block": R.m.call(R.m.stub_for("__Block_copy"), R.x(3)),
                    "objects": "managedObject" in sel}
    R.ret(obj)


for _c in ("NSBatchDeleteRequest", "NSBatchUpdateRequest", "NSBatchInsertRequest"):
    @method(_c, "setResultType:", "setPredicate:", "setPropertiesToUpdate:", "setIncludesSubentities:", "setAffectedStores:")
    def _batch_set(R, obj, sel):
        x = R.x(2)
        key = {"setResultType:": "result", "setPredicate:": "predicate", "setPropertiesToUpdate:": "values", "setIncludesSubentities:": "family"}.get(sel)
        if key:
            R.state[obj][key] = R.send(x, "retain") if key in ("predicate", "values") and x else x

    @method(_c, "resultType", "predicate", "propertiesToUpdate", "fetchRequest", "includesSubentities")
    def _batch_get(R, obj, sel):
        R.ret(R.state[obj].get({"resultType": "result", "propertiesToUpdate": "values", "fetchRequest": "request"}.get(sel, sel), 1) or 0)


def _batch(R: Runtime, ctx: int, r: int) -> int:
    c, said = context(R, ctx), R.state[r]
    psc = coordinator(R, c.home(R))
    done: List[ObjectID] = []
    if said["what"] == "insert":
        e, s = psc.model.entities[said["name"]], psc.stores[0]
        rows: Dict[ObjectID, Row] = {}

        def one(d: int) -> None:
            row: Row = {p.name: [] if isinstance(p, Relationship) and p.many else p.default if isinstance(p, Attribute) else None for p in e.all.values()}
            for k, v in (R.state.get(d) or {}).values():
                p = e.all.get(py_str(R, k))
                if isinstance(p, Attribute):
                    row[p.name] = to_python(R, p, v)
            rows[ObjectID(e)] = row
        if said.get("block"):
            while True:
                if said["objects"]:
                    o = R.alloc(R.host("NSManagedObject"))
                    R.state[o] = Managed(ObjectID(e), 0, {p.name: p.default if isinstance(p, Attribute) else None for p in e.all.values()})
                    stop = call_block(R, said["block"], o) & 0xFF
                    if not stop:
                        rows[R.state[o].id] = c.snapshot(R, o)
                else:
                    d = new_dictionary(R, [], True)
                    stop = call_block(R, said["block"], d) & 0xFF
                    if not stop:
                        one(d)
                if stop:
                    break
        else:
            for d in _items(R, said["values"]):
                one(d)
        s.apply(rows, {}, [])
        done = list(rows)
    else:
        if said["what"] == "delete" and said["request"]:
            q = request(R, said["request"])
        elif said["what"] == "delete":
            q = None
            done = said["ids"]
        else:
            q = Request(said["name"])
            q.predicate, q.flags["includesSubentities"] = said["predicate"], bool(said["family"])
        if q is not None:
            other = Context(R.alloc(R.host("NSManagedObjectContext")))
            R.state[other.obj] = other
            other.coordinator = c.home(R)
            done = [R.state[o].id for o in fetch(R, other, q)]
        for s in psc.stores:
            mine = [i for i in done if i.store is s]
            if said["what"] == "delete":
                s.apply({}, {}, mine)
                for i in s.rows:                                         # (what still named them does no more)
                    for k, v in s.rows[i].items():
                        if isinstance(v, ObjectID) and v in mine:
                            s.rows[i][k] = None
                        elif isinstance(v, list) and mine:
                            s.rows[i][k] = [x for x in v if x not in mine]
            else:
                changed = {}
                for i in mine:
                    row = dict(s.rows[i])
                    for k, v in (R.state.get(said["values"]) or {}).values():
                        name = _name_of(R, k)
                        p = i.entity.all.get(name)
                        if isinstance(p, Attribute):
                            if R.is_kind(v, "NSExpression"):
                                v = R.send(v, "expressionValueWithObject:context:", c.object(R, i), 0)
                            row[name] = to_python(R, p, v)
                    changed[i] = row
                s.apply({}, changed, [])
    result = R.alloc(R.host({"delete": "NSBatchDeleteResult", "update": "NSBatchUpdateResult", "insert": "NSBatchInsertResult"}[said["what"]]))
    kind = said["result"]
    # delete: status 0, IDs 1, count 2; update and insert: status 0, IDs 1, count 2
    R.state[result] = (new_array(R, [id_object(R, i) for i in done]) if kind == 1 else new_number(R, len(done), "q") if kind == 2 else
                       new_number(R, True, "c"), kind)
    return result


for _c in ("NSBatchDeleteResult", "NSBatchUpdateResult", "NSBatchInsertResult"):
    @method(_c, "result", "resultType")
    def _batch_result(R, obj, sel):
        R.ret(R.state[obj][0 if sel == "result" else 1])


@method("NSAsynchronousFetchRequest", "initWithFetchRequest:completionBlock:")
def _async_init(R, obj, sel):
    R.state[obj] = {"what": "fetch", "request": R.send(R.x(2), "retain"), "block": R.m.call(R.m.stub_for("__Block_copy"), R.x(3)) if R.x(3) else 0}
    R.ret(obj)


@method("NSAsynchronousFetchResult", "finalResult", "fetchRequest", "operationError", "progress", "managedObjectContext")
def _async_result(R, obj, sel):
    R.ret(R.state[obj].get(sel, 0))


@method("NSManagedObjectContext", "executeRequest:error:")
def _ctx_execute(R, obj, sel):
    r = R.x(2)
    if R.is_kind(r, "NSFetchRequest"):
        return R.ret(execute(R, obj, r))
    said = R.state[r]
    if said["what"] != "fetch":
        return R.ret(_batch(R, obj, r))
    result = R.send(R.alloc(R.host("NSAsynchronousFetchResult")), "retain")
    R.state[result] = {"fetchRequest": r, "managedObjectContext": obj}

    def go():
        R.state[result]["finalResult"] = R.send(execute(R, obj, said["request"]), "retain")
        if said["block"]:
            call_block(R, said["block"], result)
    _on_queue(R, obj, go)
    R.ret(result)


# ======================================================================= merge policies

_POLICIES = ("NSErrorMergePolicy", "NSMergeByPropertyStoreTrumpMergePolicy", "NSMergeByPropertyObjectTrumpMergePolicy", "NSRollbackMergePolicy",
             "NSOverwriteMergePolicy")


def _policy(R: Runtime, kind: int) -> int:
    known = R.data_cells.setdefault("cd-policies", {})
    if kind not in known:
        known[kind] = R.send(R.alloc(R.host("NSMergePolicy")), "retain")
        R.state[known[kind]] = ("policy", kind)
    return known[kind]


for _k, _n in enumerate(_POLICIES):
    @data_provider("_" + _n)
    def _policy_symbol(R, kind=_k):
        cell = R.m.alloc_data(8)
        R.m.put_u64(cell, _policy(R, kind))
        return cell


@classmethod_("NSMergePolicy", "errorMergePolicy", "mergeByPropertyStoreTrumpMergePolicy", "mergeByPropertyObjectTrumpMergePolicy",
              "rollbackMergePolicy", "overwriteMergePolicy")
def _policy_named(R, cls, sel):
    R.ret(_policy(R, [n[2].lower() + n[3:] for n in _POLICIES].index(sel)))


@method("NSMergePolicy", "initWithMergeType:")
def _policy_init(R, obj, sel):
    R.state[obj] = ("policy", R.x(2))
    R.ret(obj)


@method("NSMergePolicy", "mergeType")
def _policy_type(R, obj, sel):
    R.ret(R.state[obj][1])


# ======================================================================= NSFetchedResultsController

class Results:
    def __init__(self, r: int, ctx: int, path: str):
        self.request, self.context, self.path, self.delegate = r, ctx, path, 0
        self.objects: Optional[List[int]] = None
        self.sections: List[Tuple[str, List[int]]] = []
        self.watching = False


def results(R: Runtime, obj: int) -> Results:
    return R.state[obj]


@method("NSFetchedResultsController", "initWithFetchRequest:managedObjectContext:sectionNameKeyPath:cacheName:")
def _frc_init(R, obj, sel):
    R.state[obj] = Results(R.send(R.x(2), "retain"), R.send(R.x(3), "retain"), py_str(R, R.x(4)) if R.x(4) else "")
    R.ret(obj)


def _parted(R: Runtime, s: Results, objects: List[int]) -> List[Tuple[str, List[int]]]:
    if not s.path:
        return [("", objects)]
    out: List[Tuple[str, List[int]]] = []
    for o in objects:
        got = R.send(o, "valueForKeyPath:", new_string(R, s.path))
        name = "" if not got else py_str(R, got if R.is_kind(got, "NSString") else R.send(got, "description"))
        if not out or out[-1][0] != name:
            out.append((name, []))
        out[-1][1].append(o)
    return out


@method("NSFetchedResultsController", "performFetch:")
def _frc_fetch(R, obj, sel):
    from .foundation import NOTIFICATION_HOOKS

    s = results(R, obj)
    s.objects = fetch(R, context(R, s.context), request(R, s.request))
    s.sections = _parted(R, s, s.objects)
    if not s.watching:
        s.watching = True

        def hook(R2, name, sender, info):
            if name == DID_CHANGE and sender == s.context and R2 is R:
                _frc_changed(R, obj, info)
        NOTIFICATION_HOOKS.append(hook)
    R.ret(1)


def _frc_changed(R: Runtime, obj: int, info: int) -> None:
    """The context changed: which rows came, went, moved or look different now?"""
    from .foundation_objects import new_index_path

    s = results(R, obj)
    if s.objects is None:
        return
    before = {o: (a, b) for a, (_n, objs) in enumerate(s.sections) for b, o in enumerate(objs)}
    old_sections = [n for n, _o in s.sections]
    new = fetch(R, context(R, s.context), request(R, s.request))
    parts = _parted(R, s, new)
    after = {o: (a, b) for a, (_n, objs) in enumerate(parts) for b, o in enumerate(objs)}
    touched = set()
    for key in ("updated", "refreshed"):
        those = R.send(info, "objectForKey:", new_string(R, key)) if info else 0
        touched |= set(_listed(R, those))
    changes = [(2, before[o], None, o) for o in before if o not in after] + [(1, None, after[o], o) for o in after if o not in before]
    stay_old, stay_new = [o for o in s.objects if o in after], [o for o in new if o in before]
    names = [n for n, _o in parts]
    for o in stay_new:
        same = stay_old.index(o) == stay_new.index(o) and old_sections[before[o][0]] == names[after[o][0]] if o in touched else True
        if o in touched:
            changes.append((4 if same else 3, before[o], after[o], o))
    if not changes:
        s.objects, s.sections = new, parts
        return
    d = s.delegate
    if d and R.responds(d, "controllerWillChangeContent:"):
        R.send(d, "controllerWillChangeContent:", obj)
    old_info = {n: _section(R, s.sections[k]) for k, n in enumerate(old_sections)}
    s.objects, s.sections = new, parts
    if d and R.responds(d, "controller:didChangeSection:atIndex:forChangeType:"):
        for k, n in enumerate(old_sections):
            if n not in names:
                R.send(d, "controller:didChangeSection:atIndex:forChangeType:", obj, old_info[n], k, 2)
        for k, n in enumerate(names):
            if n not in old_sections:
                R.send(d, "controller:didChangeSection:atIndex:forChangeType:", obj, _section(R, parts[k]), k, 1)
    if d and R.responds(d, "controller:didChangeObject:atIndexPath:forChangeType:newIndexPath:"):
        for kind, a, b, o in changes:
            R.send(d, "controller:didChangeObject:atIndexPath:forChangeType:newIndexPath:", obj, o, new_index_path(R, *a) if a else 0, kind,
                   new_index_path(R, *b) if b else 0)
    if d and R.responds(d, "controllerDidChangeContent:"):
        R.send(d, "controllerDidChangeContent:", obj)


def _section(R: Runtime, part: Tuple[str, List[int]]) -> int:
    o = R.alloc(R.host("_NSDefaultSectionInfo"))
    R.state[o] = part
    return o


@method("_NSDefaultSectionInfo", "name", "indexTitle", "numberOfObjects", "objects")
def _section_get(R, obj, sel):
    name, objs = R.state[obj]
    R.ret(len(objs) if sel == "numberOfObjects" else new_array(R, objs) if sel == "objects" else
          new_string(R, name if sel == "name" else name[:1].upper()))


@method("NSFetchedResultsController", "fetchRequest", "managedObjectContext", "sectionNameKeyPath", "cacheName", "delegate", "fetchedObjects",
        "sections", "sectionIndexTitles")
def _frc_get(R, obj, sel):
    s = results(R, obj)
    if sel == "fetchedObjects":
        return R.ret(new_array(R, s.objects) if s.objects is not None else 0)
    if sel == "sections":
        return R.ret(new_array(R, [_section(R, p) for p in s.sections]) if s.objects is not None else 0)
    if sel == "sectionIndexTitles":
        return R.ret(_strings(R, [n[:1].upper() for n, _o in s.sections]))
    R.ret({"fetchRequest": s.request, "managedObjectContext": s.context, "delegate": s.delegate}.get(sel) or
          (new_string(R, s.path) if sel == "sectionNameKeyPath" and s.path else 0))


@method("NSFetchedResultsController", "setDelegate:")
def _frc_delegate(R, obj, sel):
    results(R, obj).delegate = R.x(2)


@classmethod_("NSFetchedResultsController", "deleteCacheWithName:")
def _frc_cache(R, cls, sel):
    pass


@method("NSFetchedResultsController", "objectAtIndexPath:", "indexPathForObject:")
def _frc_at(R, obj, sel):
    from .foundation_objects import _ip, new_index_path

    s, x = results(R, obj), R.x(2)
    if sel == "objectAtIndexPath:":
        a, b = _ip(R, x)[:2]
        return R.ret(s.sections[a][1][b] if a < len(s.sections) and b < len(s.sections[a][1]) else 0)
    R.ret(next((new_index_path(R, a, objs.index(x)) for a, (_n, objs) in enumerate(s.sections) if x in objs), 0))


@method("NSMappingModel", "initWithContentsOfURL:")
@method("NSMigrationManager", "initWithSourceModel:destinationModel:")
def _migration(R, obj, sel):
    R.ret(obj)


@classmethod_("NSMappingModel", "mappingModelFromBundles:forSourceModel:destinationModel:", "inferredMappingModelForSourceModel:destinationModel:error:")
def _mapping(R, cls, sel):
    R.ret(R.send(R.send(cls, "alloc"), "init") if sel.startswith("inferred") else 0)


_ = OBJECT_ID
