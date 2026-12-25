#!/usr/bin/env python3
"""Khayal war simulation part 2, v2.
Visual language matched to the owner's own reel: big chibi soldiers in deep
perspective rows filling the screen, huge waving flags on poles, flag patches
on helmet and chest, dark pill title at top, huge yellow numbers with black
outline at the bottom, dirt ground and gradient sky. No map dots, no planes.
Renders silent video by piping raw frames to ffmpeg. STILLS=1 writes check
frames instead (used only for visual QA, never a local publish render).
"""
import math, os, random, subprocess, sys
from PIL import Image, ImageDraw, ImageFont, ImageFilter
import arabic_reshaper
from bidi.algorithm import get_display

W, H, FPS, DUR = 1080, 1920, 30, 73.0
BASE = os.path.dirname(os.path.abspath(__file__))
random.seed(7)


def composite(img, src, dest=(0, 0)):
    """alpha_composite with clipping. Newer Pillow on the GitHub runner
    rejects negative dest coordinates (local Pillow 10.2 accepts them),
    which killed run #1; crop the source to the visible region instead."""
    x, y = int(dest[0]), int(dest[1])
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(img.width, x + src.width), min(img.height, y + src.height)
    if x1 <= x0 or y1 <= y0:
        return img
    img.alpha_composite(src.crop((x0 - x, y0 - y, x1 - x, y1 - y)), (x0, y0))
    return img

# ---------- fonts ----------
def _find_font(names):
    roots = ["/usr/share/fonts", os.path.expanduser("~/.fonts")]
    for root in roots:
        for dp, _, files in os.walk(root):
            for n in names:
                if n in files:
                    return os.path.join(dp, n)
    return None

FONT_PATH = _find_font(["NotoSansArabic-ExtraBold.ttf", "NotoSansArabic-Bold.ttf",
                        "NotoSansArabic-Regular.ttf"])
print("font:", FONT_PATH)
_cache = {}
def font(size):
    if size not in _cache:
        _cache[size] = ImageFont.truetype(FONT_PATH, size)
    return _cache[size]

def text(d, xy, s, size, fill=(255, 255, 255), stroke=0, stroke_fill=(0, 0, 0),
         anchor="mm"):
    try:  # libraqm shapes + bidi correctly on its own
        d.text(xy, s, font=font(size), fill=fill, anchor=anchor,
               stroke_width=stroke, stroke_fill=stroke_fill,
               direction="rtl", language="ar")
    except Exception:
        d.text(xy, get_display(arabic_reshaper.reshape(s)), font=font(size),
               fill=fill, anchor=anchor, stroke_width=stroke,
               stroke_fill=stroke_fill)

def text_w(s, size):
    d = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    try:
        b = d.textbbox((0, 0), s, font=font(size), direction="rtl", language="ar")
    except Exception:
        b = d.textbbox((0, 0), get_display(arabic_reshaper.reshape(s)), font=font(size))
    return b[2] - b[0]

def fit_size(s, size, max_w):
    while size > 30 and text_w(s, size) > max_w:
        size -= 4
    return size

# ---------- easing / helpers ----------
def clamp(v, a=0.0, b=1.0): return max(a, min(b, v))
def ease_out(p): return 1 - (1 - clamp(p)) ** 3
def ease_io(p):
    p = clamp(p); return p * p * (3 - 2 * p)
def pop(p):  # overshoot; floor avoids float-epsilon negative size at p=0
    p = clamp(p)
    return max(0.02, 1 + 2.2 * (p - 1) ** 3 + 1.2 * (p - 1) ** 2) if p < 1 else 1.0
def lerp(a, b, p): return a + (b - a) * p

def vgrad(w, h, top, bottom):
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        p = y / max(1, h - 1)
        d.line([(0, y), (w, y)], fill=tuple(int(lerp(top[i], bottom[i], p)) for i in range(3)))
    return img

# ---------- flags ----------
def star(d, cx, cy, r, fill, outline=None, width=2):
    pts = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * 0.45
        pts.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
    d.polygon(pts, fill=fill, outline=outline, width=width)

def flag_patch(d, x, y, w, side):
    h = int(w * 0.66)
    if side == "IL":
        d.rectangle([x, y, x + w, y + h], fill=(255, 255, 255))
        d.rectangle([x, y + h * 0.14, x + w, y + h * 0.34], fill=(0, 56, 184))
        d.rectangle([x, y + h * 0.66, x + w, y + h * 0.86], fill=(0, 56, 184))
        star(d, x + w / 2, y + h / 2, h * 0.20, None, (0, 56, 184), max(1, w // 22))
    else:  # SY: green white black, red stars
        d.rectangle([x, y, x + w, y + h / 3], fill=(0, 122, 61))
        d.rectangle([x, y + h / 3, x + w, y + 2 * h / 3], fill=(255, 255, 255))
        d.rectangle([x, y + 2 * h / 3, x + w, y + h], fill=(20, 20, 20))
        for fx in (0.28, 0.5, 0.72):
            star(d, x + w * fx, y + h / 2, h * 0.13, (206, 17, 38))
    d.rectangle([x, y, x + w, y + h], outline=(30, 30, 30), width=max(1, w // 30))

def big_flag(img, x, y, w, side, t, pole_h):
    """Waving flag on a tall pole, drawn as vertical strips with sine wave."""
    d = ImageDraw.Draw(img, "RGBA")
    h = int(w * 0.80)  # tall cloth like the reference flags
    d.line([(x, y), (x, y + pole_h)], fill=(90, 60, 35), width=13)
    d.ellipse([x - 16, y - 32, x + 16, y], fill=(240, 180, 40))
    strips = 26
    for i in range(strips):
        sx = x + 6 + i * (w / strips)
        wave = math.sin(t * 5.2 + i * 0.55) * (2 + i * 0.45)
        sy = y + 6 + wave
        sh = h - abs(math.sin(i * 0.55)) * 8
        if side == "IL":
            d.rectangle([sx, sy, sx + w / strips + 1, sy + sh], fill=(255, 255, 255))
            d.rectangle([sx, sy + sh * 0.15, sx + w / strips + 1, sy + sh * 0.36], fill=(0, 56, 184))
            d.rectangle([sx, sy + sh * 0.64, sx + w / strips + 1, sy + sh * 0.85], fill=(0, 56, 184))
        else:
            d.rectangle([sx, sy, sx + w / strips + 1, sy + sh / 3], fill=(0, 122, 61))
            d.rectangle([sx, sy + sh / 3, sx + w / strips + 1, sy + 2 * sh / 3], fill=(255, 255, 255))
            d.rectangle([sx, sy + 2 * sh / 3, sx + w / strips + 1, sy + sh], fill=(20, 20, 20))
    cx = x + 6 + w / 2
    cy = y + 6 + h / 2 + math.sin(t * 5.2 + 13 * 0.55) * 14
    if side == "IL":
        star(d, cx, cy, h * 0.21, None, (0, 56, 184), 6)
    else:
        for fx in (-0.22, 0, 0.22):
            star(d, cx + w * fx, cy, h * 0.12, (206, 17, 38))

# ---------- soldier sprite ----------
SKINS = [(242, 199, 160), (222, 170, 128), (196, 138, 96), (160, 105, 70)]
def soldier(side, skin_i=0, beard=0, phase=0):
    """Big-head chibi soldier, 360x560 supersampled. phase 0/1 = march legs."""
    S = 2
    img = Image.new("RGBA", (180 * S, 280 * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    def R(x0, y0, x1, y1, **k): d.rounded_rectangle([x0*S, y0*S, x1*S, y1*S], radius=k.pop("r", 6)*S, **k)
    def E(x0, y0, x1, y1, **k): d.ellipse([x0*S, y0*S, x1*S, y1*S], **k)
    skin = SKINS[skin_i % len(SKINS)]
    uni = (86, 104, 52) if side == "IL" else (74, 96, 58)
    uni_d = (64, 80, 38) if side == "IL" else (54, 74, 42)
    leg_off = 9 if phase else -9
    # legs + boots
    R(58 + leg_off, 218, 84 + leg_off, 262, fill=uni_d, r=7)
    R(96 - leg_off, 218, 122 - leg_off, 262, fill=uni_d, r=7)
    R(52 + leg_off, 256, 90 + leg_off, 274, fill=(25, 25, 28), r=8)
    R(90 - leg_off, 256, 128 - leg_off, 274, fill=(25, 25, 28), r=8)
    # arms (swing opposite to legs)
    arm = -leg_off
    R(26, 140 + arm, 50, 208 + arm, fill=uni, r=11)
    R(130, 140 - arm, 154, 208 - arm, fill=uni, r=11)
    E(28, 200 + arm, 50, 222 + arm, fill=skin)
    E(130, 200 - arm, 152, 222 - arm, fill=skin)
    # torso
    R(44, 128, 136, 226, fill=uni, r=14)
    R(44, 128, 136, 152, fill=uni_d, r=12)          # vest top
    R(56, 176, 82, 202, fill=uni_d, r=5)            # pockets
    R(98, 176, 124, 202, fill=uni_d, r=5)
    d.rectangle([44*S, 210*S, 136*S, 222*S], fill=(52, 44, 30))  # belt
    flag_patch(d, 66*S, 150*S, 48*S, side)          # chest patch
    # head (big)
    E(30, 30, 150, 142, fill=skin)
    E(30, 78, 48, 104, fill=skin); E(132, 78, 150, 104, fill=skin)  # ears
    # eyes: huge white + pupil
    for ex in (66, 114):
        E(ex - 20, 72, ex + 20, 112, fill=(255, 255, 255))
        E(ex - 7, 86, ex + 7, 104, fill=(20, 20, 24))
        E(ex - 3, 88, ex + 3, 95, fill=(255, 255, 255))
    d.arc([48*S, 62*S, 84*S, 86*S], 200, 335, fill=(40, 30, 20), width=5*S)   # brows
    d.arc([96*S, 62*S, 132*S, 86*S], 205, 340, fill=(40, 30, 20), width=5*S)
    E(84, 102, 96, 114, fill=tuple(max(0, c - 28) for c in skin))            # nose
    if beard == 1:  # full beard
        d.pieslice([46*S, 84*S, 134*S, 150*S], 15, 165, fill=(52, 36, 24))
        E(78, 118, 102, 130, fill=skin)
        d.arc([80*S, 112*S, 100*S, 128*S], 15, 165, fill=(120, 70, 50), width=4*S)
    elif beard == 2:  # moustache
        R(64, 116, 116, 128, fill=(40, 28, 18), r=6)
    else:
        d.arc([76*S, 108*S, 104*S, 130*S], 15, 165, fill=(140, 84, 58), width=4*S)
    # helmet dome + brim + patch
    d.pieslice([26*S, 2*S, 154*S, 92*S], 180, 360, fill=uni_d)
    R(20, 46, 160, 64, fill=uni_d, r=9)
    E(58, 18, 92, 40, fill=tuple(min(255, c + 34) for c in uni_d))  # highlight
    flag_patch(d, 68*S, 22*S, 44*S, side)
    return img

_sprites = {}
def get_sprite(side, skin_i, beard, phase):
    k = (side, skin_i, beard, phase)
    if k not in _sprites:
        _sprites[k] = soldier(side, skin_i, beard, phase)
    return _sprites[k]

def paste_soldier(img, side, cx, ground_y, height, variant, phase):
    sp = get_sprite(side, variant, variant % 3, phase)
    w = int(height * sp.width / sp.height)
    composite(img, sp.resize((w, int(height)), Image.LANCZOS),
                        (int(cx - w / 2), int(ground_y - height)))

# ---------- army block (deep rows like the reference) ----------
def army_block(side, phase):
    BW, BH = 1700, 1250
    img = Image.new("RGBA", (BW, BH), (0, 0, 0, 0))
    rows = 14
    for r in range(rows):
        p = r / (rows - 1)                     # 0 back .. 1 front
        hgt = lerp(52, 665, p ** 1.5)
        gy = lerp(105, BH + 60, p ** 1.3)
        spacing = hgt * 0.66
        n = int(BW / spacing) + 2
        offset = (r % 2) * spacing / 2
        for i in range(n):
            cx = offset + i * spacing - spacing / 2
            bob = math.sin((i + r) * 1.7 + phase * math.pi) * hgt * 0.012
            paste_soldier(img, side, cx, gy + bob, hgt, (i * 3 + r) % 4,
                          (i + phase) % 2)
    return img

BLOCKS = {}
def get_block(side, phase):
    k = (side, phase)
    if k not in BLOCKS:
        BLOCKS[k] = army_block(side, phase)
    return BLOCKS[k]


_RESIZED = {}
def _resized_block(side, phase, w, h):
    k = (side, phase, w // 24, h // 24)
    if k not in _RESIZED:
        _RESIZED[k] = get_block(side, phase).resize((w, h), Image.LANCZOS)
    return _RESIZED[k]

def draw_army(img, side, t, cx=540, bottom=1760, width=1500, advance=0.0):
    phase = int(t * 2.4) % 2
    blk = get_block(side, phase)
    w = int(width * (1 + advance * 0.16))
    h = int(w * blk.height / blk.width)
    bob = math.sin(t * 4.8) * 5
    composite(img, _resized_block(side, phase, w, h),
                        (int(cx - w / 2), int(bottom - h + bob)))

# ---------- tank ----------
def tank(side, flip=False):
    S = 2
    img = Image.new("RGBA", (380 * S, 210 * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    body = (96, 110, 62) if side == "IL" else (84, 102, 64)
    dark = (58, 68, 40)
    # tracks
    d.rounded_rectangle([30*S, 140*S, 350*S, 196*S], radius=26*S, fill=(34, 34, 36))
    for i in range(7):
        cx = 62 + i * 44
        d.ellipse([(cx-17)*S, 148*S, (cx+17)*S, 188*S], fill=(70, 72, 66), outline=(20, 20, 20), width=3*S)
        d.ellipse([(cx-6)*S, 162*S, (cx+6)*S, 174*S], fill=(30, 30, 30))
    # hull
    d.polygon([(36*S, 146*S), (70*S, 104*S), (300*S, 104*S), (346*S, 146*S)], fill=body)
    d.rectangle([70*S, 118*S, 300*S, 132*S], fill=dark)
    # turret + barrel
    d.rounded_rectangle([128*S, 58*S, 268*S, 108*S], radius=18*S, fill=body)
    d.rectangle([258*S, 72*S, 372*S, 86*S], fill=dark)
    d.rectangle([352*S, 68*S, 374*S, 90*S], fill=(40, 46, 30))
    d.ellipse([168*S, 40*S, 212*S, 66*S], fill=dark)  # hatch
    flag_patch(d, 150*S, 116*S, 54*S, side)
    if flip:
        img = img.transpose(Image.FLIP_LEFT_RIGHT)
    return img

TANKS = {}
def draw_tank(img, side, cx, ground_y, width, flip=False):
    k = (side, flip)
    if k not in TANKS:
        TANKS[k] = tank(side, flip)
    sp = TANKS[k]
    h = int(width * sp.height / sp.width)
    composite(img, sp.resize((int(width), h), Image.LANCZOS),
                        (int(cx - width / 2), int(ground_y - h)))

# ---------- scenery ----------
def sky_ground(horizon=1180, dusk=0.0):
    top = tuple(int(lerp(a, b, dusk)) for a, b in zip((96, 118, 150), (70, 64, 96)))
    mid = tuple(int(lerp(a, b, dusk)) for a, b in zip((150, 160, 175), (196, 120, 92)))
    img = vgrad(W, H, top, mid)
    d = ImageDraw.Draw(img, "RGBA")
    # distant hills
    d.polygon([(0, horizon), (240, horizon - 130), (520, horizon - 60),
               (820, horizon - 160), (1080, horizon - 70), (1080, horizon)],
              fill=(110, 104, 92, 160))
    # dirt ground
    for y in range(horizon, H):
        p = (y - horizon) / (H - horizon)
        c = tuple(int(lerp(a, b, p)) for a, b in zip((166, 124, 82), (128, 90, 56)))
        d.line([(0, y), (W, y)], fill=c)
    rng = random.Random(11)
    for _ in range(90):
        x, y = rng.uniform(0, W), rng.uniform(horizon + 30, H - 20)
        r = rng.uniform(8, 42) * (0.4 + (y - horizon) / (H - horizon))
        d.ellipse([x - r, y - r * 0.32, x + r, y + r * 0.32], fill=(105, 76, 48, 110))
    return img.convert("RGBA")

def road_scene(t, city, day, fallen, siege=False):
    img = sky_ground(980)
    d = ImageDraw.Draw(img, "RGBA")
    # perspective road
    d.polygon([(430, 980), (650, 980), (980, 1920), (100, 1920)], fill=(74, 72, 74))
    for i in range(9):
        p = ((i / 9) + (t * 0.55) % (1 / 9))
        y = lerp(990, 1920, p ** 1.7)
        wdt = lerp(4, 26, p ** 1.7); ln = lerp(10, 90, p ** 1.7)
        d.rectangle([540 - wdt / 2, y, 540 + wdt / 2, y + ln], fill=(235, 220, 170))
    # signpost right
    sx, sy = 820, 900
    d.rectangle([sx - 9, sy, sx + 9, sy + 430], fill=(80, 62, 44))
    pop_p = pop(clamp((t % 4) / 0.5))
    bw, bh = 430 * pop_p, 150 * pop_p
    d.rounded_rectangle([sx - bw / 2, sy - bh, sx + bw / 2, sy], radius=22,
                        fill=(18, 84, 52), outline=(255, 255, 255), width=7)
    if pop_p > 0.6:
        text(d, (sx, sy - bh / 2), city, 84)
    # convoy: tanks approaching (scale loop) + marching soldiers left
    for i in range(3):
        p = ((t * 0.16 + i / 3) % 1.0)
        scale = lerp(180, 760, p ** 1.6)
        x = lerp(540, 470, p) + (i - 1) * 30
        y = lerp(1010, 1860, p ** 1.6)
        draw_tank(img, "IL", x, y, scale)
        dust(img, x - scale * 0.4, y - 10, scale * 0.16, t + i)
    for i in range(5):
        gy = 1560 + (i % 2) * 130
        paste_soldier(img, "IL", 120 + i * 105, gy + math.sin(t * 6 + i) * 8,
                      330, i % 4, int(t * 3 + i) % 2)
    if siege:
        # encirclement ring of soldiers around sign
        for i in range(10):
            ang = i / 10 * math.tau + t * 0.25
            x = sx + math.cos(ang) * 300
            y = 1180 + math.sin(ang) * 90
            paste_soldier(img, "IL", x, y, 190, i % 4, int(t * 3 + i) % 2)
    day_pill(img, day)
    banner(img, f"{city} {'سقطت' if fallen else 'محاصرة'}" if siege or fallen else city,
           (196, 30, 42) if fallen else (18, 84, 52), 372)
    return img

def dust(img, x, y, r, t):
    d = ImageDraw.Draw(img, "RGBA")
    for i in range(6):
        px = x - i * r * 0.55 - (t * 60 % 30)
        py = y - i * r * 0.16 + math.sin(t * 7 + i * 2) * 8
        rr = r * (0.5 + i * 0.22)
        d.ellipse([px - rr, py - rr * 0.6, px + rr, py + rr * 0.6],
                  fill=(196, 164, 120, 70 - i * 9))

def damascus_skyline(img, base_y=1080):
    d = ImageDraw.Draw(img, "RGBA")
    # Qasioun mountain
    d.polygon([(0, base_y), (0, 760), (360, 620), (760, 700), (1080, 800),
               (1080, base_y)], fill=(104, 96, 104, 215))
    rng = random.Random(4)
    x = -20
    while x < W:
        bw = rng.uniform(60, 130); bh = rng.uniform(90, 260)
        shade = rng.randint(58, 84)
        d.rectangle([x, base_y - bh, x + bw, base_y], fill=(shade, shade - 4, shade + 14))
        for _ in range(int(bw * bh / 2600)):
            wx, wy = x + rng.uniform(8, bw - 14), base_y - rng.uniform(16, bh - 10)
            d.rectangle([wx, wy, wx + 7, wy + 10], fill=(250, 214, 120, 200))
        x += bw + rng.uniform(2, 14)
    # Umayyad-style minaret + dome
    mx = 800
    d.rectangle([mx - 22, base_y - 430, mx + 22, base_y], fill=(70, 64, 80))
    d.rectangle([mx - 40, base_y - 356, mx + 40, base_y - 330], fill=(70, 64, 80))
    d.polygon([(mx - 30, base_y - 430), (mx + 30, base_y - 430), (mx, base_y - 540)],
              fill=(46, 110, 96))
    d.pieslice([560, base_y - 250, 760, base_y - 60], 180, 360, fill=(46, 110, 96))
    d.rectangle([560, base_y - 160, 760, base_y], fill=(66, 60, 78))

# ---------- UI ----------
def pill_title(img):
    d = ImageDraw.Draw(img, "RGBA")
    s = "خيال - محاكاة حرب"
    w = text_w(s, 54) + 110
    d.rounded_rectangle([540 - w / 2, 56, 540 + w / 2, 150], radius=47,
                        fill=(10, 26, 48, 235), outline=(255, 255, 255), width=3)
    text(d, (540, 104), s, 54)

def banner(img, s, color, y=210, size=76):
    d = ImageDraw.Draw(img, "RGBA")
    size = fit_size(s, size, 930)
    w = min(1020, text_w(s, size) + 90)
    d.rounded_rectangle([540 - w / 2, y - 66, 540 + w / 2, y + 66], radius=26,
                        fill=color + (242,), outline=(255, 255, 255), width=5)
    text(d, (540, y), s, size, stroke=2)

def day_pill(img, day):
    d = ImageDraw.Draw(img, "RGBA")
    s = f"اليوم {day}"
    w = text_w(s, 58) + 80
    d.rounded_rectangle([540 - w / 2, 168, 540 + w / 2, 252], radius=42,
                        fill=(10, 26, 48, 235), outline=(255, 196, 0), width=4)
    text(d, (540, 211), s, 58, fill=(255, 196, 0))

def huge_number(img, n, label, y=1560, size=170):
    d = ImageDraw.Draw(img, "RGBA")
    s = f"{n:,}"
    text(d, (540, y), s, size, fill=(255, 196, 0), stroke=14)
    # label sits a full line below the digits (was 0.72*size, which
    # overlapped the number's descenders/stroke)
    text(d, (540, y + size * 0.98), label, 80, stroke=10)

def card(img, cx, cy, w, h, s, sub, color, p, icon=None, big=False):
    if p <= 0:
        return
    sc = pop(p)
    w, h = w * sc, h * sc
    d = ImageDraw.Draw(img, "RGBA")
    d.rounded_rectangle([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2],
                        radius=30, fill=(8, 20, 38, 238), outline=color, width=6)
    if p < 0.55:
        return
    if icon:
        draw_icon(d, icon, cx - w / 2 + 86, cy, 46, color)
        tx = cx + 56
    else:
        tx = cx
    avail = w - (190 if icon else 70)
    text(d, (tx, cy - (36 if sub else 0)), s,
         fit_size(s, 72 if big else 62, avail),
         fill=(255, 255, 255), stroke=2)
    if sub:
        text(d, (tx, cy + 42), sub, fit_size(sub, 52, avail),
             fill=(255, 196, 0), stroke=2)

def draw_icon(d, kind, cx, cy, r, color):
    if kind == "comment":
        d.rounded_rectangle([cx - r, cy - r * 0.75, cx + r, cy + r * 0.55],
                            radius=18, fill=color)
        d.polygon([(cx - r * 0.4, cy + r * 0.5), (cx - r * 0.4, cy + r),
                   (cx + r * 0.25, cy + r * 0.5)], fill=color)
        for i in (-0.45, 0, 0.45):
            d.ellipse([cx + i * r - 7, cy - 12, cx + i * r + 7, cy + 2], fill=(8, 20, 38))
    elif kind == "heart":
        d.pieslice([cx - r, cy - r * 0.8, cx, cy + r * 0.3], 90, 270, fill=color)
        d.pieslice([cx, cy - r * 0.8, cx + r, cy + r * 0.3], 270, 90, fill=color)
        d.polygon([(cx - r * 0.92, cy - r * 0.05), (cx + r * 0.92, cy - r * 0.05),
                   (cx, cy + r)], fill=color)
    elif kind == "follow":
        d.ellipse([cx - r * 0.42, cy - r * 0.95, cx + r * 0.42, cy - r * 0.12], fill=color)
        d.pieslice([cx - r * 0.85, cy - r * 0.1, cx + r * 0.85, cy + r * 1.1], 180, 360, fill=color)
        d.rectangle([cx + r * 0.45, cy + r * 0.28, cx + r * 0.95, cy + r * 0.48], fill=(255, 196, 0))
        d.rectangle([cx + r * 0.6, cy + r * 0.13, cx + r * 0.8, cy + r * 0.63], fill=(255, 196, 0))
    elif kind == "share":
        d.polygon([(cx + r, cy - r * 0.2), (cx - r * 0.2, cy - r), (cx - r * 0.2, cy - r * 0.45),
                   (cx - r, cy - r * 0.45), (cx - r, cy + r * 0.55), (cx - r * 0.2, cy + r * 0.55),
                   (cx - r * 0.2, cy + r)], fill=color)
    elif kind == "save":
        d.polygon([(cx - r * 0.62, cy - r), (cx + r * 0.62, cy - r), (cx + r * 0.62, cy + r),
                   (cx, cy + r * 0.45), (cx - r * 0.62, cy + r)], fill=color)
    elif kind == "tag":
        for i, dx in enumerate((-0.55, 0, 0.55)):
            d.ellipse([cx + dx * r - 17, cy - r * 0.8, cx + dx * r + 17, cy - r * 0.8 + 34], fill=color)
            d.pieslice([cx + dx * r - 26, cy - r * 0.25, cx + dx * r + 26, cy + r * 0.75], 180, 360, fill=color)
    elif kind == "link":
        d.rounded_rectangle([cx - r, cy - r * 0.42, cx + r * 0.25, cy + r * 0.42],
                            radius=26, outline=color, width=15)
        d.rounded_rectangle([cx - r * 0.25, cy - r * 0.42, cx + r, cy + r * 0.42],
                            radius=26, outline=(255, 196, 0), width=15)

def shake(img, amp, t):
    if amp <= 0:
        return img
    dx = int(math.sin(t * 47) * amp); dy = int(math.cos(t * 39) * amp * 0.7)
    out = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    composite(out, img, (dx, dy))
    return out

def red_flash(img, p):
    if p <= 0:
        return img
    ov = Image.new("RGBA", (W, H), (200, 20, 30, int(120 * p)))
    ov = ov.filter(ImageFilter.GaussianBlur(60))
    composite(img, ov)
    return img

# ---------- scenes ----------
def scene_hook(t):  # 0-4
    img = sky_ground(1250)
    draw_army(img, "IL", t, bottom=1790, width=1560, advance=ease_out(t / 4))
    # huge flags on long poles over the army, like the reference
    for i, fx in enumerate((-20, 340, 700)):
        big_flag(img, fx, 352, 375, "IL", t + i, 1060)
    pill_title(img)
    d = ImageDraw.Draw(img, "RGBA")
    if t > 0.7:  # breaking banner slams in
        p = pop(clamp((t - 0.7) / 0.45))
        y = lerp(-90, 268, ease_out(clamp((t - 0.7) / 0.45)))
        d.rectangle([0, y - 62, W, y + 62], fill=(196, 18, 32, 245))
        if p > 0.5:
            text(d, (540, y), "عاجل: إعلان الحرب على سوريا", 68, stroke=3)
    huge_number(img, 100000, "جندي إسرائيلي", y=1495)
    return shake(img, 7 * clamp(1 - abs(t - 1.1) / 0.5), t)

def scene_declare(t):  # 4-8 (t local)
    img = sky_ground(1050, dusk=0.25)
    draw_army(img, "IL", t, bottom=1650, width=1500, advance=ease_io(t / 4))
    for i, fx in enumerate((-20, 340, 700)):
        big_flag(img, fx, 348, 375, "IL", t + i * 1.3, 1000)
    # big tanks roll across foreground
    for i in range(2):
        x = lerp(-420, 1500, clamp((t - i * 1.1) / 3.4))
        draw_tank(img, "IL", x, 1885 - i * 6, 720)
        dust(img, x - 330, 1870, 60, t + i * 3)
    pill_title(img)
    banner(img, "القوات بدأت تتحرك!", (196, 18, 32), y=262, size=84)
    return red_flash(img, clamp(1 - t / 0.8) * (0.6 + 0.4 * math.sin(t * 20)))

def scene_damascus(t):  # 20-24
    img = sky_ground(1120, dusk=0.55)
    damascus_skyline(img, 1120)
    # distant IL columns at gates (small, far)
    draw_army(img, "IL", t, cx=250, bottom=1230, width=560)
    draw_tank(img, "IL", 830, 1245, 330)
    # Syrian defenders foreground, big
    draw_army(img, "SY", t, bottom=1810, width=1520, advance=ease_out(t / 4) * 0.5)
    for i, fx in enumerate((0, 640)):
        big_flag(img, fx, 470, 440, "SY", t + i * 2, 940)
    pill_title(img)
    day_pill(img, 7)
    banner(img, "القوات على أبواب دمشق!", (196, 18, 32), y=330, size=78)
    huge_number(img, 124920, "جندي سوري مدافع", y=1520, size=150)
    return img

RULES = [("comment", "كل تعليق", "جندي مدافع", (46, 204, 113)),
         ("heart", "كل لايك", "جندي", (255, 90, 120)),
         ("follow", "كل متابعة", "10 جنود", (80, 170, 255)),
         ("share", "كل مشاركة", "دبابة", (255, 170, 40)),
         ("save", "كل حفظ", "عربتين مدرعتين", (190, 130, 255))]

def scene_build(t):  # 24-31 (7s)
    img = sky_ground(1180, dusk=0.35)
    damascus_skyline(img, 1120)
    grow = ease_out(clamp(t / 8))
    draw_army(img, "SY", t, bottom=1740, width=lerp(900, 1560, grow))
    for i, fx in enumerate((0, 640)):
        big_flag(img, fx, 362, 440, "SY", t + i * 1.7, 980)
    pill_title(img)
    banner(img, "لكن جيش حماية سوريا يتجمع", (0, 122, 61), y=262, size=72)
    n = int(lerp(250, 124920, ease_out(clamp(t / 9))))
    huge_number(img, n, "جندي مدافع", y=1315, size=140)
    # rule cards pop in sequence at bottom
    for i, (icon, a, b, col) in enumerate(RULES):
        p = clamp((t - 1.2 - i * 1.9) / 0.6)
        if p <= 0:
            continue
        cx = 290 if i % 2 == 0 else 790
        # cards lifted clear of the bottom edge (pair bottom = 1835,
        # 85px safe margin even at pop overshoot)
        if i == 0:
            card(img, 540, 1602, 880, 152, a, b, col, p, icon, big=True)
        elif i in (1, 2):
            card(img, cx, 1762, 500, 146, a, b, col, p, icon)
        else:
            # last two replace previous pair (slide)
            p2 = clamp((t - 1.2 - i * 1.9) / 0.6)
            card(img, cx, 1762, 500, 146, a, b, col, p2, icon)
    return img

KATAIB = [("كتيبة حلب", 18450), ("كتيبة حمص", 15920), ("كتيبة إدلب", 14780),
          ("كتيبة حماة", 11240), ("كتيبة درعا", 9860)]
FAZAA = ["اللاذقية", "طرطوس", "الحسكة", "دير الزور", "الأردن", "لبنان", "العراق", "مصر"]

def scene_fazaa(t):  # 31-37 (6s)
    img = sky_ground(1200, dusk=0.3)
    damascus_skyline(img, 1120)
    draw_army(img, "SY", t, bottom=1760, width=1500)
    pill_title(img)
    banner(img, "خريطة الفزعة: مين رح يفزع؟", (0, 122, 61), y=262, size=72)
    d = ImageDraw.Draw(img, "RGBA")
    # leaderboard panel
    p = ease_out(clamp(t / 0.6))
    px = lerp(-560, 300, p)
    d.rounded_rectangle([px - 262, 400, px + 262, 400 + 5 * 104 + 92], radius=28,
                        fill=(8, 20, 38, 232), outline=(255, 196, 0), width=5)
    text(d, (px, 452), "كتائب المحافظات", 56, fill=(255, 196, 0), stroke=2)
    for i, (name, n) in enumerate(KATAIB):
        y = 548 + i * 104
        if t > 0.5 + i * 0.55:
            text(d, (px + 120, y), name, 54, stroke=2)
            text(d, (px - 150, y), f"{int(n * ease_out(clamp((t - 0.5 - i * 0.55) / 1.2))):,}",
                 50, fill=(255, 196, 0), stroke=2)
    # fazaa name chips light up on the right
    for i, name in enumerate(FAZAA):
        pp = clamp((t - 1.0 - i * 0.5) / 0.4)
        if pp <= 0:
            continue
        cx = 820; cy = 470 + i * 104
        sc = pop(pp)
        d.rounded_rectangle([cx - 190 * sc, cy - 44 * sc, cx + 190 * sc, cy + 44 * sc],
                            radius=40, fill=(0, 122, 61, 238), outline=(255, 255, 255), width=4)
        if pp > 0.55:
            text(d, (cx, cy), name, 54, stroke=2)
    card(img, 540, 1708, 940, 176, "منشن 3 من أصحابك", "سرية كاملة تنضم للجيش",
         (255, 170, 40), clamp((t - 4.4) / 0.5), "tag", big=True)
    return img

STEPS = [("comment", "أولاً: علّق باسم محافظتك أو دولتك",
          "سجّلت جندياً في كتيبتها", (46, 204, 113)),
         ("follow", "ثانياً: تابع ومنشن أصحابك",
          "ترقية وسرية كاملة", (80, 170, 255)),
         ("share", "ثالثاً: شارك واحفظ الفيديو",
          "دبابة وعربتين مدرعتين للجيش", (255, 196, 0))]
# NOTE: step 3 is switchable. Owner has not confirmed the Levant Lounge
# Discord is his, so no Discord/bio-link call is baked into v2.

def scene_enter(t):  # 37-43 (6s)
    img = sky_ground(1220, dusk=0.2)
    damascus_skyline(img, 1120)
    draw_army(img, "SY", t, bottom=1800, width=1460)
    pill_title(img)
    banner(img, "كيف تدخل المحاكاة؟", (10, 60, 120), y=262, size=84)
    for i, (icon, a, b, col) in enumerate(STEPS):
        p = clamp((t - 0.6 - i * 1.7) / 0.55)
        card(img, 540, 560 + i * 300, 980, 250, a, b, col, p, icon, big=True)
    return img

def scene_finale(t):  # 43-48 (5s)
    img = sky_ground(1180, dusk=0.65)
    damascus_skyline(img, 1120)
    # face-off: IL left, SY right, both big rows
    draw_army(img, "IL", t, cx=255, bottom=1720, width=980)
    draw_army(img, "SY", t, cx=825, bottom=1720, width=980)
    big_flag(img, 0, 400, 430, "IL", t, 950)
    big_flag(img, 650, 400, 430, "SY", t + 2, 950)
    d = ImageDraw.Draw(img, "RGBA")
    d.line([(540, 380), (540, 1500)], fill=(255, 255, 255, 200), width=6)
    pill_title(img)
    if t < 2.6:
        banner(img, "وين خط الدفاع الأول؟", (10, 60, 120), y=262, size=80)
        opts = [("الكسوة", 46), ("داريا", 34), ("قطنا", 20)]
        for i, (name, pct) in enumerate(opts):
            p = clamp((t - 0.4 - i * 0.5) / 0.5)
            if p <= 0:
                continue
            cx = 200 + i * 340; cy = 1620
            sc = pop(p)
            d.rounded_rectangle([cx - 155 * sc, cy - 105 * sc, cx + 155 * sc, cy + 105 * sc],
                                radius=28, fill=(8, 20, 38, 240),
                                outline=(255, 196, 0), width=6)
            if p > 0.55:
                text(d, (cx, cy - 38), name, 64, stroke=2)
                text(d, (cx, cy + 42), f"{int(pct * ease_out(clamp((t - 0.9 - i * 0.5) / 1.4)))} بالمئة",
                     58, fill=(255, 196, 0), stroke=2)
        card(img, 540, 1822, 920, 130, "صوّت بالتعليقات", None,
             (46, 204, 113), clamp((t - 1.8) / 0.5), "comment")
    else:
        p = pop(clamp((t - 2.6) / 0.5))
        banner(img, "هل يكفي جيشنا لحماية دمشق؟", (196, 18, 32), y=262, size=76)
        if p > 0.5:
            huge_number(img, 124920, "ضد 100,000", y=1500, size=140)
            text(d, (540, 1712), "الجزء الجاي: الأعداد الحقيقية والكتائب المتصدرة واسم القائد",
                 fit_size("الجزء الجاي: الأعداد الحقيقية والكتائب المتصدرة واسم القائد", 54, 1000),
                 fill=(255, 196, 0), stroke=8)
            card(img, 540, 1838, 940, 118, "علّق الآن وكن جزءاً من الجيش", None,
                 (46, 204, 113), clamp((t - 3.2) / 0.5), "comment")
    return shake(img, 5 * clamp(1 - abs(t - 2.75) / 0.45), t)

# ---------- big map (fills the screen) ----------
MAP_CITIES = {  # x, y on 1080x1920 canvas
    "دمشق": (620, 520), "القنيطرة": (330, 900),
    "درعا": (520, 1280), "السويداء": (830, 1220),
}
def big_map(t, arrow_p=0.0, occupied=False, vote=False, zoom=0.0):
    """Huge map of southern Syria filling the screen: terrain, roads, big
    city labels, giant advance arrow, tanks moving along it."""
    img = vgrad(W, H, (52, 66, 84), (36, 44, 58)).convert("RGBA")
    d = ImageDraw.Draw(img, "RGBA")
    # map sheet
    mx0, my0, mx1, my1 = 36, 300, 1044, 1620
    d.rounded_rectangle([mx0, my0, mx1, my1], radius=36, fill=(222, 206, 168),
                        outline=(90, 70, 44), width=8)
    # terrain patches
    rng = random.Random(5)
    for _ in range(46):
        x, y = rng.uniform(mx0 + 40, mx1 - 40), rng.uniform(my0 + 40, my1 - 40)
        r = rng.uniform(40, 150)
        col = rng.choice([(206, 188, 146), (196, 200, 152), (214, 196, 158)])
        d.ellipse([x - r, y - r * 0.55, x + r, y + r * 0.55], fill=col + (150,))
    # southern Syria region blob
    region = [(150, 420), (520, 340), (900, 430), (990, 760), (940, 1180),
              (820, 1500), (430, 1560), (180, 1380), (110, 900)]
    d.polygon(region, fill=(188, 196, 148, 120), outline=(96, 110, 70), width=7)
    # occupied zone around Quneitra grows with arrow
    qx, qy = MAP_CITIES["القنيطرة"]
    if arrow_p > 0.55:
        r = lerp(30, 235, ease_out(clamp((arrow_p - 0.55) / 0.45)))
        d.ellipse([qx - r, qy - r * 0.8, qx + r, qy + r * 0.8],
                  fill=(206, 60, 60, 95), outline=(196, 30, 42), width=6)
    # roads between cities
    roads = [("دمشق", "القنيطرة"), ("دمشق", "درعا"), ("درعا", "السويداء"),
             ("دمشق", "السويداء"), ("القنيطرة", "درعا")]
    for a, b in roads:
        d.line([MAP_CITIES[a], MAP_CITIES[b]], fill=(150, 128, 92), width=16)
        d.line([MAP_CITIES[a], MAP_CITIES[b]], fill=(240, 230, 200), width=5)
    # border + start point west
    d.line([(120, 620), (150, 1180)], fill=(196, 30, 42), width=8)
    text(d, (150, 560), "الحدود", 52, fill=(150, 20, 30), stroke=5,
         stroke_fill=(255, 255, 255))
    # giant advance arrow from border to Quneitra
    if arrow_p > 0:
        sx, sy = 215, 1040
        ex, ey = lerp(sx, qx - 40, ease_io(arrow_p)), lerp(sy, qy + 30, ease_io(arrow_p))
        d.line([(sx, sy), (ex, ey)], fill=(196, 18, 32), width=58)
        d.line([(sx, sy), (ex, ey)], fill=(255, 90, 90), width=16)
        ang = math.atan2(ey - sy, ex - sx)
        for da in (2.65, -2.65):
            d.line([(ex, ey), (ex + 95 * math.cos(ang + da), ey + 95 * math.sin(ang + da))],
                   fill=(196, 18, 32), width=40)
        # tanks riding the arrow
        for i in range(3):
            p = clamp(arrow_p * 1.15 - i * 0.22)
            if p <= 0:
                continue
            tx, ty = lerp(sx, qx - 60, ease_io(p)), lerp(sy, qy + 60, ease_io(p)) + i * 46
            draw_tank(img, "IL", tx, ty + 70, 330 - i * 44)
    # cities: big markers + labels
    for name, (x, y) in MAP_CITIES.items():
        is_q = name == "القنيطرة"
        pulse = 1 + 0.12 * math.sin(t * 4) if (is_q and not occupied) else 1
        r = (44 if is_q else 34) * pulse
        col = (196, 18, 32) if (is_q and occupied) else (18, 84, 52)
        if name == "دمشق":
            col = (10, 60, 120)
        d.ellipse([x - r, y - r, x + r, y + r], fill=col, outline=(255, 255, 255), width=7)
        star(d, x, y, r * 0.5, (255, 255, 255))
        ly = y - r - 58
        wdt = text_w(name, 72) + 56
        d.rounded_rectangle([x - wdt / 2, ly - 52, x + wdt / 2, ly + 52], radius=26,
                            fill=(8, 20, 38, 238), outline=(255, 255, 255), width=4)
        text(d, (x, ly), name, 72, stroke=2)
        if vote and name in ("درعا", "السويداء"):
            text(d, (x, y + 118), "؟", 130, fill=(255, 196, 0), stroke=12)
        if name == "دمشق":
            text(d, (x, y + 96), "الهدف البعيد", 50, fill=(150, 20, 30), stroke=5,
                 stroke_fill=(255, 255, 255))
    text(d, (210, 1460), "الأردن", 54, fill=(110, 92, 60), stroke=4,
         stroke_fill=(240, 230, 200))
    text(d, (190, 470), "لبنان", 54, fill=(110, 92, 60), stroke=4,
         stroke_fill=(240, 230, 200))
    text(d, (880, 1460), "العراق", 54, fill=(110, 92, 60), stroke=4,
         stroke_fill=(240, 230, 200))
    if occupied:
        big_flag(img, qx + 150, qy - 360, 260, "IL", t, 360)
    pill_title(img)
    return img

def scene_map_advance(t):  # 14-26, slow
    p = clamp(t / 11)
    img = big_map(t, arrow_p=p)
    day_pill(img, 1)
    banner(img, "التقدم نحو القنيطرة", (196, 18, 32), y=262, size=80)
    d = ImageDraw.Draw(img, "RGBA")
    # progress bar of the advance
    d.rounded_rectangle([140, 1700, 940, 1756], radius=28, fill=(8, 20, 38, 235),
                        outline=(255, 255, 255), width=4)
    d.rounded_rectangle([148, 1708, 148 + 784 * ease_io(p), 1748], radius=20,
                        fill=(196, 18, 32))
    text(d, (540, 1828), "القنيطرة هي الهدف الأول", 62, stroke=8)
    return img

def scene_quneitra_falls(t):  # 26-34
    img = sky_ground(1080, dusk=0.35)
    d = ImageDraw.Draw(img, "RGBA")
    # city buildings
    rng = random.Random(9)
    x = -10
    while x < W:
        bw = rng.uniform(90, 170); bh = rng.uniform(260, 560)
        shade = rng.randint(86, 118)
        d.rectangle([x, 1080 - bh, x + bw, 1080], fill=(shade, shade - 8, shade - 22))
        for _ in range(int(bw * bh / 3200)):
            wx, wy = x + rng.uniform(10, bw - 20), 1080 - rng.uniform(24, bh - 16)
            d.rectangle([wx, wy, wx + 12, wy + 16], fill=(250, 214, 120, 210))
        x += bw + rng.uniform(4, 20)
    # big city sign
    sx, sy = 705, 600
    d.rectangle([sx - 12, sy, sx + 12, sy + 380], fill=(80, 62, 44))
    sc = pop(clamp(t / 0.7))
    bw, bh = 560 * sc, 180 * sc
    d.rounded_rectangle([sx - bw / 2, sy - bh, sx + bw / 2, sy], radius=28,
                        fill=(18, 84, 52), outline=(255, 255, 255), width=8)
    if sc > 0.6:
        text(d, (sx, sy - bh / 2), "القنيطرة", 104)
    # flag raised over the city (IL flag climbs the pole)
    draw_army(img, "IL", t, bottom=1820, width=1540, advance=ease_out(clamp(t / 6)) * 0.6)
    raise_p = ease_io(clamp((t - 2.2) / 2.6))
    big_flag(img, 10, int(lerp(700, 345, raise_p)), 405, "IL", t, int(lerp(340, 1020, raise_p)))
    draw_tank(img, "IL", 880, 1890, 640)
    pill_title(img)
    if t > 4.4:
        banner(img, "سقطت القنيطرة!", (196, 18, 32), y=262, size=92)
    else:
        banner(img, "المعركة على القنيطرة", (196, 18, 32), y=262, size=80)
    return shake(img, 8 * clamp(1 - abs(t - 4.7) / 0.6), t)

def scene_next(t):  # 60-68 cliffhanger on big map
    img = big_map(t, arrow_p=1.0, occupied=True, vote=True)
    banner(img, "القنيطرة سقطت... مين التالي؟", (196, 18, 32), y=262, size=74)
    card(img, 540, 1752, 960, 168, "درعا أم السويداء؟ اكتب توقعك",
         "واسم محافظتك بالتعليقات", (46, 204, 113), clamp(t / 0.8), "comment", big=True)
    return img

SCENES = [
    (0, 7, lambda t: scene_hook(t)),
    (7, 14, lambda t: scene_declare(t - 7)),
    (14, 26, lambda t: scene_map_advance(t - 14)),
    (26, 34, lambda t: scene_quneitra_falls(t - 26)),
    (34, 46, lambda t: scene_build(t - 34)),
    (46, 55, lambda t: scene_fazaa(t - 46)),
    (55, 61, lambda t: scene_enter(t - 55)),
    (61, 73, lambda t: scene_next(t - 61)),
]

def frame(t):
    for a, b, fn in SCENES:
        if a <= t < b:
            img = fn(t)
            break
    else:
        img = SCENES[-1][2](DUR - 0.01)
    # fade in/out
    if t < 0.35 or t > DUR - 0.5:
        p = clamp(t / 0.35) if t < 0.35 else clamp((DUR - t) / 0.5)
        black = Image.new("RGBA", (W, H), (0, 0, 0, int(255 * (1 - p))))
        composite(img, black)
    return img.convert("RGB")

def main():
    if os.environ.get("STILLS"):
        outdir = os.environ.get("STILLS_DIR", os.path.join(BASE, "frames"))
        os.makedirs(outdir, exist_ok=True)
        times = [2, 10, 20, 30, 40, 50, 58, 67]
        for i, t in enumerate(times):
            frame(t).save(os.path.join(outdir, f"still{i:02d}_{t}.jpg"), quality=88)
            print("still", t)
        return
    out = os.path.join(BASE, "silent.mp4")
    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
           "-r", str(FPS), "-i", "-", "-an",
           "-c:v", "libx264", "-preset", "medium", "-crf", "19",
           "-pix_fmt", "yuv420p", out]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    n = int(DUR * FPS)
    for i in range(n):
        proc.stdin.write(frame(i / FPS).tobytes())
        if i % 150 == 0:
            print(f"frame {i}/{n}", flush=True)
    proc.stdin.close(); proc.wait()
    if proc.returncode != 0:
        sys.exit(proc.returncode)
    print(out, os.path.getsize(out))

if __name__ == "__main__":
    main()
