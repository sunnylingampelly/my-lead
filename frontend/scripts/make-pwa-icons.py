"""Make every Lead Orbit icon from the logo artwork (scripts/logo-source.png: the white megaphone-and-orbit mark on a
violet rounded square, on a white page).

The violet tile is found and cropped, its rounded corners made transparent, and from it:
    public/icons/logo-mark.png                    in-app logo mark (sidebar, headers), 256 px
    public/icons/icon-192.png, icon-512.png       web app manifest ("any")
    public/icons/maskable-192.png, -512.png       manifest "maskable": full-bleed violet, the mark inside the safe zone
    public/icons/apple-touch-icon.png             iOS home screen, 180 px, opaque (iOS rounds it)
    public/icons/badge-96.png                     notification badge: the white mark alone on transparent
    public/favicon.svg                            the favicon (an SVG holding a 64 px PNG, so every reference keeps working)
    public/favicon-32.png                         plain PNG favicon for browsers that skip SVG

    python frontend/scripts/make-pwa-icons.py      (needs Pillow)
"""
import base64
import io
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
SRC = Path(__file__).with_name("logo-source.png")
PUBLIC = ROOT / "public"
ICONS = PUBLIC / "icons"


def tile() -> tuple[Image.Image, tuple[int, int, int]]:
    """The violet rounded square, cropped, with transparent corners; and its violet."""
    im = Image.open(SRC).convert("RGB")
    # Not-white pixels: the tile (its glyph is white but inside it).
    diff = ImageChops.difference(im, Image.new("RGB", im.size, (255, 255, 255))).convert("L")
    box = diff.point(lambda v: 255 if v > 40 else 0).getbbox()
    # A little inside the tile's edge: the artwork's anti-aliased border would show as a light rim.
    inset = int(min(box[2] - box[0], box[3] - box[1]) * 0.012)
    im = im.crop((box[0] + inset, box[1] + inset, box[2] - inset, box[3] - inset))
    side = max(im.size)
    sq = Image.new("RGB", (side, side), (255, 255, 255))
    sq.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
    violet = sq.getpixel((side // 2, int(side * 0.06)))
    # Rounded-corner mask matching the artwork (corner radius about 21% of the side), 4x supersampled.
    ss = 4
    mask = Image.new("L", (side * ss, side * ss), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, side * ss - 1, side * ss - 1), radius=int(side * ss * 0.21), fill=255)
    out = sq.convert("RGBA")
    out.putalpha(mask.resize((side, side), Image.LANCZOS))
    return out, violet


def glyph(t: Image.Image) -> Image.Image:
    """The white mark alone: alpha from how white each pixel is."""
    rgb = t.convert("RGB")
    lum = rgb.convert("L")
    alpha = ImageChops.multiply(lum.point(lambda v: max(0, min(255, (v - 140) * 255 // 100))), t.getchannel("A"))
    g = Image.new("RGBA", t.size, (255, 255, 255, 0))
    g.putalpha(alpha)
    return g


def save(img: Image.Image, size: int, path: Path) -> None:
    img.resize((size, size), Image.LANCZOS).save(path, optimize=True)


def main() -> None:
    ICONS.mkdir(parents=True, exist_ok=True)
    t, violet = tile()
    for size, name in ((256, "logo-mark.png"), (192, "icon-192.png"), (512, "icon-512.png")):
        save(t, size, ICONS / name)
    # Maskable and iOS: a full violet square with the tile on it (the corners become violet too).
    full = Image.new("RGBA", t.size, violet + (255,))
    full.alpha_composite(t)
    for size in (192, 512):
        save(full, size, ICONS / f"maskable-{size}.png")
    save(full.convert("RGB"), 180, ICONS / "apple-touch-icon.png")
    save(glyph(t), 96, ICONS / "badge-96.png")
    save(t, 32, PUBLIC / "favicon-32.png")
    buf = io.BytesIO()
    t.resize((64, 64), Image.LANCZOS).save(buf, format="PNG", optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode()
    (PUBLIC / "favicon.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 64 64">'
        f'<image width="64" height="64" href="data:image/png;base64,{b64}"/></svg>\n', encoding="utf-8", newline="\n")
    print("violet", "#%02x%02x%02x" % violet)


if __name__ == "__main__":
    main()
