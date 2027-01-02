#!/usr/bin/env python3
"""
test_am_squelch.py - the squelch for the air band and CB (radio/squelch.py)

    python3 tests/test_am_squelch.py

The gate alone (numpy), on a pretend 48 kHz channel:
  - silence on noise, for minutes, at every level; a quarter of it or four times as much changes nothing
  - each level opens on a carrier a little over it, not on one a little under
  - a carrier 3.5 kHz off the dial opens it; one on the next channel (8.33 kHz away) doesn't
  - shut and opened on time against the audio, which comes later than the channel; a short dip rides
    through; level 0 passes the sound untouched
The AM receiver (with GNU Radio), on transmissions an air band has: a carrier, talk 100 ms after the
key, then nothing; on frequency, off it, weak:
  - silent between them, no burst of noise after one, every word there, and no blast as one starts
  - too weak for the level: nothing; the squelch off: the noise is heard
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
sys.path.append(os.path.join(os.path.dirname(HERE), 'radio'))

import numpy as np

from squelch import CarrierSquelchCore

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
    print('The gate alone')
    opened = [lv for lv in range(1, 10) if gate(channel(60 if lv == 1 else 10, seed=lv), lv).any()]
    check('noise never opens it', not opened, f'levels that did: {opened or "none"} (a minute at 1)')
    step = channel(6)
    step[CH * 2:CH * 4] *= 2.0
    step[CH * 4:] *= 0.5
    check('nor the gain moving under it', not gate(step, 1).any())
    bad = []
    for lv in range(1, 10):
        t = CarrierSquelchCore.LEVEL_DB[lv]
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


if __name__ == '__main__':
    alone()
    receiver()
    print('\nAll passed.' if not failed else f'\n{failed} failed.')
    sys.exit(1 if failed else 0)
