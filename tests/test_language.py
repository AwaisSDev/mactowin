"""The user's language and country, from the environment and from Windows."""

import os

import pytest

from maclayer.macrun import language


@pytest.fixture(autouse=True)
def no_environment(monkeypatch):
    for var in ("LC_ALL", "LC_TIME", "LANG"):
        monkeypatch.delenv(var, raising=False)


@pytest.mark.parametrize("value,ident,folders", [
    ("de_AT.UTF-8", "de_AT", ["de-AT", "de_AT", "de", "German"]),
    ("zh_Hans_CN", "zh_Hans_CN", ["zh-Hans-CN", "zh_Hans_CN", "zh-Hans", "zh_Hans", "zh", "zh_CN"]),
    ("en_US@euro", "en_US", ["en-US", "en_US", "en", "English"]), ("nds", "nds", ["nds"])])
def test_from_the_environment(monkeypatch, value, ident, folders):
    monkeypatch.setenv("LANG", value)
    assert language.identifier() == ident
    assert language.languages() == [ident.replace("_", "-")]
    assert language.folders() == folders


def test_what_is_no_language(monkeypatch):
    monkeypatch.setenv("LANG", "C.UTF-8")
    assert "_" in language.identifier() and not language.identifier().startswith("C")


def test_from_windows(monkeypatch):
    monkeypatch.setattr(language.os, "name", "nt")
    monkeypatch.setattr(language, "_from_windows", lambda: (["en-GB", "fr-FR"], "FR"))
    assert language.identifier() == "en_FR"                  # (English texts, a French computer)
    assert language.languages() == ["en-GB", "fr-FR"]
    assert language.folders()[:4] == ["en-GB", "en_GB", "en", "English"] and "fr" in language.folders()
    monkeypatch.setattr(language, "_from_windows", lambda: (["zh-Hans-CN"], "CN"))
    assert language.identifier() == "zh_Hans_CN"
    monkeypatch.setattr(language, "_from_windows", lambda: ([], ""))
    assert language.identifier() == "en_US"


@pytest.mark.skipif(os.name != "nt", reason="asks Windows")
def test_what_this_windows_says():
    tags, country = language._from_windows()
    assert tags and all("-" in t or t.isalpha() for t in tags) and (not country or len(country) in (2, 3))
