"""Which fonts stand for the Mac's, and characters that a font lacks."""

import os

import pytest

pytest.importorskip("PIL")
from maclayer.macrun.fonts import Face                                                # noqa: E402
from maclayer.macrun.gui import fontchoice                                            # noqa: E402
from maclayer.macrun.gui.image import _font, _parts, _path                            # noqa: E402


def test_the_windows_font_for_a_face():
    assert fontchoice.on_windows(False)[0] == "Segoe UI"
    assert fontchoice.on_windows(Face("Menlo")) == ("Consolas", 1.095)
    assert fontchoice.file_on_windows(Face("Helvetica", True))[0] == "arialbd.ttf"
    assert fontchoice.file_on_windows(True)[0] == "segoeuib.ttf"


def test_texts_are_cut_only_where_a_character_is_missing():
    font = _font(14.0, False)
    assert [p for p, _f in _parts("plain text – é…", font)] == ["plain text – é…"]
    for text in ("\u2325\u2318Y", "a \U0001F600 b", "\u65e5\u672c\u8a9e text"):
        parts = _parts(text, font)
        assert "".join(p for p, _f in parts) == text
    assert fontchoice.pieces("\u2325", None) == [("\u2325", -1)]


@pytest.mark.skipif(os.name != "nt", reason="Windows' fonts")
def test_windows_has_the_signs_of_the_keys():
    font = _font(14.0, False)
    assert os.path.basename(_path(font)).lower() == "segoeui.ttf"
    parts = fontchoice.pieces("\u2325\u2318Y", _path(font))
    assert parts[-1] == ("Y", -1) and all(which >= 0 for _p, which in parts[:-1]), parts
