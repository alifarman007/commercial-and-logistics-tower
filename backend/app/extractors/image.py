"""Pictures: photos, scans, faxes and screenshots. The AI model reads them; this module prepares them.

Every page comes out upright, in sRGB, on white, with square pixels and within the size limits of the
model, whatever the camera, scanner or fax machine wrote.
"""

import errno
import io
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from itertools import count
from math import ceil, sqrt
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms, ImageOps
from pillow_heif import register_heif_opener

from app.core.errors import ExtractionError
from app.extractors.base import ExtractContext, ImageFile, PageProblem, PageResult
from app.schemas.layout import PageLayout

register_heif_opener()

# Pillow also reads formats that run other programs or have never been hardened; they stay off.
_FORMATS = ("PNG", "JPEG", "WEBP", "GIF", "BMP", "TIFF", "HEIF", "AVIF", "JPEG2000")

_MAX_PIXELS = 250_000_000
_MAX_SIDE = 8000
_PATCH = 32
_MAX_PATCHES = 10_000

_MIN_DPI, _MAX_DPI = 72, 1200
_MIN_INCHES, _MAX_INCHES = 1, 60
_DEFAULT_DPI = 72
_LARGEST_SHEET_INCHES = 17
_LONG_SIDE_UNITS = 842
_UNITS_PER_PIXEL = 0.75

_TIFF_SUBFILE_TYPE = 254
_TIFF_PHOTOMETRIC = 262
_TIFF_COLOUR_PROFILE = 34675
_ORIENTATION = 274
_TURNED_SIDEWAYS = (5, 6, 7, 8)


def extract(ctx: ExtractContext) -> Iterator[PageResult]:
    """Yield one page per picture; only TIFF files (scans and faxes) have more than one."""
    with _open(ctx.source) as image:
        frames = _page_frames(image)
        if len(frames) > ctx.max_pages:
            raise ExtractionError(
                "too_many_pages", f"The file has {len(frames)} pages; the limit is {ctx.max_pages}."
            )
        readable = False
        damaged: list[PageResult] = []
        for number, frame in enumerate(frames, start=1):
            try:
                page = _extract_page(ctx, image, frame, number, len(frames))
            except ExtractionError as error:
                if error.code != "damaged_file":
                    raise
                page = _damaged_page(number, len(frames))
                if not readable:
                    damaged.append(page)
                    continue
            if not readable:
                readable = True
                yield from damaged
            yield page
        if not readable:
            raise _damaged()


def _damaged() -> ExtractionError:
    return ExtractionError("damaged_file", "The picture is damaged or incomplete and cannot be read.")


@contextmanager
def _guard() -> Iterator[None]:
    """Translate Pillow's failures, and apply our own size limit while Pillow works.

    Pillow only warns at its limit and fails at twice that; here the limit is a limit. Its global
    setting is put back afterwards, so the protection of other code does not change.
    """
    previous = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = _MAX_PIXELS
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            yield
    except (Image.DecompressionBombWarning, Image.DecompressionBombError):
        raise ExtractionError(
            "image_too_large", f"The picture has more than {_MAX_PIXELS // 1_000_000} megapixels."
        ) from None
    except (ExtractionError, MemoryError):
        raise
    except Exception as error:  # decoders of damaged data raise almost anything
        # Errors with a number, such as a full disk, come from the system and not from the picture.
        if isinstance(error, OSError) and error.errno not in (None, errno.EINVAL):
            raise
        raise _damaged() from error
    finally:
        Image.MAX_IMAGE_PIXELS = previous


def _open(path: Path) -> Image.Image:
    with _guard():
        return Image.open(path, formats=_FORMATS)


def _page_frames(image: Image.Image) -> list[int]:
    """Indexes of the frames that are pages. Animations count as their first frame."""
    if image.format != "TIFF":
        return [0]
    with _guard():
        frames: list[int] = []
        for index in count():
            try:
                image.seek(index)
            except EOFError:
                break
            except Exception:
                # The end of the file is lost. It counts as one damaged page after the good ones.
                if not frames:
                    raise
                frames.append(index)
                break
            # Bit 0 marks a thumbnail of another page, bit 2 a transparency mask.
            if not image.tag_v2.get(_TIFF_SUBFILE_TYPE, 0) & 0b101:
                frames.append(index)
        return frames or [0]


def _extract_page(ctx: ExtractContext, image: Image.Image, frame: int, number: int, total: int) -> PageResult:
    with _guard():
        if image.format == "TIFF":
            image.seek(frame)
        dpi = _read_dpi(image)
        full_width, full_height, picture = _load_upright(image)
        width, height = _page_size(full_width, full_height, dpi)
        picture = _resize(picture, _picture_size(full_width, full_height, width / height))
        file = _save(picture, ctx.work_dir, number, is_jpeg=image.format in ("JPEG", "MPO"))
    return PageResult(
        layout=PageLayout(page_number=number, width=width, height=height),
        total_pages=total,
        needs_vision=True,
        vision_reason="image",
        image=file,
    )


def _damaged_page(number: int, total: int) -> PageResult:
    layout = PageLayout(
        page_number=number,
        width=595,
        height=842,
    )
    problem = PageProblem(code="damaged_page", message="This page of the file is damaged and cannot be read.")
    return PageResult(layout=layout, total_pages=total, error=problem)


# --- Geometry -------------------------------------------------------------------------------------


def _load_upright(image: Image.Image) -> tuple[int, int, Image.Image]:
    """Decode the picture, turn it upright and convert its colours. Returns its full size as well."""
    orientation = _orientation(image)
    width, height = image.size
    if width * height > _MAX_PIXELS:
        raise Image.DecompressionBombError
    # A JPEG can be decoded at a fraction of its size. Twice what is needed loses nothing visible and
    # saves most of the memory for the 100 megapixel photos of current phones.
    target = _picture_size(width, height, width / height)
    image.draft(None, (target[0] * 2, target[1] * 2))
    image.load()
    # Pillow turns TIFF pictures itself while loading, and gives their upright size from the start.
    if image.format == "TIFF" or orientation == 1:
        return width, height, _to_rgb(image)
    if orientation in _TURNED_SIDEWAYS:
        width, height = height, width
    return width, height, _to_rgb(ImageOps.exif_transpose(image))


def _orientation(image: Image.Image) -> int:
    """EXIF orientation. Broken EXIF data is common and no reason to refuse a good picture."""
    try:
        return image.getexif().get(_ORIENTATION, 1)
    except Exception:
        return 1


def _read_dpi(image: Image.Image) -> tuple[float, float] | None:
    """Horizontal and vertical resolution of the upright picture, when the file states one."""
    dpi = image.info.get("dpi")
    if not dpi:
        return None
    horizontal, vertical = float(dpi[0]), float(dpi[1])
    return (vertical, horizontal) if _orientation(image) in _TURNED_SIDEWAYS else (horizontal, vertical)


def _page_size(width: int, height: int, dpi: tuple[float, float] | None) -> tuple[float, float]:
    """Page size in units of 1/72 inch: the real paper size when known, else a comfortable one."""
    if dpi and all(_MIN_DPI <= value <= _MAX_DPI for value in dpi):
        inches = width / dpi[0], height / dpi[1]
        # 72 is also what cameras write when they mean "unknown"; no phone photo is a metre wide.
        is_placeholder = round(dpi[0]) == _DEFAULT_DPI and max(inches) > _LARGEST_SHEET_INCHES
        if min(inches) >= _MIN_INCHES and max(inches) <= _MAX_INCHES and not is_placeholder:
            return inches[0] * 72, inches[1] * 72
    factor = min(_UNITS_PER_PIXEL, _LONG_SIDE_UNITS / max(width, height))
    return max(width * factor, 1), max(height * factor, 1)


def _picture_size(width: int, height: int, aspect: float) -> tuple[int, int]:
    """Largest size within the limits of the model, with the proportions of the page.

    Faxes have pixels up to twice as tall as wide; the model has to see letters in their real shape.
    """
    ideal_width, ideal_height = float(width), float(height)
    if abs(aspect * height / width - 1) > 0.02:
        ideal_width = max(ideal_width, height * aspect)
        ideal_height = ideal_width / aspect
    scale = min(
        1,
        _MAX_SIDE / ideal_width,
        _MAX_SIDE / ideal_height,
        sqrt(_MAX_PATCHES * _PATCH**2 / (ideal_width * ideal_height)),
    )
    while True:
        size = max(1, round(ideal_width * scale)), max(1, round(ideal_height * scale))
        if ceil(size[0] / _PATCH) * ceil(size[1] / _PATCH) <= _MAX_PATCHES and max(size) <= _MAX_SIDE:
            return size
        scale *= 0.998


def _resize(picture: Image.Image, size: tuple[int, int]) -> Image.Image:
    return picture if picture.size == size else picture.resize(size, Image.Resampling.LANCZOS)


# --- Colour ---------------------------------------------------------------------------------------


def _to_rgb(image: Image.Image) -> Image.Image:
    """Convert any kind of picture to what a person sees on screen: sRGB on white paper."""
    # In "info" a TIFF page without a profile still shows the one of the page before it.
    profile = (
        image.tag_v2.get(_TIFF_COLOUR_PROFILE) if image.format == "TIFF" else image.info.get("icc_profile")
    )
    if image.mode.startswith(("I", "F")):
        image = _to_8_bit(image)
    alpha = None
    if image.has_transparency_data:
        image = image.convert("RGBA")
        alpha = image.getchannel("A")
        image = image.convert("RGB")
    elif image.mode in ("1", "P", "PA"):
        image = image.convert("RGB")
    image = _apply_profile(image, profile)
    if alpha is None:
        return image
    page = Image.new("RGB", image.size, "white")
    page.paste(image, mask=alpha)
    return page


def _to_8_bit(image: Image.Image) -> Image.Image:
    """Scale high-depth grey to 0..255. Pillow's own conversion would cut everything above 255."""
    raw = np.asarray(image)
    values = raw.astype(np.float32)
    values = np.nan_to_num(values, nan=0, posinf=0, neginf=0)
    top = float(values.max(initial=0))
    if image.mode == "F" and top <= 1:
        full_scale = 1.0
    else:
        # Files state 8, 12 or 16 bits in different places; the largest value settles it.
        full_scale = next((limit for limit in (255, 4095, 65535) if top <= limit), top)
    values = np.clip(values / full_scale, 0, 1) * 255
    if image.format == "TIFF" and image.tag_v2.get(_TIFF_PHOTOMETRIC) == 0:
        values = 255 - values  # "white is zero", which Pillow only honours up to 8 bits
    if "transparency" in image.info:
        values[raw == image.info["transparency"]] = 255  # one grey level is transparent: white paper
    return Image.fromarray(np.rint(values).astype(np.uint8))


def _apply_profile(image: Image.Image, profile: bytes | None) -> Image.Image:
    """Convert to sRGB through the embedded colour profile, or plainly when it is missing or broken."""
    if image.mode == "LAB":
        source = ImageCms.createProfile("LAB")
    elif profile:
        source = io.BytesIO(profile)
    else:
        return image.convert("RGB")
    try:
        converted = ImageCms.profileToProfile(image, source, ImageCms.createProfile("sRGB"), outputMode="RGB")
    except (ImageCms.PyCMSError, OSError, ValueError, TypeError):
        return image.convert("RGB")
    return converted


# --- Output ---------------------------------------------------------------------------------------


def _save(picture: Image.Image, work_dir: Path, number: int, *, is_jpeg: bool) -> ImageFile:
    """Write the page picture: JPEG for photos and scans, lossless PNG for screenshots and faxes."""
    is_flat = not is_jpeg and _is_flat(picture)
    relative = f"pages/page-{number:04d}.{'png' if is_flat else 'jpg'}"
    path = work_dir / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    if is_flat:
        picture.save(path, "PNG")
    else:
        picture.save(path, "JPEG", quality=92, subsampling=0)
    return ImageFile(
        path=relative,
        mime_type="image/png" if is_flat else "image/jpeg",
        width=picture.width,
        height=picture.height,
    )


def _is_flat(picture: Image.Image) -> bool:
    """Drawn rather than photographed: most pixels equal their neighbour exactly, without noise."""
    pixels = np.asarray(picture)[:: max(1, picture.height // 400)]
    return bool(pixels.shape[1] < 2 or (pixels[:, 1:] == pixels[:, :-1]).all(axis=2).mean() > 0.75)
