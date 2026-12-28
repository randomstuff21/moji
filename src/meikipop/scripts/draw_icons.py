# meikipop/scripts/draw_icons.py
"""Draws Moji's icons: 文 ("writing"), painted with a brush in front of a purple moon. When Moji is paused, the moon is gray.

    python -m meikipop.scripts.draw_icons

icon.svg next to this file is the design. Large sizes are drawn from it. A shrunken large picture is a smudge at 16 pixels, so the
small sizes are drawn on their own: the moon fills the whole tile, and the lines of the character are thicker and lie on whole pixels.
Only needed after changing the design."""
import os

from PIL import Image, ImageDraw

SIZES = (16, 20, 24, 32, 40, 48, 64, 72, 96, 128, 256)
SMALL = 24       # up to this size the character has straight, even lines
FINE = 16        # small ones are drawn this much larger, and then made smaller for soft edges
NIGHT, INK = (18, 10, 30), (11, 6, 18)
MOON = (214, 178, 255), (156, 84, 255)  # its top and its bottom. Lighter than the large one, or the character would be hard to see
FOLDER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "resources")
DESIGN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.svg")


def curve(a, b, c, steps=24):
    """From a to c, bent towards b."""
    for i in range(steps + 1):
        t = i / steps
        yield tuple((1 - t) ** 2 * p + 2 * t * (1 - t) * q + t * t * r for p, q, r in zip(a, b, c))


def _small(size):
    big = size * FINE
    tile, moon = Image.new("L", (big, big), 0), Image.new("L", (big, big), 0)
    ImageDraw.Draw(tile).rounded_rectangle((0, 0, big - 1, big - 1), radius=round(big * 0.22), fill=255)
    edge = round(FINE * size * 0.035)
    ImageDraw.Draw(moon).ellipse((edge, edge, big - 1 - edge, big - 1 - edge), fill=255)
    light = Image.new("RGB", (1, big))
    for y in range(big):
        light.putpixel((0, y), tuple(round(a + (b - a) * y / big) for a, b in zip(*MOON)))
    picture = Image.new("RGB", (big, big), NIGHT)
    picture.paste(light.resize((big, big)), mask=moon)
    d = ImageDraw.Draw(picture)

    def line(points, width):
        points = [(x * FINE, y * FINE) for x, y in points]
        d.line(points, fill=INK, width=round(width * FINE), joint="curve")
        for x, y in points:  # round ends
            r = width * FINE / 2 - 0.5
            d.ellipse((x - r, y - r, x + r, y + r), fill=INK)
    thick, middle = 2 if size < 24 else 3, size / 2
    half, bar, dot = round(size * 0.34), round(size * 0.28), 2 if size < 24 else 3
    d.rectangle(((middle - 1) * FINE, (bar - dot) * FINE, (middle + 1) * FINE - 1, bar * FINE), fill=INK)
    d.rectangle(((middle - half) * FINE, bar * FINE, (middle + half) * FINE - 1, (bar + thick) * FINE - 1), fill=INK)
    top, bottom = bar + thick - 0.5, size * 0.83
    for side in (-1, 1):  # two strokes that cross
        line(curve((middle + side * half * 0.50, top), (middle + side * half * 0.26, top + (bottom - top) * 0.62),
                   (middle - side * half * 0.92, bottom)), size * 0.115)
    picture.putalpha(tile)
    return picture.resize((size, size), Image.Resampling.BOX)


def _large(size):
    from PyQt6.QtCore import QRectF
    from PyQt6.QtGui import QImage, QPainter, QPainterPath
    from PyQt6.QtSvg import QSvgRenderer
    fine = size * 4
    image = QImage(fine, fine, QImage.Format.Format_RGBA8888)
    image.fill(0)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    tile = QPainterPath()
    tile.addRoundedRect(QRectF(0, 0, fine, fine), fine * 0.22, fine * 0.22)
    painter.setClipPath(tile)
    more = fine * (0.13 if size < 48 else 0.07 if size < 128 else 0)  # a larger moon in a small icon
    QSvgRenderer(DESIGN).render(painter, QRectF(-more, -more, fine + 2 * more, fine + 2 * more))
    painter.end()
    data = image.constBits().asstring(image.sizeInBytes())
    return Image.frombytes("RGBA", (fine, fine), data).resize((size, size), Image.Resampling.BOX)


def draw(size, paused=False):
    picture = _small(size) if size <= SMALL else _large(size)
    if paused:
        gray = picture.convert("RGB").convert("L").point(lambda v: min(255, round(24 + v * (0.85 if size <= SMALL else 1.25))))
        shown = Image.merge("RGB", (gray, gray, gray))
        shown.putalpha(picture.getchannel("A"))
        return shown
    return picture


def main(folder=FOLDER):
    for name, paused in (("icon.ico", False), ("icon.inactive.ico", True)):
        pictures = [draw(size, paused) for size in SIZES]
        pictures[-1].save(os.path.join(folder, name), sizes=[(s, s) for s in SIZES], append_images=pictures[:-1])


if __name__ == "__main__":
    main()
