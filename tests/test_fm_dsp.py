#!/usr/bin/env python3
"""
test_fm_dsp.py - the FM echo canceller and static cut (radio/fm/echo.py, static.py) on pretend
stations whose sound is known, so what's left wrong after them can be measured. Needs numpy only.

    python3 tests/test_fm_dsp.py

The station: L+R tones to 9 kHz, L-R tones, a pilot. Judged by the composite's error against what
was sent, 0 to 15 kHz, each 10 ms at its best alignment (a canceller may follow another path a few
microseconds later, which nobody hears). Checks:

  - echoes 20 and 57 us late (measured on 98.1 MHz near Clayton, Georgia), changing as they do at
    highway speed: AUTO switches the canceller in and the error falls by 5 dB or more, its
    first moments included
  - no echo, only noise: a filter still rounds the circle, so the canceller must not claim much by
    it, and the sound is no worse
  - a clean, quiet station: nothing to fix, so AUTO passes it on sample for sample (its filter
    once came in on noise 70 dB down, and trimmed a BTSC and a Crosby station's subcarriers)
  - a clean station: static cut hands it on sample for sample
  - a fading, weak one: less noise, on L-R above all; constant static counts as static too
  - a strong station's short dips: still good signal, so left as good as clean
  - switched off, both pass the signal on exactly, late by what they say
  - what goes in in odd lumps comes out the same
  - the helper process: same samples as in-process; killed, the receiver's end says so once and
    returns None from then on
  - Windows is asked not to slow the processes down (radio/winpower.py)
"""
import contextlib
import ctypes
import io
import os
import sys
import time
import types
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'radio', 'fm'))      # (no GNU Radio)
sys.path.append(os.path.join(os.path.dirname(HERE), 'radio'))

import numpy as np

from echo import EchoCanceller, gap_noise
from helper import Helper
from static import StaticRemover
import winpower

FS = 240000
failed = 0


def check(name, ok, detail=''):
    global failed
    failed += not ok
    print(f"  {'ok  ' if ok else 'FAIL'} {name:58s} {detail}")


def composite(secs):
    t = np.arange(int(secs * FS)) / FS
    beat = 0.6 + 0.4 * np.sin(2 * np.pi * 3.1 * t)
    m = beat * sum(a * np.sin(2 * np.pi * f * t + f) for f, a in
                   ((210, .35), (640, .3), (1430, .2), (3170, .12), (5210, .07), (9130, .04)))
    s = beat * sum(a * np.sin(2 * np.pi * f * t) for f, a in ((830, .15), (2310, .08), (6100, .03)))
    w = 2 * np.pi * 19000 * t
    return 1.8 * (0.9 * (m + s * np.sin(2 * w)) + 0.09 * np.sin(w))


def fader(n, hz, rng, steady=0.0):
    """A Rayleigh path (with a steady part, 0 to 1 of its power)."""
    k = np.arange(-int(hz * 4) - 1, int(hz * 4) + 2) / 4.0
    k = k[np.abs(k) <= hz]
    t = np.arange(0, n + 480, 480) / FS
    g = (rng.normal(size=(len(k), 2)) @ [1, 1j]) / np.sqrt(2 * len(k)) @ np.exp(2j * np.pi * np.outer(k, t))
    g = np.sqrt(steady) + np.sqrt(1 - steady) * g
    i = np.arange(n) / 480.0
    return np.interp(i, np.arange(len(t)), g.real) + 1j * np.interp(i, np.arange(len(t)), g.imag)


def air(x, paths, cnr_db, seed=1, hz=10.0, steady=0.0):
    rng = np.random.default_rng(seed)
    s = np.exp(2j * np.pi * 75000 / 1.8 * np.cumsum(x) / FS)
    z = sum(a * fader(len(s), hz, rng, steady) * np.roll(s, int(round(us * 0.24))) for us, a in paths)
    z = z / np.sqrt(np.mean(np.abs(z) ** 2))
    n = 10 ** (-cnr_db / 20) * np.sqrt(FS / 200e3 / 2)
    return (z + n * (rng.normal(size=(len(s), 2)) @ [1, 1j])).astype(np.complex64)


def demod(z):
    d = np.angle(z[1:] * np.conj(z[:-1]))
    return np.concatenate([[0], d]).astype(np.float32) * FS / (2 * np.pi * 75000) * 1.8


def band(v, a, b):
    X = np.fft.rfft(v)
    f = np.fft.rfftfreq(len(v), 1 / FS)
    X[(f < a) | (f > b)] = 0
    return np.fft.irfft(X, len(v))


def error_db(m, x, a=60, b=15000, late=0):
    """Error against x (dB re x's L+R), typical and mean, over 10 ms pieces, each best aligned."""
    n = min(len(m) - late, len(x))
    y, r = band(m[late:late + n], a, b), band(x[:n], a, b)
    ref = np.mean(band(x[:n], 60, 15000) ** 2)
    e = []
    for t in range(24000, n - 24000, 2400):
        e.append(min(np.mean((y[t + d:t + d + 2400] - r[t:t + 2400]) ** 2) for d in range(-24, 25, 1)))
    return 10 * np.log10(np.median(e) / ref), 10 * np.log10(np.mean(e) / ref)


def fed(process, *arrays, lump=2400):
    out = [process(*[a[i:i + lump] for a in arrays]) for i in range(0, len(arrays[0]), lump)]
    return np.concatenate(out)


def main():
    x = composite(4.0)
    print('Echoes 20 and 57 us late, at highway speed')
    z = air(x, ((0, 1), (20, .6), (57, .6)), 22, steady=0.3)
    ec = EchoCanceller()
    y = fed(ec.process, z)
    raw, new = error_db(demod(z), x), error_db(demod(y), x, late=ec.delay)
    check('AUTO switches it in', ec.mix == 1.0 and ec.gain_db > 2, f'noise {ec.gain_db:.1f} dB down')
    check('the sound: 5 dB closer to what was sent, or more', new[1] < raw[1] - 5,
          f'error {raw[1]:.1f} dB raw, {new[1]:.1f} dB after')
    check('it keeps up', ec.load < 1.0, f'{100 * ec.load:.0f}% of the time here')

    print('One path, noise only')
    z = air(x, ((0, 1),), 18, steady=1.0)
    ec = EchoCanceller()
    y = fed(ec.process, z)
    raw, new = error_db(demod(z), x), error_db(demod(y), x, late=ec.delay)
    check('no gain claimed to speak of', ec.gain_db < 1.5, f'{ec.gain_db:.1f} dB')
    check('and the sound no worse', new[1] < raw[1] + 0.5, f'error {raw[1]:.1f} dB raw, {new[1]:.1f} dB after')

    print('A clean station, its program quiet')
    z = air(0.03 * x, ((0, 1),), 60, steady=1.0)
    ec = EchoCanceller()
    y = fed(ec.process, z)
    check('AUTO leaves it alone, sample for sample', ec.mix == 0.0
          and np.array_equal(y[ec.delay:], z[:len(y) - ec.delay]), f'{ec.gain_db:.1f} dB')

    z = air(x, ((0, 1),), 45, steady=1.0)
    burst = air(x, ((0, 1), (20, .9)), 10)
    ec = EchoCanceller()
    fed(ec.process, burst[:FS // 2])
    was = ec.mix
    fed(ec.process, z[FS // 2:])
    check('in for a bad start, it goes once the station is clean', was > 0.5 and ec.mix == 0.0,
          f'mix {was:.1f}, then {ec.mix:.1f}')

    print("A station's own signal in one empty stretch (a Crosby subcarrier's sideband at 20 kHz)")
    t = np.arange(8192) / FS
    fm = lambda m: np.exp(2j * np.pi * np.cumsum(m) / FS).astype(np.complex64)
    tone, sub = 30e3 * np.sin(2 * np.pi * 1100 * t), 1e3 * np.cos(2 * np.pi * 19979 * t)
    hiss = 3e3 * np.random.default_rng(5).standard_normal(len(t))
    one, both = (10 * np.log10(gap_noise(fm(v), FS)) for v in (tone + sub, tone + hiss))
    check("isn't taken for noise; hiss, in both, is", one < -50 < -40 < both,
          f'{one:.0f} dB, hiss {both:.0f} dB')

    print('Static cut')
    z = air(x, ((0, 1),), 45, steady=1.0)
    m, st = demod(z), StaticRemover()
    r = fed(st.process, z, m)
    k = slice(24000, len(r) - 24000)
    d = np.abs(r[st.delay:][k] - m[:len(r) - st.delay][k]).max()
    check('a clean station: untouched', d < 1e-5, f'largest difference {d:.1e}, noise {st.noise_db:.0f} dB')

    z = air(x, ((0, 1),), 16)
    m, st = demod(z), StaticRemover()
    r = fed(st.process, z, m)
    a, b = error_db(m, x), error_db(r, x, late=st.delay)
    check('weak and fading: L+R no worse', b[1] < a[1] + 0.3, f'error {a[1]:.1f} -> {b[1]:.1f} dB')
    a, b = error_db(m, x, 23000, 53000), error_db(r, x, 23000, 53000, late=st.delay)
    check('and L-R 2 dB better or more', b[1] < a[1] - 2, f'error {a[1]:.1f} -> {b[1]:.1f} dB')

    z = air(x, ((0, 1),), 5, steady=1.0)
    m, st = demod(z), StaticRemover()
    r = fed(st.process, z, m)
    a, b = error_db(m, x, 4000, 15000), error_db(r, x, 4000, 15000, late=st.delay)
    check('constant static: the top end 3 dB better or more', b[0] < a[0] - 3 and st.activity > 0.1,
          f'error {a[0]:.1f} -> {b[0]:.1f} dB, taking off {100 * st.activity:.0f}%')
    n = min(len(r) - st.delay, len(x))
    sent, got = band(x[:n], 23000, 53000)[FS:], band(r[st.delay:][:n], 23000, 53000)[FS:]
    k = 10 * np.log10(max(np.dot(got, sent) / np.dot(sent, sent), 1e-3)) * 2
    check('and the stereo program kept within 2 dB of its level', abs(k) < 2.0, f'{k:+.1f} dB')
    g = StaticRemover()._gain(np.array([0.05, 0.5, 0.9]))
    check('level kept where there is program, static cut where not', g[0] < 0.05 and g[1] > 0.6 and g[2] > 0.9,
          f'gains {g.round(2)} for 5, 50, 90% program')

    z = air(x, ((0, 1),), 40, steady=1.0)
    dip = np.ones(len(z))
    for c in range(48000, len(z), 24000):
        dip[c:c + 480] = 0.15                     # 2 ms, 16 dB down: 24 dB of C/N left
    rng = np.random.default_rng(3)
    z = (z * dip + 0.01 * (rng.normal(size=(len(z), 2)) @ [1, 1j])).astype(np.complex64)
    m, st = demod(z), StaticRemover()
    r = fed(st.process, z, m)
    a, b = error_db(m, x), error_db(r, x, late=st.delay)
    check("a strong station's dips: still clean", b[1] < -38, f'error {a[1]:.1f} -> {b[1]:.1f} dB')

    print("A wide stereo add-on's station (Crosby): only for a real echo")
    for echo, cnr, wide, want in ((.05, 25, False, 1.0), (.05, 25, True, 0.0), (.6, 25, True, 1.0)):
        ec = EchoCanceller()
        ec.wide = wide
        fed(ec.process, air(x, ((0, 1), (20, echo)), cnr, steady=1.0))
        check(f"echo {20 * np.log10(echo):.0f} dB, {'wide' if wide else 'ordinary'}: {'in' if want else 'out'}",
              ec.mix == want, f'{ec.gain_db:.1f} dB off the noise')

    print('Switched off while working')
    z = air(x, ((0, 1), (20, .7), (57, .5)), 25)
    ec, h = EchoCanceller(), len(z) // 2
    a = fed(ec.process, z[:h])
    was, ec.mode = ec.mix, 'off'
    y = np.concatenate([a, fed(ec.process, z[h:])])
    n = h + 15 * ec.HOP                                   # the fade out, 20 ms, and what was in hand
    w = np.array(ec.report()['taps'])
    check('the canceller: out, sample for sample', was == 1.0 and ec.mix == 0.0
          and np.array_equal(y[n:], z[n - ec.delay:len(y) - ec.delay]), f'mix {was:.0f}, then {ec.mix:.0f}')
    check('...and its response reads flat', w[0].sum() == w[0].max() == 1 and not w[1].any())
    st, m = StaticRemover(), demod(z)
    a = fed(st.process, z[:h], m[:h])
    was, st.enabled = st.activity, False
    r = np.concatenate([a, fed(st.process, z[h:], m[h:])])
    n = h + 2 * st.delay
    check('static cut: out, sample for sample', was > 0.01
          and np.abs(r[n:] - m[n - st.delay:len(r) - st.delay]).max() < 1e-5, f'taking off {100 * was:.0f}% before')

    print('Off, and in lumps')
    ec, st = EchoCanceller(), StaticRemover()
    ec.mode, st.enabled = 'off', False
    y, r = fed(ec.process, z), fed(st.process, z, m)
    check('the canceller, off: exact', np.array_equal(y[ec.delay:], z[:len(y) - ec.delay]), f'{ec.delay} samples late')
    k = slice(8192, len(r) - 8192)
    check('static cut, off: exact', np.abs(r[st.delay:][k] - m[:len(r) - st.delay][k]).max() < 1e-5,
          f'{st.delay} samples late')
    one, two = EchoCanceller(), EchoCanceller()
    one.LOAD_MAX = two.LOAD_MAX = 1e9
    one.mode = two.mode = 'on'
    a, b = one.process(z[:48000]), fed(two.process, z[:48000], lump=1777)
    check('odd lumps, same samples', len(a) == len(b) and np.allclose(a, b, atol=1e-5))

    print('Full speed on Windows (a pretend one)')
    asked = []

    def pretend(version):
        def set_info(proc, what, state, size):
            s = ctypes.cast(state, ctypes.POINTER(winpower._State)).contents
            asked.append((what, s.version, s.control, s.state, size))
            return int(version >= 11 or not s.control & 4)
        return lambda *a, **k: types.SimpleNamespace(
            GetCurrentProcess=type('F', (), {'__call__': lambda self: -1})(),
            SetProcessInformation=type('F', (), {'__call__': lambda self, *a: set_info(a[0], a[1], ctypes.cast(a[2], ctypes.c_void_p), a[3])})())
    with mock.patch.object(winpower.os, 'name', 'nt'), \
            mock.patch.object(ctypes, 'WinDLL', pretend(11), create=True):
        ok = winpower.full_speed()
    check('Windows 11: no slowing, no coarse timers', ok and asked == [(4, 1, 5, 0, 12)], str(asked))
    asked.clear()
    with mock.patch.object(winpower.os, 'name', 'nt'), \
            mock.patch.object(ctypes, 'WinDLL', pretend(10), create=True):
        ok = winpower.full_speed()
    check('Windows 10: asked again without the timers', ok and asked[-1] == (4, 1, 1, 0, 12), str(asked))
    check('elsewhere: nothing to ask', winpower.full_speed())

    print('The helper process')
    h = Helper('static', 8192)
    t0, same, core, got = time.monotonic(), True, StaticRemover(), 0
    z8, m8 = z[:40960 * 8], m[:40960 * 8]
    first = None
    for i in range(0, len(m8), 2048):
        want = core.process(z8[i:i + 2048], m8[i:i + 2048])
        while first is None and i >= 16384 and h._ready is False and time.monotonic() - t0 < 10:
            time.sleep(0.05)
            if not h._q.empty():
                break
        o = h.process(z8[i:i + 2048], m8[i:i + 2048])
        if o is not None:
            first = i if first is None else first
            got += 1
            if i > first + 240000 // 8:           # (its averages have come together)
                same &= np.abs(np.frombuffer(o, np.float32) - want).max() < 0.2
    check('starts, joins in, answers', got > 50, f'from sample {first}')
    check('with what the same code gives here', same)
    said = io.StringIO()
    h._proc.kill()
    h._proc.wait()
    with contextlib.redirect_stdout(said):
        o = [h.process(z8[:2048], m8[:2048]) for _ in range(3)]
    check('killed: says so once, and stands aside', o == [None] * 3 and said.getvalue().count('\n') == 1,
          said.getvalue().strip())
    print('\nAll passed.' if not failed else f'\n{failed} failed.')
    sys.exit(bool(failed))


if __name__ == '__main__':
    main()
