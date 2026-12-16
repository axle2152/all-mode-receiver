"""
radio/ui/art.py - Drawn artwork: segment shapes, the panel finishes (brushed metal, woodgrain),
keys, the smoked glass.
"""
import math

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .fonts import draw_text, font, text_width
from .theme import (
    GLASS_BEVEL, GLASS_DUST, GLASS_FRESNEL, GLASS_HAZE, GLASS_SHEEN, GLASS_SMOKE, GLASS_STREAK,
    GLASS_TINT, GLASS_UNDER, KEY_BOT, KEY_DN_BOT, KEY_DN_TOP, KEY_HI, KEY_SIDE, KEY_TEXT, REC_RED,
    FINISHES, KEY_TOP, PLATE_RGB, SS)


# ---------------------------------------------------------------------------
# Seven segments
# ---------------------------------------------------------------------------

SEGMENTS = {
    '0': 'abcdef', '1': 'bc', '2': 'abged', '3': 'abgcd', '4': 'fgbc', '5': 'afgcd',
    '6': 'fgedc', '7': 'abc', '8': 'abcdefg', '9': 'abcfg', '-': 'g', ' ': '',     # tail-less 6 and 9
}


def segment_polys(x, y, w, h, t, slant, segs='abcdefg', gap=None):
    """Polygons for the given segments of a 7-segment digit whose upright box
    is (x, y, w, h): square-ended bars, the verticals running into the corners
    (so a 1 is a full-height stroke) with the top, middle and bottom bars set
    between them, then sheared by `slant` into italic."""
    g = t * 0.32 if gap is None else gap
    ym = y + h / 2
    hx0, hx1 = x + t + g, x + w - t - g
    R = lambda x0, y0, x1, y1: [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    shapes = {
        'a': R(hx0, y, hx1, y + t),
        'g': R(hx0, ym - t / 2, hx1, ym + t / 2),
        'd': R(hx0, y + h - t, hx1, y + h),
        'f': R(x, y, x + t, ym - g / 2),
        'b': R(x + w - t, y, x + w, ym - g / 2),
        'e': R(x, ym + g / 2, x + t, y + h),
        'c': R(x + w - t, ym + g / 2, x + w, y + h),
    }
    bottom = y + h
    return [[(px + (bottom - py) * slant, py) for px, py in shapes[s]] for s in segs]


def num_chars(v, width=4, dec=1):
    """A reading as display characters and whether its decimal point is lit.
    None gives dashes, the way a meter shows 'no reading'."""
    if v is None or not math.isfinite(v):
        return ('-',) * width, False
    top = 10 ** (width - dec) - 10 ** -dec
    low = -(10 ** (width - dec - 1) - 10 ** -dec)
    v = min(max(v, low), top)
    s = f'{v:.{dec}f}'.replace('.', '')
    return tuple(s.rjust(width)[-width:]), dec > 0


# ---------------------------------------------------------------------------
# Brushed panel and keys (rendered once with PIL)
# ---------------------------------------------------------------------------

def _rrect(d, box, r, fill):
    d.rounded_rectangle([round(v) for v in box], radius=max(0, round(r)), fill=fill)


def panel_plate(finish, w, h, s, seed=11):
    """A unit's face plate, w x h pixels at scale s, in one of theme.FINISHES."""
    rgb = FINISHES[finish]['plate']
    return wood_plate(w, h, s, seed) if rgb is None else brushed_plate(w, h, seed, rgb)


def brushed_plate(w, h, seed=11, colour=PLATE_RGB):
    rng = np.random.default_rng(seed)
    cols = max(8, w // 70)
    streak = Image.fromarray(rng.normal(0, 1, (h, cols)).astype(np.float32))
    streak = np.asarray(streak.resize((w, h), Image.BICUBIC), np.float32)
    fine = rng.normal(0, 1, (h, w)).astype(np.float32)
    row = rng.normal(0, 1, (h, 1)).astype(np.float32)
    lum = streak * 2.4 + fine * 1.5 + row * 1.6 + np.linspace(7, -9, h, dtype=np.float32)[:, None]
    rgb = np.asarray(colour, np.float32)[None, None, :] + lum[..., None]
    e = max(1, round(h / 84))
    rgb[:e] += 30
    rgb[e:2 * e] += 12
    rgb[-3 * e:-2 * e] -= 28
    rgb[-2 * e:-e] -= 52
    rgb[-e:] -= 75
    rgb[:, :e] -= 18
    rgb[:, -e:] -= 26
    return Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8))


def _smooth_noise(rng, h, w, cy, cx):
    """Smooth noise (h, w): a random value every cy rows and cx columns, bicubic between."""
    g = rng.normal(0, 1, (max(2, int(h / cy) + 2), max(2, int(w / cx) + 2))).astype(np.float32)
    big = Image.fromarray(g).resize((max(w, int(g.shape[1] * cx)), max(h, int(g.shape[0] * cy))), Image.BICUBIC)
    return np.asarray(big, np.float32)[:h, :w]


def wood_plate(w, h, s, seed=11):
    """Walnut-finish woodgrain, the simulated wood of early-80s video recorders and receivers:
    the rings of a flat-sawn board wandering along the panel, an arch here and there, fine pores
    along the grain. Its features are in panel units, so it looks the same at any size (s)."""
    rng = np.random.default_rng(seed)
    y = np.arange(h, dtype=np.float32)[:, None] / s
    x = np.arange(w, dtype=np.float32)[None, :] / s
    warp = _smooth_noise(rng, h, w, 70 * s, 300 * s) * 16 + _smooth_noise(rng, h, w, 20 * s, 80 * s) * 3.0
    for _ in range(int(w / s / 380) + 1):                    # the arches of the figure
        xc, yc = rng.uniform(0, w / s), rng.uniform(-40, 240)
        warp = warp + rng.uniform(18, 34) * np.exp(-((x - xc) / rng.uniform(90, 170)) ** 2
                                                   - ((y - yc) / rng.uniform(60, 110)) ** 2)
    u = y + warp
    r = u / 6.5 + 1.6 * np.sin(u / 21.0) + 0.9 * np.sin(u / 9.3 + 1.7)      # rings of uneven widths
    t = r - np.floor(r)
    late = np.clip((t - 0.55) / 0.45, 0, 1) ** 1.3          # each ring's dark late wood
    ring = 1 - 0.52 * late - 0.15 * np.clip((0.12 - t) / 0.12, 0, 1)
    pores = np.clip(_smooth_noise(rng, h, w, 0.8 * s, 34 * s) - 1.1, 0, None) * 0.35
    fib = _smooth_noise(rng, h, w, 1.2 * s, 22 * s) * 0.045 + rng.normal(0, 1, (h, w)).astype(np.float32) * 0.02
    tone = _smooth_noise(rng, h, w, 300 * s, 500 * s) * 0.07  # the colour drifts along the board
    v = np.clip(ring - pores + fib + tone, 0, 1.15)
    light, dark = np.array((116, 72, 41), np.float32), np.array((46, 27, 14), np.float32)
    rgb = dark + (light - dark) * v[..., None]
    rgb += np.linspace(7, -7, h, dtype=np.float32)[:, None, None]    # a soft sheen toward the top
    e = max(1, round(h / 84))                                # the edges, as the metal plates'
    rgb[:e] += 24
    rgb[e:2 * e] += 9
    rgb[-3 * e:-2 * e] -= 16
    rgb[-2 * e:-e] -= 28
    rgb[-e:] -= 40
    rgb[:, :e] -= 12
    rgb[:, -e:] -= 18
    return Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8))


def render_key(w, h, s, legend, pressed, icon=None, size=13.0):
    """A charcoal key cap, up or pressed in. Returns an RGBA image (w, h at scale s)."""
    k = s * SS
    W, H = round(w * k), round(h * k)
    im = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    r = 2.6 * k
    side = 3.0 * k
    _rrect(d, (0, 0, W - 1, H - 1), r, KEY_SIDE + (255,))
    top = round(side * 0.7) if pressed else 0
    bot = H - 1 if pressed else H - 1 - round(side)
    c0, c1 = (KEY_DN_TOP, KEY_DN_BOT) if pressed else (KEY_TOP, KEY_BOT)
    face_h = bot - top + 1
    grad = np.linspace(0, 1, face_h, dtype=np.float32)[:, None, None]
    face = (np.asarray(c0, np.float32) * (1 - grad) + np.asarray(c1, np.float32) * grad)
    face = np.repeat(face, W, axis=1).astype(np.uint8)
    face_im = Image.fromarray(face)
    mask = Image.new('L', (W, face_h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, W - 1, face_h - 1], radius=round(r), fill=255)
    im.paste(face_im, (0, top), mask)
    hi = KEY_HI if not pressed else tuple(int(v * 0.8) for v in KEY_HI)
    d.line([(r, top + k * 0.6), (W - r, top + k * 0.6)], fill=hi + (255,), width=max(1, round(k)))

    f = font('key', size * k)
    cy = top + face_h / 2
    tw = text_width(legend, f) if legend else 0
    tri = 7 * k if icon else 0
    gap = 6 * k if (icon and legend) else 0
    total = tw + tri + gap
    x = W / 2 - total / 2
    if icon == 'left':
        d.polygon([(x, cy), (x + tri, cy - tri * 0.62), (x + tri, cy + tri * 0.62)], fill=KEY_TEXT)
        x += tri + gap
    elif icon in ('rec', 'play', 'stop'):           # a tape deck's transport keys
        a = tri * 0.5                              # (not h: that's the key's height)
        if icon == 'rec':                          # the red record dot
            d.ellipse([x, cy - a, x + tri, cy + a], fill=REC_RED)
        elif icon == 'play':
            d.polygon([(x + tri, cy), (x, cy - a * 1.15), (x, cy + a * 1.15)], fill=KEY_TEXT)
        else:
            d.rectangle([x + tri * 0.05, cy - a * 0.9, x + tri * 0.95, cy + a * 0.9], fill=KEY_TEXT)
        x += tri + gap
    if legend:
        draw_text(d, x, cy, legend, f, KEY_TEXT, vanchor='m')
        x += tw + gap
    if icon == 'right':
        d.polygon([(x + tri, cy), (x, cy - tri * 0.62), (x, cy + tri * 0.62)], fill=KEY_TEXT)
    return im.resize((round(w * s), round(h * s)), Image.LANCZOS)


LIGHT_KNEE = 200.0     # 0-255: a lit pixel brighter than this eases toward full, its colour kept


def light_image(rgb, knee=LIGHT_KNEE):
    """Light (an RGB float array, 0-255 and over: a display's lit elements plus their glow) as an
    8-bit image. A real lit filter doesn't go white when it's bright, so a pixel past the knee is
    eased toward full brightness with its three colours scaled together. Clipping each at 255 on
    its own (as this once did) let the strongest colour stop while the others kept rising: teal
    went white, amber yellow, red pink. Below the knee nothing changes (the factor is exactly 1).
    Works in place on rgb. About 1 ms for the tuner's display at 100%."""
    top = 255.0 - knee
    m = np.maximum(np.maximum(rgb[..., 0], rgb[..., 1]), rgb[..., 2])
    np.maximum(m, knee, out=m)
    rgb *= ((knee + top * (1.0 - np.exp((knee - m) / top))) / m)[..., None]
    np.clip(rgb, 0, 255, out=rgb)
    return Image.fromarray(rgb.astype(np.uint8))


def down2d(a, f=SS):
    """Box-filter an array (H, W[, C]) down by f."""
    h, w = a.shape[0] // f, a.shape[1] // f
    a = a[:h * f, :w * f]
    if a.ndim == 2:
        return a.reshape(h, f, w, f).mean(axis=(1, 3))
    return a.reshape(h, f, w, f, -1).mean(axis=(1, 3))


# ---------------------------------------------------------------------------
# Glass: a sheet of smoked glass in front of a display
# ---------------------------------------------------------------------------

def glass_layers(W, H, k, seed=3, curved=False):
    """Transmission T (H, W) and reflected light A (H, W, 3) for the glass in
    front of a display, at drawing resolution (k pixels per base pixel).
    T: the smoke tint, and the bezel lip shading the glass's edges.
    A: a broad sheen and a narrow streak (a window across the room), Fresnel
    brightening toward the top, light caught along the top edge of the pane,
    a little dust and a few faint hairline scratches."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    xn, yn = xx / W, yy / H
    T = np.full((H, W), GLASS_SMOKE, np.float32)
    T *= 1 - 0.55 * np.exp(-yy / (6 * k))
    T *= 1 - 0.30 * np.exp(-xx / (5 * k))
    T *= 1 - 0.30 * np.exp(-(W - 1 - xx) / (5 * k))
    T *= 1 - 0.22 * np.exp(-(H - 1 - yy) / (4 * k))
    bow = 0.0
    if curved:                                        # a CRT face bulges toward you
        r2 = ((xn - 0.5) / 0.5) ** 2 + ((yn - 0.5) / 0.5) ** 2
        T *= np.clip(1 - 0.22 * r2 ** 1.6, 0.3, 1)
        bow = 0.10 * ((xn - 0.5) ** 2) - 0.06 * ((yn - 0.5) ** 2)

    u = (xx + yy * 0.55) / W + bow
    edge = 0.24                                       # the sheen: a sharp edge, then a long fade
    lead = np.exp(-((u - edge) / (0.004 + 0.6 / W)) ** 2)
    tail = np.exp(-np.maximum(u - edge, 0) / 0.10)
    A = GLASS_SHEEN * np.where(u < edge, lead, tail) * (1 - 0.45 * yn)
    A += GLASS_STREAK * np.exp(-((u - 0.43) / 0.012) ** 2) * (1 - 0.35 * yn)
    A += GLASS_FRESNEL * np.exp(-yn / 0.12) * (0.65 + 0.35 * (1 - xn))
    A += 0.4 * GLASS_SHEEN * np.exp(-(((xn - 0.82) / 0.17) ** 2 + ((yn - 0.22) / 0.30) ** 2))
    A += GLASS_BEVEL * np.exp(-((yy - 1.5 * k) / (0.5 * k)) ** 2) * (0.5 + 0.5 * np.sin(np.pi * xn))
    A += 0.35 * GLASS_BEVEL * np.exp(-((yy - 3.2 * k) / (1.1 * k)) ** 2) * (0.5 + 0.5 * np.sin(np.pi * xn))
    A += GLASS_UNDER * np.exp(-((H - 1 - yy - 1.2 * k) / (0.5 * k)) ** 2) * (0.6 + 0.4 * np.sin(np.pi * xn))
    A += GLASS_HAZE

    speck = Image.new('L', (W, H), 0)
    sd = ImageDraw.Draw(speck)
    for _ in range(int(W * H * 1.2e-5) + 3):
        x, y = rng.uniform(0, W), rng.uniform(0, H)
        r = rng.uniform(0.3, 0.9) * k
        sd.ellipse([x - r, y - r, x + r, y + r], fill=int(rng.uniform(90, 230)))
    for _ in range(5):
        x0, y0 = rng.uniform(0, W), rng.uniform(0, H)
        ang, ln = rng.uniform(-0.5, 0.5), rng.uniform(0.08, 0.3) * W
        sd.line([(x0, y0), (x0 + ln * math.cos(ang), y0 + ln * math.sin(ang))],
                fill=int(rng.uniform(40, 70)), width=max(1, int(0.5 * k)))
    speck = speck.filter(ImageFilter.GaussianBlur(0.5 * k))
    A += np.asarray(speck, np.float32) * GLASS_DUST

    if curved:                                        # rounded corners of the tube face
        m = Image.new('L', (W, H), 0)
        ImageDraw.Draw(m).rounded_rectangle([0, 0, W - 1, H - 1], radius=int(11 * k), fill=255)
        m = np.asarray(m.filter(ImageFilter.GaussianBlur(1.2 * k)), np.float32) / 255.0
        T *= m
        A *= m
    return T, A[..., None] * GLASS_TINT
