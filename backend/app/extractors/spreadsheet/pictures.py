"""Stores embedded pictures as files a browser can show."""

import io
import warnings
from pathlib import Path
from uuid import uuid4

from PIL import Image

from app.extractors.base import AssetFile

_BROWSER_FORMATS = {"PNG": ("png", "image/png"), "JPEG": ("jpg", "image/jpeg"), "GIF": ("gif", "image/gif")}
_MAX_PIXELS = 80_000_000
_MAX_SIDE = 4000
Crop = tuple[float, float, float, float]


def store_picture(data: bytes, crop: Crop, work_dir: Path) -> AssetFile | None:
    """Write a picture below ``work_dir``. Returns None when it cannot be decoded.

    The original bytes are kept when a browser can show them, so nothing is lost by recompression.
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with Image.open(io.BytesIO(data)) as image:
                if image.width * image.height > _MAX_PIXELS:
                    return None
                image.load()
                kind = _BROWSER_FORMATS.get(image.format or "")
                if kind and not any(crop) and image.mode != "CMYK":
                    extension, mime = kind
                    size = image.size
                else:
                    data, size = _as_png(image, crop)
                    extension, mime = _BROWSER_FORMATS["PNG"]
    except Exception:  # Pillow raises many kinds of errors on damaged or hostile pictures
        return None
    identifier = uuid4().hex
    path = f"assets/{identifier}.{extension}"
    (work_dir / "assets").mkdir(parents=True, exist_ok=True)
    (work_dir / path).write_bytes(data)
    return AssetFile(id=identifier, path=path, mime_type=mime, width=size[0], height=size[1])


def _as_png(image: Image.Image, crop: Crop) -> tuple[bytes, tuple[int, int]]:
    if any(crop):
        left, top, right, bottom = crop
        width, height = image.size
        image = image.crop(
            (
                round(left * width),
                round(top * height),
                max(round((1 - right) * width), round(left * width) + 1),
                max(round((1 - bottom) * height), round(top * height) + 1),
            )
        )
    if image.mode not in ("L", "LA", "RGB", "RGBA"):
        transparent = image.mode in ("P", "PA") and "transparency" in image.info
        image = image.convert("RGBA" if transparent or image.mode == "PA" else "RGB")
    image.thumbnail((_MAX_SIDE, _MAX_SIDE))
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue(), image.size
