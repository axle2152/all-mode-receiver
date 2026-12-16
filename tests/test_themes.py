#!/usr/bin/env python3
"""
test_themes.py - can everyone read the radio? The colour themes and panel finishes held to the
WCAG 2 contrast guidelines and checked for colour blindness; the glass glow keeping colours as
they are. Needs numpy and Pillow, neither GNU Radio nor a screen.

    python3 tests/test_themes.py

Contrast is WCAG's (relative luminance, sRGB): text and lit display elements at 4.5 to 1 or
better on what's behind them (AA; 7 to 1, AAA, for HIGH CONTRAST), lines and other graphics at
3 to 1. Colour blindness is simulated with Machado, Oliveira and Fernandes (2009) at full
severity, for the three kinds (protanopia, deuteranopia, tritanopia); two colours count as apart
by their CIELAB distance (dE 1976). The warning colour (REC, OVER, past 0 dBFS or 100%) has to
stay apart from the display's own colour under each. The displays themselves are drawn too: the
glow must not wash a colour toward white, and HIGH CONTRAST must leave nothing on the glass but
what's lit.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import numpy as np  # noqa: E402

from radio.ui.theme import (  # noqa: E402
    COLOR_DEFAULTS, COLOR_PANEL, CRT_BG, FINISH_NAMES, FINISHES, GLASS_MID, GLASS_SHEEN, GLASS_SMOKE,
    GLASS_TINT, KEY_BOT, KEY_TEXT, KEY_TOP, THEME_NAMES, THEMES, ghost_of, rgb_of, theme_colors,
    theme_plain)

failed = 0


def check(name, ok, detail=''):
    global failed
    failed += not ok
    print(f"  {'ok  ' if ok else 'FAIL'} {name:52s} {detail}")


# ---- WCAG contrast
def linear(c):
    c = np.asarray(c, np.float64) / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def luminance(c):
    return float(linear(c) @ (0.2126, 0.7152, 0.0722))


def contrast(a, b):
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


# ---- colour blindness: Machado 2009, severity 1, on linear RGB
CVD = {
    'protanopia': ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216),
                   (-0.003882, -0.048116, 1.051998)),
    'deuteranopia': ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413),
                     (-0.011820, 0.042940, 0.968881)),
    'tritanopia': ((1.255528, -0.076749, -0.178779), (-0.078411, 0.930809, 0.147602),
                   (0.004733, 0.691367, 0.303900)),
}


def lab(lin):
    xyz = np.array(((0.4124, 0.3576, 0.1805), (0.2126, 0.7152, 0.0722), (0.0193, 0.1192, 0.9505))) @ lin
    xyz = xyz / (0.95047, 1.0, 1.08883)
    f = np.where(xyz > 216 / 24389, np.cbrt(xyz), (24389 / 27 * xyz + 16) / 116)
    return np.array((116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])))


def apart(a, b, kind=None):
    """How far apart two colours look (CIELAB dE), to normal eyes or one kind of colour blindness."""
    la, lb = linear(a), linear(b)
    if kind:
        m = np.array(CVD[kind])
        la, lb = np.clip(m @ la, 0, 1), np.clip(m @ lb, 0, 1)
    return float(np.linalg.norm(lab(la) - lab(lb)))


# A colour as it's seen through a display's smoked glass, where the window's reflection across
# the glass is brightest (it lies over the lit elements and the dark glass alike). HIGH CONTRAST
# has no reflections.
def seen(c, plain=False):
    return np.asarray(c, np.float64) * GLASS_SMOKE + (0 if plain else GLASS_SHEEN * GLASS_TINT)


VFD_BEHIND, CRT_BEHIND = GLASS_MID, CRT_BG                 # the dark glass, the scope's dark face
APART_DE = 20.0                       # warnings apart from the display's colour, any theme, any eyes
APART_SAFE_DE = 40.0                  # ... COLOUR-SAFE and HIGH CONTRAST: by a wide margin


def themes():
    print('The colour themes')
    check('CLASSIC is the defaults', theme_colors('classic') == COLOR_DEFAULTS)
    check('every theme named, every name a theme', [k for k, _ in THEME_NAMES] == list(THEMES))
    for name, label in THEME_NAMES:
        cols = theme_colors(name)
        bad = [k for k, c in cols.items() if c is None and COLOR_DEFAULTS[k] is not None]
        check(f'{label}: a colour for every element', set(cols) == set(COLOR_DEFAULTS) and not bad, ', '.join(bad))
        aaa = theme_plain(name)
        need = 7.0 if aaa else 4.5
        on_glass = lambda c, behind: contrast(seen(c, aaa), seen(behind, aaa))
        lit = {k: c for k, c in cols.items() if c and COLOR_PANEL[k] != 'screen'}
        worst = min(lit, key=lambda k: on_glass(rgb_of(lit[k]), VFD_BEHIND))
        r = on_glass(rgb_of(lit[worst]), VFD_BEHIND)
        check(f'{label}: lit elements {need:g} to 1 on the glass', r >= need, f'{r:.1f} ({worst})')
        if not aaa:                    # lit against unlit: what shows a lamp is on
            r = min(on_glass(rgb_of(c), ghost_of(rgb_of(c))) for c in lit.values())
            check(f'{label}: lit 3 to 1 against unlit', r >= 3.0, f'{r:.1f}')
        trace, scale, text = (rgb_of(cols[k]) for k in ('crt_trace', 'crt_scale', 'crt_text'))
        rs = (on_glass(trace, CRT_BEHIND), on_glass(scale, CRT_BEHIND), on_glass(text, CRT_BEHIND))
        check(f'{label}: scope trace and lines 3 to 1, lettering {need:g}',
              rs[0] >= 3 and rs[1] >= 3 and rs[2] >= need, '%.1f %.1f %.1f' % rs)
        t = THEMES[name]
        lit_c, hot_c = rgb_of(t['lit']), rgb_of(t['hot'])
        floor = APART_SAFE_DE if name in ('safe', 'contrast') else APART_DE
        des = {kind: apart(lit_c, hot_c, kind) for kind in (None, *CVD)}
        check(f'{label}: warnings apart from it, any eyes (dE {floor:g})', min(des.values()) >= floor,
              ' '.join(f"{(k or 'normal')[:4]} {v:.0f}" for k, v in des.items()))


def finishes():
    print('The panel finishes')
    for key, label in FINISH_NAMES:
        f = FINISHES[key]
        if f['plate'] is None:          # woodgrain: its light and dark grain
            plates = (np.array((116, 72, 41)) + 12, np.array((46, 27, 14)) - 7)
        else:                           # the brushed plate's brightest and darkest
            plates = (np.clip(np.array(f['plate']) + 10, 0, 255), np.clip(np.array(f['plate']) - 12, 0, 255))
        rp = min(contrast(f['print'], p) for p in plates)
        rs = min(contrast(f['soft'], p) for p in plates)
        check(f'{label}: printing and softer notes 4.5 to 1', rp >= 4.5 and rs >= 4.5, f'{rp:.1f}, {rs:.1f}')
    r = min(contrast(KEY_TEXT, KEY_TOP), contrast(KEY_TEXT, KEY_BOT))
    check('key legends 4.5 to 1 on the keys', r >= 4.5, f'{r:.1f}')


def drawn():
    print('The displays as drawn')
    try:
        from radio.ui.frequency import freq_digits
        from radio.ui.vfd import TunerVfd
    except ImportError as e:            # no Pillow here
        print(f'  (skipped: {e})')
        return
    big, dots, fine, unit = freq_digits(96.1e6, 100e3)
    st = dict(legends=frozenset({'FM', 'STEREO', 'RDS', 'TUNED'}), fixed=True, unit=unit,
              freq=(big, dots, fine), sig=12, ch=(' ', ' '), rds=('WXYZ', 'ROCK', 'STATION'))
    for name, label in THEME_NAMES:
        cols = {k: c for k, c in theme_colors(name).items() if c and COLOR_PANEL[k] == 'tuner'}
        v = TunerVfd(0.5, cols, theme_plain(name))
        want = rgb_of(THEMES[name]['lit'])
        want = want / want.max()
        v.glow = 0.0
        a0 = np.asarray(v.render(st), np.float32)
        v.glow = 1.5
        a = np.asarray(v.render(st), np.float32)
        core = (a0 - v.base).max(axis=2) > 120
        px = a[core]
        drift = np.abs(px / np.maximum(px.max(axis=1, keepdims=True), 1) - want).max(axis=1)
        full = (px >= 254.5).sum(axis=1) > (want >= 0.999).sum()
        check(f'{label}: full glow keeps the colour', np.median(drift) < 0.03 and full.mean() < 0.001,
              f'drift {np.median(drift):.3f}, {full.mean() * 100:.1f}% washed toward white')
        if theme_plain(name):
            unlit = a[~core & ((a - v.base).max(axis=2) < 1)]
            bright = np.percentile(px.max(axis=1), 50)
            check(f'{label}: nothing on the glass but what is lit', np.array_equal(a, a0) and unlit.max() < 20,
                  f'glow changes {int((a != a0).any(axis=2).sum())} px; the glass at most {unlit.max():.0f}')
            r = contrast(np.full(3, bright), np.full(3, np.percentile(unlit.max(axis=1), 99)))
            check(f'{label}: lit 7 to 1 on its glass, as drawn', r >= 7, f'{r:.1f}')


def main():
    themes()
    finishes()
    drawn()
    print('\nAll passed.' if not failed else f'\n{failed} failed.')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
