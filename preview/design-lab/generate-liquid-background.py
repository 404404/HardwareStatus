"""Generate the original Liquid Glass preview background using only Pillow."""
from math import exp, sin, pi
from pathlib import Path
from random import Random

from PIL import Image


def generate():
    width, height = 1920, 1200
    rng = Random(3305)
    columns = []
    for i in range(width):
        x = i / (width - 1)
        columns.append((x, 0.94 - 0.73 * x + 0.10 * sin(3.7 * x + 0.4),
                        1.20 - 0.73 * x + 0.10 * sin(4.1 * x + 1.6)))
    pixels = bytearray()
    for j in range(height):
        y = j / (height - 1)
        for x, ridge, lower in columns:
            # Broad fields and a pair of curved, softly lit bands.
            cyan = exp(-((x - 0.13) / 0.27) ** 2 - ((y - 0.70) / 0.34) ** 2)
            violet = exp(-((x - 0.68) / 0.43) ** 2 - ((y - 0.48) / 0.42) ** 2)
            blue = exp(-((x - 0.88) / 0.48) ** 2 - ((y - 0.07) / 0.30) ** 2)
            d = y - ridge
            e = y - lower
            band = exp(-(d / 0.115) ** 2)
            rim = exp(-(d / 0.009) ** 2) * (0.42 + 0.58 * sin(pi * x) ** 2)
            echo = exp(-(e / 0.085) ** 2)
            grain = (rng.random() - 0.5) * 2.4
            rgb = (10 + 22 * violet + 10 * blue + 8 * band + 12 * echo + 13 * rim,
                   20 + 42 * cyan + 19 * violet + 27 * blue + 33 * band + 18 * echo + 47 * rim,
                   43 + 35 * cyan + 66 * violet + 63 * blue + 67 * band + 42 * echo + 44 * rim)
            pixels.extend(max(0, min(255, round(c + grain))) for c in rgb)
    image = Image.frombytes("RGB", (width, height), bytes(pixels))
    target = Path(__file__).resolve().parents[2] / "web/assets/liquid-glass.webp"
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target, "WEBP", quality=91, method=6)


if __name__ == "__main__":
    generate()
