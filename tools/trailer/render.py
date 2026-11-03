#!/usr/bin/env python3
"""Render The Last Lexicon trailers from the game's own art, voices and music.

    WORDBOUND=/path/to/wordbound python3 tools/trailer/render.py wide       # 16:9 story trailer
    WORDBOUND=/path/to/wordbound python3 tools/trailer/render.py vertical   # 9:16 social teaser
    ... render.py wide --preview 5,20,33     # write single frames to tools/trailer/build/, no encode
    ... render.py wide --poster              # preview the poster frame only
    ... render.py wide --reuse-master        # re-mix audio / re-encode without re-rendering frames

Needs Python 3 with Pillow, and ffmpeg/ffprobe on PATH. WORDBOUND defaults to
../wordbound next to this repo; the game repo is only read. Outputs go to
assets/video/: <name>.mp4 (H.264 + AAC, faststart), <name>.jpg (poster) and
<name>.vtt (captions). Intermediate files go to tools/trailer/build/ (git-ignored).

Everything is deterministic: frames are composited in Python with sub-pixel
Ken Burns moves (no ffmpeg zoompan jitter), then piped to x264; the audio is
mixed in one ffmpeg graph (voice lines loudness-matched, music ducked under
voice, final two-pass loudnorm to -16 LUFS / -1.5 dBTP).
"""
import json
import math
import os
import random
import re
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
WB = Path(os.environ.get("WORDBOUND", ROOT.parent / "wordbound")).resolve()
RES = WB / "Assets/_Project/Resources"
STAGES = RES / "Stages"
CAST = STAGES / "Cast"
AUDIO = WB / "Assets/_Project/Audio"
FONTS = WB / "Assets/_Project/Art/Fonts"
SHOTS = WB / "docs/store/the-last-lexicon/screenshots/ios-6.9"
BUILD = HERE / "build"
OUTDIR = ROOT / "assets/video"

FPS = 30
INK = (11, 15, 28)
INK2 = (20, 26, 48)
GOLD = (232, 179, 60)
PARCH = (243, 233, 210)

# --------------------------------------------------------------------------------------
# small helpers


def ease(t):
    t = min(1.0, max(0.0, t))
    return 0.5 - 0.5 * math.cos(math.pi * t)


def ramp(t, a, b):
    if b <= a:
        return 1.0 if t >= b else 0.0
    return min(1.0, max(0.0, (t - a) / (b - a)))


def lerp(a, b, k):
    return a + (b - a) * k


def stage_art(stage, name="place"):
    for ext in (".png", ".jpg"):
        p = STAGES / stage / (name + ext)
        if p.exists():
            return p
    raise FileNotFoundError(stage)


_cache = {}


def img(path, mode="RGBA"):
    key = (str(path), mode)
    if key not in _cache:
        _cache[key] = Image.open(path).convert(mode)
    return _cache[key]


def trim(im):
    box = im.getchannel("A").getbbox()
    return im.crop(box) if box else im


def font(size, family="Cinzel", weight=None):
    f = ImageFont.truetype(str(FONTS / f"{family}.ttf"), size)
    if weight:
        f.set_variation_by_axes([weight])
    return f


def mul_alpha(im, k):
    if k >= 0.999:
        return im
    r, g, b, a = im.split()
    a = a.point(lambda v: int(v * k))
    return Image.merge("RGBA", (r, g, b, a))


def shadowed(im, radius=10, strength=0.85, pad=24):
    """Text/overlay with a soft dark halo behind it (legible over bright art)."""
    w, h = im.width + pad * 2, im.height + pad * 2
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sh = Image.new("RGBA", (w, h), (4, 5, 12, 0))
    a = Image.new("L", (w, h), 0)
    a.paste(im.getchannel("A"), (pad, pad))
    a = a.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(radius)).point(lambda v: min(255, int(v * strength * 1.6)))
    sh.putalpha(a)
    out.alpha_composite(sh)
    out.alpha_composite(im, (pad, pad))
    return out


def graded(path, bright=1.0, tint=(1.0, 1.0, 1.0), sat=1.0):
    key = ("graded", str(path), bright, tint, sat)
    if key in _cache:
        return _cache[key]
    im = img(path, "RGB")
    if sat != 1.0:
        gray = im.convert("L").convert("RGB")
        im = Image.blend(gray, im, sat)
    r, g, b = im.split()
    r = r.point(lambda v: min(255, int(v * bright * tint[0])))
    g = g.point(lambda v: min(255, int(v * bright * tint[1])))
    b = b.point(lambda v: min(255, int(v * bright * tint[2])))
    out = Image.merge("RGB", (r, g, b))
    _cache[key] = out
    return out


def kb(src, W, H, k, a, b):
    """Ken Burns: a/b = (cx, cy, zoom) in source fractions; zoom 1 = cover."""
    cx = lerp(a[0], b[0], k)
    cy = lerp(a[1], b[1], k)
    z = lerp(a[2], b[2], k)
    sw, sh = src.size
    s = max(W / sw, H / sh) * z
    vw, vh = W / s, H / s
    x0 = min(max(cx * sw - vw / 2, 0), sw - vw)
    y0 = min(max(cy * sh - vh / 2, 0), sh - vh)
    return src.transform((W, H), Image.AFFINE, (1 / s, 0, x0, 0, 1 / s, y0), Image.BICUBIC)


def paste_sub(canvas, im, x, y, alpha=1.0):
    """Alpha-composite im at a fractional position (premultiplied resample)."""
    ix, iy = math.floor(x), math.floor(y)
    fx, fy = x - ix, y - iy
    if alpha < 0.999:
        im = mul_alpha(im, alpha)
    if fx > 0.01 or fy > 0.01:
        p = im.convert("RGBa").transform((im.width + 1, im.height + 1), Image.AFFINE, (1, 0, -fx, 0, 1, -fy), Image.BICUBIC)
        im = p.convert("RGBA")
    canvas.alpha_composite(im, (ix, iy)) if (ix >= 0 and iy >= 0 and ix + im.width <= canvas.width and iy + im.height <= canvas.height) else _safe_comp(canvas, im, ix, iy)


def _safe_comp(canvas, im, ix, iy):
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    layer.paste(im, (ix, iy))
    canvas.alpha_composite(layer)


def actor(name, height=None, width=None, flip=False, mul=None, frame=None):
    key = ("actor", name, height, width, flip, mul)
    if key in _cache:
        return _cache[key]
    a = trim(img(CAST / f"{name}.png"))
    if flip:
        a = a.transpose(Image.FLIP_LEFT_RIGHT)
    s = (height / a.height) if height else (width / a.width)
    a = a.resize((max(1, round(a.width * s)), max(1, round(a.height * s))), Image.LANCZOS)
    if mul:
        r, g, b, al = a.split()
        r = r.point(lambda v: min(255, int(v * mul[0])))
        g = g.point(lambda v: min(255, int(v * mul[1])))
        b = b.point(lambda v: min(255, int(v * mul[2])))
        a = Image.merge("RGBA", (r, g, b, al))
    _cache[key] = a
    return a


def shadow_for(w):
    key = ("shadow", w)
    if key not in _cache:
        s = Image.new("RGBA", (int(w * 1.3) + 40, 60), (0, 0, 0, 0))
        ImageDraw.Draw(s).ellipse((20, 18, 20 + w * 1.3, 42), fill=(4, 5, 10, 130))
        _cache[key] = s.filter(ImageFilter.GaussianBlur(9))
    return _cache[key]


def put_actor(canvas, a, cx, feet, alpha=1.0, shadow=True):
    if shadow:
        sh = shadow_for(int(a.width * 0.8))
        paste_sub(canvas, sh, cx - sh.width / 2, feet - 30, alpha)
    paste_sub(canvas, a, cx - a.width / 2, feet - a.height, alpha)


def vignette(W, H, strength=0.6):
    key = ("vig", W, H, strength)
    if key in _cache:
        return _cache[key]
    m = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(m)
    steps = 50
    for i in range(steps):
        t = i / (steps - 1)
        a = int(255 * strength * (1 - t) ** 2.2)
        inset = t * min(W, H) * 0.42
        d.rounded_rectangle((inset * W / min(W, H) * 0.6, inset, W - inset * W / min(W, H) * 0.6, H - inset), radius=int(min(W, H) * 0.2), outline=a, width=int(min(W, H) * 0.02))
    m = m.filter(ImageFilter.GaussianBlur(min(W, H) * 0.06))
    v = Image.new("RGBA", (W, H), (4, 5, 12, 255))
    v.putalpha(m)
    _cache[key] = v
    return v


def card_bg(W, H):
    key = ("cardbg", W, H)
    if key in _cache:
        return _cache[key]
    bg = Image.new("RGB", (W, H), INK)
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    R = int(max(W, H) * 0.55)
    for r in range(R, 0, -8):
        t = r / R
        gd.ellipse((W / 2 - r * 1.25, H * 0.5 - r * 0.8, W / 2 + r * 1.25, H * 0.5 + r * 0.8), fill=(64, 48, 24, int(70 * (1 - t) ** 1.6)))
    glow = glow.filter(ImageFilter.GaussianBlur(40))
    bg = bg.convert("RGBA")
    bg.alpha_composite(glow)
    # faint paper grain (static, low contrast so it compresses)
    rnd = random.Random(7)
    grain = Image.new("L", (W // 4, H // 4))
    grain.putdata([128 + rnd.randint(-10, 10) for _ in range(grain.width * grain.height)])
    grain = grain.resize((W, H), Image.BICUBIC).filter(ImageFilter.GaussianBlur(1.2))
    tex = Image.new("RGBA", (W, H), (255, 240, 210, 0))
    tex.putalpha(grain.point(lambda v: max(0, v - 128)))
    bg.alpha_composite(tex)
    _cache[key] = bg.convert("RGB")
    return _cache[key]


def motes(canvas, t, seed=3, n=18):
    W, H = canvas.size
    rnd = random.Random(seed)
    d = ImageDraw.Draw(canvas)
    for i in range(n):
        x0, y0 = rnd.random() * W, rnd.random() * H
        sp = 6 + rnd.random() * 14
        ph = rnd.random() * 6.28
        x = (x0 + math.sin(t * 0.4 + ph) * 18) % W
        y = (y0 - t * sp) % H
        r = 1.2 + rnd.random() * 2.2
        a = int(60 + 90 * (0.5 + 0.5 * math.sin(t * 1.3 + ph)))
        d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 210, 130, a))


# --------------------------------------------------------------------------------------
# text


def tracked(text, fnt, fill, tracking=0.0):
    tmp = ImageDraw.Draw(Image.new("L", (4, 4)))
    extra = fnt.size * tracking
    ws = [tmp.textlength(c, font=fnt) for c in text]
    asc, desc = fnt.getmetrics()
    w = int(sum(ws) + extra * max(0, len(text) - 1)) + 12
    h = asc + desc + 12
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    x = 6
    for c, cw in zip(text, ws):
        d.text((x, 6), c, font=fnt, fill=fill)
        x += cw + extra
    return im


def gold_fill(mask_im):
    """Turn an RGBA text image into a vertical gold gradient (keeps alpha)."""
    w, h = mask_im.size
    grad = Image.new("RGBA", (w, h))
    gd = ImageDraw.Draw(grad)
    top, mid, bot = (255, 236, 178), (238, 190, 78), (182, 122, 36)
    for y in range(h):
        t = y / max(1, h - 1)
        if t < 0.55:
            k = t / 0.55
            c = tuple(round(lerp(top[i], mid[i], k)) for i in range(3))
        else:
            k = (t - 0.55) / 0.45
            c = tuple(round(lerp(mid[i], bot[i], k)) for i in range(3))
        gd.line([(0, y), (w, y)], fill=c + (255,))
    grad.putalpha(mask_im.getchannel("A"))
    return grad


def text_block(lines, W):
    """lines: list of (text, kind). Returns a centered RGBA block."""
    rendered = []
    for text, kind in lines:
        if kind == "title":
            im = gold_fill(tracked(text, font(int(W * 0.040), weight=600), (255, 255, 255, 255), 0.06))
        elif kind == "big":
            im = gold_fill(tracked(text, font(int(W * 0.085), weight=700), (255, 255, 255, 255), 0.07))
        elif kind == "huge":
            im = gold_fill(tracked(text, font(int(W * 0.105), weight=700), (255, 255, 255, 255), 0.07))
        elif kind == "eyebrow":
            im = tracked(text, font(int(W * 0.0155), weight=600), PARCH + (225,), 0.24)
        elif kind == "serif":
            im = tracked(text, font(int(W * 0.03), family="EBGaramond"), PARCH + (255,), 0.0)
        elif kind == "serifgold":
            im = tracked(text, font(int(W * 0.026), family="EBGaramond", weight=500), GOLD + (255,), 0.0)
        elif kind == "url":
            im = tracked(text, font(int(W * 0.017), weight=600), PARCH + (200,), 0.16)
        elif kind == "rule":
            im = rule(int(W * 0.16))
        else:
            raise ValueError(kind)
        rendered.append(trim(im) if kind != "rule" else im)
    return rendered


def rule(w):
    h = 22 + 36
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cy = h // 2
    d.line((0, cy, w / 2 - 14, cy), fill=GOLD + (200,), width=2)
    d.line((w / 2 + 14, cy, w, cy), fill=GOLD + (200,), width=2)
    d.polygon([(w / 2, cy - 7), (w / 2 + 7, cy), (w / 2, cy + 7), (w / 2 - 7, cy)], fill=GOLD + (255,))
    return im


def stack(canvas, items, cy, gap, alphas=None):
    total = sum(i.height for i in items) + gap * (len(items) - 1)
    y = cy - total / 2
    for n, it in enumerate(items):
        a = 1.0 if alphas is None else alphas[n]
        if a > 0.001:
            paste_sub(canvas, it, round(canvas.width / 2 - it.width / 2), round(y), a)
        y += it.height + gap


# --------------------------------------------------------------------------------------
# particles: black snow


class Snow:
    def __init__(self, W, H, n=150, seed=11, scale=1.0):
        rnd = random.Random(seed)
        sprites = [img(RES / f"Journey011/snow_{i:02d}.png") for i in range(8)]
        self.W, self.H = W, H
        self.flakes = []
        for _ in range(n):
            depth = rnd.random()
            size = int((14 + 44 * depth ** 1.5) * scale)
            sp = sprites[rnd.randrange(8)].resize((size, size), Image.LANCZOS)
            sp = mul_alpha(sp, 0.7 + 0.3 * depth)
            if depth < 0.35:
                sp = sp.filter(ImageFilter.GaussianBlur(1.2))
            self.flakes.append(dict(
                x=rnd.random() * W, y=rnd.random() * H, vy=(40 + 90 * depth) * scale,
                vx=(-14 - 22 * depth) * scale, sway=rnd.random() * 6.28, sp=sp))

    def draw(self, canvas, t, alpha=1.0):
        for f in self.flakes:
            x = (f["x"] + f["vx"] * t + math.sin(t * 0.9 + f["sway"]) * 14) % (self.W + 60) - 30
            y = (f["y"] + f["vy"] * t) % (self.H + 60) - 30
            sp = f["sp"] if alpha >= 0.999 else mul_alpha(f["sp"], alpha)
            canvas.alpha_composite(sp, (int(x), int(y))) if 0 <= int(x) < self.W - sp.width and 0 <= int(y) < self.H - sp.height else None


# --------------------------------------------------------------------------------------
# phone frame


def phone(screen_h, shots_list):
    """Return (frame RGBA, screen box, [resized screenshots])."""
    sw = round(screen_h * 1290 / 2796)
    pad = round(screen_h * 0.022)
    rad = round(screen_h * 0.07)
    fw, fh = sw + pad * 2, screen_h + pad * 2
    frame = Image.new("RGBA", (fw + 80, fh + 80), (0, 0, 0, 0))
    sh = Image.new("RGBA", frame.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((40, 52, 40 + fw, 52 + fh), radius=rad + pad, fill=(0, 0, 0, 170))
    frame.alpha_composite(sh.filter(ImageFilter.GaussianBlur(22)))
    d = ImageDraw.Draw(frame)
    d.rounded_rectangle((40, 40, 40 + fw, 40 + fh), radius=rad + pad, fill=(14, 14, 18, 255), outline=(150, 118, 58, 255), width=3)
    d.rounded_rectangle((44, 44, 36 + fw, 36 + fh), radius=rad + pad - 4, outline=(40, 40, 46, 255), width=2)
    box = (40 + pad, 40 + pad, 40 + pad + sw, 40 + pad + screen_h)
    mask = Image.new("L", (sw, screen_h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, sw - 1, screen_h - 1), radius=rad, fill=255)
    screens = []
    for p in shots_list:
        s = img(SHOTS / p, "RGB").resize((sw, screen_h), Image.LANCZOS).convert("RGBA")
        s.putalpha(mask)
        screens.append(s)
    # dynamic-island pill drawn on top later
    island = Image.new("RGBA", (round(sw * 0.3), round(screen_h * 0.028)), (0, 0, 0, 0))
    ImageDraw.Draw(island).rounded_rectangle((0, 0, island.width - 1, island.height - 1), radius=island.height // 2, fill=(0, 0, 0, 255))
    return frame, box, screens, island


# --------------------------------------------------------------------------------------
# voices and captions

VOICE = {
    # key: (stage, line id, trim start, trim end, speaker, text)
    "a05": ("W01-S01", "a05", 1.22, 6.80, "MAEVE", "Last night, at the Festival of First Light, the tenth lamp turned black."),
    "a08": ("W01-S01", "a08", 4.28, 9.72, "MAEVE", "They call it keeping. Every word they take makes the city quieter."),
    "v3s0_4": ("W01-S01", "v3s0_4", 0.0, 4.95, "ALARIC VOSS", "I have waited twenty-four years to learn your name. I am a patient man."),
    "v3s0_5": ("W01-S01", "v3s0_5", 0.0, 1.49, "ALARIC VOSS", "I can wait a little longer."),
    "a11": ("W01-S01", "a11", 4.10, 8.18, "MAEVE", "The Book of Ten Lamps has waited a long time for a reader like you."),
    "q04b": ("W01-S03", "q04", 3.96, 6.62, "QUILL", "Lamp words, dawn words, shine words."),
    "n06": ("W01-S02", "n06", 1.96, 4.28, "NIMA", "Words can heal, too. Try one!"),
    "v3a2": ("W01-S20", "v3a2", 0.0, 3.40, "QUILL", "One lamp, lit by a thousand hands. Nine to go."),
    "n01": ("W01-S02", "n01", 1.55, 5.42, "NIMA", "Hello, reader. I'm Nima. I live in the margins of your book."),
    "q01a": ("W01-S03", "q01", 0.0, 1.88, "QUILL", "Brass raven, Quill by name."),
    "q01b": ("W01-S03", "q01", 4.16, 6.97, "QUILL", "Try not to look so surprised; it wastes daylight."),
    "b01": ("W01-S01", "b01", 0.0, 5.38, "ASHWING VARO", "Stop there, scholar. By order of the Black Index, this gate is closed."),
    "b04": ("W01-S01", "b04", 0.0, 3.14, "AREN", "Protection that cannot be refused has another name."),
    "a10": ("W01-S01", "a10", 0.0, 1.95, "AREN", "Then someone has to stand against him."),
}


def voice_path(key):
    st, lid = VOICE[key][0], VOICE[key][1]
    return STAGES / st / "voices" / f"{lid}.mp3"


def voice_len(key):
    v = VOICE[key]
    return v[3] - v[2]


def cue_windows(spec):
    """(key, start, end) for every voice line; shared by the .vtt and the burned-in subtitles."""
    cues = sorted(spec["cues"], key=lambda c: c[1])
    out = []
    for n, (key, st) in enumerate(cues):
        end = st + voice_len(key) + 0.25
        if n + 1 < len(cues):
            end = min(end, cues[n + 1][1] - 0.05)
        out.append((key, st, end))
    return out


def subtitle_img(text, W, max_w):
    """One burned-in subtitle: EB Garamond on a soft dark halo, in as few balanced lines as fit max_w.
    Sized to stay readable when the 16:9 video plays at phone width."""
    f = font(int(W * 0.034), family="EBGaramond", weight=500)
    tmp = ImageDraw.Draw(Image.new("L", (4, 4)))
    words = text.split()
    width = lambda ws: tmp.textlength(" ".join(ws), font=f)

    def best(ws, n):
        # split ws into n lines minimising the widest line (n <= 3, lines are short)
        if n == 1:
            return [ws], width(ws)
        top = None
        for i in range(1, len(ws) - n + 2):
            rest, rw = best(ws[i:], n - 1)
            w = max(width(ws[:i]), rw)
            if top is None or w < top[1]:
                top = ([ws[:i]] + rest, w)
        return top
    for n in range(1, 4):
        lines, w = best(words, min(n, len(words)))
        if w <= max_w:
            break
    ims = [trim(tracked(" ".join(l), f, PARCH + (255,), 0.0)) for l in lines]
    gap = int(f.size * 0.22)
    block = Image.new("RGBA", (max(i.width for i in ims), sum(i.height for i in ims) + gap * (len(ims) - 1)), (0, 0, 0, 0))
    y = 0
    for im in ims:
        block.alpha_composite(im, ((block.width - im.width) // 2, y))
        y += im.height + gap
    return shadowed(block, radius=16, strength=1.0, pad=36)


# --------------------------------------------------------------------------------------
# timelines


class Shot:
    def __init__(self, start, end, draw, fade=0.6, fade_out_black=0.0):
        self.start, self.end, self.draw, self.fade, self.fob = start, end, draw, fade, fade_out_black


def build_wide():
    W, H = 1920, 1080
    vig = vignette(W, H, 0.62)
    snow = Snow(W, H, n=230, seed=11)
    shots = []
    cues = []  # (key, start)

    def bg_shot(stage_path, a, b, dur, bright=1.0, tint=(1, 1, 1), sat=1.0, extra=None, vig_on=True):
        src = graded(stage_path, bright, tint, sat)

        def draw(tl):
            frame = kb(src, W, H, ease(tl / dur), a, b).convert("RGBA")
            if extra:
                extra(frame, tl)
            if vig_on:
                frame.alpha_composite(vig)
            return frame
        return draw

    # A — Lumenfall road (0 - 8.4)
    t0 = 0.0
    pres = shadowed(text_block([("WORDBOUND GAMES PRESENTS", "eyebrow")], W)[0], radius=14, strength=0.9, pad=40)

    def a_extra(fr, tl):
        al = ramp(tl, 0.9, 1.7) * (1 - ramp(tl, 4.0, 4.8))
        if al > 0:
            paste_sub(fr, pres, W / 2 - pres.width / 2, H * 0.08, al)
    shots.append(Shot(0.0, 8.4, bg_shot(RES / "Opening010/panorama.png", (0.40, 0.5, 1.0), (0.60, 0.46, 1.16), 8.4, extra=a_extra), fade=1.2))
    cues.append(("a05", 1.3))

    # B — Festival Gate under black snow (7.8 - 14.4)
    def b_extra(fr, tl):
        snow.draw(fr, tl + 3.0)
    shots.append(Shot(7.8, 14.4, bg_shot(RES / "Journey011/festival_gate.png", (0.55, 0.42, 1.04), (0.58, 0.40, 1.18), 6.6, bright=0.72, tint=(0.92, 0.95, 1.08), sat=0.75, extra=b_extra)))
    cues.append(("a08", 8.5))

    # C — card
    def card(lines, dur, delays=None, seed=1):
        items = text_block(lines, W)
        delays = delays or [0.35] * len(items)

        def draw(tl):
            fr = card_bg(W, H).convert("RGBA")
            motes(fr, tl, seed=seed)
            alphas = [ramp(tl, d, d + 0.7) * (1 - ramp(tl, dur - 0.55, dur - 0.05)) for d in delays]
            stack(fr, items, H / 2, int(H * 0.03), alphas)
            return fr
        return draw
    shots.append(Shot(13.8, 16.8, card([("Someone is erasing", "title"), ("the world's words.", "title"), ("", "rule")], 3.0, [0.35, 0.65, 1.0], seed=2)))

    # D — the Black Index, the Curator (16.2 - 23.6)
    voss = actor("voss", height=640, mul=(0.78, 0.76, 0.82))

    def d_extra(fr, tl):
        al = ramp(tl, 0.5, 1.6)
        put_actor(fr, voss, W * 0.66 - tl * 6, H * 0.94, al)
    shots.append(Shot(16.2, 23.6, bg_shot(stage_art("W10-S19"), (0.42, 0.45, 1.0), (0.48, 0.42, 1.10), 7.4, bright=0.62, tint=(0.95, 0.95, 1.08), sat=0.8, extra=d_extra)))
    cues += [("v3s0_4", 16.9), ("v3s0_5", 22.15)]

    # E — the beacon terrace: Maeve gives Aren the Book (23.0 - 28.2)
    aren_e = actor("aren", height=560)
    maeve_e = actor("maeve", height=524, flip=True)

    def e_extra(fr, tl):
        al = ramp(tl, 0.0, 0.6)
        put_actor(fr, aren_e, W * 0.345 + tl * 4, H * 0.95, al)
        put_actor(fr, maeve_e, W * 0.655 - tl * 4, H * 0.95, al)
    shots.append(Shot(23.0, 28.2, bg_shot(stage_art("W01-S20"), (0.50, 0.46, 1.02), (0.52, 0.44, 1.10), 5.2, extra=e_extra)))
    cues.append(("a11", 23.7))

    # F — card: the mechanic
    shots.append(Shot(27.6, 30.8, card([("Spell a word.", "big"), ("Its meaning becomes magic.", "title"), ("", "rule")], 3.2, [0.35, 1.15, 1.5], seed=4)))

    # G — gameplay in a phone frame (30.2 - 38.6)
    frame, box, screens, island = phone(840, ["01.png", "04.png", "07.png"])
    schools = ["flame", "frost", "storm", "light", "ward", "mend", "echo", "wild", "mind", "wing"]
    icons = [img(RES / f"Spells/Icons/school_{s}.png").resize((96, 96), Image.LANCZOS) for s in schools]
    labels = [trim(tracked(s.upper(), font(19, weight=600), PARCH + (230,), 0.16)) for s in schools]
    words = trim(tracked("FIRE BURNS  ·  WALL SHIELDS  ·  HEAL MENDS", font(24, weight=600), GOLD + (255,), 0.12))
    longer = trim(gold_fill(tracked("Longer words hit harder.", font(46, weight=600), (255, 255, 255, 255), 0.04)))
    gdur = 8.4

    def g_draw(tl):
        fr = card_bg(W, H).convert("RGBA")
        motes(fr, tl, seed=5)
        px, py = W * 0.30 - frame.width / 2, H / 2 - frame.height / 2 + 8 - tl * 2.0
        paste_sub(fr, frame, px, py)
        # screenshots cross-fade inside the frame
        seg = [0.0, 3.1, 6.0]
        for i, s in enumerate(screens):
            a = ramp(tl, seg[i], seg[i] + 0.5) if i else 1.0
            if i + 1 < len(seg) and tl > seg[i + 1] + 0.5:
                continue
            if a > 0:
                paste_sub(fr, s, px + box[0], py + box[1], a)
        paste_sub(fr, island, px + box[0] + (box[2] - box[0]) / 2 - island.width / 2, py + box[1] + 14)
        # school icons appear one by one on the right (2 rows of 5)
        gx, gy = W * 0.555, H * 0.27
        for i, (ic, lb) in enumerate(zip(icons, labels)):
            a = ramp(tl, 0.5 + i * 0.22, 0.9 + i * 0.22)
            if a <= 0:
                continue
            cx = gx + (i % 5) * 150
            cy = gy + (i // 5) * 190
            paste_sub(fr, ic, cx - ic.width / 2 + 60, cy, a)
            paste_sub(fr, lb, cx - lb.width / 2 + 60, cy + 108, a)
        a = ramp(tl, 3.0, 3.7)
        if a > 0:
            paste_sub(fr, words, gx + 360 - words.width / 2, H * 0.67, a)
        a = ramp(tl, 6.4, 7.1)
        if a > 0:
            paste_sub(fr, longer, gx + 360 - longer.width / 2, H * 0.75, a)
        return fr
    shots.append(Shot(30.2, 38.6, g_draw))
    sub_zones = [(30.2, 38.6, W * 0.555 + 360, W * 0.40)]  # gx + 360, as in g_draw
    cues += [("q04b", 31.2), ("n06", 34.4)]

    # H — card: ten realms
    shots.append(Shot(38.0, 40.6, card([("Ten realms.", "big"), ("One book.", "title"), ("", "rule")], 2.6, [0.3, 0.9, 1.2], seed=6)))

    # I — realm montage (40.0 - 49.2)
    realms = [
        ("W01-S19", "I", "LUMENFALL"), ("W02-S14", "II", "THE VERDANT CODEX"), ("W03-S13", "III", "BRASSHAVEN COLLEGIUM"),
        ("W04-S01", "IV", "CELESTIAL ARCHIPELAGO"), ("W05-S02", "V", "NACREUM"), ("W06-S20", "VI", "THE CARNIVAL OF LIVING INK"),
        ("W07-S10", "VII", "THE IVORY LABYRINTH"), ("W08-S13", "VIII", "THE ATLAS WASTES"), ("W09-S03", "IX", "THE SCARLET MERIDIAN"),
        ("W10-S17", "X", "THE BLACK INDEX"),
    ]
    rstart, rdur, rx = 40.0, 0.98, 0.28
    for n, (st, num, name) in enumerate(realms):
        s0 = rstart + n * (rdur)
        cap = shadowed(trim(tracked(f"{num}  ·  {name}", font(36, weight=600), PARCH + (255,), 0.16)), radius=12, strength=0.8, pad=30)
        capshadow = None
        dirn = 1 if n % 2 == 0 else -1

        def mk(st=st, cap=cap, capshadow=capshadow, dirn=dirn):
            src = graded(stage_art(st))
            d = rdur + rx

            def draw(tl):
                k = ease(tl / d)
                fr = kb(src, W, H, k * 0.7 + 0.15, (0.5 - 0.03 * dirn, 0.40, 1.22), (0.5 + 0.03 * dirn, 0.38, 1.32)).convert("RGBA")
                fr.alpha_composite(vig)
                a = ramp(tl, 0.15, 0.4) * (1 - ramp(tl, d - rx, d - rx * 0.4))
                paste_sub(fr, cap, 96 - 30, 64 - 30, a)
                return fr
            return draw
        shots.append(Shot(s0, s0 + rdur + rx, mk(), fade=rx))
    cues.append(("v3a2", 40.8))
    rend = rstart + len(realms) * rdur + rx  # ~50.1

    # J — Nima at the Scholars' Market
    nima = actor("nima", height=330)
    jst = rend - 0.5

    def j_extra(fr, tl):
        al = ramp(tl, 0.3, 1.0)
        put_actor(fr, nima, W * 0.60 - tl * 5, H * 0.70 + 10 * math.sin(tl * 2.6), al, shadow=False)
    shots.append(Shot(jst, jst + 5.2, bg_shot(stage_art("W01-S02", "market_street"), (0.45, 0.45, 1.05), (0.52, 0.43, 1.14), 5.2, extra=j_extra)))
    cues.append(("n01", jst + 0.5))

    # K — Quill over the amphitheatre (wing flap = the game's two frames)
    q1 = actor("quill", width=360)
    q2 = trim(img(CAST / "quill_f2.png"))
    q2 = q2.resize((round(q2.width * 360 / trim(img(CAST / "quill.png")).width), round(q2.height * 360 / trim(img(CAST / "quill.png")).width)), Image.LANCZOS)
    kst = jst + 4.6

    def k_extra(fr, tl):
        q = q1 if int(tl * 6) % 2 == 0 else q2
        x = W * 0.78 - tl * 95
        y = H * 0.30 + 16 * math.sin(tl * 2.2)
        paste_sub(fr, q, x - q.width / 2, y, ramp(tl, 0.0, 0.5))
    shots.append(Shot(kst, kst + 5.8, bg_shot(stage_art("W01-S03"), (0.46, 0.40, 1.04), (0.54, 0.40, 1.12), 5.8, extra=k_extra)))
    cues += [("q01a", kst + 0.5), ("q01b", kst + 2.75)]

    # L — Ashwing Varo holds Festival Gate
    ash = actor("ashwing", height=600, mul=(0.85, 0.85, 0.9))
    lst = kst + 5.2

    def l_extra(fr, tl):
        put_actor(fr, ash, W * 0.66 - tl * 5, H * 0.96, ramp(tl, 0.1, 0.8))
        snow.draw(fr, tl + 12.0)
    shots.append(Shot(lst, lst + 6.0, bg_shot(RES / "Journey011/festival_gate.png", (0.62, 0.42, 1.12), (0.60, 0.42, 1.2), 6.0, bright=0.72, tint=(0.92, 0.95, 1.08), sat=0.75, extra=l_extra)))
    cues.append(("b01", lst + 0.45))

    # M — Aren answers
    aren_m = actor("aren", height=620, mul=(0.88, 0.88, 0.92))
    mst = lst + 5.6

    def m_extra(fr, tl):
        put_actor(fr, aren_m, W * 0.34 + tl * 5, H * 0.97, ramp(tl, 0.0, 0.6))
        snow.draw(fr, tl + 20.0)
    shots.append(Shot(mst, mst + 4.0, bg_shot(RES / "Journey011/festival_gate.png", (0.40, 0.42, 1.12), (0.42, 0.42, 1.2), 4.0, bright=0.72, tint=(0.92, 0.95, 1.08), sat=0.75, extra=m_extra)))
    cues.append(("b04", mst + 0.6))

    # N — Lantern Avenue, Aren sets out
    aren_n = actor("aren", height=520, mul=(0.86, 0.82, 0.80))
    nst = mst + 3.6

    def n_extra(fr, tl):
        put_actor(fr, aren_n, W * 0.42 + tl * 6, H * 0.93, 1.0)
    shots.append(Shot(nst, nst + 3.6, bg_shot(stage_art("W01-S16"), (0.48, 0.45, 1.0), (0.50, 0.42, 1.12), 3.6, extra=n_extra)))
    cues.append(("a10", nst + 0.7))

    # O — end title
    ost = nst + 3.2
    odur = 7.4
    items = text_block([("BOOK ONE  ·  THE UNWRITTEN HEIR", "eyebrow"), ("THE LAST", "big"), ("LEXICON", "huge"), ("", "rule"),
                        ("Coming soon to iOS and Android", "serifgold"), ("WORDBOUNDGAMES.COM", "url")], W)
    delays = [0.9, 0.4, 0.55, 1.2, 1.5, 2.0]

    def o_draw(tl):
        fr = card_bg(W, H).convert("RGBA")
        motes(fr, tl, seed=9, n=26)
        alphas = [ramp(tl, d, d + 0.8) for d in delays]
        stack(fr, items, H / 2, int(H * 0.022), alphas)
        return fr
    shots.append(Shot(ost, ost + odur, o_draw, fade=0.6, fade_out_black=1.0))
    total = ost + odur
    music = dict(menu=(0.0, 28.0), battle=(27.6, ost + 4.5), stinger=ost + 0.15)
    sfx = [("sfx_book.wav", 27.25, -6), ("sfx_valid_submit.wav", 33.9, -10), ("sfx_paper_flutter.wav", kst + 0.2, -12)]
    return dict(name="the-last-lexicon-trailer", W=W, H=H, shots=shots, cues=cues, total=total, music=music, sfx=sfx,
                poster_t=ost + 3.4, vbr="2300k", vmax="4000k", subtitles=True, sub_zones=sub_zones)


def build_vertical():
    W, H = 1080, 1920
    shots, cues = [], []
    art_top, art_h = 360, 1180
    vig = vignette(W, art_h, 0.5)
    snow = Snow(W, art_h, n=150, seed=5, scale=1.0)
    head_font = font(58, weight=600)

    def header(text_lines):
        ims = [trim(gold_fill(tracked(t, head_font, (255, 255, 255, 255), 0.05))) for t in text_lines]
        return ims

    def caption_imgs(key):
        sp = VOICE[key][4]
        tx = VOICE[key][5]
        sp_im = trim(tracked(sp, font(26, weight=600), GOLD + (255,), 0.2))
        f = font(46, family="EBGaramond")
        words = tx.split()
        lines, cur = [], ""
        tmp = ImageDraw.Draw(Image.new("L", (4, 4)))
        for wd in words:
            test = (cur + " " + wd).strip()
            if tmp.textlength(test, font=f) > W - 150 and cur:
                lines.append(cur)
                cur = wd
            else:
                cur = test
        lines.append(cur)
        line_ims = [trim(tracked(l, f, PARCH + (255,), 0.0)) for l in lines]
        return [sp_im] + line_ims

    def framed(draw_art, head=None, caps=()):
        """caps: list of (key, start_local)."""
        cap_cache = {k: caption_imgs(k) for k, _ in caps}

        def draw(tl):
            fr = card_bg(W, H).convert("RGBA")
            art = draw_art(tl)
            # soft edges top/bottom of the art window
            fr.alpha_composite(art, (0, art_top))
            fade = Image.new("RGBA", (W, 90), (0, 0, 0, 0))
            fd = ImageDraw.Draw(fade)
            for y in range(90):
                fd.line([(0, y), (W, y)], fill=INK + (int(255 * (1 - y / 89) ** 1.5),))
            fr.alpha_composite(fade, (0, art_top))
            fr.alpha_composite(fade.transpose(Image.FLIP_TOP_BOTTOM), (0, art_top + art_h - 90))
            if head:
                a = ramp(tl, 0.2, 0.9)
                y = 150
                for im in head:
                    paste_sub(fr, im, W / 2 - im.width / 2, y, a)
                    y += im.height + 18
            for key, st in caps:
                ims = cap_cache[key]
                a = ramp(tl, st - 0.1, st + 0.15) * (1 - ramp(tl, st + voice_len(key) + 0.1, st + voice_len(key) + 0.35))
                if a <= 0:
                    continue
                y = art_top + art_h + 40
                for n, im in enumerate(ims):
                    paste_sub(fr, im, W / 2 - im.width / 2, y, a)
                    y += im.height + (18 if n == 0 else 12)
            return fr
        return draw

    def art_kb(stage_path, a, b, dur, bright=1.0, tint=(1, 1, 1), sat=1.0, extra=None):
        src = graded(stage_path, bright, tint, sat)

        def draw(tl):
            fr = kb(src, W, art_h, ease(tl / dur), a, b).convert("RGBA")
            if extra:
                extra(fr, tl)
            fr.alpha_composite(vig)
            return fr
        return draw

    # A — Festival Gate, black snow
    ash = actor("ashwing", height=520, mul=(0.85, 0.85, 0.9))

    def a_extra(fr, tl):
        put_actor(fr, ash, W * 0.70, art_h * 0.97, ramp(tl, 1.5, 2.4))
        snow.draw(fr, tl)
    shots.append(Shot(0.0, 6.4, framed(art_kb(RES / "Journey011/festival_gate.png", (0.55, 0.42, 1.0), (0.58, 0.42, 1.12), 6.4, 0.74, (0.92, 0.95, 1.08), 0.75, a_extra),
                                       header(["Someone is erasing", "the world's words."]), [("a05", 0.6)]), fade=0.8))
    cues.append(("a05", 0.6))

    # B — the Curator
    voss = actor("voss", height=600, mul=(0.78, 0.76, 0.82))

    def b_extra(fr, tl):
        put_actor(fr, voss, W * 0.55 - tl * 4, art_h * 0.96, ramp(tl, 0.3, 1.2))
    shots.append(Shot(5.8, 11.8, framed(art_kb(stage_art("W10-S19"), (0.45, 0.45, 1.0), (0.47, 0.43, 1.1), 6.0, 0.62, (0.95, 0.95, 1.08), 0.8, b_extra),
                                        header(["He calls it", "keeping."]), [("v3s0_4", 0.5)])))
    cues.append(("v3s0_4", 6.3))

    # C — gameplay
    frame, box, screens, island = phone(1080, ["01.png", "04.png"])

    def c_art(tl):
        fr = card_bg(W, art_h).convert("RGBA")
        motes(fr, tl, seed=8)
        px, py = W / 2 - frame.width / 2, art_h / 2 - frame.height / 2 + 10 - tl * 2
        paste_sub(fr, frame, px, py)
        paste_sub(fr, screens[0], px + box[0], py + box[1])
        a = ramp(tl, 3.7, 4.2)
        if a > 0:
            paste_sub(fr, screens[1], px + box[0], py + box[1], a)
        paste_sub(fr, island, px + box[0] + (box[2] - box[0]) / 2 - island.width / 2, py + box[1] + 16)
        return fr
    shots.append(Shot(11.2, 19.0, framed(c_art, header(["Spell a word.", "Its meaning becomes magic."]), [("q04b", 0.8), ("n06", 4.0)])))
    cues += [("q04b", 12.0), ("n06", 15.2)]

    # D — realm montage
    rl = [("W04-S01", "CELESTIAL ARCHIPELAGO"), ("W05-S02", "NACREUM"), ("W06-S20", "THE CARNIVAL OF LIVING INK"),
          ("W02-S14", "THE VERDANT CODEX"), ("W03-S13", "BRASSHAVEN COLLEGIUM")]
    head_d = header(["Ten realms.", "One book."])
    d0 = 18.4
    for n, (st, name) in enumerate(rl):
        cap = trim(tracked(name, font(30, weight=600), PARCH + (255,), 0.16))

        def mk(st=st, cap=cap, n=n):
            src = graded(stage_art(st))

            def art(tl):
                fr = kb(src, W, art_h, ease(tl / 1.1), (0.5, 0.4, 1.05), (0.5 + (0.03 if n % 2 else -0.03), 0.38, 1.13)).convert("RGBA")
                fr.alpha_composite(vig)
                return fr

            def draw(tl):
                fr = framed(art, head_d)(tl + (1.0 if n else 0.0))
                a = ramp(tl, 0.1, 0.35) * (1 - ramp(tl, 0.85, 1.0))
                paste_sub(fr, cap, W / 2 - cap.width / 2, art_top + art_h + 50, a)
                return fr
            return draw
        shots.append(Shot(d0 + n * 0.85, d0 + n * 0.85 + 1.1, mk(), fade=0.25))

    # E — end card
    ost = d0 + len(rl) * 0.85 + 0.0
    items = text_block([("BOOK ONE  ·  THE UNWRITTEN HEIR", "eyebrow"), ("THE LAST", "big"), ("LEXICON", "huge"), ("", "rule"),
                        ("Coming soon to iOS and Android", "serifgold"), ("WORDBOUNDGAMES.COM", "url")], 1650)
    # scale for portrait width
    items = items
    delays = [0.8, 0.3, 0.45, 1.1, 1.4, 1.8]
    odur = 6.2

    def o_draw(tl):
        fr = card_bg(W, H).convert("RGBA")
        motes(fr, tl, seed=9, n=30)
        alphas = [ramp(tl, d, d + 0.8) for d in delays]
        stack(fr, items, H * 0.47, 26, alphas)
        return fr
    shots.append(Shot(ost, ost + odur, o_draw, fade=0.5, fade_out_black=0.9))
    total = ost + odur
    music = dict(menu=None, battle=(0.0, ost + 3.0), stinger=ost + 0.1)
    sfx = [("sfx_valid_submit.wav", 14.6, -10)]
    return dict(name="the-last-lexicon-teaser-vertical", W=W, H=H, shots=shots, cues=cues, total=total, music=music, sfx=sfx,
                poster_t=ost + 3.0, vbr="2000k", vmax="3500k")


def key_art(W, H, k=1.0):
    """Lantern Avenue at night with the four friends (the site's hero composition)."""
    src = graded(stage_art("W01-S16"))
    fr = kb(src, W, H, 0, (0.47, 0.5, 1.0), (0.47, 0.5, 1.0)).convert("RGBA")
    night = (0.86, 0.82, 0.80)
    put_actor(fr, actor("aren", height=round(560 * k), mul=night), W - 715 * k, H - 70 * k)
    put_actor(fr, actor("maeve", height=round(524 * k), flip=True, mul=night), W - 420 * k, H - 70 * k)
    nima = actor("nima", height=round(200 * k), mul=(0.95, 0.93, 0.92))
    paste_sub(fr, nima, W - 230 * k - nima.width / 2, H - 390 * k - nima.height)
    q = actor("quill", width=round(250 * k))
    paste_sub(fr, q, W - 568 * k - q.width / 2, H - 660 * k - q.height)
    return fr


def poster_wide(W=1920, H=1080):
    fr = key_art(W, H)
    shade = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(shade)
    for x in range(W):
        t = min(1.0, max(0.0, (x - W * 0.22) / (W * 0.42)))
        d.line([(x, 0), (x, H)], fill=int(236 * (1 - t) ** 1.4))
    ink = Image.new("RGBA", (W, H), INK + (255,))
    ink.putalpha(shade)
    fr.alpha_composite(ink)
    fr.alpha_composite(vignette(W, H, 0.5))
    items = text_block([("BOOK ONE  ·  THE UNWRITTEN HEIR", "eyebrow"), ("THE LAST", "big"), ("LEXICON", "huge"), ("", "rule"),
                        ("Spell a word. Its meaning becomes magic.", "serif"), ("Coming soon to iOS and Android", "serifgold")], W * 0.86)
    total = sum(i.height for i in items) + 26 * (len(items) - 1)
    y = H / 2 - total / 2
    for it in items:
        paste_sub(fr, it, 130, round(y))
        y += it.height + 26
    return fr.convert("RGB")


def poster_vertical(W=1080, H=1920):
    fr = card_bg(W, H).convert("RGBA")
    art = key_art(1500, 1180, 0.92).crop((330, 0, 1410, 1180))
    fade = Image.new("L", art.size, 255)
    d = ImageDraw.Draw(fade)
    for y in range(140):
        d.line([(0, y), (art.width, y)], fill=int(255 * (y / 139) ** 1.2))
        d.line([(0, art.height - 1 - y), (art.width, art.height - 1 - y)], fill=int(255 * (y / 139) ** 1.2))
    art.putalpha(fade)
    fr.alpha_composite(art, (0, 330))
    top = text_block([("BOOK ONE  ·  THE UNWRITTEN HEIR", "eyebrow")], 1700)[0]
    paste_sub(fr, top, W / 2 - top.width / 2, 200)
    items = text_block([("THE LAST", "big"), ("LEXICON", "huge"), ("", "rule"), ("Coming soon to iOS and Android", "serifgold")], 1500)
    stack(fr, items, 1700, 18)
    return fr.convert("RGB")


# --------------------------------------------------------------------------------------
# frame compositor


def render_frame(spec, t):
    W, H = spec["W"], spec["H"]
    active = [s for s in spec["shots"] if s.start <= t < s.end]
    out = Image.new("RGB", (W, H), (0, 0, 0))
    for s in active:
        tl = t - s.start
        fr = s.draw(tl).convert("RGB")
        a = ramp(tl, 0, s.fade) if s.fade > 0 else 1.0
        if s.fob > 0:
            a *= 1 - ramp(tl, (s.end - s.start) - s.fob, (s.end - s.start))
        out = fr if a >= 0.999 and s is active[0] else Image.blend(out, fr, a)
    if spec.get("subtitles"):
        if "_subs" not in spec:
            # a shot can move its subtitles out of the way: sub_zones = [(t0, t1, centre_x, max_width)]
            def zone(t0):
                return next(((cx, mw) for a, b, cx, mw in spec.get("sub_zones", ()) if a <= t0 < b), (W / 2, W * 0.80))
            spec["_subs"] = [(st, end, zone(st)[0], subtitle_img(VOICE[key][5], W, zone(st)[1])) for key, st, end in cue_windows(spec)]
        for st, end, cx, im in spec["_subs"]:
            a = ramp(t, st - 0.08, st + 0.12) * (1 - ramp(t, end - 0.12, end + 0.08))
            if a > 0:
                out = out.convert("RGBA")
                paste_sub(out, im, cx - im.width / 2, H - im.height - H * 0.02, a)
                out = out.convert("RGB")
    return out


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode != 0:
        sys.stderr.write(r.stderr[-3000:])
        raise SystemExit(f"command failed: {' '.join(map(str, cmd[:6]))} ...")
    return r


def measure_lufs(path, ss, to):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-ss", f"{ss}", "-to", f"{to}", "-i", str(path),
                        "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True)
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)
    return float(m[-1]) if m else -20.0


def render_bus(inputs, graph, label, out, total):
    """Render one labelled bus of a filter graph to a WAV of exactly `total` seconds."""
    gfile = out.with_suffix(".graph.txt")
    gfile.write_text(graph + f";[{label}]apad=whole_dur={total:.3f},atrim=end={total:.3f},asetpts=N/SR/TB[out]")
    run(["ffmpeg", "-y", "-hide_banner", *inputs, "-filter_complex_script", str(gfile), "-map", "[out]",
         "-ar", "48000", "-ac", "2", "-c:a", "pcm_s24le", str(out)])
    return out


def build_audio(spec):
    """Voice bus + ducked music bus + stinger/SFX bus -> mixed -> two-pass loudnorm."""
    BUILD.mkdir(exist_ok=True)
    name = spec["name"]
    total = spec["total"]

    # 1. voices: trim, edge-fade, loudness-match each line to -17 LUFS, place on the timeline
    inputs, filters, labels, windows = [], [], [], []
    for n, (key, st) in enumerate(spec["cues"]):
        v = VOICE[key]
        p = voice_path(key)
        ss, to = max(0.0, v[2] - 0.04), v[3] + 0.08
        gain = -17.0 - measure_lufs(p, ss, to)
        inputs += ["-i", str(p)]
        d = to - ss
        ms = int(round(st * 1000))
        filters.append(f"[{n}:a]atrim=start={ss:.3f}:end={to:.3f},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,"
                       f"afade=t=in:d=0.02,afade=t=out:st={d - 0.06:.3f}:d=0.06,volume={gain:.2f}dB,adelay=delays={ms}:all=1,asetpts=N/SR/TB[v{n}]")
        labels.append(f"[v{n}]")
        windows.append((st, st + d))
    filters.append("".join(labels) + f"amix=inputs={len(labels)}:normalize=0:duration=longest,asetpts=N/SR/TB[voice]")
    voice = render_bus(inputs, ";".join(filters), "voice", BUILD / f"{name}_voice.wav", total)

    # 2. music: menu theme and/or battle theme, ducked 11 dB under every voice line
    windows.sort()
    merged = []
    for a, b in windows:
        if merged and a - merged[-1][1] < 1.1:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    r = 0.35
    terms = "+".join(f"clip((t-{a - r:.3f})/{r},0,1)*clip(({b + r:.3f}-t)/{r},0,1)" for a, b in merged)
    env = f"1-{1 - 10 ** (-11 / 20):.4f}*min(1,{terms})"
    inputs, filters, labels = [], [], []
    mcfg = spec["music"]
    for key, fname, gain, fin, fout in (("menu", "music_menu.wav", -4, 1.6, 2.6), ("battle", "music_battle.wav", -5, 2.0, 3.5)):
        if not mcfg.get(key):
            continue
        a, b = mcfg[key]
        i = len(inputs) // 2
        inputs += ["-i", str(AUDIO / "Music" / fname)]
        ms = int(a * 1000)
        filters.append(f"[{i}:a]atrim=start=0:end={b - a:.3f},asetpts=PTS-STARTPTS,afade=t=in:d={fin},afade=t=out:st={b - a - fout:.3f}:d={fout},"
                       f"volume={gain}dB,adelay=delays={ms}:all=1,asetpts=N/SR/TB[m{i}]")
        labels.append(f"[m{i}]")
    filters.append("".join(labels) + f"amix=inputs={len(labels)}:normalize=0:duration=longest,asetpts=N/SR/TB,apad=whole_dur={total:.3f},asetpts=N/SR/TB,volume='{env}':eval=frame[music]")
    music = render_bus(inputs, ";".join(filters), "music", BUILD / f"{name}_music.wav", total)

    # 3. stinger + SFX
    inputs = ["-i", str(AUDIO / "SFX/stinger_victory.wav")]
    sms = int(mcfg["stinger"] * 1000)
    filters = [f"[0:a]aresample=48000,aformat=channel_layouts=stereo,volume=-6dB,afade=t=out:st=5.5:d=2.5,adelay=delays={sms}:all=1,asetpts=N/SR/TB[x0]"]
    labels = ["[x0]"]
    for n, (f, t, g) in enumerate(spec["sfx"], start=1):
        inputs += ["-i", str(AUDIO / "SFX" / f)]
        ms = int(t * 1000)
        filters.append(f"[{n}:a]aresample=48000,aformat=channel_layouts=stereo,volume={g}dB,adelay=delays={ms}:all=1,asetpts=N/SR/TB[x{n}]")
        labels.append(f"[x{n}]")
    filters.append("".join(labels) + f"amix=inputs={len(labels)}:normalize=0:duration=longest,asetpts=N/SR/TB[fx]")
    fx = render_bus(inputs, ";".join(filters), "fx", BUILD / f"{name}_fx.wav", total)

    # 4. mix, fade the tail, loudnorm (two-pass) to -16 LUFS / -1.5 dBTP
    raw = BUILD / f"{name}_mix_raw.wav"
    run(["ffmpeg", "-y", "-hide_banner", "-i", str(voice), "-i", str(music), "-i", str(fx), "-filter_complex",
         f"[0:a][1:a][2:a]amix=inputs=3:normalize=0:duration=longest,atrim=end={total:.3f},afade=t=out:st={total - 1.2:.3f}:d=1.2[mix]",
         "-map", "[mix]", "-ar", "48000", "-c:a", "pcm_s24le", str(raw)])
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(raw), "-af", "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"], capture_output=True, text=True)
    js = json.loads(r.stderr[r.stderr.rindex("{"):r.stderr.rindex("}") + 1])
    out = BUILD / f"{name}_mix.wav"
    af = (f"loudnorm=I=-16:TP=-1.5:LRA=11:measured_I={js['input_i']}:measured_TP={js['input_tp']}:measured_LRA={js['input_lra']}:"
          f"measured_thresh={js['input_thresh']}:offset={js['target_offset']}:linear=true")
    run(["ffmpeg", "-y", "-hide_banner", "-i", str(raw), "-af", af, "-ar", "48000", "-c:a", "pcm_s16le", str(out)])
    dur = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)]).stdout)
    if abs(dur - total) > 0.05:
        raise SystemExit(f"audio length {dur:.3f}s != timeline {total:.3f}s")
    return out, merged


def write_vtt(spec):
    def ts(x):
        h, rem = divmod(x, 3600)
        m, sec = divmod(rem, 60)
        return f"{int(h):02d}:{int(m):02d}:{sec:06.3f}"
    lines = ["WEBVTT", ""]
    for n, (key, st, end) in enumerate(cue_windows(spec)):
        who = VOICE[key][4].title()
        lines += [str(n + 1), f"{ts(st)} --> {ts(end)}", f"<v {who}>{who}: {VOICE[key][5]}", ""]
    (OUTDIR / f"{spec['name']}.vtt").write_text("\n".join(lines))


def render_master(spec):
    """Composite every frame and encode a near-lossless master (build/, not published)."""
    W, H, total = spec["W"], spec["H"], spec["total"]
    n = int(round(total * FPS))
    master = BUILD / f"{spec['name']}_master.mp4"
    enc = subprocess.Popen([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
        "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
        "-c:v", "libx264", "-preset", "medium", "-crf", "14",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", str(master)], stdin=subprocess.PIPE)
    for f in range(n):
        t = f / FPS
        enc.stdin.write(render_frame(spec, t).tobytes())
        if f % (FPS * 5) == 0:
            print(f"  {spec['name']}: {t:5.1f}s / {total:.1f}s", flush=True)
    enc.stdin.close()
    if enc.wait() != 0:
        raise SystemExit("master encode failed")
    return master


def encode(spec, audio, master):
    """Two-pass H.264 at a fixed budget + AAC, web-optimised (moov first)."""
    out = OUTDIR / f"{spec['name']}.mp4"
    common = ["-c:v", "libx264", "-preset", "slow", "-b:v", spec["vbr"], "-maxrate", spec["vmax"], "-bufsize", spec["vmax"],
              "-profile:v", "high", "-level", "4.1", "-pix_fmt", "yuv420p", "-g", str(FPS * 2), "-bf", "3",
              "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-passlogfile", str(BUILD / spec["name"])]
    run(["ffmpeg", "-y", "-hide_banner", "-i", str(master), *common, "-pass", "1", "-an", "-f", "mp4", os.devnull])
    run(["ffmpeg", "-y", "-hide_banner", "-i", str(master), "-i", str(audio), "-map", "0:v", "-map", "1:a", *common, "-pass", "2",
         "-c:a", "aac", "-b:a", "160k", "-ac", "2", "-movflags", "+faststart",
         "-metadata", "title=The Last Lexicon", "-metadata", "artist=Wordbound Games",
         "-metadata", "copyright=(c) 2026 Adaptive Digital Studio LLC", str(out)])
    poster = poster_wide() if spec["W"] > spec["H"] else poster_vertical()
    poster.save(OUTDIR / f"{spec['name']}.jpg", "JPEG", quality=84, optimize=True, progressive=True)
    return out


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("wide", "vertical"):
        sys.exit(__doc__)
    if not RES.exists():
        sys.exit(f"Game source not found at {WB} (set WORDBOUND=/path/to/wordbound)")
    spec = build_wide() if sys.argv[1] == "wide" else build_vertical()
    BUILD.mkdir(exist_ok=True)
    OUTDIR.mkdir(parents=True, exist_ok=True)
    if "--poster" in sys.argv:
        p = BUILD / f"{spec['name']}_poster_preview.jpg"
        (poster_wide() if spec["W"] > spec["H"] else poster_vertical()).save(p, quality=88)
        print(p)
        return
    if "--preview" in sys.argv:
        ts = [float(x) for x in sys.argv[sys.argv.index("--preview") + 1].split(",")]
        for t in ts:
            p = BUILD / f"{spec['name']}_preview_{t:06.2f}.jpg"
            render_frame(spec, t).save(p, quality=88)
            print(p)
        return
    print(f"{spec['name']}: {spec['total']:.2f}s")
    audio, windows = build_audio(spec)
    write_vtt(spec)
    master = BUILD / f"{spec['name']}_master.mp4"
    if "--reuse-master" not in sys.argv or not master.exists():
        master = render_master(spec)
    out = encode(spec, audio, master)
    print("wrote", out, out.stat().st_size)


if __name__ == "__main__":
    main()
