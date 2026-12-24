"""NSSpellChecker. There is no dictionary here, so every word counts as spelled right: programs that
check while typing work, and mark nothing. What a program learns or ignores is remembered."""

from __future__ import annotations

from . import appkit
from .appkit_extras import APPKIT_MODULES
from .foundation import new_array, new_string, py_str
from .foundation_collections import _items
from .libsystem import libc
from .objc import Runtime, classmethod_, host_class, method

APPKIT_MODULES.add("appkit_spelling")
NOT_FOUND = 0x7FFFFFFFFFFFFFFF
NONE = 0xFFFFFFFFFFFFFFFF

host_class("NSSpellChecker", "NSObject")


class Spelling:
    def __init__(self):
        self.language = "en"
        self.learned: set = set()
        self.ignored: dict = {}                           # document tag -> words
        self.next_tag = 1
        self.automatic = True


def _spelling(R: Runtime) -> Spelling:
    return R.data_cells.setdefault("spelling", Spelling())


@classmethod_("NSSpellChecker", "sharedSpellChecker")
def _shared(R, cls, sel):
    if "spell-checker" not in R.data_cells:
        R.data_cells["spell-checker"] = R.alloc(R.by_addr[cls])
    R.ret(R.data_cells["spell-checker"])


@classmethod_("NSSpellChecker", "sharedSpellCheckerExists")
def _exists(R, cls, sel):
    R.ret(int("spell-checker" in R.data_cells))


@classmethod_("NSSpellChecker", "uniqueSpellDocumentTag")
def _tag(R, cls, sel):
    s = _spelling(R)
    s.next_tag += 1
    R.ret(s.next_tag - 1)


for _name in ("isAutomaticTextReplacementEnabled", "isAutomaticSpellingCorrectionEnabled",
              "isAutomaticQuoteSubstitutionEnabled", "isAutomaticDashSubstitutionEnabled",
              "isAutomaticCapitalizationEnabled", "isAutomaticPeriodSubstitutionEnabled",
              "isAutomaticTextCompletionEnabled"):
    @classmethod_("NSSpellChecker", _name)
    def _automatic_option(R, cls, sel):
        R.ret(0)


@method("NSSpellChecker", "checkSpellingOfString:startingAt:",
        "checkSpellingOfString:startingAt:language:wrap:inSpellDocumentWithTag:wordCount:",
        "checkGrammarOfString:startingAt:language:wrap:inSpellDocumentWithTag:details:")
def _check(R, obj, sel):
    if "wordCount:" in sel and R.x(7):
        R.m.put_u64(R.x(7), NONE)                         # (counting words is optional)
    if "details:" in sel and R.x(7):
        R.m.put_u64(R.x(7), 0)
    R.m.set_x(1, 0)
    R.ret(NOT_FOUND if "Grammar" not in sel else 0)


@method("NSSpellChecker", "checkString:range:types:options:inSpellDocumentWithTag:orthography:wordCount:")
def _check_all(R, obj, sel):
    R.ret(new_array(R, []))


@method("NSSpellChecker", "requestCheckingOfString:range:types:options:inSpellDocumentWithTag:completionHandler:")
def _request(R, obj, sel):
    from .dispatch import later
    from .objc import call_block

    s = _spelling(R)
    s.next_tag += 1
    number, given = s.next_tag, R.m.u64(R.m.sp)           # (the ninth argument: past the registers)
    if given:
        block = R.m.call(R.m.stub_for("__Block_copy"), given)
        later(R, 0.0, lambda: call_block(R, block, number, new_array(R, []), 0, 0))
    R.ret(number)


@method("NSSpellChecker", "guessesForWordRange:inString:language:inSpellDocumentWithTag:", "guessesForWord:",
        "completionsForPartialWordRange:inString:language:inSpellDocumentWithTag:")
def _guesses(R, obj, sel):
    R.ret(new_array(R, []))


@method("NSSpellChecker", "correctionForWordRange:inString:language:inSpellDocumentWithTag:", "spellingPanel",
        "substitutionsPanel", "accessoryView", "userReplacementsDictionary")
def _nothing(R, obj, sel):
    R.ret(0)


@method("NSSpellChecker", "learnWord:", "unlearnWord:")
def _learn(R, obj, sel):
    word = py_str(R, R.x(2))
    (_spelling(R).learned.add if sel == "learnWord:" else _spelling(R).learned.discard)(word)


@method("NSSpellChecker", "hasLearnedWord:")
def _learned(R, obj, sel):
    R.ret(int(py_str(R, R.x(2)) in _spelling(R).learned))


@method("NSSpellChecker", "ignoreWord:inSpellDocumentWithTag:")
def _ignore(R, obj, sel):
    _spelling(R).ignored.setdefault(R.x(3), []).append(py_str(R, R.x(2)))


@method("NSSpellChecker", "ignoredWordsInSpellDocumentWithTag:")
def _ignored(R, obj, sel):
    R.ret(new_array(R, [new_string(R, w) for w in _spelling(R).ignored.get(R.x(2), [])]))


@method("NSSpellChecker", "setIgnoredWords:inSpellDocumentWithTag:")
def _set_ignored(R, obj, sel):
    _spelling(R).ignored[R.x(3)] = [py_str(R, w) for w in _items(R, R.x(2))]


@method("NSSpellChecker", "closeSpellDocumentWithTag:")
def _close(R, obj, sel):
    _spelling(R).ignored.pop(R.x(2), None)


@method("NSSpellChecker", "language")
def _language(R, obj, sel):
    R.ret(new_string(R, _spelling(R).language))


@method("NSSpellChecker", "setLanguage:")
def _set_language(R, obj, sel):
    wanted = py_str(R, R.x(2)) if R.x(2) else ""
    if wanted.partition("_")[0] == "en":
        _spelling(R).language = wanted
    R.ret(int(wanted.partition("_")[0] == "en"))


@method("NSSpellChecker", "availableLanguages", "userPreferredLanguages")
def _languages(R, obj, sel):
    R.ret(new_array(R, [new_string(R, "en")]))


@method("NSSpellChecker", "automaticallyIdentifiesLanguages")
def _identifies(R, obj, sel):
    R.ret(int(_spelling(R).automatic))


@method("NSSpellChecker", "setAutomaticallyIdentifiesLanguages:")
def _set_identifies(R, obj, sel):
    _spelling(R).automatic = bool(R.x(2) & 0xFF)


@method("NSSpellChecker", "countWordsInString:language:")
def _count(R, obj, sel):
    R.ret(len(py_str(R, R.x(2)).split()))


@method("NSSpellChecker", "updateSpellingPanelWithMisspelledWord:", "updatePanels")
def _panels(R, obj, sel):
    pass


# ======================================================================= what menus ask of windows, sharing

@method("NSWindow", "validateMenuItem:", "validateUserInterfaceItem:")
def _window_validates(R, obj, sel):
    """A window's own commands: closing, minimizing and zooming need a window that can."""
    item = R.x(2)
    action = R.sel_name(R.send(item, "action")) if R.send(item, "action") else ""
    style = appkit.window(R, obj).style
    need = {"performClose:": 2, "performMiniaturize:": 4, "miniaturize:": 4, "performZoom:": 8, "zoom:": 8}.get(action, 0)
    R.ret(int(not need or bool(style & need)))


@method("NSMenuItem", "userKeyEquivalent")
def _user_key(R, obj, sel):
    R.ret(new_string(R, ""))


@method("NSMenuItem", "userKeyEquivalentModifierMask")
def _user_mask(R, obj, sel):
    R.ret(0)


@method("NSApplication", "orderedDocuments")
def _ordered_documents(R, obj, sel):
    st, out = appkit.app_state(R), []
    for w in reversed(st.windows):
        controller = R.state.get(("window-controller", w), 0)
        doc = R.send(controller, "document") if controller and R.responds(controller, "document") else 0
        if doc and doc not in out:
            out.append(doc)
    R.ret(new_array(R, out))


@classmethod_("NSSharingService", "sharingServicesForItems:")
def _sharing_for(R, cls, sel):
    R.ret(new_array(R, []))


@method("NSMenu", "propertiesToUpdate")
def _properties_to_update(R, obj, sel):
    R.ret(0x3F)                                           # NSMenuProperty...: title, keys, image, all of it


@method("NSPasteboard", "canReadItemWithDataConformingToTypes:")
def _can_read_types(R, obj, sel):
    have = _items(R, R.send(obj, "types") or 0)
    for wanted in _items(R, R.x(2)):
        for kind in have:
            a, b = (R.send(R.host("UTType").addr, "typeWithIdentifier:", k) for k in (kind, wanted))
            if py_str(R, kind) == py_str(R, wanted) or a and b and R.send(a, "conformsToType:", b) & 0xFF:
                return R.ret(1)
    R.ret(0)


# ======================================================================= four-letter file types ('TEXT')

@libc("NSFileTypeForHFSTypeCode")
def _type_for_code(L):
    """'fldr' as a string AppKit takes for a file type: "'fldr'"."""
    code = (L.arg(0) & 0xFFFFFFFF).to_bytes(4, "big").decode("mac_roman")
    L.ret(new_string(L.m.objc, f"'{code}'"))


@libc("NSHFSTypeCodeFromFileType")
def _code_from_type(L):
    text = py_str(L.m.objc, L.arg(0)) if L.arg(0) else ""
    quoted = len(text) == 6 and text[0] == text[-1] == "'"
    L.ret(int.from_bytes(text[1:5].encode("mac_roman", "replace"), "big") if quoted else 0)


@libc("NSHFSTypeOfFile")
def _type_of_file(L):
    L.ret(new_string(L.m.objc, "''"))                     # files here have no such type
