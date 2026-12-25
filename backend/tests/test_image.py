"""Preparing pictures for the AI model."""

import errno
import warnings
from math import ceil

import numpy as np
import pytest
from PIL import Image, ImageCms

from app.core.errors import ExtractionError
from app.extractors import image as image_module
from app.extractors.base import ExtractContext
from app.extractors.image import _picture_size, extract


def _pages(tmp_path, source, **options):
    return list(extract(ExtractContext(source=source, work_dir=tmp_path / "work", **options)))


def _result(tmp_path, page) -> Image.Image:
    picture = Image.open(tmp_path / "work" / page.image.path)
    assert picture.size == (page.image.width, page.image.height)
    assert picture.mode == "RGB"
    return picture


def _noise(width: int, height: int) -> Image.Image:
    return Image.fromarray(np.random.default_rng(1).integers(0, 256, (height, width, 3), dtype=np.uint8))


def test_scan_keeps_its_paper_size(tmp_path):
    Image.new("RGB", (1654, 2339), "white").save(tmp_path / "scan.png", dpi=(200, 200))
    [page] = _pages(tmp_path, tmp_path / "scan.png")
    assert page.layout.width == pytest.approx(595.4, abs=0.2)
    assert page.layout.height == pytest.approx(842, abs=0.2)
    assert (page.needs_vision, page.vision_reason, page.layout.elements) == (True, "image", [])
    assert page.image.path == "pages/page-0001.png"
    assert (page.image.width, page.image.height) == (1654, 2339)


@pytest.mark.parametrize(("dpi", "size"), [(None, (842, 631.5)), (72, (842, 631.5)), (5, (842, 631.5))])
def test_photo_without_a_real_resolution_gets_a_comfortable_size(tmp_path, dpi, size):
    options = {"dpi": (dpi, dpi)} if dpi else {}
    _noise(2000, 1500).save(tmp_path / "photo.jpg", **options)
    [page] = _pages(tmp_path, tmp_path / "photo.jpg")
    assert (page.layout.width, page.layout.height) == size
    assert page.image.mime_type == "image/jpeg"


@pytest.mark.parametrize("format_name", ["JPEG", "PNG", "TIFF", "WEBP", "AVIF", "HEIF"])
def test_exif_orientation_is_applied_once(tmp_path, format_name):
    upright = Image.new("RGB", (400, 200), "white")
    upright.paste("red", (0, 0, 100, 200))  # red on the left
    exif = Image.Exif()
    exif[274] = 6  # turn 90 degrees clockwise to view
    stored = upright.transpose(Image.Transpose.ROTATE_90)
    stored.save(tmp_path / "x", format_name, exif=exif.tobytes(), dpi=(150, 100))
    [page] = _pages(tmp_path, tmp_path / "x")
    picture = _result(tmp_path, page)
    assert picture.width > picture.height
    red, _, blue = picture.getpixel((20, picture.height // 2))
    assert red > 200 and blue < 60
    assert min(picture.getpixel((picture.width - 20, picture.height // 2))) > 240


def _grey16(mode_values: np.ndarray) -> Image.Image:
    return Image.fromarray(mode_values.astype(np.uint16))


def test_every_colour_mode_becomes_correct_rgb(tmp_path):
    half = np.full((64, 64), 32768)
    half[0, 0] = 65535
    palette = Image.new("P", (64, 64), 0)
    palette.putpalette([0, 0, 0, 0, 0, 255])
    palette.info["transparency"] = 0
    palette.paste(1, (32, 0, 64, 64))
    cases = {
        "bilevel.png": (Image.new("1", (64, 64), 1), (255, 255, 255)),
        "palette.png": (palette, (255, 255, 255)),
        "la.png": (Image.new("LA", (64, 64), (0, 128)), (127, 127, 127)),
        "rgba.png": (Image.new("RGBA", (64, 64), (255, 0, 0, 0)), (255, 255, 255)),
        "grey16.png": (_grey16(half), (128, 128, 128)),
        "grey16.tiff": (_grey16(half), (128, 128, 128)),
        "float.tiff": (Image.new("F", (64, 64), 0.5), (128, 128, 128)),
        "cmyk.tiff": (Image.new("CMYK", (64, 64), (0, 255, 255, 0)), (255, 0, 0)),
        "cmyk.jpg": (Image.new("CMYK", (64, 64), (0, 255, 255, 0)), (255, 0, 0)),
    }
    for name, (picture, expected) in cases.items():
        picture.save(tmp_path / name)
        [page] = _pages(tmp_path, tmp_path / name)
        got = _result(tmp_path, page).getpixel((10, 32))
        assert got == pytest.approx(expected, abs=3), name


def test_transparent_level_of_16_bit_grey_becomes_white(tmp_path):
    values = np.zeros((40, 40))
    values[20:] = 65535
    values[:, 20:] = 30000
    _grey16(values).save(tmp_path / "x.png", transparency=0)
    [page] = _pages(tmp_path, tmp_path / "x.png")
    picture = _result(tmp_path, page)
    assert picture.getpixel((5, 5)) == (255, 255, 255)
    assert picture.getpixel((30, 5)) == (117, 117, 117)


def test_white_is_zero_16_bit_fax(tmp_path):
    _grey16(np.array([[0, 65535]] * 40).repeat(20, axis=1)).save(tmp_path / "x.tiff", tiffinfo={262: 0})
    [page] = _pages(tmp_path, tmp_path / "x.tiff")
    picture = _result(tmp_path, page)
    assert picture.getpixel((2, 20)) == (255, 255, 255)
    assert picture.getpixel((37, 20)) == (0, 0, 0)


def test_colour_profile_is_converted_and_a_broken_one_ignored(tmp_path):
    xyz_like = ImageCms.ImageCmsProfile(ImageCms.createProfile("LAB")).tobytes()
    for profile in (b"not a profile", xyz_like):
        Image.new("RGB", (64, 64), (10, 200, 30)).save(tmp_path / "x.png", icc_profile=profile)
        [page] = _pages(tmp_path, tmp_path / "x.png")
        assert _result(tmp_path, page).getpixel((5, 5)) == (10, 200, 30)


def test_colour_profile_of_one_page_does_not_change_the_next(tmp_path, monkeypatch):
    used = []
    monkeypatch.setattr(
        image_module, "_apply_profile", lambda image, profile: used.append(profile) or image.convert("RGB")
    )
    tagged, plain = (Image.new("RGB", (64, 64), "red") for _ in range(2))
    tagged.encoderinfo = {"tiffinfo": {34675: b"profile"}}
    plain.encoderinfo = {"tiffinfo": {}}
    tagged.save(tmp_path / "x.tiff", save_all=True, append_images=[plain], tiffinfo={34675: b"profile"})
    assert len(_pages(tmp_path, tmp_path / "x.tiff")) == 2
    assert used == [b"profile", None]


def test_fax_pages_get_square_pixels_and_thumbnails_are_skipped(tmp_path):
    pages = [Image.new("1", (1728, 1100), 1) for _ in range(3)]
    pages[1].encoderinfo = {"tiffinfo": {254: 1}}
    pages[0].save(
        tmp_path / "fax.tiff", save_all=True, append_images=pages[1:], dpi=(204, 98), compression="group4"
    )
    result = _pages(tmp_path, tmp_path / "fax.tiff")
    assert len(result) == 2
    assert result[0].total_pages == 2
    page = result[0]
    assert page.layout.width == pytest.approx(1728 / 204 * 72, abs=0.1)
    assert page.layout.height == pytest.approx(1100 / 98 * 72, abs=0.1)
    ratio = page.image.width / page.image.height
    assert ratio == pytest.approx(page.layout.width / page.layout.height, rel=0.002)
    with pytest.raises(ExtractionError) as error:
        _pages(tmp_path, tmp_path / "fax.tiff", max_pages=1)
    assert error.value.code == "too_many_pages"


def test_animation_is_one_page(tmp_path):
    frames = [Image.new("RGB", (80, 80), colour) for colour in ("red", "blue")]
    for name in ("x.gif", "x.webp", "x.png"):
        frames[0].save(tmp_path / name, save_all=True, append_images=frames[1:])
        [page] = _pages(tmp_path, tmp_path / name)
        assert _result(tmp_path, page).getpixel((5, 5))[0] > 240, name


@pytest.mark.parametrize(
    "size", [(3200, 3200), (3201, 3199), (12240, 16320), (60, 30000), (5000, 2047), (1, 1)]
)
def test_picture_fits_the_model(size):
    width, height = _picture_size(*size, size[0] / size[1])
    patches = ceil(width / 32) * ceil(height / 32)
    assert patches <= 10_000 and max(width, height) <= 8000
    if max(size) <= 8000 and ceil(size[0] / 32) * ceil(size[1] / 32) <= 10_000:
        assert (width, height) == size
    elif max(width, height) < 7900:
        assert patches > 9_700  # no resolution is given away


def test_large_photo_is_reduced(tmp_path):
    _noise(1200, 900).resize((6000, 4500)).save(tmp_path / "x.jpg")
    [page] = _pages(tmp_path, tmp_path / "x.jpg")
    assert page.image.width / page.image.height == pytest.approx(4 / 3, rel=0.001)
    assert ceil(page.image.width / 32) * ceil(page.image.height / 32) <= 10_000
    assert (page.layout.width, page.layout.height) == (842, 631.5)


def test_damaged_and_oversized_pictures(tmp_path, monkeypatch):
    path = tmp_path / "x.jpg"
    _noise(300, 300).save(path)
    path.write_bytes(path.read_bytes()[:20_000])
    with pytest.raises(ExtractionError) as error:
        _pages(tmp_path, path)
    assert error.value.code == "damaged_file"

    limit = Image.MAX_IMAGE_PIXELS
    monkeypatch.setattr(image_module, "_MAX_PIXELS", 10_000)
    for name in ("big.png", "big.tiff"):
        Image.new("L", (101, 100)).save(tmp_path / name)
        with warnings.catch_warnings(), pytest.raises(ExtractionError) as error:
            warnings.simplefilter("error")
            _pages(tmp_path, tmp_path / name)
        assert error.value.code == "image_too_large"
    assert limit == Image.MAX_IMAGE_PIXELS


def test_one_damaged_page_does_not_lose_the_others(tmp_path):
    path = tmp_path / "x.tiff"
    pages = [_noise(200, 200), Image.new("RGB", (200, 200), "white")]
    pages[0].save(path, save_all=True, append_images=pages[1:], compression="tiff_lzw")
    with Image.open(path) as picture:
        offset = picture.tag_v2[273][0]
    data = bytearray(path.read_bytes())
    data[offset : offset + 400] = b"\xff" * 400
    path.write_bytes(data)
    first, second = _pages(tmp_path, path)
    assert (first.error.code, first.needs_vision, first.image) == ("damaged_page", False, None)
    assert second.needs_vision and second.layout.page_number == 2 and second.error is None


def test_full_disk_is_not_blamed_on_the_picture(tmp_path, monkeypatch):
    def full(*_, **__):
        raise OSError(errno.ENOSPC, "No space left on device")

    _noise(200, 200).save(tmp_path / "x.tiff")
    monkeypatch.setattr(image_module, "_save", full)
    with pytest.raises(OSError, match="No space left"):
        _pages(tmp_path, tmp_path / "x.tiff")


def test_pages_before_a_cut_are_kept(tmp_path):
    path = tmp_path / "x.tiff"
    pages = [_noise(100, 100) for _ in range(3)]
    pages[0].save(path, save_all=True, append_images=pages[1:])
    path.write_bytes(path.read_bytes()[:45_000])  # each page takes 30 KB
    first, *lost = _pages(tmp_path, path)
    assert first.needs_vision and first.error is None
    assert len(lost) == 2 and all(page.error and page.image is None for page in lost)
