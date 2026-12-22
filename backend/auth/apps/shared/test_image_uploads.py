from unittest.mock import patch

import pyvips
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from rest_framework import serializers

from .image_uploads import MAX_IMAGE_BYTES, save_uploaded_image


class UploadTests(SimpleTestCase):
    def upload(self, data, mime):
        upload = SimpleUploadedFile("image", data, content_type=mime)
        return save_uploaded_image(upload, folder="profiles/1", max_size=(64, 64))

    @patch("apps.shared.image_uploads.default_storage.save")
    def test_webp_conversion(self, save):
        for fmt in ("jpeg", "png", "webp"):
            with self.subTest(fmt=fmt):
                image = pyvips.Image.black(128, 32, bands=3)
                if fmt != "jpeg":
                    image = image.bandjoin(128)
                self.upload(image.write_to_buffer("." + fmt), "image/" + fmt)
                path, file = save.call_args.args
                self.assertTrue(path.endswith(".webp"))
                result = pyvips.Image.webpload_buffer(file.read())
                self.assertEqual((result.width, result.height), (64, 16))
                self.assertEqual(result.bands, 3 if fmt == "jpeg" else 4)

    @patch("apps.shared.image_uploads.default_storage.save")
    def test_orientation_without_upscaling(self, save):
        image = pyvips.Image.black(30, 12, bands=3).copy()
        image.set_type(pyvips.GValue.gint_type, "orientation", 6)
        self.upload(image.jpegsave_buffer(), "image/jpeg")
        result = pyvips.Image.webpload_buffer(save.call_args.args[1].read())
        self.assertEqual((result.width, result.height), (12, 30))
        self.assertFalse(result.get_typeof("exif-data"))

    @patch("apps.shared.image_uploads.default_storage.save")
    def test_invalid_images_are_never_saved(self, save):
        for data, mime in (
            (b"", "image/jpeg"),
            (b"bad data", "image/webp"),
            (b"<svg/>", "image/png"),
            (b"bad data", "image/svg+xml"),
            (b"x" * (MAX_IMAGE_BYTES + 1), "image/png"),
            (pyvips.Image.black(12, 12).pngsave_buffer(), "image/jpeg"),
        ):
            with self.assertRaises(serializers.ValidationError):
                self.upload(data, mime)
        save.assert_not_called()
