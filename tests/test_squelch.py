#!/usr/bin/env python3
"""
test_squelch.py - the squelches: narrow FM's, and AM's for the air band and CB (radio/squelch.py)

    python3 tests/test_squelch.py

AM's gate alone (numpy), on a pretend 48 kHz channel:
  - silence on noise, for minutes, at every level; a quarter of it or four times as much changes nothing
  - each level opens on a carrier a little over it, not on one a little under
  - a carrier 3.5 kHz off the dial opens it; one on the next channel (8.33 kHz away) doesn't
  - shut and opened on time against the audio, which comes later than the channel; a short dip rides
    through; level 0 passes the sound untouched
Narrow FM's alone, on what its noise band would hand it:
  - noise never opens it, and always shuts it, at every level; a 15 ms dip rides through; tone squelch
The AM receiver (with GNU Radio), on transmissions an air band has: a carrier, talk 100 ms after the
key, then nothing; on frequency, off it, weak:
  - silent between them, no burst of noise after one, every word there, and no blast as one starts
  - too weak for the level: nothing; the squelch off: the noise is heard
The narrow FM receiver, the dongle's samples coming in lumps as they do:
  - no tail: silence from the moment a transmission ends, at any level, strong or weak, with tone
    squelch or without; open within 15 ms of its start
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
sys.path.append(os.path.join(os.path.dirname(HERE), 'radio'))

import numpy as np

from squelch import LEVEL_DB, CarrierSquelchCore, NoiseSquelchCore

CH = 48000
failed = 0


def check(name, ok, detail=''):
    global failed
    failed += not ok
    print(f"  {'ok  ' if ok else 'FAIL'} {name:58s} {detail}")


def channel(secs, cn_db=None, hz=0.0, on=None, seed=1, scale=1.0):
    """Noise of power 1 in 10 kHz and a carrier cn_db over that (where `on`)."""
    n = int(secs * CH)
    rng = np.random.default_rng(seed)
    x = np.sqrt(CH / 1e4 / 2) * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    if cn_db is not None:
        c = 10 ** (cn_db / 20) * np.exp(2j * np.pi * hz * np.arange(n) / CH)
        x = x + (c if on is None else c * on)
    return (scale * x).astype(np.complex64)


def gate(x, level, lag=0, lump=480):
    """What a constant 1 becomes behind the gate, for the channel x."""
    c = CarrierSquelchCore(CH, lag)
    c.level = level
    one = np.ones((2, lump), np.float32)
    return np.concatenate([c.process(x[i:i + lump], one)[0] for i in range(0, len(x) // lump * lump, lump)])


def alone():
    print("AM's gate alone")
    opened = [lv for lv in range(1, 10) if gate(channel(60 if lv == 1 else 10, seed=lv), lv).any()]
    check('noise never opens it', not opened, f'levels that did: {opened or "none"} (a minute at 1)')
    step = channel(6)
    step[CH * 2:CH * 4] *= 2.0
    step[CH * 4:] *= 0.5
    check('nor the gain moving under it', not gate(step, 1).any())
    bad = []
    for lv in range(1, 10):
        t = LEVEL_DB[lv]
        over, under = gate(channel(2, t + 2), lv)[CH:].mean(), gate(channel(2, t - 4), lv).mean()
        if over < 0.999 or under > 0:
            bad.append((lv, round(over, 2), round(under, 2)))
    check('each level: 2 dB over opens it, 4 dB under does not', not bad, str(bad or ''))
    check('a carrier 3.5 kHz off the dial counts', gate(channel(1, 20, 3500), 3)[CH // 2:].min() == 1)
    check("the next channel's (8.33 kHz away) doesn't", not gate(channel(3, 40, 8333), 1).any())

    on = np.zeros(CH * 2)
    on[CH // 2:CH] = 1
    for lag in (0, 1650):
        g = gate(channel(2, 25, on=on), 3, lag)
        w = np.nonzero(g > 0.01)[0]
        up, down = (w[0] - lag - CH // 2) / 48, (w[-1] - lag - CH) / 48
        check(f'audio {lag / 48:.0f} ms behind: opens and shuts with it', 40 <= up <= 80 and down <= (70 if lag == 0 else 25),
              f'{up:.0f} ms after the carrier, {down:+.0f} ms after it goes')
    dip = np.ones(CH * 2)
    dip[CH:CH + CH // 50] = 0.05
    check('a 20 ms dip rides through', gate(channel(2, 25, on=dip), 3, 1650)[CH // 2:].min() == 1)
    x, a = channel(1, 25), np.random.default_rng(3).standard_normal((2, 480)).astype(np.float32)
    c = CarrierSquelchCore(CH, 1650)
    check('level 0: the sound untouched', np.array_equal(c.process(x[:480], a), a))
    y, z = gate(channel(2, 25, on=on), 3, 1650), gate(channel(2, 25, on=on), 3, 1650, lump=1700)
    n = min(len(y), len(z))
    d = np.nonzero(np.abs(y[:n] - z[:n]) > 1e-6)[0]
    check('in larger lumps the same, or shut a little sooner', len(d) < 0.02 * CH and np.all(z[d] <= y[d]),
          f'{len(d) / 48:.0f} ms of 2 s differ')


def noise_gate(levels, level, lag=0, **tell):
    """What a constant 1 becomes behind narrow FM's gate; levels: [(seconds, C/N dB)...]. The noise
    band: 2.5 kHz of noise, squared."""
    rng = np.random.default_rng(level + 3)
    X = np.fft.rfft(rng.standard_normal(int(sum(t for t, _ in levels) * CH)))
    f = np.fft.rfftfreq(2 * (len(X) - 1), 1 / CH)
    X[(f < 5000) | (f > 7500)] = 0
    v = np.fft.irfft(X)
    v = v / v.std() * np.concatenate([np.full(int(t * CH), 10 ** (-q / 20)) for t, q in levels])[:len(v)]
    c = NoiseSquelchCore(CH, lag)
    c.level = level
    for name, x in tell.items():
        setattr(c, name, x)
    one, x = np.ones((1, 480), np.float32), (v * v).astype(np.float32)
    return np.concatenate([c.process(x[i:i + 480], one)[0] for i in range(0, len(x) // 480 * 480, 480)])


def noise_alone():
    print("Narrow FM's gate alone")
    lag = 2182
    opened = [lv for lv in range(1, 10) if noise_gate([(60 if lv < 3 else 10, 0)], lv).any()]
    check('noise never opens it', not opened, f'levels that did: {opened or "none"} (a minute at 1 and 2)')
    bad = []
    for lv in range(1, 10):
        for q in (LEVEL_DB[lv] + 3, 35):
            g = noise_gate([(0.5, 0), (1, q), (0.6, 0)], lv, lag)
            w = np.nonzero(g > 0.01)[0] - lag
            if not len(w) or not -6 <= w[0] / 48 - 500 <= 25 or w[-1] / 48 - 1500 > 6 or \
                    g[int(0.55 * CH) + lag:int(1.45 * CH) + lag].min() < 1:
                bad.append((lv, q))
    check('every level, weak and strong: open for all of it, then shut', not bad, str(bad or ''))
    check('a 15 ms dip rides through', noise_gate([(0.5, 25), (0.015, 0), (0.5, 25)], 3, lag)[CH // 3:].min() == 1)
    s = [(0.3, 0), (1, 25), (0.5, 0)]
    check('tone squelch: shut without its tone, open with it', not noise_gate(s, 3, tone_on=True).any()
          and noise_gate(s, 3, tone_on=True, tone_ok=True).any())
    check('just tuned: shut', not noise_gate(s, 3, hold=True).any())


def air(off_hz, cn_db, level, secs=8.5):
    """Transmissions through the real receiver. (the sound, where a carrier was, where talk was)"""
    from gnuradio import gr
    import cpu_receivers as C
    from radio.am import AMReceiver
    FS, T = 960000, 4
    t = np.arange(T * FS) / FS
    on = ((t >= .5) & (t < 1.5)) | ((t >= 2.0) & (t < 2.4)) | ((t >= 3.0) & (t < 3.8))
    talk = on & (t % .5 > .1)
    v = 0.7 * np.sin(2 * np.pi * 1100 * t) * (t % .5 > .1)
    rng = np.random.default_rng(1)
    x = 0.1 * on * (1 + v) * np.exp(2j * np.pi * (off_hz - AMReceiver.LO_OFFSET) * t)
    x = x + 0.1 * 10 ** (-cn_db / 20) * np.sqrt(FS / 1e4 / 2) * (rng.standard_normal(len(t))
                                                                 + 1j * rng.standard_normal(len(t)))
    x = x.astype(np.complex64)

    class Speakers(gr.sync_block):
        def __init__(self):
            gr.sync_block.__init__(self, 'speakers', [np.float32] * 2, None)
            self.got = []

        def work(self, ins, outs):
            self.got.append(ins[0].copy())
            return len(ins[0])

    class Rx(AMReceiver):
        def _make_source(self, args):
            return self._open_device(args, lambda _: C.Dongle(x, FS))

        def _make_audio_sink(self, rate, device):
            self.speakers = Speakers()
            return self.speakers
    tb = Rx(freq=121.5e6, agc=False, am_source='native')
    tb.set_output_gain(1, 1)
    tb.set_tone(0, 0)
    tb.set_mute(False)
    tb.set_auto_ceiling(5000)
    tb.set_if_mode('auto')
    tb.set_squelch(level)
    tb.start()
    t0, seen = time.monotonic(), set()
    while time.monotonic() - t0 < secs:
        tb.update_blend()
        if time.monotonic() - t0 > 3:
            seen.add((tb.squelch_open, tb.cnr_db > 5))
        time.sleep(0.02)
    tb.stop()
    tb.wait()
    y = np.concatenate(tb.speakers.got)[CH * 3:int(CH * (secs - 0.7))]
    on, talk = (np.tile(k[::20], 3) for k in (on, talk))
    e = np.abs(np.convolve(y * np.exp(-2j * np.pi * 1100 * np.arange(len(y)) / CH), np.ones(480) / 480, 'same'))
    ref = talk[:len(y) + 4 * CH].astype(float)
    # where in the 4 s this starts: the tone's envelope against the talk's
    best = max(range(0, 4 * CH, 48), key=lambda d: float(np.dot(e, ref[d:d + len(y)] - ref.mean())))
    return y, on[best:best + len(y)], talk[best:best + len(y)], seen


def receiver():
    try:
        import gnuradio.gr  # noqa: F401
    except ImportError:
        print('GNU Radio is not installed here: the receiver not tested.')
        return
    import radio.addons
    radio.addons._entry_points = lambda: []
    rms = lambda v: 20 * np.log10(max(float(np.sqrt(np.mean(np.square(v)))), 1e-6))
    print('In the AM receiver: transmissions on 121.5 MHz')
    for off, cn, what in ((30, 30, 'on frequency'), (2200, 30, '2.2 kHz off'), (-900, 12, 'weak, 900 Hz off')):
        y, on, talk, seen = air(off, cn, 3)
        k = np.ones(1920)                                     # 40 ms either side of a transmission left out
        quiet = np.convolve(on, k, 'same') < 0.5
        check(f'{what}: silence between them', np.abs(y[quiet]).max() < 1e-4 and (False, False) in seen,
              f'{rms(y[quiet]):.0f} dB')
        words = np.abs(np.convolve(y * np.exp(-2j * np.pi * 1100 * np.arange(len(y)) / CH), np.ones(480) / 240, 'same'))
        inside = np.convolve(talk, np.ones(960) / 960, 'same') > 0.999
        check('  every word, at one level', words[inside].min() > 0.75 * np.median(words[inside]),
              f'{20 * np.log10(words[inside].min() / np.median(words[inside])):+.1f} dB at the least')
        peak = np.abs(y).max() / np.percentile(np.abs(y[talk]), 99)
        check('  no blast as one starts', peak < 1.5, f'the loudest sample {peak:.2f} times the talk')
    y, *_, seen = air(30, 4, 3)
    check('weaker than the level (4 dB, level 3): nothing', not np.abs(y).max() > 1e-4, f'{rms(y):.0f} dB')
    y, on, _, _ = air(30, 30, 0)
    check('the squelch off: the noise between them is heard', rms(y[~on]) > -45, f'{rms(y[~on]):.0f} dB')


def repeater(cn_db, level, mode='NFM', tone=None, secs=8.5):
    """Transmissions through the real narrow FM receiver: (the sound, where a carrier was)."""
    from gnuradio import gr
    import cpu_receivers as C
    from radio.nfm import NFMReceiver
    FS, T = 960000, 4
    t = np.arange(T * FS) / FS
    on = ((t >= .5) & (t < 1.437)) | ((t >= 2.0) & (t < 2.411)) | ((t >= 3.0) & (t < 3.779))
    dev = 5000 if mode == 'NFM' else 2500
    m = 0.5 * np.sin(2 * np.pi * 1100 * t) + (0.12 * np.sin(2 * np.pi * tone * t) if tone else 0)
    rng = np.random.default_rng(1)
    x = 0.1 * on * np.exp(2j * np.pi * (-NFMReceiver.LO_OFFSET * t + dev / FS * np.cumsum(m)))
    x = x + 0.1 * 10 ** (-cn_db / 20) * np.sqrt(FS / 12.5e3 / 2) * (rng.standard_normal(len(t))
                                                                   + 1j * rng.standard_normal(len(t)))
    x = x.astype(np.complex64)

    class Speakers(gr.sync_block):
        def __init__(self):
            gr.sync_block.__init__(self, 'speakers', [np.float32] * 2, None)
            self.got = []

        def work(self, ins, outs):
            self.got.append(ins[0].copy())
            return len(ins[0])

    class Rx(NFMReceiver):
        def _make_source(self, args):
            return self._open_device(args, lambda _: C.Dongle(x, FS))

        def _make_audio_sink(self, rate, device):
            self.speakers = Speakers()
            return self.speakers
    tb = Rx(freq=146.94e6, agc=False)
    tb.set_output_gain(1, 1)
    tb.set_tone(0, 0)
    tb.set_mute(False)
    tb.set_width(mode)
    tb.set_squelch(level)
    tb.set_tone_squelch(tone)
    tb.start()
    t0 = time.monotonic()
    while time.monotonic() - t0 < secs:
        tb.update_blend()
        time.sleep(0.02)
    tb.stop()
    tb.wait()
    y = np.concatenate(tb.speakers.got)[CH * 2:int(CH * (secs - 0.7))]
    e = np.abs(np.convolve(y * np.exp(-2j * np.pi * 1100 * np.arange(len(y)) / CH), np.ones(240) / 120, 'same'))
    e = np.minimum(e, 0.9 * np.percentile(e, 95))
    ref, n = np.tile(on[::20], 4).astype(float), 2 ** 21
    q = np.fft.irfft(np.fft.rfft(ref, n) * np.conj(np.fft.rfft(e - e.mean(), n)), n)
    d = int(np.argmax(q[:4 * CH]))
    return y, ref[d:d + len(y)] > 0


def narrow():
    try:
        import gnuradio.gr  # noqa: F401
    except ImportError:
        return
    import radio.addons
    radio.addons._entry_points = lambda: []
    print('In the narrow FM receiver: transmissions on 146.94 MHz')
    for cn, lv, mode in ((30, 1, 'NFM'), (30, 3, 'NFM'), (30, 9, 'NFM'), (7, 1, 'NFM'), (12, 3, 'NFM2')):
        y, on = repeater(cn, lv, mode)
        edge = np.diff(on.astype(int))
        ends = [b for b in np.nonzero(edge == -1)[0] if b + 9600 < len(y)]
        starts = [a for a in np.nonzero(edge == 1)[0] if 960 < a < len(y) - 9600]
        first = lambda v: int(np.nonzero(np.abs(v) > 1e-4)[0][0]) if (np.abs(v) > 1e-4).any() else 99999
        tail = max((int(np.nonzero(np.abs(y[b:b + 9600]) > 1e-4)[0][-1]) if (np.abs(y[b:b + 9600]) > 1e-4).any() else 0)
                   for b in ends) / 48
        late = max(first(y[a - 960:a + 9600]) - 960 for a in starts) / 48
        check(f'{cn} dB, level {lv}, {mode}: no tail, and open in time', tail < 8 and late < 15,
              f'tail {tail:.0f} ms, opens within {late:.0f} ms')
    y, _ = repeater(30, 3, tone=100.0)
    talk = np.percentile(np.abs(y[np.abs(y) > 1e-3]), 99) if (np.abs(y) > 1e-3).any() else 0.0
    check('with tone squelch: no burst of noise either', talk > 0.1 and np.abs(y).max() < 1.3 * talk,
          f'the loudest sample {np.abs(y).max() / max(talk, 1e-9):.2f} times the talk')


if __name__ == '__main__':
    alone()
    noise_alone()
    receiver()
    narrow()
    print('\nAll passed.' if not failed else f'\n{failed} failed.')
    sys.exit(1 if failed else 0)
