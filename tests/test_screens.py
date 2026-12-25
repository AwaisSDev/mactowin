"""Screens: from Windows' coordinates to a Mac's, and which one a window is on."""

import pytest

from mactowin.macrun import screens


@pytest.fixture
def two(monkeypatch):
    """The first with a taskbar below; a smaller one to its left, higher up."""
    found = screens.from_corner([
        (False, (-1280, -200, 0, 824), (-1280, -200, 0, 824), "DISPLAY2"),
        (True, (0, 0, 1920, 1080), (0, 0, 1920, 1040), "DISPLAY1")])
    monkeypatch.setattr(screens, "_known", found)
    return found


def test_upwards_from_the_corner(two):
    first, second = two
    assert first.frame == (0, 0, 1920, 1080) and first.free == (0, 40, 1920, 1040)       # the taskbar is at the bottom
    assert second.frame == (-1280, 256, 1280, 1024) and second.number == 2


def test_which_screen(two):
    first, second = two
    assert screens.of_rect((100, 100, 300, 300)) is first
    assert screens.of_rect((-200, 300, 300, 300)) is second            # most of it is there
    assert screens.of_rect((-900, 5000, 10, 10)) is second             # on neither: the nearest


def test_windows_stay_within_reach(two):
    first, _second = two
    assert screens.kept_on((10, 900, 400, 300), first) == (10, 780, 400, 300)            # not above the screen
    assert screens.kept_on((10, 100, 400, 3000), first) == (10, 40, 400, 1040)           # not taller
    assert screens.kept_on((10, 100, 400, 300), first) == (10, 100, 400, 300)


def test_screens_asked_for(monkeypatch):
    monkeypatch.setenv("MACTOWIN_SCREEN", "1920x1080/40,1280x1024+1920+0")
    a, b = screens._wanted()
    assert a.free == (0, 40, 1920, 1040) and b.frame == (1920, 0, 1280, 1024)
