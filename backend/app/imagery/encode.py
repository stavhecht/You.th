"""Encoding and cropping, for generated images and a reviewer's own."""

from __future__ import annotations

import io
from collections.abc import Sequence
from typing import Any

from app.imagery.base import ImageError, RenderedImage

#: WebP, at a quality that is visually indistinguishable from the PNG the
#: provider returns and roughly a tenth the size. It matters twice: these files
#: are served from our own origin on every feed render, and ``store_image``
#: caps a file at ``media_max_bytes``. ``method=6`` is the slowest, smallest
#: encoder setting — worth it here because encoding happens once and the result
#: is content-addressed forever.
WEBP_QUALITY = 82
WEBP_METHOD = 6
WEBP_CONTENT_TYPE = "image/webp"

#: A render whose brightest pixel is under this (of 255) is blank. The two all-black
#: ones of 40 peaked at 2, the darkest real picture at 127 (2026-12-25).
BLACK_PEAK = 10

#: How many times a reviewer's picture may be enlarged to fill a frame.
MAX_UPSCALE = 2


def encode_webp(image: Any) -> tuple[bytes, int, int]:
    """PIL image -> (webp bytes, width, height). Runs off the event loop.

    Dimensions are read off the decoded image rather than echoed from the
    request, so a provider that rounded to its own grid is caught rather than
    believed.
    """
    from PIL import Image

    if not isinstance(image, Image.Image):
        raise ImageError(f"expected an image from the provider, got {type(image).__name__}")

    # WebP has no alpha problem, but a P- or LA-mode image encodes poorly and a
    # CMYK one not at all. RGB is what every one of these renders is anyway.
    prepared = image if image.mode == "RGB" else image.convert("RGB")

    buffer = io.BytesIO()
    try:
        prepared.save(buffer, format="WEBP", quality=WEBP_QUALITY, method=WEBP_METHOD)
    except Exception as exc:
        raise ImageError(f"could not encode the render as WebP: {exc}") from exc
    return buffer.getvalue(), prepared.width, prepared.height


def is_black(image: Any) -> bool:
    """Whether a provider answered with an all-black frame, which it calls a success."""
    return bool(image.convert("L").getextrema()[1] < BLACK_PEAK)


def fit_upload(data: bytes, sizes: Sequence[tuple[int, int]]) -> list[RenderedImage]:
    """A reviewer's own picture, centre-cropped and scaled to each size, as WebP.

    Turned upright first: a phone stores a portrait photo sideways with a rotation
    tag. A see-through background becomes white, where dropping the transparency
    alone turns it black. Re-encoding also drops the file's metadata, GPS included.

    Raises:
        ImageError: the bytes do not decode as a picture, or it would have to be
            enlarged more than ``MAX_UPSCALE`` times, which shows as blur.
    """
    from PIL import Image, ImageOps

    try:
        with Image.open(io.BytesIO(data)) as source:
            upright = ImageOps.exif_transpose(source)
            if upright.has_transparency_data:
                cutout = upright.convert("RGBA")
                upright = Image.new("RGBA", cutout.size, "white")
                upright.alpha_composite(cutout)
            opaque = upright.convert("RGB")
    except Exception as exc:
        raise ImageError(f"could not read the picture: {exc}") from exc
    least_width = max(width for width, _ in sizes) // MAX_UPSCALE
    least_height = max(height for _, height in sizes) // MAX_UPSCALE
    if opaque.width < least_width or opaque.height < least_height:
        raise ImageError(
            f"This picture is {opaque.width}x{opaque.height} pixels. "
            f"Use one that is at least {least_width}x{least_height}."
        )
    fitted = [ImageOps.fit(opaque, size, Image.Resampling.LANCZOS) for size in sizes]
    frames = []
    for image in fitted:
        encoded, width, height = encode_webp(image)
        frames.append(RenderedImage(encoded, WEBP_CONTENT_TYPE, width, height, seed=0))
    return frames
