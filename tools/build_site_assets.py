#!/usr/bin/env python3
"""Build the website's images and fonts from The Last Lexicon's game source.

Usage (from the repo root):
    WORDBOUND=/path/to/wordbound python3 tools/build_site_assets.py

Needs Pillow; fontTools + brotli for the font subsets (skipped when missing).
WORDBOUND defaults to ../wordbound next to this repo. The game repo is only
read, never written. Every output lands under assets/ or press-kit/.
"""
import os
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
WB = Path(os.environ.get("WORDBOUND", ROOT.parent / "wordbound")).resolve()
RES = WB / "Assets/_Project/Resources"
STAGES = RES / "Stages"
CAST = STAGES / "Cast"
FONTS = WB / "Assets/_Project/Art/Fonts"
SHOTS = WB / "docs/store/the-last-lexicon/screenshots/ios-6.9"
OUT = ROOT / "assets"
IMG = OUT / "img"
PRESS = ROOT / "press-kit"

INK = (11, 15, 28)
GOLD = (232, 179, 60)
PARCHMENT = (243, 233, 210)


def stage_art(stage, name="place"):
    for ext in (".png", ".jpg"):
        p = STAGES / stage / (name + ext)
        if p.exists():
            return p
    raise FileNotFoundError(stage)


def load(path):
    return Image.open(path).convert("RGBA")


def save_webp(im, path, quality=80, alpha=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not alpha:
        im = im.convert("RGB")
    im.save(path, "WEBP", quality=quality, method=6)
    return path


def save_jpg(im, path, quality=82):
    path.parent.mkdir(parents=True, exist_ok=True)
    im.convert("RGB").save(path, "JPEG", quality=quality, optimize=True, progressive=True)
    return path


def cover(bg, w, h, fx=0.5, fy=0.5, zoom=1.0):
    """Scale bg to cover w*h (times zoom) and crop around focus (fx, fy)."""
    s = max(w / bg.width, h / bg.height) * zoom
    sw, sh = round(bg.width * s), round(bg.height * s)
    big = bg.resize((sw, sh), Image.LANCZOS)
    x0 = min(max(round(sw * fx - w / 2), 0), sw - w)
    y0 = min(max(round(sh * fy - h / 2), 0), sh - h)
    return big.crop((x0, y0, x0 + w, y0 + h))


def trim(im):
    box = im.getchannel("A").getbbox()
    return im.crop(box) if box else im


def grade(im, mul=(1.0, 1.0, 1.0)):
    """Multiply RGB (keeps alpha) - used to sit daylight cut-outs in a night scene."""
    r, g, b, a = im.split()
    r = r.point(lambda v: min(255, int(v * mul[0])))
    g = g.point(lambda v: min(255, int(v * mul[1])))
    b = b.point(lambda v: min(255, int(v * mul[2])))
    return Image.merge("RGBA", (r, g, b, a))


def place(canvas, actor, cx, feet_y, height=None, width=None, flip=False, mul=None, shadow=True, glow=None):
    a = trim(load(actor))
    if flip:
        a = a.transpose(Image.FLIP_LEFT_RIGHT)
    if height:
        s = height / a.height
    else:
        s = width / a.width
    a = a.resize((max(1, round(a.width * s)), max(1, round(a.height * s))), Image.LANCZOS)
    if mul:
        a = grade(a, mul)
    x = round(cx - a.width / 2)
    y = round(feet_y - a.height)
    if glow:
        # soft warm rim light: blurred silhouette behind the figure
        sil = Image.new("RGBA", a.size, glow + (0,))
        sil.putalpha(a.getchannel("A").point(lambda v: int(v * 0.55)))
        pad = 40
        g = Image.new("RGBA", (a.width + pad * 2, a.height + pad * 2), (0, 0, 0, 0))
        g.alpha_composite(sil, (pad, pad))
        g = g.filter(ImageFilter.GaussianBlur(18))
        canvas.alpha_composite(g, (x - pad, y - pad))
    if shadow:
        sh = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(sh)
        w = a.width * 0.9
        d.ellipse((cx - w / 2, feet_y - 14, cx + w / 2, feet_y + 12), fill=(5, 6, 12, 120))
        sh = sh.filter(ImageFilter.GaussianBlur(10))
        canvas.alpha_composite(sh)
    canvas.alpha_composite(a, (x, y))
    return canvas


def font(size, family="Cinzel", weight=None):
    f = ImageFont.truetype(str(FONTS / f"{family}.ttf"), size)
    if weight:
        try:
            f.set_variation_by_axes([weight])
        except Exception:
            pass
    return f


def spaced(draw, xy, text, fnt, fill, tracking=0.0, anchor_center=False):
    """Draw text with letter-spacing (tracking in em)."""
    x, y = xy
    extra = fnt.size * tracking
    widths = [draw.textlength(c, font=fnt) for c in text]
    total = sum(widths) + extra * (len(text) - 1)
    if anchor_center:
        x -= total / 2
    for c, w in zip(text, widths):
        draw.text((x, y), c, font=fnt, fill=fill)
        x += w + extra
    return total


def gold_text(size_px, text, weight=700, tracking=0.04, stroke=0):
    """Render text with a vertical gold gradient on transparent, return RGBA."""
    f = font(size_px, weight=weight)
    tmp = Image.new("L", (10, 10))
    d = ImageDraw.Draw(tmp)
    extra = size_px * tracking
    widths = [d.textlength(c, font=f) for c in text]
    w = int(sum(widths) + extra * (len(text) - 1)) + 8
    asc, desc = f.getmetrics()
    h = asc + desc + 8
    mask = Image.new("L", (w, h), 0)
    md = ImageDraw.Draw(mask)
    x = 4
    for c, cw in zip(text, widths):
        md.text((x, 4), c, font=f, fill=255)
        x += cw + extra
    grad = Image.new("RGBA", (w, h))
    top, mid, bot = (255, 233, 170), (236, 186, 72), (176, 118, 34)
    gd = ImageDraw.Draw(grad)
    for yy in range(h):
        t = yy / max(1, h - 1)
        if t < 0.55:
            k = t / 0.55
            c = tuple(round(top[i] + (mid[i] - top[i]) * k) for i in range(3))
        else:
            k = (t - 0.55) / 0.45
            c = tuple(round(mid[i] + (bot[i] - mid[i]) * k) for i in range(3))
        gd.line([(0, yy), (w, yy)], fill=c + (255,))
    grad.putalpha(mask)
    return trim(grad)


# --------------------------------------------------------------------------------------
# Fonts


def build_fonts():
    try:
        from fontTools import subset
    except ImportError:
        print("fontTools not installed: skipping font subsets")
        return
    dest = OUT / "fonts"
    dest.mkdir(parents=True, exist_ok=True)
    unicodes = "U+0020-007E,U+00A0-00FF,U+0131,U+0152-0153,U+02C6,U+02DA,U+02DC,U+2010-2027,U+2030-203A,U+2044,U+20AC,U+2122,U+2190-2193,U+2212,U+2215"
    for src, out in (("Cinzel.ttf", "cinzel-latin.woff2"), ("EBGaramond.ttf", "eb-garamond-latin.woff2")):
        args = [
            str(FONTS / src),
            f"--unicodes={unicodes}",
            "--layout-features=kern,liga,lnum,onum,smcp,c2sc",
            "--flavor=woff2",
            f"--output-file={dest / out}",
        ]
        subset.main(args)
        print("font", out, (dest / out).stat().st_size)
    for lic, out in (("Cinzel-OFL.txt", "OFL-Cinzel.txt"), ("EBGaramond-OFL.txt", "OFL-EBGaramond.txt")):
        (dest / out).write_bytes((FONTS / lic).read_bytes())


# --------------------------------------------------------------------------------------
# Hero / key art


def hero_wide(w=1920, h=1080):
    bg = load(stage_art("W01-S16"))
    c = cover(bg, w, h, fx=0.47, fy=0.5).convert("RGBA")
    k = h / 1080
    night = (0.86, 0.82, 0.80)
    glow = (255, 186, 92)
    place(c, CAST / "aren.png", 1205 * k, 1010 * k, height=560 * k, mul=night, glow=glow)
    place(c, CAST / "maeve.png", 1500 * k, 1010 * k, height=524 * k, flip=True, mul=night, glow=glow)
    place(c, CAST / "nima.png", 1690 * k, 690 * k, height=200 * k, mul=(0.95, 0.93, 0.92), shadow=False, glow=glow)
    place(c, CAST / "quill.png", 1352 * k, 420 * k, width=250 * k, mul=(1.05, 1.0, 0.98), shadow=False, glow=glow)
    return c


def hero_tall(w=720, h=1280):
    bg = load(stage_art("W01-S16"))
    c = cover(bg, w, h, fx=0.5, fy=0.5).convert("RGBA")
    k = h / 1280
    night = (0.86, 0.82, 0.80)
    glow = (255, 186, 92)
    place(c, CAST / "aren.png", 250 * k, 800 * k, height=455 * k, mul=night, glow=glow)
    place(c, CAST / "maeve.png", 482 * k, 800 * k, height=426 * k, flip=True, mul=night, glow=glow)
    place(c, CAST / "nima.png", 600 * k, 520 * k, height=150 * k, mul=(0.95, 0.93, 0.92), shadow=False, glow=glow)
    place(c, CAST / "quill.png", 380 * k, 300 * k, width=200 * k, mul=(1.05, 1.0, 0.98), shadow=False, glow=glow)
    return c


def vignette(im, strength=0.55, left_dark=0.0, bottom_dark=0.0):
    w, h = im.size
    m = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(m)
    for i in range(60):
        t = i / 59
        a = int(255 * strength * (1 - t) ** 2)
        d.rectangle((t * w * 0.18, t * h * 0.18, w - t * w * 0.18, h - t * h * 0.18), outline=a, width=max(1, int(w * 0.003)))
    m = m.filter(ImageFilter.GaussianBlur(w * 0.04))
    if left_dark:
        # 255 at the left edge fading to 0 by 62% of the width
        g = Image.new("L", (w, h), 0)
        gd = ImageDraw.Draw(g)
        for x in range(w):
            t = min(1.0, x / (w * 0.62))
            gd.line([(x, 0), (x, h)], fill=int(255 * left_dark * (1 - t) ** 1.3))
        m = ImageChops.lighter(m, g)
    if bottom_dark:
        g = Image.linear_gradient("L").resize((w, h))  # top black -> bottom white
        g = g.point(lambda v: int(max(0, (v - 128)) * 2 * bottom_dark))
        m = ImageChops.lighter(m, g)
    dark = Image.new("RGBA", (w, h), INK + (255,))
    out = im.copy().convert("RGBA")
    dark.putalpha(m)
    out.alpha_composite(dark)
    return out


def build_hero():
    wide = hero_wide()
    save_webp(wide, IMG / "hero/hero-wide-1920.webp", quality=78)
    save_webp(wide.resize((1280, 720), Image.LANCZOS), IMG / "hero/hero-wide-1280.webp", quality=80)
    tall = hero_tall()
    save_webp(tall, IMG / "hero/hero-tall-720.webp", quality=78)
    # press key art (clean, no text)
    save_jpg(wide, PRESS / "the-last-lexicon-key-art-1920x1080.jpg", quality=92)
    save_jpg(tall, PRESS / "the-last-lexicon-key-art-portrait-720x1280.jpg", quality=92)
    return wide


def build_og(wide):
    w, h = 1200, 630
    base = cover(wide, w, h, fx=0.80, fy=0.46, zoom=1.08)
    base = vignette(base, strength=0.45, left_dark=1.0)
    d = ImageDraw.Draw(base)
    x0 = 70
    spaced(d, (x0 + 2, 132), "BOOK ONE  ·  THE UNWRITTEN HEIR", font(23, weight=600), PARCHMENT + (235,), tracking=0.18)
    title = gold_text(84, "THE LAST", weight=700, tracking=0.06)
    title2 = gold_text(108, "LEXICON", weight=700, tracking=0.06)
    base.alpha_composite(title, (x0, 180))
    base.alpha_composite(title2, (x0 - 4, 180 + title.height + 12))
    yy = 180 + title.height + 12 + title2.height + 30
    d.text((x0 + 2, yy), "Spell a word. Its meaning becomes magic.", font=font(38, family="EBGaramond"), fill=PARCHMENT + (255,))
    d.line((x0 + 2, yy + 68, x0 + 110, yy + 68), fill=GOLD + (255,), width=2)
    d.text((x0 + 2, yy + 84), "Coming soon to iOS and Android", font=font(30, family="EBGaramond", weight=500), fill=GOLD + (255,))
    save_jpg(base, IMG / "og/the-last-lexicon-og.jpg", quality=86)


# --------------------------------------------------------------------------------------
# Realms

REALMS = [
    ("w01", "W01-S19", 0.55, 0.0),
    ("w02", "W02-S14", 0.5, 0.0),
    ("w03", "W03-S13", 0.5, 0.0),
    ("w04", "W04-S01", 0.5, 0.0),
    ("w05", "W05-S02", 0.5, 0.0),
    ("w06", "W06-S20", 0.42, 0.0),
    ("w07", "W07-S10", 0.5, 0.0),
    ("w08", "W08-S13", 0.5, 0.1),
    ("w09", "W09-S03", 0.5, 0.0),
    ("w10", "W10-S17", 0.5, 0.0),
]


def realm_crop(stage, fx, fy):
    im = load(stage_art(stage))
    # keep the top ~72% (the painted place, not the empty stage floor) at 16:9
    ch = int(im.height * 0.72)
    cw = int(ch * 16 / 9)
    x0 = int((im.width - cw) * fx)
    y0 = int((im.height - ch) * fy)
    return im.crop((x0, y0, x0 + cw, y0 + ch))


def build_realms():
    for key, stage, fx, fy in REALMS:
        c = realm_crop(stage, fx, fy)
        save_webp(c.resize((1120, 630), Image.LANCZOS), IMG / f"realms/{key}-1120.webp", quality=78)
        save_webp(c.resize((640, 360), Image.LANCZOS), IMG / f"realms/{key}-640.webp", quality=78)
        save_jpg(load(stage_art(stage)), PRESS / f"realms/the-last-lexicon-realm-{key[1:]}.jpg", quality=90)
    # story band art: festival gate
    gate = load(RES / "Journey011/festival_gate.png")
    ch = int(gate.height * 0.8)
    cw = int(ch * 16 / 9)
    g = gate.crop(((gate.width - cw) // 2, 0, (gate.width - cw) // 2 + cw, ch))
    save_webp(g.resize((1280, 720), Image.LANCZOS), IMG / "story/festival-gate-1280.webp", quality=76)
    save_webp(g.resize((720, 405), Image.LANCZOS), IMG / "story/festival-gate-720.webp", quality=78)
    pano = load(RES / "Opening010/panorama.png")
    save_webp(cover(pano, 1280, 640, fx=0.35), IMG / "story/lumenfall-road-1280.webp", quality=76)


# --------------------------------------------------------------------------------------
# Cast, rulers, schools


CAST_OUT = {
    "aren": ("aren.png", 640, False),
    "maeve": ("maeve.png", 640, True),
    "quill": ("quill.png", 520, False),
    "nima": ("nima.png", 520, False),
    "alaric-voss": ("voss.png", 640, False),
    "ashwing-varo": ("ashwing.png", 640, False),
}


def build_cast():
    for key, (src, hmax, flip) in CAST_OUT.items():
        a = trim(load(CAST / src))
        if flip:
            a = a.transpose(Image.FLIP_LEFT_RIGHT)
        s = min(1.0, hmax / a.height) if a.height > a.width else min(1.0, hmax / a.width)
        a = a.resize((round(a.width * s), round(a.height * s)), Image.LANCZOS)
        save_webp(a, IMG / f"cast/{key}.webp", quality=82, alpha=True)
        save_png = PRESS / f"characters/the-last-lexicon-{key}.png"
        save_png.parent.mkdir(parents=True, exist_ok=True)
        trim(load(CAST / src)).save(save_png, optimize=True)
    for i in range(1, 11):
        f = RES / f"Map/RulerFaces/w{i:02d}.png"
        a = load(f).resize((192, 192), Image.LANCZOS)
        save_webp(a, IMG / f"rulers/w{i:02d}.webp", quality=82, alpha=True)
    for school in ("flame", "frost", "storm", "light", "ward", "mend", "echo", "wild", "mind", "wing", "ink"):
        a = load(RES / f"Spells/Icons/school_{school}.png").resize((128, 128), Image.LANCZOS)
        save_webp(a, IMG / f"schools/{school}.webp", quality=84, alpha=True)


# --------------------------------------------------------------------------------------
# Screenshots

SHOT_NAMES = {
    "01.png": "duel-shield-wall",
    "02.png": "story-lumenfall",
    "03.png": "stage-page",
    "04.png": "duel-dean-otho",
    "05.png": "story-brasshaven",
    "06.png": "charm-choice",
    "07.png": "arens-book",
    "08.png": "main-menu",
}


def build_shots():
    for src, name in SHOT_NAMES.items():
        im = Image.open(SHOTS / src).convert("RGB")
        # site: phone-frame size (display ~300 css px wide -> 600 px)
        save_webp(im.resize((600, round(600 * im.height / im.width)), Image.LANCZOS), IMG / f"shots/{name}-600.webp", quality=80)
        save_jpg(im, PRESS / f"screenshots/the-last-lexicon-{src[:2]}-{name}-1290x2796.jpg", quality=90)
        save_jpg(im.resize((645, 1398), Image.LANCZOS), PRESS / f"screenshots/web/the-last-lexicon-{src[:2]}-{name}-645.jpg", quality=82)


# --------------------------------------------------------------------------------------
# Icons (temporary: crop of game art; replaced later by the final app icon)


def build_icons():
    S = 1024
    c = Image.new("RGBA", (S, S), INK + (255,))
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for r in range(480, 0, -4):
        t = r / 480
        col = (int(255 - 40 * t), int(214 - 90 * t), int(130 - 70 * t), int(255 * min(1.0, (1 - t) ** 0.9 * 1.15)))
        gd.ellipse((S / 2 - r, S / 2 - r + 30, S / 2 + r, S / 2 + r + 30), fill=col)
    glow = glow.filter(ImageFilter.GaussianBlur(30))
    c.alpha_composite(glow)
    q = trim(load(CAST / "quill.png"))
    s = 860 / q.width
    q = q.resize((round(q.width * s), round(q.height * s)), Image.LANCZOS)
    c.alpha_composite(q, ((S - q.width) // 2 + 10, (S - q.height) // 2 + 40))
    d = ImageDraw.Draw(c)
    d.rounded_rectangle((18, 18, S - 18, S - 18), radius=150, outline=GOLD + (255,), width=10)
    # rounded-square mask for favicon / icon-512; apple-touch-icon stays square (iOS rounds it)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, S - 1, S - 1), radius=170, fill=255)
    rounded = c.copy()
    rounded.putalpha(mask)
    rounded.resize((512, 512), Image.LANCZOS).save(ROOT / "icon-512.png", optimize=True)
    rounded.resize((64, 64), Image.LANCZOS).save(ROOT / "favicon.png", optimize=True)
    flat = Image.new("RGBA", (S, S), INK + (255,))
    flat.alpha_composite(c)
    flat.convert("RGB").resize((180, 180), Image.LANCZOS).save(ROOT / "apple-touch-icon.png", optimize=True)
    rounded.resize((512, 512), Image.LANCZOS).save(PRESS / "the-last-lexicon-icon-512-placeholder.png", optimize=True)


def build_logo():
    for name, w in (("the-last-lexicon-logo-gold.png", 2400),):
        top = gold_text(220, "THE LAST", weight=700, tracking=0.06)
        bot = gold_text(300, "LEXICON", weight=700, tracking=0.06)
        sub = Image.new("RGBA", (10, 10))
        W = max(top.width, bot.width) + 40
        Hh = top.height + bot.height + 60
        canvas = Image.new("RGBA", (W, Hh), (0, 0, 0, 0))
        canvas.alpha_composite(top, ((W - top.width) // 2, 10))
        canvas.alpha_composite(bot, ((W - bot.width) // 2, 10 + top.height + 30))
        canvas.save(PRESS / name, optimize=True)
        # on-ink version
        bgc = Image.new("RGBA", (W + 300, Hh + 240), INK + (255,))
        bgc.alpha_composite(canvas, (150, 120))
        save_jpg(bgc, PRESS / "the-last-lexicon-logo-on-ink.jpg", quality=92)


def main():
    if not RES.exists():
        sys.exit(f"Game source not found at {WB} (set WORDBOUND=/path/to/wordbound)")
    PRESS.mkdir(parents=True, exist_ok=True)
    build_fonts()
    wide = build_hero()
    build_og(wide)
    build_realms()
    build_cast()
    build_shots()
    build_icons()
    build_logo()
    print("done")


if __name__ == "__main__":
    main()
