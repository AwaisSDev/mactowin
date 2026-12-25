/* JavaScriptCore's C interface (JSContextRef, JSValueRef, JSObjectRef, JSStringRef) on QuickJS.
 *
 * A JSValueRef is a pointer to a box that holds a reference to a QuickJS value. Apple's collector looks for such
 * pointers on the stack; here a box lives as long as its context does, unless JSValueUnprotect gives it back. */
#include <math.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "quickjs.h"

#define EXPORT __attribute__((visibility("default")))

typedef struct Str { int refs; size_t length; uint16_t *chars; } Str, *JSStringRef;
typedef struct Group { int refs; JSRuntime *rt; } Group, *JSContextGroupRef;
struct Context;
typedef struct Box { JSValue v; struct Box *next; struct Context *in; int kept; } Box;
typedef const Box *JSValueRef;
typedef Box *JSObjectRef;
typedef struct Context { int refs; JSContext *q; Group *group; Box *boxes; Box *global; Str *name; } Context, *JSContextRef;
typedef struct Names { int refs; size_t count; Str **names; } Names, *JSPropertyNameArrayRef;

typedef JSValueRef (*CallAsFunction)(JSContextRef, JSObjectRef, JSObjectRef, size_t, const JSValueRef[], JSValueRef *);
typedef JSObjectRef (*CallAsConstructor)(JSContextRef, JSObjectRef, size_t, const JSValueRef[], JSValueRef *);
typedef void (*Initialize)(JSContextRef, JSObjectRef);
typedef void (*Finalize)(JSObjectRef);
typedef bool (*HasProperty)(JSContextRef, JSObjectRef, JSStringRef);
typedef JSValueRef (*GetProperty)(JSContextRef, JSObjectRef, JSStringRef, JSValueRef *);
typedef bool (*SetProperty)(JSContextRef, JSObjectRef, JSStringRef, JSValueRef, JSValueRef *);
typedef bool (*DeleteProperty)(JSContextRef, JSObjectRef, JSStringRef, JSValueRef *);
typedef void (*GetNames)(JSContextRef, JSObjectRef, void *);
typedef bool (*HasInstance)(JSContextRef, JSObjectRef, JSValueRef, JSValueRef *);
typedef JSValueRef (*Convert)(JSContextRef, JSObjectRef, int, JSValueRef *);
typedef struct { const char *name; GetProperty get; SetProperty set; unsigned attributes; } StaticValue;
typedef struct { const char *name; CallAsFunction call; unsigned attributes; } StaticFunction;
struct Class;
typedef struct {
    int version; unsigned attributes; const char *name; struct Class *parent;
    const StaticValue *values; const StaticFunction *functions;
    Initialize initialize; Finalize finalize; HasProperty has; GetProperty get; SetProperty set; DeleteProperty del;
    GetNames names; CallAsFunction call; CallAsConstructor construct; HasInstance has_instance; Convert convert;
} Definition;
typedef struct Class { int refs; Definition d; } Class, *JSClassRef;
/* what an object of ours carries: its class (NULL for a plain function), private data, a function's code */
typedef struct { Class *cls; void *data; CallAsFunction call; CallAsConstructor construct; JSContext *q; } Carried;

static JSClassID carried_id;                              /* every object of ours is of this QuickJS class */

/* ------------------------------------------------------------------ strings */
static Str *new_string(size_t n)
{
    Str *s = malloc(sizeof *s + 2 * (n + 1));
    s->refs = 1, s->length = n, s->chars = (uint16_t *)(s + 1), s->chars[n] = 0;
    return s;
}
EXPORT JSStringRef JSStringCreateWithCharacters(const uint16_t *c, size_t n)
{
    Str *s = new_string(n);
    memcpy(s->chars, c, 2 * n);
    return s;
}
static size_t decode(const unsigned char *p, const unsigned char *end, uint16_t *out)
{
    size_t n = 0;
    while (p < end) {
        uint32_t c = *p++;
        int more = c < 0x80 ? 0 : c >> 5 == 6 ? 1 : c >> 4 == 14 ? 2 : c >> 3 == 30 ? 3 : -1;
        if (more < 0) c = 0xFFFD, more = 0;
        else if (more) for (c &= 0x3F >> more; more && p < end && (*p & 0xC0) == 0x80; more--) c = c << 6 | (*p++ & 0x3F);
        if (c > 0xFFFF) {
            if (out) out[n] = 0xD7C0 + (c >> 10), out[n + 1] = 0xDC00 | (c & 0x3FF);
            n += 2;
        } else {
            if (out) out[n] = c;
            n++;
        }
    }
    return n;
}
static Str *from_utf8(const char *t, size_t n)
{
    const unsigned char *p = (const unsigned char *)t;
    Str *s = new_string(decode(p, p + n, NULL));
    decode(p, p + n, s->chars);
    return s;
}
EXPORT JSStringRef JSStringCreateWithUTF8CString(const char *t) { return from_utf8(t ? t : "", t ? strlen(t) : 0); }
EXPORT JSStringRef JSStringRetain(JSStringRef s) { s->refs++; return s; }
EXPORT void JSStringRelease(JSStringRef s) { if (s && !--s->refs) free(s); }
EXPORT size_t JSStringGetLength(JSStringRef s) { return s ? s->length : 0; }
EXPORT const uint16_t *JSStringGetCharactersPtr(JSStringRef s) { return s ? s->chars : NULL; }
EXPORT size_t JSStringGetMaximumUTF8CStringSize(JSStringRef s) { return 3 * s->length + 1; }
EXPORT size_t JSStringGetUTF8CString(JSStringRef s, char *out, size_t room)
{
    size_t n = 0;
    if (!room) return 0;
    for (size_t i = 0; i < s->length; i++) {
        uint32_t c = s->chars[i];
        if (c >> 10 == 0x36 && i + 1 < s->length && s->chars[i + 1] >> 10 == 0x37)
            c = 0x10000 + ((c & 0x3FF) << 10 | (s->chars[++i] & 0x3FF));
        int size = c < 0x80 ? 1 : c < 0x800 ? 2 : c < 0x10000 ? 3 : 4;
        if (n + size >= room) break;
        if (size == 1) out[n] = c;
        else for (int k = size - 1; k >= 0; k--, c >>= 6) out[n + k] = k ? 0x80 | (c & 0x3F) : (0xF00 >> size) | c;
        n += size;
    }
    out[n++] = 0;
    return n;
}
EXPORT bool JSStringIsEqual(JSStringRef a, JSStringRef b)
{
    return a == b || (a && b && a->length == b->length && !memcmp(a->chars, b->chars, 2 * a->length));
}
EXPORT bool JSStringIsEqualToUTF8CString(JSStringRef a, const char *t)
{
    Str *b = JSStringCreateWithUTF8CString(t);
    bool same = JSStringIsEqual(a, b);
    JSStringRelease(b);
    return same;
}
static Str *string_of(JSContext *q, JSValueConst v)
{
    size_t n;
    const char *t = JS_ToCStringLen(q, &n, v);
    if (!t) return NULL;
    Str *s = from_utf8(t, n);
    JS_FreeCString(q, t);
    return s;
}
static JSValue js_string(JSContext *q, Str *s) { return JS_NewTwoByteString(q, s->chars, s->length); }
static JSAtom atom(JSContext *q, Str *s)
{
    JSValue v = js_string(q, s);
    JSAtom a = JS_ValueToAtom(q, v);
    JS_FreeValue(q, v);
    return a;
}

/* ------------------------------------------------------------------ boxes */
static Box *box(Context *c, JSValue v)
{
    Box *b = malloc(sizeof *b);
    b->v = v, b->next = c->boxes, b->in = c, b->kept = 0;
    c->boxes = b;
    return b;
}
static JSValue failed(Context *c, JSValueRef *exception)
{
    JSValue e = JS_GetException(c->q);
    if (exception) *exception = box(c, e);
    else JS_FreeValue(c->q, e);
    return JS_UNDEFINED;
}
static JSValueRef give(Context *c, JSValue v, JSValueRef *exception)
{
    if (JS_IsException(v)) { failed(c, exception); return NULL; }
    return box(c, v);
}
static Context *context_of(JSContext *q) { return JS_GetContextOpaque(q); }
static void enter(Context *c) { JS_UpdateStackTop(c->group->rt); }     /* (it may be another thread's stack) */
static void run_jobs(Context *c)
{
    JSContext *q;
    for (int i = 0; i < 10000 && JS_ExecutePendingJob(c->group->rt, &q) > 0; i++) {}
}

/* ------------------------------------------------------------------ objects of ours */
static Carried *carried(JSValueConst v) { return JS_GetOpaque(v, carried_id); }

static void finalizer(JSRuntime *rt, JSValueConst v)
{
    Carried *k = carried(v);
    if (!k) return;
    for (Class *c = k->cls; c; c = c->d.parent)
        if (c->d.finalize) {
            Box b = {v, NULL, NULL, 0};
            c->d.finalize(&b);
        }
    free(k);
}
static JSValue call_ours(JSContext *q, JSValueConst f, JSValueConst this, int argc, JSValueConst *argv, int flags)
{
    Context *c = context_of(q);
    Carried *k = carried(f);
    CallAsFunction call = k->call;
    CallAsConstructor construct = k->construct;
    for (Class *cls = k->cls; cls; cls = cls->d.parent) {
        if (!call) call = cls->d.call;
        if (!construct) construct = cls->d.construct;
    }
    JSValueRef args[argc + 1], exception = NULL, result = NULL;
    for (int i = 0; i < argc; i++) args[i] = box(c, JS_DupValue(q, argv[i]));
    Box *me = box(c, JS_DupValue(q, f));
    if (flags & JS_CALL_FLAG_CONSTRUCTOR) {
        if (!construct) return JS_ThrowTypeError(q, "not a constructor");
        result = construct(c, me, argc, args, &exception);
    } else {
        if (!call) return JS_ThrowTypeError(q, "not a function");
        Box *it = box(c, JS_IsUndefined(this) || JS_IsNull(this) ? JS_GetGlobalObject(q) : JS_DupValue(q, this));
        result = call(c, me, it, argc, args, &exception);
    }
    if (exception) return JS_Throw(q, JS_DupValue(q, exception->v));
    return result ? JS_DupValue(q, result->v) : JS_UNDEFINED;
}
/* a class's own getters and setters come first, then its static values, then what the object has like any other */
static Str *atom_string(JSContext *q, JSAtom a)
{
    JSValue v = JS_AtomToString(q, a);
    Str *s = string_of(q, v);
    JS_FreeValue(q, v);
    return s;
}
static int own_property(JSContext *q, JSPropertyDescriptor *d, JSValueConst o, JSAtom a)
{
    Carried *k = carried(o);
    if (!k || !k->cls) return 0;
    Context *c = context_of(q);
    Str *name = NULL;
    JSValueRef found = NULL, exception = NULL;
    int flags = JS_PROP_ENUMERABLE | JS_PROP_CONFIGURABLE | JS_PROP_WRITABLE;
    for (Class *cls = k->cls; cls && !found && !exception; cls = cls->d.parent) {
        if (!cls->d.get && !cls->d.values) continue;
        if (!name) name = atom_string(q, a);
        if (!name) break;
        Box *me = box(c, JS_DupValue(q, o));
        if (cls->d.get) found = cls->d.get(c, me, name, &exception);
        for (const StaticValue *v = cls->d.values; v && v->name && !found && !exception; v++)
            if (v->get && JSStringIsEqualToUTF8CString(name, v->name)) found = v->get(c, me, name, &exception);
    }
    JSStringRelease(name);
    if (exception) { JS_Throw(q, JS_DupValue(q, exception->v)); return -1; }
    if (!found) return 0;
    if (d) d->flags = flags, d->value = JS_DupValue(q, found->v), d->getter = d->setter = JS_UNDEFINED;
    return 1;
}
static int set_property(JSContext *q, JSValueConst o, JSAtom a, JSValueConst value, JSValueConst receiver, int flags)
{
    Carried *k = carried(o);
    Context *c = context_of(q);
    Str *name = NULL;
    JSValueRef exception = NULL;
    int done = 0;
    for (Class *cls = k ? k->cls : NULL; cls && !done && !exception; cls = cls->d.parent) {
        if (!cls->d.set && !cls->d.values) continue;
        if (!name) name = atom_string(q, a);
        if (!name) break;
        Box *me = box(c, JS_DupValue(q, o)), *v = box(c, JS_DupValue(q, value));
        if (cls->d.set) done = cls->d.set(c, me, name, v, &exception);
        for (const StaticValue *s = cls->d.values; s && s->name && !done && !exception; s++)
            if (s->set && JSStringIsEqualToUTF8CString(name, s->name)) done = s->set(c, me, name, v, &exception);
    }
    JSStringRelease(name);
    if (exception) { JS_Throw(q, JS_DupValue(q, exception->v)); return -1; }
    if (done) return 1;
    return JS_DefinePropertyValue(q, receiver, a, JS_DupValue(q, value), JS_PROP_C_W_E);
}
static JSClassExoticMethods exotic = {.get_own_property = own_property, .set_property = set_property};
static JSClassDef carried_class = {"CallbackObject", .finalizer = finalizer, .call = call_ours, .exotic = &exotic};

static Group *new_group(void)
{
    Group *g = calloc(1, sizeof *g);
    g->refs = 1;
    g->rt = JS_NewRuntime();
    JS_SetMaxStackSize(g->rt, 512 * 1024);
    JS_NewClassID(g->rt, &carried_id);
    JS_NewClass(g->rt, carried_id, &carried_class);
    return g;
}

/* ------------------------------------------------------------------ contexts */
EXPORT JSContextGroupRef JSContextGroupCreate(void) { return new_group(); }
EXPORT JSContextGroupRef JSContextGroupRetain(JSContextGroupRef g) { g->refs++; return g; }
EXPORT void JSContextGroupRelease(JSContextGroupRef g) { if (g && !--g->refs) { JS_FreeRuntime(g->rt); free(g); } }

static JSValue new_object(Context *c, Class *cls, void *data, CallAsFunction call, CallAsConstructor construct);

EXPORT JSContextRef JSGlobalContextCreateInGroup(JSContextGroupRef g, JSClassRef cls)
{
    Context *c = calloc(1, sizeof *c);
    c->refs = 1;
    c->group = g ? JSContextGroupRetain(g) : new_group();
    JS_UpdateStackTop(c->group->rt);
    c->q = JS_NewContext(c->group->rt);
    JS_SetContextOpaque(c->q, c);
    JSValue proto = JS_NewObject(c->q), function = JS_GetGlobalObject(c->q);
    JS_SetClassProto(c->q, carried_id, proto);
    JS_FreeValue(c->q, function);
    if (cls) {                                            /* its functions and values belong to the global object */
        JSValue global = JS_GetGlobalObject(c->q), o = new_object(c, cls, NULL, NULL, NULL);
        for (Class *k = cls; k; k = k->d.parent) {
            for (const StaticFunction *f = k->d.functions; f && f->name; f++)
                JS_SetPropertyStr(c->q, global, f->name, new_object(c, NULL, NULL, f->call, NULL));
            for (const StaticValue *v = k->d.values; v && v->name; v++)
                JS_SetPropertyStr(c->q, global, v->name, JS_GetPropertyStr(c->q, o, v->name));
        }
        JS_FreeValue(c->q, o);
        JS_FreeValue(c->q, global);
    }
    return c;
}
EXPORT JSContextRef JSGlobalContextCreate(JSClassRef cls) { return JSGlobalContextCreateInGroup(NULL, cls); }
EXPORT JSContextRef JSGlobalContextRetain(JSContextRef c) { c->refs++; return c; }
EXPORT void JSGlobalContextRelease(JSContextRef c)
{
    if (!c || --c->refs) return;
    for (Box *b = c->boxes, *next; b; b = next) {
        next = b->next;
        JS_FreeValue(c->q, b->v);
        free(b);
    }
    c->boxes = NULL;
    JS_RunGC(c->group->rt);
    JS_FreeContext(c->q);
    JSStringRelease(c->name);
    JSContextGroupRelease(c->group);
    free(c);
}
EXPORT JSObjectRef JSContextGetGlobalObject(JSContextRef c)
{
    if (!c->global) c->global = box(c, JS_GetGlobalObject(c->q));
    return c->global;
}
EXPORT JSContextGroupRef JSContextGetGroup(JSContextRef c) { return c->group; }
EXPORT JSContextRef JSContextGetGlobalContext(JSContextRef c) { return c; }
EXPORT JSStringRef JSGlobalContextCopyName(JSContextRef c) { return c->name ? JSStringRetain(c->name) : NULL; }
EXPORT void JSGlobalContextSetName(JSContextRef c, JSStringRef s) { JSStringRelease(c->name); c->name = s ? JSStringRetain(s) : NULL; }
EXPORT void JSGlobalContextSetInspectable(JSContextRef c, bool on) {}
EXPORT bool JSGlobalContextIsInspectable(JSContextRef c) { return false; }
EXPORT void JSGarbageCollect(JSContextRef c) { if (c) JS_RunGC(c->group->rt); }

EXPORT JSValueRef JSEvaluateScript(JSContextRef c, JSStringRef script, JSObjectRef this, JSStringRef url, int line, JSValueRef *exception)
{
    enter(c);
    size_t room = 3 * script->length + 1;
    char *text = malloc(room), name[512] = "script";
    size_t n = JSStringGetUTF8CString(script, text, room);
    if (url) JSStringGetUTF8CString(url, name, sizeof name);
    JSValue v;
    if (this) v = JS_EvalThis(c->q, this->v, text, n - 1, name, JS_EVAL_TYPE_GLOBAL);
    else v = JS_Eval(c->q, text, n - 1, name, JS_EVAL_TYPE_GLOBAL);
    free(text);
    JSValueRef r = give(c, v, exception);
    run_jobs(c);
    return r;
}
EXPORT bool JSCheckScriptSyntax(JSContextRef c, JSStringRef script, JSStringRef url, int line, JSValueRef *exception)
{
    enter(c);
    size_t room = 3 * script->length + 1;
    char *text = malloc(room);
    size_t n = JSStringGetUTF8CString(script, text, room);
    JSValue v = JS_Eval(c->q, text, n - 1, "script", JS_EVAL_TYPE_GLOBAL | JS_EVAL_FLAG_COMPILE_ONLY);
    free(text);
    if (JS_IsException(v)) { failed(c, exception); return false; }
    JS_FreeValue(c->q, v);
    return true;
}

/* ------------------------------------------------------------------ values */
enum { Undefined, Null, Boolean, Number, String, Object, Symbol, BigInt };
EXPORT int JSValueGetType(JSContextRef c, JSValueRef b)
{
    JSValueConst v = b ? b->v : JS_NULL;
    return JS_IsUndefined(v) ? Undefined : JS_IsNull(v) ? Null : JS_IsBool(v) ? Boolean : JS_IsNumber(v) ? Number :
        JS_IsString(v) ? String : JS_IsSymbol(v) ? Symbol : JS_IsBigInt(v) ? BigInt : Object;
}
EXPORT bool JSValueIsUndefined(JSContextRef c, JSValueRef v) { return JSValueGetType(c, v) == Undefined; }
EXPORT bool JSValueIsNull(JSContextRef c, JSValueRef v) { return JSValueGetType(c, v) == Null; }
EXPORT bool JSValueIsBoolean(JSContextRef c, JSValueRef v) { return JSValueGetType(c, v) == Boolean; }
EXPORT bool JSValueIsNumber(JSContextRef c, JSValueRef v) { return JSValueGetType(c, v) == Number; }
EXPORT bool JSValueIsString(JSContextRef c, JSValueRef v) { return JSValueGetType(c, v) == String; }
EXPORT bool JSValueIsSymbol(JSContextRef c, JSValueRef v) { return JSValueGetType(c, v) == Symbol; }
EXPORT bool JSValueIsObject(JSContextRef c, JSValueRef v) { return JSValueGetType(c, v) == Object; }
EXPORT bool JSValueIsArray(JSContextRef c, JSValueRef v) { return v && JS_IsArray(v->v); }
EXPORT bool JSValueIsDate(JSContextRef c, JSValueRef v) { return v && JS_IsDate(v->v); }
static Class *class_of(JSValueConst v) { Carried *k = JS_IsObject(v) ? carried(v) : NULL; return k ? k->cls : NULL; }
EXPORT bool JSValueIsObjectOfClass(JSContextRef c, JSValueRef v, JSClassRef want)
{
    for (Class *cls = v ? class_of(v->v) : NULL; cls; cls = cls->d.parent) if (cls == want) return true;
    return false;
}
EXPORT bool JSValueIsEqual(JSContextRef c, JSValueRef a, JSValueRef b, JSValueRef *exception)
{
    int r = JS_IsEqual(c->q, a->v, b->v);
    if (r < 0) failed(c, exception);
    return r > 0;
}
EXPORT bool JSValueIsStrictEqual(JSContextRef c, JSValueRef a, JSValueRef b) { return JS_IsStrictEqual(c->q, a->v, b->v); }
EXPORT bool JSValueIsInstanceOfConstructor(JSContextRef c, JSValueRef v, JSObjectRef f, JSValueRef *exception)
{
    int r = JS_IsInstanceOf(c->q, v->v, f->v);
    if (r < 0) failed(c, exception);
    return r > 0;
}
EXPORT JSValueRef JSValueMakeUndefined(JSContextRef c) { return box(c, JS_UNDEFINED); }
EXPORT JSValueRef JSValueMakeNull(JSContextRef c) { return box(c, JS_NULL); }
EXPORT JSValueRef JSValueMakeBoolean(JSContextRef c, bool b) { return box(c, JS_NewBool(c->q, b)); }
EXPORT JSValueRef JSValueMakeNumber(JSContextRef c, double d) { return box(c, JS_NewNumber(c->q, d)); }
EXPORT JSValueRef JSValueMakeString(JSContextRef c, JSStringRef s) { return box(c, js_string(c->q, s)); }
EXPORT JSValueRef JSValueMakeFromJSONString(JSContextRef c, JSStringRef s)
{
    size_t room = 3 * s->length + 1;
    char *text = malloc(room);
    size_t n = JSStringGetUTF8CString(s, text, room);
    enter(c);
    JSValue v = JS_ParseJSON(c->q, text, n - 1, "json");
    free(text);
    return give(c, v, NULL);
}
EXPORT JSStringRef JSValueCreateJSONString(JSContextRef c, JSValueRef v, unsigned indent, JSValueRef *exception)
{
    enter(c);
    if (!v) return NULL;
    JSValue space = JS_NewInt32(c->q, indent), r = JS_JSONStringify(c->q, v->v, JS_UNDEFINED, space);
    if (JS_IsException(r)) { failed(c, exception); return NULL; }
    Str *s = JS_IsUndefined(r) ? NULL : string_of(c->q, r);
    JS_FreeValue(c->q, r);
    return s;
}
EXPORT bool JSValueToBoolean(JSContextRef c, JSValueRef v) { return v && JS_ToBool(c->q, v->v) > 0; }
EXPORT double JSValueToNumber(JSContextRef c, JSValueRef v, JSValueRef *exception)
{
    double d = NAN;
    enter(c);
    if (!v) return 0;
    if (JS_ToFloat64(c->q, &d, v->v)) { failed(c, exception); return NAN; }
    return d;
}
EXPORT int32_t JSValueToInt32(JSContextRef c, JSValueRef v, JSValueRef *exception) { int32_t i = 0; if (JS_ToInt32(c->q, &i, v->v)) failed(c, exception); return i; }
EXPORT JSStringRef JSValueToStringCopy(JSContextRef c, JSValueRef v, JSValueRef *exception)
{
    enter(c);
    Str *s = string_of(c->q, v ? v->v : JS_NULL);
    if (!s) failed(c, exception);
    return s;
}
EXPORT JSObjectRef JSValueToObject(JSContextRef c, JSValueRef v, JSValueRef *exception)
{
    if (v && JS_IsObject(v->v)) return (Box *)v;
    JSValue global = JS_GetGlobalObject(c->q), f = JS_GetPropertyStr(c->q, global, "Object");
    JSValue r = !v || JS_IsNull(v->v) || JS_IsUndefined(v->v) ? JS_ThrowTypeError(c->q, "not an object")
                                                              : JS_Call(c->q, f, JS_UNDEFINED, 1, (JSValueConst *)&v->v);
    JS_FreeValue(c->q, f);
    JS_FreeValue(c->q, global);
    return (Box *)give(c, r, exception);
}
EXPORT void JSValueProtect(JSContextRef c, JSValueRef v) { if (v) ((Box *)v)->kept++; }
EXPORT void JSValueUnprotect(JSContextRef c, JSValueRef v) { if (v) ((Box *)v)->kept--; }

/* ------------------------------------------------------------------ objects */
static void initialize(Context *c, Class *cls, Box *o)
{
    if (!cls) return;
    initialize(c, cls->d.parent, o);
    if (cls->d.initialize) cls->d.initialize(c, o);
}
static JSValue new_object(Context *c, Class *cls, void *data, CallAsFunction call, CallAsConstructor construct)
{
    Carried *k = calloc(1, sizeof *k);
    k->cls = cls, k->data = data, k->call = call, k->construct = construct, k->q = c->q;
    JSValue global = JS_GetGlobalObject(c->q), base = JS_GetPropertyStr(c->q, global, call || construct ? "Function" : "Object");
    JSValue proto = JS_GetPropertyStr(c->q, base, "prototype");
    JSValue v = JS_NewObjectProtoClass(c->q, proto, carried_id);
    JS_FreeValue(c->q, proto);
    JS_FreeValue(c->q, base);
    JS_FreeValue(c->q, global);
    JS_SetOpaque(v, k);
    bool constructs = construct != NULL;
    for (Class *p = cls; p; p = p->d.parent) {
        constructs |= p->d.construct != NULL;
        for (const StaticFunction *f = p->d.functions; f && f->name; f++) {
            JSAtom a = JS_NewAtom(c->q, f->name);
            JS_DefinePropertyValue(c->q, v, a, new_object(c, NULL, NULL, f->call, NULL), JS_PROP_CONFIGURABLE | JS_PROP_WRITABLE);
            JS_FreeAtom(c->q, a);
        }
    }
    if (constructs) JS_SetConstructorBit(c->q, v, true);
    return v;
}
EXPORT JSClassRef JSClassCreate(const Definition *d)
{
    Class *cls = calloc(1, sizeof *cls);
    cls->refs = 1, cls->d = *d;
    if (d->parent) d->parent->refs++;
    return cls;
}
EXPORT JSClassRef JSClassRetain(JSClassRef cls) { cls->refs++; return cls; }
EXPORT void JSClassRelease(JSClassRef cls) { if (cls) cls->refs--; }      /* (objects may still refer to it) */
EXPORT const Definition kJSClassDefinitionEmpty = {0};
EXPORT JSObjectRef JSObjectMake(JSContextRef c, JSClassRef cls, void *data)
{
    enter(c);
    if (!cls) return box(c, JS_NewObject(c->q));
    Box *o = box(c, new_object(c, cls, data, NULL, NULL));
    initialize(c, cls, o);
    return o;
}
static void set_name(Context *c, JSValueConst f, Str *name)
{
    if (name) JS_DefinePropertyValueStr(c->q, f, "name", js_string(c->q, name), JS_PROP_CONFIGURABLE);
}
EXPORT JSObjectRef JSObjectMakeFunctionWithCallback(JSContextRef c, JSStringRef name, CallAsFunction call)
{
    Box *f = box(c, new_object(c, NULL, NULL, call, NULL));
    set_name(c, f->v, name);
    return f;
}
EXPORT JSObjectRef JSObjectMakeConstructor(JSContextRef c, JSClassRef cls, CallAsConstructor construct)
{
    return box(c, new_object(c, cls, NULL, NULL, construct));
}
static JSValue global_call(Context *c, const char *name, size_t n, const JSValueRef *args)
{
    JSValueConst argv[n + 1];
    for (size_t i = 0; i < n; i++) argv[i] = args[i]->v;
    JSValue global = JS_GetGlobalObject(c->q), f = JS_GetPropertyStr(c->q, global, name);
    JSValue r = JS_CallConstructor(c->q, f, n, argv);
    JS_FreeValue(c->q, f);
    JS_FreeValue(c->q, global);
    return r;
}
EXPORT JSObjectRef JSObjectMakeArray(JSContextRef c, size_t n, const JSValueRef *args, JSValueRef *exception)
{
    JSValue a = JS_NewArray(c->q);
    for (size_t i = 0; i < n; i++) JS_SetPropertyUint32(c->q, a, i, JS_DupValue(c->q, args[i]->v));
    return box(c, a);
}
EXPORT JSObjectRef JSObjectMakeDate(JSContextRef c, size_t n, const JSValueRef *args, JSValueRef *exception) { return (Box *)give(c, global_call(c, "Date", n, args), exception); }
EXPORT JSObjectRef JSObjectMakeError(JSContextRef c, size_t n, const JSValueRef *args, JSValueRef *exception) { return (Box *)give(c, global_call(c, "Error", n, args), exception); }
EXPORT JSObjectRef JSObjectMakeRegExp(JSContextRef c, size_t n, const JSValueRef *args, JSValueRef *exception) { return (Box *)give(c, global_call(c, "RegExp", n, args), exception); }
EXPORT JSObjectRef JSObjectMakeFunction(JSContextRef c, JSStringRef name, unsigned n, const JSStringRef *names, JSStringRef body,
                                        JSStringRef url, int line, JSValueRef *exception)
{
    JSValueRef args[n + 1];
    for (unsigned i = 0; i < n; i++) args[i] = JSValueMakeString(c, names[i]);
    args[n] = JSValueMakeString(c, body);
    Box *f = (Box *)give(c, global_call(c, "Function", n + 1, args), exception);
    if (f) set_name(c, f->v, name);
    return f;
}
EXPORT JSValueRef JSObjectGetPrototype(JSContextRef c, JSObjectRef o) { return box(c, JS_GetPrototype(c->q, o->v)); }
EXPORT void JSObjectSetPrototype(JSContextRef c, JSObjectRef o, JSValueRef p) { JS_SetPrototype(c->q, o->v, p->v); }
EXPORT bool JSObjectHasProperty(JSContextRef c, JSObjectRef o, JSStringRef name)
{
    JSAtom a = atom(c->q, name);
    int r = JS_HasProperty(c->q, o->v, a);
    JS_FreeAtom(c->q, a);
    return r > 0;
}
EXPORT JSValueRef JSObjectGetProperty(JSContextRef c, JSObjectRef o, JSStringRef name, JSValueRef *exception)
{
    enter(c);
    JSAtom a = atom(c->q, name);
    JSValue v = JS_GetProperty(c->q, o->v, a);
    JS_FreeAtom(c->q, a);
    return give(c, v, exception);
}
enum { ReadOnly = 2, DontEnum = 4, DontDelete = 8 };
EXPORT void JSObjectSetProperty(JSContextRef c, JSObjectRef o, JSStringRef name, JSValueRef v, unsigned attributes, JSValueRef *exception)
{
    enter(c);
    JSAtom a = atom(c->q, name);
    int r;
    if (attributes) r = JS_DefinePropertyValue(c->q, o->v, a, JS_DupValue(c->q, v->v), (attributes & ReadOnly ? 0 : JS_PROP_WRITABLE)
        | (attributes & DontEnum ? 0 : JS_PROP_ENUMERABLE) | (attributes & DontDelete ? 0 : JS_PROP_CONFIGURABLE));
    else r = JS_SetProperty(c->q, o->v, a, JS_DupValue(c->q, v->v));
    JS_FreeAtom(c->q, a);
    if (r < 0) failed(c, exception);
}
EXPORT bool JSObjectDeleteProperty(JSContextRef c, JSObjectRef o, JSStringRef name, JSValueRef *exception)
{
    JSAtom a = atom(c->q, name);
    int r = JS_DeleteProperty(c->q, o->v, a, 0);
    JS_FreeAtom(c->q, a);
    if (r < 0) failed(c, exception);
    return r > 0;
}
EXPORT JSValueRef JSObjectGetPropertyAtIndex(JSContextRef c, JSObjectRef o, unsigned i, JSValueRef *exception) { return give(c, JS_GetPropertyUint32(c->q, o->v, i), exception); }
EXPORT void JSObjectSetPropertyAtIndex(JSContextRef c, JSObjectRef o, unsigned i, JSValueRef v, JSValueRef *exception)
{
    if (JS_SetPropertyUint32(c->q, o->v, i, JS_DupValue(c->q, v->v)) < 0) failed(c, exception);
}
EXPORT void *JSObjectGetPrivate(JSObjectRef o) { Carried *k = o && JS_IsObject(o->v) ? carried(o->v) : NULL; return k ? k->data : NULL; }
EXPORT bool JSObjectSetPrivate(JSObjectRef o, void *data) { Carried *k = carried(o->v); if (k) k->data = data; return k != NULL; }
EXPORT bool JSObjectIsFunction(JSContextRef c, JSObjectRef o)
{
    Carried *k = o && JS_IsObject(o->v) ? carried(o->v) : NULL;
    if (k) {
        bool calls = k->call != NULL;
        for (Class *p = k->cls; p; p = p->d.parent) calls |= p->d.call != NULL;
        return calls;
    }
    return o && JS_IsFunction(c->q, o->v);
}
EXPORT bool JSObjectIsConstructor(JSContextRef c, JSObjectRef o) { return o && JS_IsConstructor(c->q, o->v); }
EXPORT JSValueRef JSObjectCallAsFunction(JSContextRef c, JSObjectRef f, JSObjectRef this, size_t n, const JSValueRef *args, JSValueRef *exception)
{
    enter(c);
    JSValueConst argv[n + 1];
    for (size_t i = 0; i < n; i++) argv[i] = args[i] ? args[i]->v : JS_UNDEFINED;
    JSValueRef r = give(c, JS_Call(c->q, f->v, this ? this->v : JSContextGetGlobalObject(c)->v, n, argv), exception);
    run_jobs(c);
    return r;
}
EXPORT JSObjectRef JSObjectCallAsConstructor(JSContextRef c, JSObjectRef f, size_t n, const JSValueRef *args, JSValueRef *exception)
{
    enter(c);
    JSValueConst argv[n + 1];
    for (size_t i = 0; i < n; i++) argv[i] = args[i] ? args[i]->v : JS_UNDEFINED;
    return (Box *)give(c, JS_CallConstructor(c->q, f->v, n, argv), exception);
}
EXPORT JSPropertyNameArrayRef JSObjectCopyPropertyNames(JSContextRef c, JSObjectRef o)
{
    Names *list = calloc(1, sizeof *list);
    JSPropertyEnum *tab = NULL;
    uint32_t n = 0;
    list->refs = 1;
    if (JS_GetOwnPropertyNames(c->q, &tab, &n, o->v, JS_GPN_STRING_MASK | JS_GPN_ENUM_ONLY) < 0) { failed(c, NULL); return list; }
    list->names = calloc(n + 1, sizeof(Str *));
    for (uint32_t i = 0; i < n; i++) list->names[list->count++] = atom_string(c->q, tab[i].atom);
    JS_FreePropertyEnum(c->q, tab, n);
    return list;
}
EXPORT JSPropertyNameArrayRef JSPropertyNameArrayRetain(JSPropertyNameArrayRef l) { l->refs++; return l; }
EXPORT void JSPropertyNameArrayRelease(JSPropertyNameArrayRef l)
{
    if (!l || --l->refs) return;
    for (size_t i = 0; i < l->count; i++) JSStringRelease(l->names[i]);
    free(l->names);
    free(l);
}
EXPORT size_t JSPropertyNameArrayGetCount(JSPropertyNameArrayRef l) { return l->count; }
EXPORT JSStringRef JSPropertyNameArrayGetNameAtIndex(JSPropertyNameArrayRef l, size_t i) { return i < l->count ? l->names[i] : NULL; }
EXPORT void JSPropertyNameAccumulatorAddName(void *a, JSStringRef name) {}
