"""Public branding contains no secrets; only admins may persist safe images."""
import io
import struct
import zlib
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from PIL import Image, PngImagePlugin

import test_api as fixture
from core.branding import MAX_IMAGE_BYTES, sanitize_background, sanitize_image
from core.branding_limits import MAX_BACKGROUND_BYTES, MAX_LOGO_BYTES
from models.branding import BrandingConfiguration


def picture(format="PNG", size=(640, 360), **options):
    buffer = io.BytesIO()
    Image.new("RGB", size, "#1a334c").save(buffer, format=format, **options)
    return buffer.getvalue()


class BrandingTests(unittest.TestCase):
    setUpClass = classmethod(fixture.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(fixture.APIRegressionTests.tearDownClass.__func__)
    setUp = fixture.APIRegressionTests.setUp
    headers = fixture.APIRegressionTests.headers

    def upload(self, data=None, revision=1, username="admin"):
        return self.client.post(f"/api/v1/admin/branding/background?revision={revision}",
            headers=self.headers(username), files={"file": ("background.png", data or picture(), "image/png")})

    def test_public_defaults_exclude_other_configuration(self):
        value = self.client.get("/api/v1/branding").json()
        self.assertEqual(value["revision"], 1)
        self.assertFalse(value["drk_branding"])
        self.assertFalse(value["custom_background"])
        self.assertEqual(value["login_theme"], "dark")
        self.assertFalse(value["login_tint"])
        self.assertEqual(value["accent_color"], "#e60005")
        self.assertIsNone(value["logo_dark_url"])
        self.assertEqual(set(value), {"revision", "drk_branding", "custom_background", "background_url", "organization_name", "organization_line_1", "organization_line_2", "organization_line_3", "show_organization_name", "accent_color", "logo_light_url", "logo_dark_url", "limits", "login_theme", "login_tint"})
        self.assertEqual(self.client.get("/api/v1/admin/branding").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/branding/background/unknown").status_code, 404)

    def test_login_modes_are_validated_preserved_and_exported(self):
        url = '/api/v1/admin/branding'
        for theme in ['light', 'dark', 'system']:
            revision = self.client.get('/api/v1/branding').json()['revision']
            result = self.client.put(url, headers=self.headers('admin'), json={
                'revision': revision, 'drk_branding': True, 'login_theme': theme, 'login_tint': True})
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()['login_theme'], theme)
            css = self.client.get(url + '/keycloak.css', headers=self.headers('admin')).text
            self.assertIn('--drk-overlay:var(--drk-theme-overlay)', css)
            self.assertEqual('@media(prefers-color-scheme:dark)' in css, theme == 'system')
        revision = self.client.get('/api/v1/branding').json()['revision']
        invalid = self.client.put(url, headers=self.headers('admin'), json={
            'revision': revision, 'drk_branding': True, 'login_theme': 'url(evil)'})
        self.assertEqual(invalid.status_code, 422)
        result = self.client.put(url, headers=self.headers('admin'), json={'revision': revision, 'drk_branding': False})
        self.assertEqual(result.json()['login_theme'], 'system')
        self.assertTrue(result.json()['login_tint'])

    def test_admin_only_and_stale_revision(self):
        for user in ["member", "treasurer", "outsider"]:
            self.assertEqual(self.client.get("/api/v1/admin/branding", headers=self.headers(user)).status_code, 403)
            self.assertEqual(self.client.put("/api/v1/admin/branding", headers=self.headers(user),
                json={"revision": 1, "drk_branding": False}).status_code, 403)
            with patch("api.branding.sanitize_image") as decode:
                self.assertEqual(self.upload(username=user).status_code, 403)
                decode.assert_not_called()
            self.assertEqual(self.client.delete("/api/v1/admin/branding/background?revision=1", headers=self.headers(user)).status_code, 403)
        result = self.client.put("/api/v1/admin/branding", headers=self.headers("admin"),
            json={"revision": 1, "drk_branding": False})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertFalse(result.json()["drk_branding"])
        self.assertEqual(result.json()["revision"], 2)
        self.assertEqual(self.upload().status_code, 409)
        self.assertEqual(self.client.delete("/api/v1/admin/branding/background?revision=1", headers=self.headers("admin")).status_code, 409)
        self.assertEqual(self.client.put("/api/v1/admin/branding", headers=self.headers("admin"),
            json={"revision": 1, "drk_branding": True}).status_code, 409)
        self.assertFalse(self.client.get("/api/v1/branding").json()["drk_branding"])

    def test_keycloak_export_requires_admin_and_embeds_only_sanitized_raster(self):
        url = "/api/v1/admin/branding/keycloak.css"
        self.assertEqual(self.client.get(url).status_code, 401)
        self.assertEqual(self.client.get(url, headers=self.headers("treasurer")).status_code, 403)
        default = self.client.get(url, headers=self.headers("admin"))
        self.assertNotIn("data:image", default.text)
        self.assertEqual(default.headers["cache-control"], "no-store")
        self.client.put("/api/v1/admin/branding", headers=self.headers("admin"),
                        json={"revision": 1, "drk_branding": False})
        self.assertEqual(self.upload(picture() + b"unsafe-marker", revision=2).status_code, 200)
        result = self.client.get(url, headers=self.headers("admin"))
        self.assertEqual(result.status_code, 200)
        self.assertIn(".drk-logo { display:none!important; }", result.text)
        self.assertIn("data:image/webp;base64,", result.text)
        self.assertNotIn("unsafe-marker", result.text)
        self.assertNotIn("https:", result.text)
        self.assertIn('filename="appearance.css"', result.headers["content-disposition"])

    def test_uploaded_image_is_reencoded_public_and_resettable(self):
        metadata = PngImagePlugin.PngInfo(); metadata.add_text("GPS", "private-location-marker")
        uploaded = self.upload(picture(pnginfo=metadata) + b"<script>unsafe-marker</script>")
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        value = uploaded.json()
        self.assertTrue(value["custom_background"])
        result = self.client.get(value["background_url"])
        self.assertEqual(result.headers["content-type"], "image/webp")
        self.assertEqual(result.headers["x-content-type-options"], "nosniff")
        for marker in [b"private-location-marker", b"unsafe-marker"]:
            self.assertNotIn(marker, result.content)
        with Image.open(io.BytesIO(result.content)) as decoded:
            self.assertEqual(decoded.size, (640, 360))
            self.assertFalse(decoded.getexif())
        reset = self.client.delete("/api/v1/admin/branding/background?revision=2", headers=self.headers("admin"))
        self.assertEqual(reset.status_code, 200)
        self.assertFalse(reset.json()["custom_background"])
        self.assertEqual(self.client.get(value["background_url"]).status_code, 404)
        with fixture.database.SessionLocal() as db:
            self.assertIsNone(db.get(BrandingConfiguration, 1).background)

    def test_invalid_images_and_unknown_settings_leave_state_unchanged(self):
        for data in [b"<svg onload='alert(1)'/>", b"<html>test</html>", picture()[:30], picture("GIF")]:
            response = self.upload(data)
            self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.client.put("/api/v1/admin/branding", headers=self.headers("admin"),
            json={"revision": 1, "drk_branding": True, "background_url": "https://example.org/tracking"}).status_code, 422)
        self.assertEqual(self.client.get("/api/v1/branding").json()["revision"], 1)

    def test_permission_rechecked_after_decoding(self):
        def revoked(data):
            with fixture.database.SessionLocal() as db:
                db.get(fixture.User, 3).is_active = False
                db.commit()
            return sanitize_image(data)
        with patch("api.branding.sanitize_image", side_effect=revoked):
            self.assertEqual(self.upload().status_code, 403)
        self.assertFalse(self.client.get("/api/v1/branding").json()["custom_background"])

    def test_multipart_body_limit(self):
        response = self.client.post("/api/v1/admin/branding/background?revision=1",
            headers={**self.headers("admin"), "Content-Length": str(MAX_IMAGE_BYTES + 100_000)}, content=b"x")
        self.assertEqual(response.status_code, 413)

    def test_logos_are_independent_transparent_public_and_revision_guarded(self):
        source = io.BytesIO()
        Image.new("RGBA", (400, 150), (230, 0, 5, 128)).save(source, format="PNG")
        for mode, revision in (("light", 1), ("dark", 2)):
            result = self.client.post(f"/api/v1/admin/branding/logo/{mode}?revision={revision}",
                headers=self.headers("admin"), files={"file": ("logo.png", source.getvalue(), "image/png")})
            self.assertEqual(result.status_code, 200, result.text)
            public = self.client.get(result.json()[f"logo_{mode}_url"])
            self.assertEqual(public.headers["x-content-type-options"], "nosniff")
            with Image.open(io.BytesIO(public.content)) as image:
                self.assertEqual(image.getpixel((10, 10)), (230, 0, 5, 128))
        both = self.client.get("/api/v1/branding").json()
        self.assertTrue(both["logo_light_url"] and both["logo_dark_url"])
        self.assertEqual(self.client.delete("/api/v1/admin/branding/logo/dark?revision=1", headers=self.headers("admin")).status_code, 409)
        self.assertEqual(self.client.delete("/api/v1/admin/branding/logo/dark?revision=3", headers=self.headers("admin")).status_code, 200)
        self.assertEqual(self.client.get(both["logo_dark_url"]).status_code, 404)
        self.assertEqual(self.client.get(both["logo_light_url"]).status_code, 200)

    def test_custom_settings_validate_css_and_preserve_values_for_older_clients(self):
        for color in ("red", "#fff", "#123456; color:red", "url(https://example.org)", "#123456\n"):
            result = self.client.put("/api/v1/admin/branding", headers=self.headers("admin"),
                json={"revision": 1, "drk_branding": False, "accent_color": color})
            self.assertEqual(result.status_code, 422, result.text)
        for name in ("a\nb", "a\x00b", "a\u2028b"):
            self.assertEqual(self.client.put("/api/v1/admin/branding", headers=self.headers("admin"),
                json={"revision": 1, "drk_branding": False, "organization_name": name}).status_code, 422)
        result = self.client.put("/api/v1/admin/branding", headers=self.headers("admin"),
            json={"revision": 1, "drk_branding": False, "accent_color": "#AABBCC", "organization_name": "  Ortsverein  ", "show_organization_name": False})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["organization_name"], "Ortsverein")
        legacy = self.client.put("/api/v1/admin/branding", headers=self.headers("admin"), json={"revision": 2, "drk_branding": True})
        self.assertEqual(legacy.json()["accent_color"], "#aabbcc")
        self.assertFalse(legacy.json()["show_organization_name"])

    def test_sender_lines_persist_trim_clear_and_keep_plain_name_and_export_in_sync(self):
        url = "/api/v1/admin/branding"
        result = self.client.put(url, headers=self.headers("admin"), json={
            "revision": 1, "drk_branding": True, "organization_line_1": "  DRK-Ortsverein ",
            "organization_line_2": " Musterstadt e.V. ", "organization_line_3": " Bereitschaft "})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["organization_line_1"], "DRK-Ortsverein")
        self.assertEqual(result.json()["organization_name"], "DRK-Ortsverein Musterstadt e.V. Bereitschaft")
        self.assertEqual(self.client.get("/api/v1/branding").json(), result.json())
        css = self.client.get(url + "/keycloak.css", headers=self.headers("admin")).text
        self.assertIn('content:"DRK-Ortsverein Musterstadt e.V. Bereitschaft"', css)
        stale = self.client.put(url, headers=self.headers("admin"), json={
            "revision": 1, "drk_branding": True, "organization_line_1": "Stale"})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(self.client.put(url, headers=self.headers("treasurer"), json={
            "revision": 2, "drk_branding": True, "organization_line_2": "Andere Stadt"}).status_code, 403)
        partial = self.client.put(url, headers=self.headers("admin"), json={
            "revision": 2, "drk_branding": True, "organization_line_3": " "})
        self.assertEqual(partial.json()["organization_name"], "DRK-Ortsverein Musterstadt e.V.")
        self.assertEqual(partial.json()["organization_line_3"], "")
        toggle = self.client.put(url, headers=self.headers("admin"), json={
            "revision": 3, "drk_branding": False})
        self.assertEqual(toggle.json()["organization_line_2"], "Musterstadt e.V.")
        cleared = self.client.put(url, headers=self.headers("admin"), json={
            "revision": 4, "drk_branding": True, "organization_line_1": "", "organization_line_2": ""})
        self.assertEqual(cleared.json()["organization_name"], "")
        self.assertNotIn(".drk-organization::after", self.client.get(url + "/keycloak.css", headers=self.headers("admin")).text)

    def test_sender_lines_reject_line_breaks_and_bound_each_line(self):
        for number in (1, 2, 3):
            for name in ("a\nb", "a\rb", "a\x00b", "a\u2028b", "a" * 101):
                result = self.client.put("/api/v1/admin/branding", headers=self.headers("admin"),
                    json={"revision": 1, "drk_branding": True, f"organization_line_{number}": name})
                self.assertEqual(result.status_code, 422, result.text)
        self.assertEqual(self.client.get("/api/v1/branding").json()["revision"], 1)

    def test_legacy_name_update_and_explicit_lines_have_deterministic_precedence(self):
        url = "/api/v1/admin/branding"
        first = self.client.put(url, headers=self.headers("admin"), json={
            "revision": 1, "drk_branding": True, "organization_name": "Alter Name",
            "organization_line_1": "Verband", "organization_line_2": "Ort"})
        self.assertEqual(first.json()["organization_name"], "Verband Ort")
        legacy = self.client.put(url, headers=self.headers("admin"), json={
            "revision": 2, "drk_branding": True, "organization_name": "Neuer Name"})
        self.assertEqual(legacy.json()["organization_line_1"], "Neuer Name")
        self.assertEqual(legacy.json()["organization_line_2"], "")
        self.assertEqual(legacy.json()["organization_line_3"], "")

    def test_logo_writes_require_admin_before_decode_and_recheck_after(self):
        for mode in ("light", "dark"):
            with patch("api.branding.sanitize_image") as decode:
                result = self.client.post(f"/api/v1/admin/branding/logo/{mode}?revision=1", headers=self.headers("member"),
                    files={"file": ("logo.png", picture(), "image/png")})
                self.assertEqual(result.status_code, 403); decode.assert_not_called()
            self.assertEqual(self.client.delete(f"/api/v1/admin/branding/logo/{mode}?revision=1", headers=self.headers("treasurer")).status_code, 403)
        def revoked(data, kind):
            with fixture.database.SessionLocal() as db:
                db.get(fixture.User, 3).is_active = False; db.commit()
            return sanitize_image(data, kind)
        with patch("api.branding.sanitize_image", side_effect=revoked):
            result = self.client.post("/api/v1/admin/branding/logo/light?revision=1", headers=self.headers("admin"), files={"file": ("logo.png", picture(), "image/png")})
            self.assertEqual(result.status_code, 403)
        self.assertIsNone(self.client.get("/api/v1/branding").json()["logo_light_url"])

    def test_keycloak_exports_both_logos_and_escapes_organization_text(self):
        for mode, revision in (("light", 1), ("dark", 2)):
            self.client.post(f"/api/v1/admin/branding/logo/{mode}?revision={revision}", headers=self.headers("admin"),
                files={"file": ("logo.png", picture(), "image/png")})
        self.client.put("/api/v1/admin/branding", headers=self.headers("admin"), json={"revision": 3,
            "drk_branding": False, "login_theme": "system", "accent_color": "#ffff00", "organization_name": 'Verein "; body{display:none} /*'})
        result = self.client.get("/api/v1/admin/branding/keycloak.css", headers=self.headers("admin"))
        self.assertIn("prefers-color-scheme:dark", result.text)
        self.assertIn("color-scheme:light", result.text)
        self.assertIn("--drk-on-accent:#000000", result.text)
        self.assertIn('content:"Verein \\"; body', result.text)
        self.assertEqual(result.text.count("data:image/webp;base64,"), 2)


class ImageSanitizerTests(unittest.TestCase):
    def test_large_photos_are_resized_and_large_files_compressed(self):
        # Common 48 MP camera JPEG, and a file exceeding the previous 5 MiB cap.
        for data in (picture("JPEG", (8000, 6000)), picture() + b"x" * (6 * 1024 * 1024)):
            result = sanitize_image(data)
            self.assertLessEqual(len(result["content"]), MAX_BACKGROUND_BYTES)
            info = result["info"]
            self.assertLessEqual(max(info["width"], info["height"]), 2560)
            self.assertLessEqual(info["width"] * info["height"], 3686400)
        self.assertEqual(info["width"], 640)  # Never upscale an already small image.

    def test_hard_pixel_limit_uses_header_without_decoding_a_bomb(self):
        data = bytearray(picture())
        data[16:24] = struct.pack(">II", 10000, 10000)
        data[29:33] = struct.pack(">I", zlib.crc32(data[12:29]))
        with self.assertRaises(HTTPException):
            sanitize_image(bytes(data))

    def test_orientation_and_logo_output_budget(self):
        exif = Image.Exif(); exif[274] = 6
        image = sanitize_image(picture("JPEG", (600, 400), exif=exif))
        self.assertEqual((image["info"]["width"], image["info"]["height"]), (400, 600))
        result = sanitize_image(picture(size=(4000, 2000)), "logo")
        self.assertLessEqual(len(result["content"]), MAX_LOGO_BYTES)
        self.assertEqual((result["info"]["width"], result["info"]["height"]), (1024, 512))

    def test_detailed_photo_obeys_file_size_budget_without_discarding_image(self):
        output = io.BytesIO()
        Image.effect_noise((2560, 1440), 100).convert("RGB").save(output, format="PNG")
        result = sanitize_image(output.getvalue())
        self.assertLessEqual(len(result["content"]), MAX_BACKGROUND_BYTES)
        with Image.open(io.BytesIO(result["content"])) as image:
            self.assertGreater(image.width, 500)
            self.assertGreater(image.height, 300)
            self.assertTrue(result["info"]["compressed"])

    def test_decoder_timeout_does_not_leave_slot_locked(self):
        import subprocess
        with patch("core.branding.subprocess.run", side_effect=subprocess.TimeoutExpired("worker", 30)):
            with self.assertRaises(HTTPException) as error:
                sanitize_image(picture())
            self.assertEqual(error.exception.status_code, 422)
        self.assertTrue(sanitize_image(picture())["content"])
    def test_supported_rasters_and_bounded_output(self):
        for format in ["PNG", "JPEG", "WEBP"]:
            result = sanitize_background(picture(format, (3000, 1000)))
            with Image.open(io.BytesIO(result)) as decoded:
                self.assertEqual(decoded.format, "WEBP")
                self.assertEqual(decoded.width, 2560)

    def test_dimensions_animation_and_bytes_are_rejected(self):
        frames = io.BytesIO()
        Image.new("RGB", (640, 360), "red").save(frames, format="PNG", save_all=True,
            append_images=[Image.new("RGB", (640, 360), "blue")], duration=100, loop=0)
        for data in [picture(size=(10, 10)), frames.getvalue(), b"x" * (MAX_IMAGE_BYTES + 1)]:
            with self.subTest(length=len(data)), self.assertRaises(HTTPException):
                sanitize_background(data)

    def test_busy_decoder_rejects_without_waiting(self):
        with patch("core.branding._image_slots") as slots:
            slots.acquire.return_value = False
            with self.assertRaises(HTTPException) as raised:
                sanitize_background(picture())
            self.assertEqual(raised.exception.status_code, 503)
            slots.release.assert_not_called()
