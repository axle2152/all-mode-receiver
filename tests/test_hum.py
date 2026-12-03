#!/usr/bin/env python3
"""
test_hum.py - the AM hum filter (radio/hum.py). Needs neither GNU Radio nor a dongle.

    python3 tests/test_hum.py

A pretend program (noise with its bass 14 dB over the mids, as the owner's Stereo Tool station
sends, 36% rms) with the owner's hum on it (120 Hz at 2.6% of full modulation, 240 Hz 1.9%,
360 Hz 0.9%, the mains at 59.98 Hz): the finder names 60 Hz, measures the mains to 0.01 Hz and
names the lines within 14 s; with 50 Hz mains, 100, 200 and 300 Hz instead. Without hum it names
nothing, nor for a bass note held at 49.7 Hz with its harmonics, nor for steady test tones at
1 kHz and at 400 Hz with 1 kHz (multiples of 50 Hz), nor for loud ones at 120 and 240 Hz (30 and
20%: a program's, not hum). Hum that stops is let go. The notches: deep
on their line, 3 dB down 1 Hz off, 26 dB down 0.05 Hz off, nothing an octave away.
"""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import numpy as np  # noqa: E402

from radio.hum import HumFinderCore, notch_taps  # noqa: E402

failed = 0
RATE = HumFinderCore.RATE


def check(name, ok, detail=''):
    global failed
    failed += not ok
    print(f"  {'ok  ' if ok else 'FAIL'} {name:60s} {detail}")


def program(secs, seed=1):
    """Noise shaped like a processed music station: bass to 200 Hz 14 dB over the mids, 36% rms."""
    n = int(secs * RATE)
    rng = np.random.default_rng(seed)
    X = np.fft.rfft(rng.normal(size=n))
    f = np.fft.rfftfreq(n, 1 / RATE)
    X *= np.where(f < 200, 5.0, 1.0) * (f > 30)
    x = np.fft.irfft(X, n)
    return 0.36 * x / np.std(x)


def tones(secs, lines, start=0.0):
    """Steady lines [(Hz, amplitude)], from `start` seconds on."""
    t = np.arange(int(secs * RATE)) / RATE
    return sum(a * np.sin(2 * np.pi * hz * t + 0.3 * i) for i, (hz, a) in enumerate(lines)) * (t >= start)


def listen(x, chunk=400):
    """The finder over x; its result after each analysis [(seconds, result)]."""
    core = HumFinderCore()
    out, seen = [], 0
    for i in range(0, len(x), chunk):
        core.process(x[i:i + chunk])
        if core.analyses != seen:
            seen = core.analyses
            out.append(((i + chunk) / RATE, core.result))
    return core, out


def first(out, pred):
    return next((t for t, r in out if pred(r)), None)


def main():
    print('The owner\'s hum on a program (60 Hz mains, at 59.98 Hz)')
    mains = 59.98
    hum = [(2 * mains, 0.026), (4 * mains, 0.019), (6 * mains, 0.009)]
    x = program(40) + tones(40, hum)
    core, out = listen(x)
    t60 = first(out, lambda r: r[0] == 60.0 and any(abs(h - 2 * mains) < 0.05 for h, _ in r[2])
                and any(abs(h - 4 * mains) < 0.05 for h, _ in r[2]))
    check('found: 60 Hz, with 120 and 240 Hz, within 14 s', t60 is not None and t60 <= 14.0,
          f"after {t60} s")
    m, hz, lines = core.result
    check('the mains measured to 0.01 Hz', hz is not None and abs(hz - mains) < 0.01,
          f"{hz:.3f} Hz" if hz else 'none')
    check('the notches on the lines (to 0.05 Hz)', all(min(abs(h - k * hz) for k in range(1, 17)) < 1e-9 for h, _ in lines)
          and all(any(abs(h - f0) < 0.05 for h, _ in lines) for f0, _ in hum[:2]),
          ', '.join(f"{h:.2f}" for h, _ in lines))
    check('never a 50 Hz answer on the way', all(r[0] != 50.0 for _, r in out))
    _, out2 = listen(x, chunk=977)
    check('chunks of another size: the same answers', [r for _, r in out2] == [r for _, r in out])

    print('50 Hz mains')
    hum50 = [(100.03, 0.026), (200.06, 0.019), (300.09, 0.009)]
    core, out = listen(program(30, seed=2) + tones(30, hum50))
    check('found: 50 Hz, with 100 and 200 Hz', core.result[0] == 50.0
          and all(any(abs(h - f0) < 0.05 for h, _ in core.result[2]) for f0, _ in hum50[:2]),
          f"{core.result[0]}: " + ', '.join(f"{h:.2f}" for h, _ in core.result[2]))

    print('No hum')
    for name, x in (('the program alone', program(40, seed=3)),
                    ('a bass note held at 49.7 Hz, with harmonics', program(40, seed=4)
                     + tones(40, [(49.7, 0.08), (99.4, 0.04), (149.1, 0.02), (198.8, 0.01)])),
                    ('a test tone at 1 kHz (20 x 50 Hz), 30%', program(40, seed=5) * 0.1 + tones(40, [(1000.0, 0.3)])),
                    ('test tones at 400 Hz and 1 kHz, 10% each', program(40, seed=6) * 0.1
                     + tones(40, [(400.0, 0.1), (1000.0, 0.1)])),
                    ('a loud tone at 120 Hz (program, 30%), with 240 Hz', program(40, seed=7) * 0.1
                     + tones(40, [(120.0, 0.3), (240.0, 0.2)]))):
        core, out = listen(x)
        named = [r for _, r in out if r[0]]
        check(f'{name}: nothing', not named, str(named[0]) if named else '')

    print('Hum that stops')
    x = program(60, seed=8) + np.concatenate([tones(30, hum), np.zeros(30 * RATE)])
    core, out = listen(x)
    t_on = first(out, lambda r: r[0] == 60.0)
    t_off = first([(t, r) for t, r in out if t > 30], lambda r: r[0] is None)
    check('found, then let go within 20 s of stopping', t_on is not None and t_off is not None and t_off <= 50.0,
          f"found after {t_on} s, let go at {t_off} s")

    print('The notches (2 Hz wide at 48 kHz)')
    fs = 48000.0

    def gain(b, a, f):
        z = np.exp(-2j * np.pi * f / fs)
        return 20 * math.log10(abs(np.polyval(b[::-1], z) / np.polyval(a[::-1], z)))
    b, a = notch_taps(120.0, 2.0, fs)
    g = {f: gain(b, a, f) for f in (120.0, 120.05, 121.0, 119.0, 240.0, 60.0, 1000.0)}
    check('deep on its line', g[120.0] < -60, f"{g[120.0]:.0f} dB")
    check('26 dB down 0.05 Hz off (more than the grid strays)', g[120.05] < -25, f"{g[120.05]:.1f} dB")
    check('3 dB down 1 Hz either side', abs(g[121.0] + 3) < 0.5 and abs(g[119.0] + 3) < 0.5,
          f"{g[121.0]:.1f}, {g[119.0]:.1f} dB")
    check('nothing an octave away', max(abs(g[f]) for f in (240.0, 60.0, 1000.0)) < 0.01,
          f"{max(abs(g[f]) for f in (240.0, 60.0, 1000.0)):.4f} dB")
    check('no notch: a straight pass', notch_taps(None, 2.0, fs) == ([1.0, 0.0, 0.0], [1.0, 0.0, 0.0]))

    print()
    print('all passed' if not failed else f'{failed} FAILED')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
