"""Compare grid screenshots from qualify.cjs. Requires Pillow."""
import json
import sys
from pathlib import Path

from PIL import Image, ImageChops


def main():
    directory = Path(sys.argv[1])
    result = {}
    for engine in ("chromium", "webkit"):
        result[engine] = {}
        for renderer in ("a1", "a2", "b"):
            try:
                with Image.open(directory / f"{engine}-{renderer}-off.png") as a:
                    with Image.open(directory / f"{engine}-{renderer}-on.png") as b:
                        if a.size != b.size:
                            raise ValueError("different dimensions")
                        diff = ImageChops.difference(a.convert("RGB"), b.convert("RGB"))
                        pixels = diff.get_flattened_data() if hasattr(diff, "get_flattened_data") else diff.getdata()
                        result[engine][renderer] = {
                            "changed_pixels_over_8": sum(max(pixel) > 8 for pixel in pixels),
                            "total_pixels": a.width * a.height,
                        }
            except (OSError, ValueError):
                result[engine][renderer] = {"failure": "missing_or_incompatible_images"}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
