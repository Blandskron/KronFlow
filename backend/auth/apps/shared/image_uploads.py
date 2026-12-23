from pathlib import PurePosixPath
from urllib.parse import urlsplit
from uuid import uuid4

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
import pyvips
from rest_framework import serializers

# Select a decoder explicitly. Never auto-detect formats such as SVG or PDF.
IMAGE_LOADERS = {
    "image/jpeg": pyvips.Image.jpegload_buffer,
    "image/png": pyvips.Image.pngload_buffer,
    "image/webp": pyvips.Image.webpload_buffer,
}
MAX_IMAGE_BYTES = 3 * 1024 * 1024
# A 3 MB compressed file can still declare gigapixel dimensions (decompression bomb).
MAX_IMAGE_PIXELS = 25_000_000


def encode_uploaded_image(uploaded_file, *, max_size: tuple[int, int]) -> bytes:
    if uploaded_file.size > MAX_IMAGE_BYTES:
        raise serializers.ValidationError("La imagen no puede superar 3 MB.", code="IMAGE_TOO_LARGE")

    content_type = getattr(uploaded_file, "content_type", "")
    if content_type not in IMAGE_LOADERS:
        raise serializers.ValidationError("Formato no soportado. Usa JPG, PNG o WebP.", code="IMAGE_INVALID_TYPE")

    uploaded_file.seek(0)
    raw = uploaded_file.read(MAX_IMAGE_BYTES + 1)
    if len(raw) > MAX_IMAGE_BYTES:
        raise serializers.ValidationError("La imagen no puede superar 3 MB.", code="IMAGE_TOO_LARGE")

    try:
        # libvips reads the header lazily. Bound dimensions before decoding pixels.
        image = IMAGE_LOADERS[content_type](raw, access="sequential", fail_on="warning")
        if image.width * image.height > MAX_IMAGE_PIXELS:
            raise serializers.ValidationError("La imagen tiene dimensiones demasiado grandes.", code="IMAGE_TOO_LARGE")
        image = image.autorot().colourspace("srgb")
        scale = min(max_size[0] / image.width, max_size[1] / image.height)
        if scale < 1:
            image = image.resize(scale, kernel="lanczos3")
        output = image.webpsave_buffer(Q=86, effort=6, strip=True)
    except (pyvips.Error, ValueError, OverflowError):
        raise serializers.ValidationError("El archivo no es una imagen valida.", code="IMAGE_INVALID") from None

    return output


def save_uploaded_image(uploaded_file, *, folder: str, max_size: tuple[int, int]) -> str:
    output = encode_uploaded_image(uploaded_file, max_size=max_size)
    safe_folder = str(PurePosixPath(folder))
    path = f"{safe_folder}/{uuid4().hex}.webp"
    return default_storage.save(path, ContentFile(output))


def absolute_media_url(request, stored_path: str) -> str:
    return request.build_absolute_uri(default_storage.url(stored_path))


def current_media_url(url: str) -> str:
    """The database keeps the address used to upload the image. On one machine that changes with the
    port, so an image of this machine is always given from where it is served now."""
    parts = urlsplit(url or "")
    host = parts.hostname or ""
    if parts.path.startswith(settings.MEDIA_URL) and (host in ("localhost", "127.0.0.1") or host.endswith(".localhost")):
        return settings.PRODUCT_MEDIA_ORIGIN.rstrip("/") + parts.path
    return url
