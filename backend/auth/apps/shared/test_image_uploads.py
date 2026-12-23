from unittest.mock import patch

import pyvips
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from rest_framework import serializers

from .image_uploads import MAX_IMAGE_BYTES, current_media_url, save_uploaded_image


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


@override_settings(MEDIA_URL="/media/", PRODUCT_MEDIA_ORIGIN="https://crm.kronflow.localhost:8443")
class MediaAddressTests(SimpleTestCase):
    def test_an_image_of_this_machine_follows_the_current_entry(self):
        now = "https://crm.kronflow.localhost:8443/media/profiles/1/a.webp"
        for old in ("http://localhost:8000", "http://127.0.0.1:18000", "https://crm.kronflow.localhost:9443"):
            self.assertEqual(current_media_url(old + "/media/profiles/1/a.webp"), now)

    def test_any_other_address_is_left_alone(self):
        for url in ("", "https://cdn.example.test/media/a.webp", "http://localhost:8000/other/a.webp", "https://notlocalhost/media/a.webp"):
            self.assertEqual(current_media_url(url), url)
