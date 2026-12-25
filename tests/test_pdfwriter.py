"""PDF files: read back by another reader."""

import io

import pytest

pytest.importorskip("PIL")
pypdf = pytest.importorskip("pypdf")


def _file():
    from maclayer.macrun.gui.image import _font
    from maclayer.macrun.pdfwriter import PdfFile

    f = _font(12.0, False)
    if not hasattr(f, "path") or not isinstance(f.path, str):
        pytest.skip("no TrueType font here")

    def fonts(size, face):
        f = _font(size, face)
        return f.path, lambda: open(f.path, "rb").read(), float(f.size), float(f.getmetrics()[0])
    return PdfFile(fonts, {"Title": "Größe"})


def _page(file, w=200, h=100):
    from maclayer.macrun.pdfwriter import PdfPainter

    return PdfPainter(file, w, h)


def test_text_stays_text():
    file = _file()
    for words in ("Hello, Grüße", "second page"):
        p = _page(file)
        p.push(10, 10, (0, 0, 150, 50))
        p.text(0, 0, words, 12.0, False, (0, 0, 0, 1))
        p.pop()
        p.link((10, 10, 50, 12), "https://example.com/a(b)")
        p.done()
    data = file.finish()
    doc = pypdf.PdfReader(io.BytesIO(data), strict=True)
    assert [page.extract_text().strip() for page in doc.pages] == ["Hello, Grüße", "second page"]
    assert doc.metadata.title == "Größe" and tuple(doc.pages[0].mediabox) == (0, 0, 200, 100)
    assert doc.pages[0]["/Annots"][0].get_object()["/A"]["/URI"] == "https://example.com/a%28b%29"
    assert len(data) < 60000                              # only the glyphs that occur


def test_where_things_are():
    pdfium = pytest.importorskip("pypdfium2")
    file = _file()
    p = _page(file)
    p.fill_rect((0, 0, 50, 20), (1, 0, 0, 1))                                             # at the top left
    p.fill_path([[(100, 50), (200, 50), (200, 100), (100, 100)]], (0, 0, 1, 0.5))         # half as strong
    p.save()
    p.clip_rect((0, 80, 10, 10))
    p.fill_rect((0, 60, 100, 40), (0, 1, 0, 1))
    p.restore()
    p.image((60, 0, 20, 20), 1, 2, bytes((255, 0, 255, 255, 0, 255, 255, 255)))
    p.stroke_path([([(0, 40), (50, 40)], False)], (0, 0, 0, 1), 4)
    p.done()
    im = pdfium.PdfDocument(file.finish())[0].render(scale=1).to_pil().convert("RGB")
    assert im.size == (200, 100)
    assert im.getpixel((25, 10)) == (255, 0, 0) and im.getpixel((25, 30)) == (255, 255, 255)
    assert all(abs(a - b) < 3 for a, b in zip(im.getpixel((150, 75)), (128, 128, 255)))
    assert im.getpixel((5, 85)) == (0, 255, 0) and im.getpixel((50, 85)) == (255, 255, 255)
    top, low = im.getpixel((70, 2)), im.getpixel((70, 17))
    assert top[1] < 60 and low[0] < 60                    # its first row is the upper one
    assert im.getpixel((25, 40)) == (0, 0, 0)


def test_pages_onto_paper():
    """What PDFKit prints: as large as fits, turned when they lie; or as they are."""
    from maclayer.macrun.appkit_print import _some, on_paper

    file = _file()
    for w, h in ((200, 100), (100, 200), (1000, 1000)):
        p = _page(file, w, h)
        p.text(10, 10, f"page {w}", 12.0, False, (0, 0, 0, 1))
        p.done()
    data = file.finish()
    doc = pypdf.PdfReader(io.BytesIO(on_paper(data, (595, 842), 1, True)))
    assert [tuple(p.mediabox[2:]) for p in doc.pages] == [(842, 595), (595, 842), (595, 842)]
    assert [p.extract_text().strip() for p in doc.pages] == ["page 200", "page 100", "page 1000"]
    assert len(pypdf.PdfReader(io.BytesIO(_some(data, 2, 3))).pages) == 2
