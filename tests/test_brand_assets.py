"""Check that original, severity-neutral integration art ships locally."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
BRAND = ROOT / "custom_components" / "abcemergency" / "brand"
SIZES = {"icon.png": 256, "icon@2x.png": 512, "dark_icon.png": 256, "dark_icon@2x.png": 512}


def test_brand_icons_are_original_local_pngs() -> None:
    """Package icons, rather than the existing third-party ABC wordmarks."""
    for filename, size in SIZES.items():
        icon = BRAND / filename
        with Image.open(icon) as image:
            assert image.format == "PNG"
            assert image.size == (size, size)
            assert image.mode == "RGBA"
            assert image.getpixel((size // 2, size // 2))[3] == 255
        assert icon.read_bytes() not in {
            (ROOT / "images" / existing).read_bytes()
            for existing in ("icon.png", "icon@2x.png", "logo.png", "logo@2x.png")
        }


def test_release_zip_contains_brand_images() -> None:
    """Mirror the release workflow, which zips the integration directory."""
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for file in (ROOT / "custom_components" / "abcemergency").rglob("*"):
            if file.is_file():
                archive.write(file, file.relative_to(BRAND.parent))
    with ZipFile(BytesIO(output.getvalue())) as archive:
        for filename, size in SIZES.items():
            with Image.open(BytesIO(archive.read(f"brand/{filename}"))) as image:
                assert image.size == (size, size)
