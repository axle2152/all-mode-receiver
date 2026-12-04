#!/usr/bin/env python3
"""
test_nr.py - the AM noise reducer (radio/nr.py). Needs neither GNU Radio nor a dongle.

    python3 tests/test_nr.py

Off, or told no noise, it passes the sound through exactly, one frame (1024 samples) late. Told
the hiss it gets (white noise, shaped as an 8 kHz IF filter shapes it, as loud as at 30 dB C/N),
it takes the noise alone down by nearly its full depth (10 dB) and says so; keeps tones (a loud
one in the middle of a band, with only hiss in the bands either side, and a weaker one between
two bins, at a band's edge) and a program's own band to a fraction of a dB, and takes the hiss
above the program. L-R passes
untouched in mono and is worked on in stereo. Chunks of any size give the same sound as one
long call, and a new station's reset starts the gains afresh, closed (the noise never comes
through at full; a program opens them within 20 ms) without moving the delay.
"""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import numpy as np  # noqa: E402

from radio.nr import NoiseReducerCore  # noqa: E402

failed = 0
RATE, N = 48_000, NoiseReducerCore.N
rng = np.random.default_rng(11)


def check(name, ok, detail=''):
    global failed
    failed += not ok
    print(f"  {'ok  ' if ok else 'FAIL'} {name:60s} {detail}")


def db(x):
    return 10 * math.log10(float(np.mean(np.asarray(x) ** 2)) + 1e-30)


def run(core, x, chunk=480):
    """x: (chans, n) through the core in chunks of `chunk`; the output lined up with x again."""
    x = np.atleast_2d(x)
    out = np.concatenate([core.process(x[:, i:i + chunk]) for i in range(0, x.shape[1], chunk)], axis=1)
    return out[:, N:], x[:, :-N]


def hiss(n, width=8000.0, rms=0.05):
    """White noise through an 8 kHz low-pass (as the IF filter leaves it), and its density: rms
    0.05 before the filter is the hiss the receiver hears at 30 dB C/N (5e-8 per Hz)."""
    w = rng.normal(size=n)
    X = np.fft.rfft(w)
    f = np.fft.rfftfreq(n, 1 / RATE)
    X[f > width] = 0
    y = np.fft.irfft(X, n) * rms
    core_f = np.fft.rfftfreq(N, 1 / RATE)
    psd = np.where(core_f <= width, rms ** 2 / RATE, 0.0)        # two-sided density, per Hz
    return y, psd


def main():
    secs = 6 * RATE
    print('Pass-through')
    x = rng.normal(size=(2, secs)) * 0.1
    core = NoiseReducerCore(RATE)                         # depth 0: off
    y, ref = run(core, x)
    check('off: the same sound one frame late (after the first frame)',
          np.max(np.abs(y[:, N:] - ref[:, N:])) < 1e-12, f"{np.max(np.abs(y[:, N:] - ref[:, N:])):.1e}")
    core = NoiseReducerCore(RATE)
    core.depth_db = 10.0                                  # on, but no noise to take off
    y, ref = run(core, x)
    check('on, told no noise: the same', np.max(np.abs(y[:, N:] - ref[:, N:])) < 1e-12)

    print('Hiss')
    n, psd = hiss(secs)
    core = NoiseReducerCore(RATE)
    core.depth_db = 10.0
    core.set_noise(psd)
    y, ref = run(core, np.vstack([n, n]))
    cut = db(y[0, RATE:]) - db(ref[0, RATE:])
    check('the noise alone: down nearly 10 dB, never more', -10.2 < cut < -8.5, f"{cut:+.1f} dB")
    check('  and the reading says so', 8.5 < core.reduction_db <= 10.0, f"{core.reduction_db:.1f} dB")
    check('  L-R untouched in mono', np.max(np.abs(y[1, N:] - ref[1, N:])) < 1e-12)
    core = NoiseReducerCore(RATE)
    core.depth_db = 10.0
    core.set_noise(psd)
    core.set_stereo(True)
    y, ref = run(core, np.vstack([n, n]))
    cut1 = db(y[1, RATE:]) - db(ref[1, RATE:])
    check('  L-R worked on in stereo', -10.2 < cut1 < -8.5, f"{cut1:+.1f} dB")

    t = np.arange(secs) / RATE
    tone = 0.3 * np.sin(2 * np.pi * 1000.0 * t)
    core = NoiseReducerCore(RATE)
    core.depth_db = 10.0
    core.set_noise(psd)
    y, ref = run(core, np.vstack([tone + n, n]))
    lv = lambda s: 20 * math.log10(abs(np.dot(s, np.exp(-2j * np.pi * 1000.0 * t[N:N + len(s)]))) * 2 / len(s))
    kept = lv(y[0, RATE:]) - lv(ref[0, RATE:])
    check('a tone in the hiss (1 kHz, a band\'s middle): kept', abs(kept) < 0.2, f"{kept:+.2f} dB")
    tone2 = 0.05 * np.sin(2 * np.pi * 1100.0 * t)         # between two bins, one of them in the band
    core = NoiseReducerCore(RATE)                         # below; the Wiener rule's own cost 0.2 dB
    core.depth_db = 10.0
    core.set_noise(psd)
    y, ref = run(core, np.vstack([tone2 + n, n]))
    lv11 = lambda s: 20 * math.log10(abs(np.dot(s, np.exp(-2j * np.pi * 1100.0 * t[N:N + len(s)]))) * 2 / len(s))
    kept = lv11(y[0, RATE:]) - lv11(ref[0, RATE:])
    check('  and a weaker one between two bins (1100 Hz)', abs(kept) < 0.3, f"{kept:+.2f} dB")

    X = np.fft.rfft(rng.normal(size=secs))                # a program: noise to 5 kHz, 20% rms,
    f = np.fft.rfftfreq(secs, 1 / RATE)                   # 17 dB over the hiss
    X[f > 5000] = 0
    prog = np.fft.irfft(X, secs)
    prog *= 0.2 / np.std(prog)
    core = NoiseReducerCore(RATE)
    core.depth_db = 10.0
    core.set_noise(psd)
    y, _ = run(core, np.vstack([prog + n, n]))
    clean = prog[:-N][RATE:]
    Y, C = np.fft.rfft(y[0, RATE:]), np.fft.rfft(clean)
    H = np.fft.rfft(n[:-N][RATE:])
    fb = np.fft.rfftfreq(len(clean), 1 / RATE)
    pw = lambda Z, m: float(np.sum(np.abs(Z[m]) ** 2))
    band, above = (fb > 500) & (fb < 4500), (fb > 5500) & (fb < 7800)
    loss = 10 * math.log10(pw(Y, band) / pw(C, band))
    check('a program over the hiss: its own band kept', abs(loss) < 0.5, f"{loss:+.2f} dB")
    cut = 10 * math.log10(pw(Y, above) / pw(H, above))
    check('  the hiss above it down nearly 10 dB', -10.2 < cut < -8.5, f"{cut:+.1f} dB")

    print('Chunks and resets')
    core_a, core_b = NoiseReducerCore(RATE), NoiseReducerCore(RATE)
    for c in (core_a, core_b):
        c.depth_db = 10.0
        c.set_noise(psd)
    s = np.vstack([tone[:4 * RATE] + n[:4 * RATE], n[:4 * RATE]])
    ya, _ = run(core_a, s, chunk=4 * RATE)
    sizes = rng.integers(1, 3000, size=4000)
    edges = np.concatenate([[0], np.cumsum(sizes)])
    edges = edges[edges < s.shape[1]]
    yb = np.concatenate([core_b.process(s[:, a:b]) for a, b in zip(edges, list(edges[1:]) + [s.shape[1]])], axis=1)
    check('chunks of any size: the same sound', np.max(np.abs(ya - yb[:, N:])) < 1e-12,
          f"{np.max(np.abs(ya - yb[:, N:])):.1e}")
    core = NoiseReducerCore(RATE)
    core.depth_db = 10.0
    core.set_noise(psd)
    a = core.process(np.vstack([n[:2 * RATE], n[:2 * RATE]]))
    core.reset()
    b = core.process(np.vstack([n[2 * RATE:3 * RATE], n[2 * RATE:3 * RATE]]))
    early = db(b[0, N:N + 2 * 1024]) - db(n[2 * RATE:2 * RATE + 2 * 1024])
    check('reset (a new station): the noise kept down from the start', early < -8.0, f"first 40 ms {early:+.1f} dB")
    s2 = tone[3 * RATE:4 * RATE] + n[3 * RATE:4 * RATE]
    core.reset()
    b = core.process(np.vstack([s2, n[3 * RATE:4 * RATE]]))
    t2 = t[:RATE - N]
    seg = lambda y, a, z: y[a:z]
    lv2 = lambda y, a, z: 20 * math.log10(abs(np.dot(seg(y, a, z), np.exp(-2j * np.pi * 1000.0 * t2[a:z]))) * 2 / (z - a))
    opened = lv2(b[0, N:], 960, 1920) - lv2(s2[:RATE - N], 960, 1920)
    check('  and a program opens it within 20 ms', abs(opened) < 0.5, f"{opened:+.2f} dB 20 to 40 ms in")
    core2 = NoiseReducerCore(RATE)                        # the delay unmoved: off, a reset changes nothing
    s = rng.normal(size=(2, RATE))
    o1 = core2.process(s[:, :RATE // 2])
    core2.reset()
    o2 = core2.process(s[:, RATE // 2:])
    o = np.concatenate([o1, o2], axis=1)
    check('  and the delay stays one frame', np.max(np.abs(o[:, 2 * N:] - s[:, N:-N])) < 1e-12)

    print()
    print('all passed' if not failed else f'{failed} FAILED')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
