"""Draw the Lead Orbit app icons (PNG) from the favicon's design, for the web app manifest and iOS.

The favicon (public/favicon.svg) is an indigo rounded square with a white wave:
    <rect width="32" height="32" rx="8" fill="#4f46e5"/>
    <path d="M8 19c3-6 6-6 8 0s5 6 8 0" stroke="#fff" stroke-width="2.6" stroke-linecap="round"/>
Pillow can't read SVG, so the same shapes are drawn here (4x supersampled, then downscaled).

    python frontend/scripts/make-pwa-icons.py      (needs Pillow; writes frontend/public/icons/*.png)
"""
from pathlib import Path

from PIL import Image, ImageDraw

BRAND = (79, 70, 229, 255)  # #4f46e5
WHITE = (255, 255, 255, 255)
OUT = Path(__file__).resolve().parents[1] / "public" / "icons"
SS = 4  # supersampling


def _bezier(p0, p1, p2, p3, steps=600):
    for i in range(steps + 1):
        t = i / steps
        u = 1 - t
        yield (u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
               u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1])


# The wave in favicon units (32x32): "M8 19 c3-6 6-6 8 0 s5 6 8 0".
WAVE = list(_bezier((8, 19), (11, 13), (14, 13), (16, 19))) + list(_bezier((16, 19), (18, 25), (21, 25), (24, 19)))[1:]


def draw(size: int, *, rounded: bool, glyph_scale: float = 1.0, background: bool = True,
         color=WHITE) -> Image.Image:
    """glyph_scale < 1 shrinks the wave towards the centre (maskable icons keep it inside the safe zone)."""
    big = size * SS
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    unit = big / 32
    if background:
        if rounded:
            d.rounded_rectangle((0, 0, big - 1, big - 1), radius=8 * unit, fill=BRAND)
        else:
            d.rectangle((0, 0, big, big), fill=BRAND)
    # The wave's middle is at y=19 in the favicon; scaled-down variants (maskable, badge) centre it instead.
    cy = 19 if glyph_scale == 1.0 else 16
    r = 2.6 * glyph_scale * unit / 2
    # Stroke with round caps and joins: stamp a disc along a densely sampled path.
    for x, y in WAVE:
        px, py = (16 + (x - 16) * glyph_scale) * unit, (cy + (y - 19) * glyph_scale) * unit
        d.ellipse((px - r, py - r, px + r, py + r), fill=color)
    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    draw(192, rounded=True).save(OUT / "icon-192.png", optimize=True)
    draw(512, rounded=True).save(OUT / "icon-512.png", optimize=True)
    # Maskable: full-bleed background, the wave within the central 80% safe zone.
    draw(512, rounded=False, glyph_scale=1.25).save(OUT / "maskable-512.png", optimize=True)
    draw(192, rounded=False, glyph_scale=1.25).save(OUT / "maskable-192.png", optimize=True)
    # iOS rounds the corners itself and shows transparency as black: full-bleed.
    draw(180, rounded=False).save(OUT / "apple-touch-icon.png", optimize=True)
    # Android status-bar badge: white on transparent (the system tints it).
    draw(96, rounded=False, glyph_scale=1.6, background=False).save(OUT / "badge-96.png", optimize=True)
    print(f"Icons written to {OUT}")


if __name__ == "__main__":
    main()
