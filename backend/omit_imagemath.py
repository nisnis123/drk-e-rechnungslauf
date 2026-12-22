"""Build step for CVE-2026-137940. Remove with the Pillow 13.0.0 audit exception."""
from importlib import invalidate_caches
from importlib.util import find_spec
from pathlib import Path


def main():
    import PIL

    if PIL.__version__ != "13.0.0":
        raise SystemExit("Review the ImageMath mitigation before changing Pillow.")

    # Keep Pillow for branding, letterheads and OCR. Remove the unused API,
    # its cached bytecode and the native extension in the installation layer.
    package = Path(PIL.__file__).parent
    (package / "ImageMath.py").unlink()
    for pattern in ("__pycache__/ImageMath.*.pyc", "_imagingmath.*"):
        for path in package.glob(pattern):
            path.unlink()

    invalidate_caches()
    if any(find_spec(name) is not None for name in ("PIL.ImageMath", "PIL._imagingmath")):
        raise SystemExit("Pillow ImageMath is still importable.")

    from PIL import Image, ImageDraw, ImageOps  # noqa: F401


if __name__ == "__main__":
    main()
