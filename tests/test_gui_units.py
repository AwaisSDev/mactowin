"""Small parts of the window drawing that need no program: who gets which pixels and how much room."""

import pytest

from maclayer.macrun.appkit_controls import segment_widths
from maclayer.macrun.autolayout import parse_visual_format
from maclayer.macrun.corelocation import Place, distance
from maclayer.macrun.gui.draw import bezel, pixels


def test_hairlines_stay_in_their_view():
    assert pixels(3.0, 1.0) == (3, 4)
    assert pixels(3.5, 0.5) == (3, 4)                     # the lower half of a view one point high
    assert pixels(3.0, 0.5) == (3, 4)
    assert pixels(2.4, 5.0) == (2, 7)


class Ruler:
    def text_width(self, text, font):
        return 10.0 * len(text)


def test_segments_share_their_room():
    def segs(*words, width=0):
        return [(w, None, width, False) for w in words]
    assert segment_widths(Ruler(), segs("aa", "bb"), None, 100) == [50, 50]
    wide = segment_widths(Ruler(), segs("a", "bbbbbbbb"), None, 128)               # "b..." needs more than its half
    assert wide == [29, 99] and sum(wide) == 128
    assert segment_widths(Ruler(), segs("a", "bbbbbbbb"), None, 128, equal=True) == [64, 64]
    assert segment_widths(Ruler(), segs("a", "b", width=30), None, 128) == [30, 30]


def test_visual_format_gaps():
    def gaps(text):
        return [(c.relation, c.constant, c.priority) for c in parse_visual_format(text, {"v": 5}, {})]
    assert gaps("H:|->=7-[v]-<=3@250-|") == [(1, 7.0, 1000), (-1, 3.0, 250.0)]
    assert gaps("H:|-(>=7)-[v]-3-|") == [(1, 7.0, 1000), (0, 3.0, 1000)]
    assert gaps("H:|-[v]|") == [(0, 20.0, 1000), (0, 0.0, 1000)]


def test_buttons_have_room_for_their_words():
    assert bezel((0, 0, 80, 32)) == (5, 4, 70, 22)
    x, y, w, h = bezel((0, 0, 80, 28))
    assert h == 22 and 0 <= y and y + h <= 28


def test_distances():
    berlin, paris = Place(52.52, 13.405), Place(48.8566, 2.3522)
    assert distance(berlin, paris) == pytest.approx(877_500, rel=0.01) and distance(paris, paris) == 0
