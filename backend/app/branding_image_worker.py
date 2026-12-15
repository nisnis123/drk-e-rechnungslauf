"""Decode one raster with finite memory, CPU, output and wall time (parent)."""
import base64
import io
import json
import math
import resource
import sys
import warnings


def optimize(data, kind):
    from PIL import Image, ImageOps
    from core.branding_limits import (MAX_IMAGE_BYTES, MAX_IMAGE_PIXELS, MAX_IMAGE_EDGE,
        MAX_BACKGROUND_BYTES, MAX_LOGO_BYTES, MAX_BACKGROUND_EDGE, MAX_BACKGROUND_PIXELS)
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Bitte ein Bild mit höchstens 32 MiB auswählen.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(data)) as source:
            if source.format not in {"JPEG", "PNG", "WEBP"}:
                raise ValueError("Bitte ein JPEG-, PNG- oder WebP-Bild auswählen.")
            width, height = source.size
            if width * height > MAX_IMAGE_PIXELS or max(width, height) > MAX_IMAGE_EDGE:
                raise ValueError("Das Original überschreitet die Sicherheitsgrenze von 64 Megapixeln oder 20.000 Pixeln je Seite. Bitte zuvor verkleinern.")
            if getattr(source, "n_frames", 1) != 1:
                raise ValueError("Bitte ein unbewegtes Bild ohne Animation auswählen.")
            if kind == "background" and (min(width, height) < 180 or max(width, height) < 320):
                raise ValueError("Das Hintergrundbild muss mindestens 320 × 180 Pixel groß sein.")
            if kind == "logo" and min(width, height) < 8:
                raise ValueError("Das Logo muss auf beiden Seiten mindestens 8 Pixel groß sein.")
            # thumbnail asks the JPEG decoder for reduced decoding before load.
            # Rotate after reduction to avoid a second full-size allocation.
            source.thumbnail((MAX_BACKGROUND_EDGE, MAX_BACKGROUND_EDGE) if kind == "background" else (1024, 1024), Image.Resampling.LANCZOS)
            oriented = ImageOps.exif_transpose(source)
            if kind == "background":
                factor = min(1, math.sqrt(MAX_BACKGROUND_PIXELS / (oriented.width * oriented.height)))
                oriented.thumbnail((max(1, int(oriented.width * factor)), max(1, int(oriented.height * factor))), Image.Resampling.LANCZOS)
            else:
                oriented.thumbnail((1024, 512), Image.Resampling.LANCZOS)
            # New pixels discard EXIF/GPS, ICC, comments and trailing payloads.
            rgba = oriented.convert("RGBA")
            clean = Image.new("RGB" if kind == "background" else "RGBA", rgba.size,
                              "#16272f" if kind == "background" else (0, 0, 0, 0))
            if kind == "background":
                clean.paste(rgba, mask=rgba.getchannel("A"))
            else:
                clean.paste(rgba)
            limit = MAX_BACKGROUND_BYTES if kind == "background" else MAX_LOGO_BYTES
            while True:
                for quality in ([85, 75, 65] if kind == "background" else [100]):
                    output = io.BytesIO()
                    clean.save(output, format="WEBP", quality=quality, lossless=kind == "logo", method=4)
                    content = output.getvalue()
                    if len(content) <= limit:
                        return content, {"input_bytes": len(data), "output_bytes": len(content),
                            "original_width": width, "original_height": height,
                            "width": clean.width, "height": clean.height,
                            "resized": sorted(clean.size) != sorted((width, height)),
                            "compressed": len(content) < len(data)}
                clean = clean.resize((max(1, int(clean.width * .8)), max(1, int(clean.height * .8))), Image.Resampling.LANCZOS)


def main():
    resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_CPU, (25, 25))
    resource.setrlimit(resource.RLIMIT_FSIZE, (2 * 1024 * 1024, 2 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    from core.branding_limits import MAX_IMAGE_BYTES
    try:
        kind = sys.argv[1]
        if kind not in {"background", "logo"}:
            raise ValueError("Ungültige Bildart.")
        content, info = optimize(sys.stdin.buffer.read(MAX_IMAGE_BYTES + 1), kind)
        result = {"ok": True, "content": base64.b64encode(content).decode("ascii"), "info": info}
    except ValueError as exc:
        message = str(exc)
        safe = message if message.startswith(("Bitte ", "Das Original ", "Das Hintergrundbild ", "Das Logo ", "Ungültige Bildart")) else "Das Bild ist beschädigt oder hat ein nicht unterstütztes Format."
        result = {"ok": False, "error": safe}
    except Exception:
        result = {"ok": False, "error": "Das Bild ist beschädigt oder überschreitet die sicheren Verarbeitungsgrenzen."}
    sys.stdout.write(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
