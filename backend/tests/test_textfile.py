"""Plain text laid out on paper."""

import pytest

from app.core.errors import ExtractionError
from app.extractors.base import ExtractContext
from app.extractors.textfile import decode_text, extract


def _pages(tmp_path, data: bytes, **options):
    source = tmp_path / "source.txt"
    source.write_bytes(data)
    return list(extract(ExtractContext(source=source, work_dir=tmp_path, **options)))


@pytest.mark.parametrize(
    ("text", "encoding"),
    [
        ("চালান", "utf-8"),
        ("চালান", "utf-8-sig"),
        ("চালান", "utf-16"),
        ("Invoice No,Qty\nTotal: 1.200,50 €,30\n", "cp1252"),
        ("Société Générale – façade, déjà reçu", "cp1252"),
        ("Invoice\nرقم الفاتورة: 1042 شركة الشحن", "cp1256"),
        ("发票号码:1042 上海国际物流有限公司", "gb18030"),
    ],
)
def test_decoding(text, encoding):
    assert decode_text(text.encode(encoding)) == text


def test_lines_are_placed_on_a_character_grid(tmp_path):
    [page] = _pages(tmp_path, "Item\tQty\r\n\r\n    上海 5\n".encode())
    layout = page.layout
    assert not page.needs_vision and page.image is None
    assert (layout.width, layout.height) == (595.28, 841.89)
    first, second = layout.elements
    assert first.text == "Item    Qty"
    assert first.bbox.width == pytest.approx(11 * 5.4)
    assert second.text == "上海 5"
    assert second.bbox.width == pytest.approx(6 * 5.4)  # wide characters take two cells
    assert second.bbox.x - first.bbox.x == pytest.approx(4 * 5.4)
    assert second.bbox.y - first.bbox.y == pytest.approx(2 * 11.25)
    assert layout.text == "Item    Qty\n\n    上海 5"


def test_long_lines_wrap_without_losing_characters(tmp_path):
    words = " ".join(f"word{n}" for n in range(60))
    unbroken = "0123456789" * 30
    [page] = _pages(tmp_path, f"{words}\n{unbroken}".encode())
    texts = [element.text for element in page.layout.elements]
    split = next(i for i, text in enumerate(texts) if text.startswith("0123"))
    assert " ".join(texts[:split]) == words
    assert "".join(texts[split:]) == unbroken
    assert all(e.bbox.x + e.bbox.width <= 595.28 - 36 for e in page.layout.elements)


def test_pages(tmp_path):
    pages = _pages(tmp_path, b"first\n\fsecond\n" + b"line\n" * 100 + b"\f")
    assert [p.layout.page_number for p in pages] == [1, 2, 3]
    assert {p.total_pages for p in pages} == {3}
    assert pages[1].layout.elements[0].text == "second"
    assert all(e.bbox.y + e.bbox.height <= 841.89 - 36 for p in pages for e in p.layout.elements)
    with pytest.raises(ExtractionError) as error:
        _pages(tmp_path, b"a\fb\fc", max_pages=2)
    assert error.value.code == "too_many_pages"


@pytest.mark.parametrize(
    ("text", "encoding"),
    [
        ("提单号 ABC123 收货人 张三", "gb18030"),
        ("装箱单", "gb18030"),
        ("\xa0\xa0Price\xa0\xa0\xa045 €\n——————\nGröße", "cp1252"),
    ],
)
def test_decoding_of_short_labels_and_filled_lines(text, encoding):
    assert decode_text(text.encode(encoding)) == text


def test_a_few_broken_bytes_do_not_change_the_encoding():
    text = "চালান নম্বর ১০৪২\n" * 20
    data = text.encode()
    assert decode_text(data + b"\xff" + data) == f"{text}\ufffd{text}"
    assert decode_text(data[:-2]).startswith(text[:-2])  # cut off inside the last letter
    assert decode_text(data[1:]).endswith(text[1:])


def test_form_feeds_around_the_text_are_not_empty_pages(tmp_path):
    for data in (b"\fone\ftwo", b"one\ftwo\f\r\n", b"one\ftwo\f\x1a"):
        pages = _pages(tmp_path, data)
        assert [page.layout.text for page in pages] == ["one", "two"], data
    assert len(_pages(tmp_path, b"\n")) == 1


def test_other_line_breaks_separate_words(tmp_path):
    [page] = _pages(tmp_path, "Shipper\vConsignee\u2028Notify".encode())
    assert [element.text for element in page.layout.elements] == ["Shipper", "Consignee", "Notify"]
