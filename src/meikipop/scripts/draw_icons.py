# meikipop/scripts/draw_icons.py
"""Draws Moji's icons: 文 ("writing") inside the four corner brackets of a viewfinder, on a red tile like a Japanese name seal.

    python -m meikipop.scripts.draw_icons

Every size is drawn on its own, with its lines on whole pixels, because a shrunken large picture is blurry at 16 pixels.
Only needed after changing the design. It takes Pillow, which Moji itself uses too."""
import os

from PIL import Image, ImageDraw

SIZES = (16, 20, 24, 32, 40, 48, 64, 72, 96, 128, 256)
RED, GRAY, WHITE, AMBER, BLACK = (206, 58, 44), (112, 112, 118), (255, 255, 255), (245, 184, 61), (42, 30, 0)
FINE = 16  # drawn this much larger, and then made smaller for soft edges
FOLDER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "resources")


def curve(a, b, c, steps=24):
    """From a to c, bent towards b."""
    for i in range(steps + 1):
        t = i / steps
        yield tuple((1 - t) ** 2 * p + 2 * t * (1 - t) * q + t * t * r for p, q, r in zip(a, b, c))


def draw(size, paused=False):
    picture = Image.new("RGBA", (size * FINE, size * FINE), (0, 0, 0, 0))
    d = ImageDraw.Draw(picture)

    def line(points, width):
        points = [(x * FINE, y * FINE) for x, y in points]
        d.line(points, fill=WHITE, width=round(width * FINE), joint="curve")
        for x, y in points:  # round ends
            r = width * FINE / 2 - 0.5
            d.ellipse((x - r, y - r, x + r, y + r), fill=WHITE)

    def box(x0, y0, x1, y1, color):
        d.rectangle((x0 * FINE, y0 * FINE, x1 * FINE - 1, y1 * FINE - 1), fill=color)
    d.rounded_rectangle((0, 0, size * FINE - 1, size * FINE - 1), radius=round(size * 0.2 * FINE), fill=GRAY if paused else RED)
    edge = max(1, round(size * 0.055))             # how thick the brackets are
    gap, reach = round(size * 0.125), max(3, round(size * 0.2))  # from the edge of the tile, and how long they are
    for right in (False, True):
        for low in (False, True):
            x = size - gap - reach if right else gap
            y = size - gap - reach if low else gap
            top, left = size - gap - edge if low else gap, size - gap - edge if right else gap
            box(x, top, x + reach, top + edge, WHITE)
            box(left, y, left + edge, y + reach, WHITE)
    # 文: a dot, a long line and two strokes that cross
    stroke = max(1.25, size * 0.078)
    half, top, bottom = size * 0.255, round(size * 0.27) + 0.5, size * 0.735
    middle, bar = size / 2, round(size * 0.40)
    if size < 32:  # straight lines exactly on the pixels
        thick, wide = 1 if size < 20 else 2, round(half)
        bar = round(size * 0.37)
        box(middle - 1, bar - 2, middle + 1, bar, WHITE)
        box(middle - wide, bar, middle + wide, bar + thick, WHITE)
        bar += thick - 0.5
    else:
        line([(middle, top), (middle, bar)], stroke)
        line([(middle - half, bar), (middle + half, bar)], stroke)
    for side in (-1, 1):
        line(list(curve((middle + side * half * 0.56, bar), (middle + side * half * 0.28, bar + (bottom - bar) * 0.66), (middle - side * half * 0.98, bottom))), stroke)
    small = picture.resize((size, size), Image.Resampling.BOX)
    if paused and size >= 20:  # two bars in a yellow circle
        big = Image.new("RGBA", picture.size, (0, 0, 0, 0))
        b, r, c = ImageDraw.Draw(big), size * 0.24 * FINE, size * 0.76 * FINE
        b.ellipse((c - r, c - r, c + r, c + r), fill=AMBER)
        for side in (-1, 1):
            x = c + side * r * 0.36
            b.rounded_rectangle((x - r * 0.17, c - r * 0.5, x + r * 0.17, c + r * 0.5), radius=r * 0.12, fill=BLACK)
        small.alpha_composite(big.resize((size, size), Image.Resampling.BOX))
    return small


def main(folder=FOLDER):
    for name, paused in (("icon.ico", False), ("icon.inactive.ico", True)):
        pictures = [draw(size, paused) for size in SIZES]
        pictures[-1].save(os.path.join(folder, name), sizes=[(s, s) for s in SIZES], append_images=pictures[:-1])


if __name__ == "__main__":
    main()
