#!/usr/bin/env python3
"""
test_sca.py - the programs on FM's subcarriers, 67 and 92 kHz (radio/fm/sca.py)

    python3 tests/test_sca.py

A pretend station: stereo (L+R and L-R tones, a pilot), RDS (57 kHz) and an SCA at 67 and at 92 kHz,
each 10% of the modulation with tones of its own, so what comes through where it shouldn't can be
measured. The tones aren't harmonics of each other.

The decoder alone (numpy):
  - finds both, reads about 10% each; none on a station without, on noise, or from RDS and stereo alone
  - plays each: its own tones at the level sent, the main program, RDS and the other SCA far under
  - a noisy station where the echo canceller trims the subcarrier off: played as received instead
  - an echo (20 us) spoils the 67 kHz one; through the echo canceller it's clean again
  - a weak station: the hiss reduction helps, and the program keeps its level
  - switched off: silence

The FM receiver (with GNU Radio): heard, played on both channels as loud as the main program, the
main program back again; volume and mute; the filter held wide; a retune goes back to the main program.
"""
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.append(os.path.join(os.path.dirname(HERE), 'radio', 'fm'))      # (no GNU Radio)
sys.path.append(os.path.join(os.path.dirname(HERE), 'radio'))

import numpy as np

import sca
from echo import EchoCanceller
from nr import NoiseReducerCore

FS = 960000
MAIN, SIDE = (1100.0, 6130.0), (730.0, 5210.0)    # Hz
SCA = {67: (433.0, 1291.0, 3119.0), 92: (557.0, 1709.0, 2903.0)}
failed = 0


def check(name, ok, detail=''):
    global failed
    failed += not ok
    print(f"  {'ok  ' if ok else 'FAIL'} {name:58s} {detail}")


def station(secs, which=(67, 92), inj=0.1):
    """Its IQ at 960 ksps, amplitude 1. Whole seconds loop without a seam."""
    t = np.arange(int(secs * FS)) / FS
    s = lambda hz, a=1.0, ph=0.0: a * np.sin(2 * np.pi * hz * t + ph)
    m = 0.18 * (s(MAIN[0]) + s(MAIN[1])) + 0.12 * (s(SIDE[0]) + s(SIDE[1])) * s(38000)
    rng = np.random.default_rng(4)                          # and program of every frequency (noise to
    X = np.fft.rfft(rng.standard_normal(len(t)))            # 12 kHz): an equalizer can't work from tones
    X[np.fft.rfftfreq(len(t), 1 / FS) > 12000] = 0
    v = np.fft.irfft(X, len(t))
    m += 0.12 * v / v.std()
    m += 0.09 * s(19000)
    bits = np.sign(rng.standard_normal(int(secs * 1000)))
    m += 0.04 * np.repeat(bits, FS // 1000)[:len(t)] * np.sin(np.pi * 1000 * t) * s(57000)     # RDS, about
    for c in which:
        ph = sum(2000.0 / hz * -np.cos(2 * np.pi * hz * t) for hz in SCA[c])        # 2 kHz deviation each
        m += inj * np.cos(2 * np.pi * c * 1000 * t + ph)
    m -= m.mean()
    return np.exp(2j * np.pi * 75e3 / FS * np.cumsum(m)).astype(np.complex64)


def channel(z, cnr_db, seed=1, echo=None):
    """Through the air and the receiver's channel filter, to 240 ksps."""
    if echo is not None:
        d = int(round(echo[0] * FS))
        z = z + echo[1] * np.concatenate([np.zeros(d, z.dtype), z[:-d]])
    rng = np.random.default_rng(seed)
    a = 10 ** (-cnr_db / 20) * math.sqrt(FS / 200e3 / 2)
    z = z + a * (rng.standard_normal(len(z)) + 1j * rng.standard_normal(len(z)))
    return np.convolve(z, sca.lowpass(110e3, 20e3, FS), 'same')[::4].astype(np.complex64)


def demod(z):
    d = np.angle(z[1:] * np.conj(z[:-1])) * 240e3 / (2 * np.pi * 75e3) * sca.FULL
    return np.concatenate([[0.0], d]).astype(np.float32)


def play(x, c, reduce=True, chunk=4800):
    d = sca.ScaDecoder(nr=NoiseReducerCore(48000, 1) if reduce else None)
    d.select(c)
    return d, np.concatenate([d.process(x[i:i + chunk]) for i in range(0, len(x) // chunk * chunk, chunk)])


def tone(y, hz, rate=48000):
    w = np.hanning(len(y))
    return 2 * abs(np.sum(y * w * np.exp(-2j * np.pi * hz * np.arange(len(y)) / rate))) / np.sum(w)


def db(a, b=1.0):
    return 20 * math.log10(max(a, 1e-9) / b)


def expect(hz, us=150.0):
    """A 2 kHz deviation tone's level, de-emphasized."""
    return sca.ScaDecoder.LEVEL * 2000 / sca.ScaDecoder.DEV_HZ / math.hypot(1, 2 * math.pi * hz * us * 1e-6)


def rest_db(y, c):
    """What isn't the program (its tones taken out), against it, dB."""
    n = np.arange(len(y))
    A = np.concatenate([[np.cos(2 * np.pi * h * n / 48000), np.sin(2 * np.pi * h * n / 48000)] for h in SCA[c]]).T
    w, *_ = np.linalg.lstsq(A, y, rcond=None)
    own = A @ w
    return 10 * math.log10(np.mean((y - own) ** 2) / np.mean(own ** 2))


def decoder():
    z = station(4)
    print('The decoder: a strong station, both subcarriers')
    x = demod(channel(z, 45))
    for c in (67, 92):
        other = 159 - c
        d, y = play(x, c)
        y = y[96000:]
        check(f'{c} kHz: found', d.there[c] and 7 < d.level[c] < 13 and abs(d.ears[1].offset_hz[c]) < 600,
              f'{d.level[c]:.1f}%, {d.cn_db[c]:.0f} dB over the noise')
        off = max(abs(db(tone(y, h), expect(h))) for h in SCA[c])
        check('  its tones at the level sent', off < 1.0, f'within {off:.2f} dB')
        ref = tone(y, SCA[c][0])
        worst = max(((db(tone(y, h), ref), what) for what, hs in (('main', MAIN), ('stereo', SIDE[:1]),
                                                                  (f'{other} kHz', SCA[other])) for h in hs))
        check('  nothing of the other programs', worst[0] < -45, f'{worst[1]} at {worst[0]:.0f} dB')
        check('  and little else', rest_db(y, c) < -22, f'{rest_db(y, c):.0f} dB')
    a, b = play(x, 67)[1], play(x, 67, chunk=960)[1]
    n = min(len(a), len(b))
    check('in lumps of another size, the same', np.abs(a[48000:n] - b[48000:n]).max() < 0.02)
    check('none selected: silence', not play(x, None)[1].any())

    print('Stations without one')
    for name, x in (('stereo and RDS alone', demod(channel(station(3, ()), 45))),
                    ('the same, weak', demod(channel(station(3, ()), 12))),
                    ('nothing but noise', demod(channel(np.zeros(3 * FS, np.complex64), 0)))):
        d, y = play(x, 67)
        check(name, not any(d.there.values()) and not y.any(),
              f"at best {max(d.level.values()):.1f}%, steadiness {min(d.ears[1].steady.values()):.2f} (found under {sca.Ear.STEADY})")

    print('A weaker station (24 dB C/N)')
    x = demod(channel(z, 24))
    d, y = play(x, 67)
    _, plain = play(x, 67, reduce=False)
    a, b = rest_db(plain[96000:], 67), rest_db(y[96000:], 67)
    off = max(abs(db(tone(y[96000:], h), expect(h))) for h in SCA[67])
    check('the hiss reduction helps, the program keeps its level', b < a - 0.5 and off < 1.5,
          f'{a:.1f} -> {b:.1f} dB, tones within {off:.1f} dB')

    print('The noise reduction is told of the clicks (20 dB C/N, the 92 kHz subcarrier silent)')
    kept, SCA[92] = SCA[92], ()
    x = demod(channel(station(3), 20))
    SCA[92] = kept
    d = sca.ScaDecoder(nr=NoiseReducerCore(48000, 1))
    d.NR_DB = 0.0                                             # (told, and taking nothing off)
    d.select(92)
    y = np.concatenate([d.process(x[i:i + 4800]) for i in range(0, len(x) // 4800 * 4800, 4800)])[72000:]
    P = np.mean(np.abs(np.fft.rfft(np.lib.stride_tricks.sliding_window_view(y, 1024)[::512] * d.nr.w)) ** 2, axis=0)
    there, told = np.bincount(d.nr.band, weights=P, minlength=d.nr.nb), d.nr.noise
    off = [10 * math.log10(there[a:b].sum() / told[a:b].sum()) for a, b in ((3, 9), (9, 15), (15, 19))]
    check('within 6 dB below 1 kHz, to 2.7 and to 6', d.there[92] and max(map(abs, off)) < 6,
          ' '.join(f'{v:+.1f}' for v in off) + ' dB (hiss alone told: +6 and more at the bottom)')

    print('A noisy station with a faint echo (20 dB C/N; 25 us late, 20 dB down), as 90.1 was')
    q = channel(z, 20, echo=(25e-6, 0.1 * np.exp(1j)))
    ec = EchoCanceller()
    fixed = demod(np.concatenate([ec.process(q[i:i + 4800]) for i in range(0, len(q), 4800)]))
    q = demod(q)
    d = sca.ScaDecoder(nr=NoiseReducerCore(48000, 1))
    d.select(67)
    y = np.concatenate([d.process(fixed[i:i + 4800], q[i:i + 4800]) for i in range(0, len(fixed) // 4800 * 4800, 4800)])
    alone = play(fixed, 67)[1]
    eq, raw = d.ears
    check('the echo canceller, in, takes the subcarrier down', ec.mix == 1.0 and eq.level[67] < 0.75 * raw.level[67],
          f'{raw.level[67]:.1f}% -> {eq.level[67]:.1f}%')
    check('so it plays as received, and better for it', d.there[67] and d.src == 1
          and rest_db(y[120000:], 67) < rest_db(alone[120000:], 67) - 3,
          f'{rest_db(y[120000:], 67):.0f} dB, {rest_db(alone[120000:], 67):.0f} through the canceller')

    print('An echo 20 us late, 6 dB down')
    q = channel(z, 35, echo=(20e-6, 0.5 * np.exp(1j)))
    ec = EchoCanceller()
    fixed = np.concatenate([ec.process(q[i:i + 4800]) for i in range(0, len(q), 4800)])
    for c in (67, 92):
        said = []
        for v in (q, fixed):
            d, y = play(demod(v), c)
            said.append(rest_db(y[120000:], c) if d.there[c] else 0.0)
        check(f'{c} kHz, through the echo canceller (AUTO): clean again',
              ec.mix == 1.0 and said[1] < min(said[0] - 10, -25), f'{said[0]:.0f} dB -> {said[1]:.0f} dB')


def receiver():
    try:
        from gnuradio import gr, blocks, analog
    except ImportError:
        print('GNU Radio is not installed here: the receiver not tested.')
        return
    import radio.addons
    from radio.fm.receiver import FMStereoReceiver
    radio.addons._entry_points = lambda: []

    class Dongle(gr.hier_block2):
        """The station above, over and over, on 90.5 MHz; retuning moves it."""
        def __init__(self, rate):
            gr.hier_block2.__init__(self, 'dongle', gr.io_signature(0, 0, 0),
                                    gr.io_signature(1, 1, gr.sizeof_gr_complex))
            src = blocks.vector_source_c((0.3 * station(1)).tolist(), True)
            self.rot, add = blocks.rotator_cc(0.0), blocks.add_cc()
            noise = analog.noise_source_c(analog.GR_GAUSSIAN, 0.3 * 10 ** (-45 / 20) * math.sqrt(rate / 200e3), 7)
            self.connect(src, self.rot, (add, 0))
            self.connect(noise, (add, 1))
            self.connect(add, blocks.throttle(gr.sizeof_gr_complex, rate), self)

        def set_center_freq(self, f, *a):
            self.rot.set_phase_inc(2 * math.pi * (90.5e6 - f) / FS)
            return f

        def get_gain_range(self, *a):
            raise RuntimeError('none')

        def __getattr__(self, name):
            if name.startswith('__'):
                raise AttributeError(name)
            try:
                return getattr(object.__getattribute__(self, '_impl'), name)
            except AttributeError:
                return lambda *a, **k: 0

    class Speakers(gr.sync_block):
        def __init__(self):
            gr.sync_block.__init__(self, 'speakers', [np.float32, np.float32], None)
            self.got = []

        def work(self, ins, outs):
            self.got.append(np.array(ins))
            return len(ins[0])

        def last(self, secs):
            return np.concatenate(list(self.got), axis=1)[:, -int(secs * 48000):]

    class Rx(FMStereoReceiver):
        def _make_source(self, args):
            return Dongle(self.samp_rate)

        def _make_audio_sink(self, rate, device):
            return Speakers()

    print('In the FM receiver')
    tb = Rx(freq=90.5e6, agc=False)
    tb.set_output_gain(1.0, 1.0)
    tb.set_tone(0, 0)
    tb.set_mute(False)
    tb.start()

    def run(secs, until=lambda: False):
        t0 = time.monotonic()
        while time.monotonic() - t0 < secs and not until():
            tb.update_blend()
            time.sleep(0.02)
        return time.monotonic() - t0
    took = run(6, lambda: tb.sca_heard() == (67, 92))
    check('hears both', tb.sca_heard() == (67, 92), f'after {took:.1f} s')
    check('plays the main program, in stereo', tb.sca is None and tb.stereo_indicator)
    run(2.0)
    main = tb.audio_sink.last(0.8)
    # the receiver's own path, from the main program's 1100 Hz tone (sent at 18%, 75 us): headroom and all
    path = db(tone(main[0] + main[1], MAIN[0]) / 2, 0.18 * 0.9 / math.hypot(1, 2 * math.pi * MAIN[0] * 75e-6))
    print(f'       (what the receiver does to the main program: {path:+.2f} dB)')
    tb.set_if_mode('narrow')
    for c in (67, 92):
        tb.set_sca(c)
        run(2.5)
        l, r = tb.audio_sink.last(0.8)
        ref = tone(l, SCA[c][0])
        off = max(abs(db(tone(l, h), expect(h)) - path) for h in SCA[c])
        lost = max(db(tone(l, h), ref) for h in MAIN + SCA[159 - c])
        check(f'SCA {c}: its program, at its level, nothing else', off < 1.0 and lost < -40,
              f'within {off:.1f} dB, the rest at {lost:.0f} dB')
        check('  on both channels alike, STEREO dark', np.allclose(l, r, atol=1e-6) and not tb.stereo_indicator)
    check('the filter stays wide for it, though set narrow', tb.if_khz >= tb.IF_WIDE_KHZ, f'{tb.if_khz:.0f} kHz')
    loud = lambda v: db(float(np.sqrt(np.mean(np.square(v)))))
    full = loud(l)
    tb.set_output_gain(0.5, 0.5)
    run(1.5)
    half = loud(tb.audio_sink.last(0.5))
    tb.set_mute(True)
    run(1.5)
    check('volume and mute work on it', abs(full - half - 6) < 0.5 and loud(tb.audio_sink.last(0.5)) < -100,
          f'{full - half:.1f} dB down at half')
    tb.set_mute(False)
    tb.set_output_gain(1.0, 1.0)
    tb.set_if_mode('auto')
    tb.set_sca(None)
    run(2.5)
    again = tb.audio_sink.last(0.8)
    diff = db(tone(again[0], MAIN[0]), tone(main[0], MAIN[0]))
    side = db(tone(again[0] - again[1], SIDE[0]), tone(main[0] - main[1], SIDE[0]))
    check('MAIN: the main program again, as it was, in stereo', abs(diff) < 0.3 and abs(side) < 0.5 and tb.stereo_indicator,
          f'{diff:+.2f} dB, L-R {side:+.2f} dB')
    tb.set_sca(92)
    run(0.5)
    tb.set_freq(90.51e6)
    stays = tb.sca
    tb.set_freq(91.9e6)
    run(2.0)
    check('Fine tune keeps it; another station: the main program', stays == 92 and tb.sca is None
          and tb.sca_heard() == (), f'then {tb.sca}, hears {tb.sca_heard()}')
    tb.stop()
    tb.wait()
    tb.close()


if __name__ == '__main__':
    decoder()
    receiver()
    print('\nAll passed.' if not failed else f'\n{failed} failed.')
    sys.exit(1 if failed else 0)
