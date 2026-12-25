"""Avatars and logos. Every picture is decoded and written again as WebP: nothing uploaded is served."""

import re
import secrets

import pyvips
from sqlalchemy import delete, select

from app.public_models.product_media import ProductMedia
from app.services.company_store import Refused

MAX_BYTES = 3 * 1024 * 1024
# A small compressed file can still declare gigapixels.
MAX_PIXELS = 25_000_000
SIZES = {"avatar": 512, "logo": 800}
# The decoder is chosen here, never guessed: libvips can also read SVG or PDF.
LOADERS = {
    "image/jpeg": pyvips.Image.jpegload_buffer,
    "image/png": pyvips.Image.pngload_buffer,
    "image/webp": pyvips.Image.webpload_buffer,
}
NAME = re.compile(r"([0-9a-f]{32})\.webp")


def encode(raw, content_type, kind):
    if len(raw) > MAX_BYTES:
        raise Refused(413, "IMAGE_TOO_LARGE", "La imagen no puede superar 3 MB.")
    if content_type not in LOADERS:
        raise Refused(415, "IMAGE_TYPE", "Formato no admitido. Usa JPG, PNG o WebP.")
    try:
        # Reading the header is lazy: the size is known before decoding the pixels.
        image = LOADERS[content_type](raw, access="sequential", fail_on="warning")
        if image.width * image.height > MAX_PIXELS:
            raise Refused(413, "IMAGE_TOO_LARGE", "La imagen tiene dimensiones demasiado grandes.")
        image = image.autorot().colourspace("srgb")
        scale = min(SIZES[kind] / image.width, SIZES[kind] / image.height)
        if scale < 1:
            image = image.resize(scale, kernel="lanczos3")
        return image.webpsave_buffer(Q=86, effort=4, strip=True)
    except (pyvips.Error, ValueError, OverflowError):
        raise Refused(422, "IMAGE_INVALID", "El archivo no es una imagen válida.") from None


def address(db, kind, owner_id):
    found = db.scalar(select(ProductMedia.id).where(ProductMedia.kind == kind, ProductMedia.owner_id == owner_id))
    return f"/media/{found}.webp" if found else ""


def replace(db, kind, owner_id, content=None):
    """The new address, or empty when the picture is removed. The previous address stops working."""
    db.execute(delete(ProductMedia).where(ProductMedia.kind == kind, ProductMedia.owner_id == owner_id))
    if not content:
        return ""
    name = secrets.token_hex(16)
    db.add(ProductMedia(id=name, kind=kind, owner_id=owner_id, content=content))
    db.flush()
    return f"/media/{name}.webp"


def read(db, name):
    found = NAME.fullmatch(name)
    return db.scalar(select(ProductMedia.content).where(ProductMedia.id == found[1])) if found else None
