"""Draw Logger's icon: a slice through a tree, one ring a year.

    pip install pillow && python packaging/make_icon.py

Writes icon.png (used by the page), icon.icns (macOS) and icon.ico (Windows).
"""
import math
import os

from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
N = 4096                              # drawn at four times the final size
CX, CY = N / 2, N / 2


def slice_edge(r, seed):
    """A closed, slightly uneven outline: no tree grows in circles."""
    pts = []
    for i in range(720):
        a = i / 720 * 2 * math.pi
        k = 1 + .022 * math.sin(2 * a + seed) + .016 * math.sin(3 * a + 1.7 * seed) + .008 * math.sin(5 * a - seed)
        pts.append((CX + r * k * math.cos(a), CY + r * k * math.sin(a)))
    return pts


def draw():
    img = Image.new('RGBA', (N, N), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    m, w = 400, N - 400               # Apple's icon grid: 824 of 1024, corner 185
    d.rounded_rectangle((m, m, w, w), 740, fill='#1B2A1F')
    shade = Image.new('RGBA', (N, N), (0, 0, 0, 0))
    ImageDraw.Draw(shade).polygon([(x + 10, y + 70) for x, y in slice_edge(1330, 1)], fill=(0, 0, 0, 120))
    img.alpha_composite(shade.filter(ImageFilter.GaussianBlur(60)))
    # Bark, then rings from the outside in.
    for r, color, seed in [
            (1330, '#5B3B20', 1.0), (1225, '#F1E3C6', 1.05), (1130, '#D9920A', 1.12), (965, '#F1E3C6', 1.2),
            (880, '#A5672E', 1.3), (770, '#F1E3C6', 1.4), (695, '#5C9A32', 1.5), (520, '#F1E3C6', 1.65),
            (440, '#A5672E', 1.8), (350, '#F1E3C6', 1.95), (140, '#5B3B20', 2.1)]:
        d.polygon(slice_edge(r, seed), fill=color)
    return img.resize((1024, 1024), Image.LANCZOS)


if __name__ == '__main__':
    icon = draw()
    icon.save(os.path.join(HERE, 'icon.icns'))
    # Windows draws icons edge to edge, so lose most of the margin there.
    icon.crop((88, 88, 936, 936)).resize((256, 256), Image.LANCZOS).save(
        os.path.join(HERE, 'icon.ico'), sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    icon.crop((88, 88, 936, 936)).resize((256, 256), Image.LANCZOS).save(
        os.path.join(HERE, '..', 'static', 'icon.png'), optimize=True)
    icon.save(os.path.join(HERE, 'icon-1024.png'), optimize=True)
