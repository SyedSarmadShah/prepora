"""Secure image upload handling.

Every upload is verified with Pillow, size/dimension limited, restricted to JPEG/PNG/WEBP,
decoded and RE-ENCODED (strips EXIF/metadata and any polyglot payload), and stored under a
random server-generated filename. The client-supplied name is never used.
"""
import uuid
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image, UnidentifiedImageError
from rest_framework import serializers

MAX_BYTES = 2 * 1024 * 1024
MAX_SIDE = 4000
MAX_PIXELS = 16_000_000
_FORMATS = {"JPEG": ("jpg", "image/jpeg"), "PNG": ("png", "image/png"), "WEBP": ("webp", "image/webp")}


def process_image(uploaded):
    if uploaded.size > MAX_BYTES:
        raise ValueError(f"Image is too large (max {MAX_BYTES // (1024 * 1024)} MB).")
    try:
        img = Image.open(uploaded)  # lazy: reads the header only
        fmt = img.format
        if fmt not in _FORMATS:
            raise ValueError("Only JPEG, PNG or WEBP images are allowed.")
        if img.width > MAX_SIDE or img.height > MAX_SIDE or img.width * img.height > MAX_PIXELS:
            raise ValueError(f"Image dimensions are too large (max {MAX_SIDE}px per side).")
        img.load()
    except ValueError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError):
        raise ValueError("The file is not a valid image.")

    ext, mime = _FORMATS[fmt]
    buf = BytesIO()
    if fmt == "JPEG":
        img.convert("RGB").save(buf, "JPEG", quality=88, optimize=True)
    elif fmt == "PNG":
        img.save(buf, "PNG", optimize=True)
    else:
        img.save(buf, "WEBP", quality=88)
    return SimpleUploadedFile(f"{uuid.uuid4().hex}.{ext}", buf.getvalue(), content_type=mime)


class SecureImageField(serializers.FileField):
    """DRF field that validates and re-encodes uploaded images."""

    def to_internal_value(self, data):
        upload = super().to_internal_value(data)
        try:
            return process_image(upload)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc))


class ImageUploadSerializer(serializers.Serializer):
    image = SecureImageField()
