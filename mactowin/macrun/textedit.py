"""Editing text the way AppKit's text views do: a selection and the standard commands (moveLeft:,
deleteWordBackward:, ...). Text fields and text views share this; both hold ordinary Python strings,
and positions are character indexes (callers convert to and from UTF-16 at the API)."""

from __future__ import annotations

from typing import Optional, Tuple


def u16_index(text: str, index: int) -> int:
    """A character index as the UTF-16 index the program sees."""
    return index if text.isascii() else index + sum(1 for c in text[:index] if c > "\uffff")


def char_index(text: str, units: int) -> int:
    """The character index of a UTF-16 index."""
    if text.isascii() or units <= 0:
        return max(0, min(units, len(text)))
    seen = 0
    for i, c in enumerate(text):
        if seen >= units:
            return i
        seen += 2 if c > "\uffff" else 1
    return len(text)


def _word(c: str) -> bool:
    return c.isalnum() or c == "_" or c == "'"


def word_left(text: str, pos: int) -> int:
    while pos > 0 and not _word(text[pos - 1]):
        pos -= 1
    while pos > 0 and _word(text[pos - 1]):
        pos -= 1
    return pos


def word_right(text: str, pos: int) -> int:
    n = len(text)
    while pos < n and not _word(text[pos]):
        pos += 1
    while pos < n and _word(text[pos]):
        pos += 1
    return pos


def word_at(text: str, pos: int) -> Tuple[int, int]:
    """What a double click selects: the word there, or the one character."""
    pos = min(pos, max(0, len(text) - 1))
    if not text:
        return 0, 0
    if not _word(text[pos]):
        return pos, pos + 1
    a = b = pos
    while a > 0 and _word(text[a - 1]):
        a -= 1
    while b < len(text) and _word(text[b]):
        b += 1
    return a, b


def paragraph(text: str, start: int, end: int) -> Tuple[int, int]:
    """The paragraphs touching [start, end], with the last one's newline."""
    a = text.rfind("\n", 0, start) + 1
    b = text.find("\n", max(start, end - 1) if end > start else end)
    return a, len(text) if b < 0 else b + 1


_joiners = "\u200d\ufe0f\ufe0e"


def _step_left(text: str, pos: int) -> int:
    pos -= 1
    while pos > 0 and _attached(text, pos):
        pos -= 1
    return max(pos, 0)


def _step_right(text: str, pos: int) -> int:
    pos += 1
    while pos < len(text) and _attached(text, pos):
        pos += 1
    return min(pos, len(text))


def _attached(text: str, pos: int) -> bool:
    import unicodedata

    c = text[pos]
    if c.isascii():
        return c == "\n" and text[pos - 1] == "\r"
    return bool(unicodedata.combining(c)) or c in _joiners or text[pos - 1] == "\u200d" or \
        "\U0001f3fb" <= c <= "\U0001f3ff"


class Editor:
    """A selection in some text. Subclasses say where the text lives (replace) and how it is laid out."""

    def __init__(self):
        self.anchor = self.head = 0          # the selection runs from anchor to head, where the caret is
        self.column: Optional[float] = None  # the x position up and down keep to
        self.killed = ""                     # what deleteToEndOfParagraph: took, for yank:

    # ---------------------------------------------------------------- for subclasses
    @property
    def text(self) -> str:
        raise NotImplementedError

    def replace(self, start: int, end: int, new: str) -> bool:
        """Change the text and put the caret after new. False: the change was refused."""
        raise NotImplementedError

    def line_range(self, pos: int) -> Tuple[int, int]:
        """The line (as laid out) around pos, without its newline."""
        a, b = paragraph(self.text, pos, pos)
        return a, b - 1 if b > a and self.text[b - 1] == "\n" else b

    def vertical(self, pos: int, lines: int) -> int:
        """The position some lines below (or above) pos."""
        start, _end = self.line_range(pos)
        if self.column is None:
            self.column = pos - start
        for _ in range(abs(lines)):
            a, b = self.line_range(pos)
            if lines < 0:
                if a == 0:
                    return 0
                a, b = self.line_range(a - 1)
            else:
                if b >= len(self.text):
                    return len(self.text)
                a, b = self.line_range(b + 1)
            pos = min(b, a + int(self.column))
        return pos

    def page_lines(self) -> int:
        return 20

    def selection_changed(self) -> None:
        pass

    def beep(self) -> None:
        pass

    # ---------------------------------------------------------------- selection
    @property
    def start(self) -> int:
        return min(self.anchor, self.head)

    @property
    def end(self) -> int:
        return max(self.anchor, self.head)

    def select(self, start: int, end: Optional[int] = None) -> None:
        n = len(self.text)
        end = start if end is None else end
        new = max(0, min(start, n)), max(0, min(end, n))
        self.column = None
        if new != (self.anchor, self.head):
            self.anchor, self.head = new
            self.selection_changed()

    def _go(self, pos: int, extend: bool, keep_column: bool = False) -> None:
        column = self.column
        self.select(self.anchor if extend else pos, pos)
        if keep_column:
            self.column = column

    def insert(self, new: str) -> bool:
        return self.replace(self.start, self.end, new)

    def _delete(self, a: int, b: int, keep: bool = False) -> None:
        if self.start != self.end:
            a, b = self.start, self.end
        if a == b:
            return self.beep()
        if keep:
            self.killed = self.text[a:b]
        self.replace(a, b, "")

    # ---------------------------------------------------------------- commands
    def perform(self, command: str) -> bool:
        """Do one of the standard commands (a selector's name). False: not an editing command."""
        extend = command.endswith("AndModifySelection:")
        name = command[:-len("AndModifySelection:")] if extend else command.rstrip(":")
        text, head = self.text, self.head
        moves = {
            "moveForward": "moveRight", "moveBackward": "moveLeft", "moveWordForward": "moveWordRight",
            "moveWordBackward": "moveWordLeft", "moveToLeftEndOfLine": "moveToBeginningOfLine",
            "moveToRightEndOfLine": "moveToEndOfLine", "moveParagraphForward": "moveToEndOfParagraph",
            "moveParagraphBackward": "moveToBeginningOfParagraph"}
        name = moves.get(name, name)
        if name in ("moveLeft", "moveRight"):
            left = name == "moveLeft"
            if not extend and self.start != self.end:
                self._go(self.start if left else self.end, False)
            elif 0 < head if left else head < len(text):
                self._go(_step_left(text, head) if left else _step_right(text, head), extend)
        elif name in ("moveUp", "moveDown", "pageUp", "pageDown"):
            n = self.page_lines() if name.startswith("page") else 1
            self._go(self.vertical(head, -n if name.endswith("Up") else n), extend, keep_column=True)
        elif name == "moveWordLeft":
            self._go(word_left(text, head), extend)
        elif name == "moveWordRight":
            self._go(word_right(text, head), extend)
        elif name == "moveToBeginningOfLine":
            self._go(self.line_range(head)[0], extend)
        elif name == "moveToEndOfLine":
            self._go(self.line_range(head)[1], extend)
        elif name in ("moveToBeginningOfParagraph", "moveToEndOfParagraph"):
            a, b = Editor.line_range(self, head)
            self._go(a if "Beginning" in name else b, extend)
        elif name == "moveToBeginningOfDocument":
            self._go(0, extend)
        elif name == "moveToEndOfDocument":
            self._go(len(text), extend)
        elif name == "selectAll":
            self.select(0, len(text))
        elif name == "selectWord":
            self.select(*word_at(text, head))
        elif name == "selectLine":
            a, b = self.line_range(head)
            self.select(a, min(len(text), b + 1))
        elif name == "selectParagraph":
            self.select(*paragraph(text, self.start, self.end))
        elif name in ("deleteBackward", "deleteBackwardByDecomposingPreviousCharacter"):
            self._delete(_step_left(text, head) if head else 0, head)
        elif name == "deleteForward":
            self._delete(head, _step_right(text, head) if head < len(text) else head)
        elif name == "deleteWordBackward":
            self._delete(word_left(text, head), head)
        elif name == "deleteWordForward":
            self._delete(head, word_right(text, head))
        elif name == "deleteToBeginningOfLine":
            a = self.line_range(head)[0]
            self._delete(a if a < head else max(0, head - 1), head)
        elif name == "deleteToEndOfLine":
            self._delete(head, self.line_range(head)[1], keep=True)
        elif name == "deleteToBeginningOfParagraph":
            self._delete(Editor.line_range(self, head)[0], head, keep=True)
        elif name == "deleteToEndOfParagraph":
            b = Editor.line_range(self, head)[1]
            self._delete(head, b if b > head else min(len(text), head + 1), keep=True)
        elif name == "yank":
            self.insert(self.killed)
        elif name in ("insertNewline", "insertNewlineIgnoringFieldEditor", "insertParagraphSeparator"):
            self.insert("\n")
        elif name == "insertLineBreak":
            self.insert("\u2028")
        elif name in ("insertTab", "insertTabIgnoringFieldEditor"):
            self.insert("\t")
        elif name == "transpose":
            i = min(head, len(text) - 1) if head and head == len(text) else head
            if 0 < i < len(text):
                self.replace(i - 1, i + 1, text[i] + text[i - 1])
        elif name in ("uppercaseWord", "lowercaseWord", "capitalizeWord"):
            a, b = (self.start, self.end) if self.start != self.end else word_at(text, head)
            part = text[a:b]
            self.replace(a, b, part.upper() if name[0] == "u" else part.lower() if name[0] == "l" else part.title())
        else:
            return False
        return True


COMMANDS = [f"{m}{s}" for m in (
    "moveLeft", "moveRight", "moveUp", "moveDown", "pageUp", "pageDown", "moveForward", "moveBackward",
    "moveWordLeft", "moveWordRight", "moveWordForward", "moveWordBackward", "moveToBeginningOfLine",
    "moveToEndOfLine", "moveToLeftEndOfLine", "moveToRightEndOfLine", "moveToBeginningOfParagraph",
    "moveToEndOfParagraph", "moveParagraphForward", "moveParagraphBackward", "moveToBeginningOfDocument",
    "moveToEndOfDocument") for s in (":", "AndModifySelection:")] + [
    "selectAll:", "selectWord:", "selectLine:", "selectParagraph:", "deleteBackward:", "deleteForward:",
    "deleteBackwardByDecomposingPreviousCharacter:", "deleteWordBackward:", "deleteWordForward:",
    "deleteToBeginningOfLine:", "deleteToEndOfLine:", "deleteToBeginningOfParagraph:", "deleteToEndOfParagraph:",
    "yank:", "insertNewline:", "insertNewlineIgnoringFieldEditor:", "insertParagraphSeparator:",
    "insertLineBreak:", "insertTab:", "insertTabIgnoringFieldEditor:", "transpose:", "uppercaseWord:",
    "lowercaseWord:", "capitalizeWord:"]
