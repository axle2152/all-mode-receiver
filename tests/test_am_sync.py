#!/usr/bin/env python3
"""
test_am_sync.py - synchronous AM in the AM receiver, in real GNU Radio

    python3 tests/test_am_sync.py          # needs GNU Radio

First the level arithmetic alone (radio/sync.py). Then a pretend station in its mush zone: the
groundwave and a skywave as strong, 1 ms later, fading every few seconds, its program noise to
5 kHz, at 40 dB C/N, through the real AM receiver with the detector set to ENVELOPE and then to
SYNC. The audio is scored against the program: the distortion and noise left once a short
filter fitted to each 85 ms is taken out (the comb filtering an echo makes, which no detector
can remove, doesn't count). Then AUTO on that station and on a steady one, an AM stereo pilot
keeping the envelope even with SYNC chosen, and the audio flowing steadily. December 2026: the
steady station's floor -27.3 dB; fading, the envelope -15.7 dB and sync -26.0 dB; with the hiss
reduction on (as the window starts it), -28.9, -15.7 and -27.1 dB (the bin rule: -29.2, -15.8, -27.3).
"""
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from radio.sync import SyncLevelCore                 # noqa: E402

failed = 0
RATE, CH = 960_000, 48_000
SEC = 12.0                                           # the pretend station loops every 12 s


def check(name, ok, detail):
    global failed
    failed += not ok
    print(f"  {'ok  ' if ok else 'FAIL'} {name:56s} {detail}")


def core():
    print('The held level (no GNU Radio)')
    rng = np.random.default_rng(1)
    c = np.abs(rng.normal(1.0, 0.3, 20000))
    core_ = SyncLevelCore(CH, 0.05)
    got = np.concatenate([core_.held(c[i:i + n]) for i, n in zip(range(0, 20000, 1000), [1000] * 20)])
    r, L, ref = math.exp(-1 / (0.05 * CH)), 0.0, []
    for v in c:
        L = max(v, L * r)
        ref.append(L)
    check('the same as a sample-by-sample hold, across calls', np.allclose(got, ref, rtol=1e-9),
          f"largest difference {np.max(np.abs(got - ref)):.1e}")
    core_ = SyncLevelCore(CH, 2.0)
    up = core_.held(np.ones(480))
    down = core_.held(np.full(2 * CH, 0.1))
    check('up at once, down over 2 s (e^-1 after 2 s)', up[0] == 1.0 and abs(down[-1] - math.exp(-1)) < 1e-3,
          f"{up[0]:.2f}, after 2 s {down[-1]:.3f}")
    core_.reset()
    check('a new station starts afresh', core_.held(np.array([0.2]))[0] == 0.2, f"{core_.level:.2f}")
    core_ = SyncLevelCore(CH, 2.0)
    t = np.arange(4800) / CH
    m = 0.5 * np.sin(2 * np.pi * 1000 * t)
    x = 0.3 * (1 + m) * np.exp(1j * 0.7)                 # a carrier at some phase, 50% modulated
    out = core_.process(x, np.full(len(x), 0.3 * np.exp(1j * 0.7)))
    check('the channel turned to the carrier: 1 + modulation', np.allclose(out, 1 + m), f"{np.max(np.abs(out - 1 - m)):.1e}")
    core_ = SyncLevelCore(CH, 2.0)                        # no carrier: the narrow-filtered "carrier"
    n = (rng.normal(size=CH) + 1j * rng.normal(size=CH)) * 0.01   # is a sliver of the noise
    sliver = np.full(CH, 0.0005 + 0j)
    out = np.concatenate([core_.process(n[i:i + 480], sliver[i:i + 480]) for i in range(0, CH, 480)])
    rms = float(np.sqrt(np.mean(out[CH // 2:] ** 2)))
    check('no carrier: held to the envelope, not blown up by the sliver', rms < 2.5, f"rms {rms:.2f} (by the sliver: ~14)")


def station(fading=True, pilot=False, seed=3):
    """The pretend station at 48 kHz, looping without a seam: program (noise from 300 Hz to 5 kHz,
    20% rms: below that the receiver's 60 Hz high-pass would count against it),
    a skywave 1 ms later fading at about 0.3 Hz (made around the circle, by FFT), and the
    C-QUAM pilot (25 Hz, 4%) on the phase if asked."""
    rng = np.random.default_rng(seed)
    n = int(SEC * CH)
    f = np.fft.rfftfreq(n, 1 / CH)
    X = np.fft.rfft(rng.normal(size=n))
    X[(f > 5000) | (f < 300)] = 0
    m = np.fft.irfft(X, n)
    m = 0.2 * m / np.std(m)
    s = (1 + m).astype(np.complex128)
    if pilot:
        s = s * np.exp(1j * 0.04 * np.sin(2 * np.pi * 25.0 * np.arange(n) / CH))
    y = s
    if fading:
        G = np.fft.fft(rng.normal(size=n) + 1j * rng.normal(size=n))
        G[np.abs(np.fft.fftfreq(n, 1 / CH)) > 0.3] = 0
        g = np.fft.ifft(G)
        g /= np.sqrt(np.mean(np.abs(g) ** 2))
        y = s + g * np.roll(s, 48)
    return (0.1 * y).astype(np.complex64), m


def receiver(y):
    from gnuradio import gr, blocks, filter, analog
    import radio.addons
    radio.addons._entry_points = lambda: []          # the radio alone
    from radio.am import AMReceiver

    class Dongle(gr.hier_block2):
        def __init__(self):
            gr.hier_block2.__init__(self, 'pretend_dongle', gr.io_signature(0, 0, 0),
                                    gr.io_signature(1, 1, gr.sizeof_gr_complex))
            self.src = blocks.vector_source_c(y, True)
            self.up = filter.rational_resampler_ccc(RATE // CH, 1)
            self.lo = analog.sig_source_c(RATE, analog.GR_COS_WAVE, -AMReceiver.LO_OFFSET, 1.0)
            self.mix = blocks.multiply_cc()
            n0 = 0.01 * 10 ** (-40 / 10) / 1e4                # 40 dB C/N in 10 kHz on the groundwave
            self.noise = analog.noise_source_c(analog.GR_GAUSSIAN, math.sqrt(n0 * RATE), 7)
            self.add = blocks.add_cc()
            self.thr = blocks.throttle(gr.sizeof_gr_complex, RATE)
            self.connect(self.src, self.up, (self.mix, 0))
            self.connect(self.lo, (self.mix, 1))
            self.connect(self.mix, (self.add, 0))
            self.connect(self.noise, (self.add, 1))
            self.connect(self.add, self.thr, self)

        def __getattr__(self, name):
            if name.startswith('__'):
                raise AttributeError(name)
            try:
                return getattr(object.__getattribute__(self, '_impl'), name)
            except AttributeError:
                return lambda *a, **k: 0

    class Speaker(gr.hier_block2):
        def __init__(self):
            gr.hier_block2.__init__(self, 'speaker', gr.io_signature(2, 2, gr.sizeof_float),
                                    gr.io_signature(0, 0, 0))
            self.left, self.right = blocks.vector_sink_f(), blocks.null_sink(gr.sizeof_float)
            self.connect((self, 0), self.left)
            self.connect((self, 1), self.right)

    class Rx(AMReceiver):
        def _make_source(self, args):
            return Dongle()

        def _make_audio_sink(self, rate, device):
            return Speaker()
    return Rx


def play(y, detector, secs=SEC + 4.0):
    tb = receiver(y)(freq=1080e3, agc=False, am_source='native')
    tb.set_output_gain(0.5, 0.5)
    tb.set_tone(0, 0)
    tb.set_mute(False)
    tb.set_auto_ceiling(8000)
    tb.set_if_mode('fixed')
    tb.set_detector(detector)
    tb.start()
    t0, ks = time.monotonic(), []
    while time.monotonic() - t0 < secs:
        tb.update_blend()
        ks.append((time.monotonic() - t0, tb.sync_k, tb.pilot_on))
        time.sleep(0.02)
    took = time.monotonic() - t0
    a = np.asarray(tb.audio_sink.left.data(), np.float64)
    tb.stop()
    tb.wait()
    return a, ks, len(a) / took


def distortion(a, m):
    """Everything but the program, once a short filter per 85 ms block is allowed for (dB)."""
    from numpy.lib.stride_tricks import sliding_window_view
    n = len(m)
    seg = a[len(a) - n:]                             # the last full loop
    corr = np.fft.irfft(np.fft.rfft(seg) * np.conj(np.fft.rfft(m)), n)
    j = int(np.argmax(np.abs(corr)))                 # where the program lines up
    ref = np.roll(m, j)
    lo, hi, blk = -16, 112, 4096
    num = den = 0.0
    for b in range(1, n // blk - 1):
        a0 = b * blk
        X = sliding_window_view(ref[a0 - hi:a0 + blk - lo], hi - lo)[:blk][:, ::-1]
        yb = seg[a0:a0 + blk]
        h, *_ = np.linalg.lstsq(X, yb, rcond=None)
        e = yb - X @ h
        num += np.sum((X @ h) ** 2)
        den += np.sum(e ** 2)
    return -10 * math.log10(num / den)


def main():
    core()
    print('\nThe same station steady, then in its mush zone (skywave as strong, 1 ms later, fading)')
    ys, ms = station(fading=False)
    a, ks, rate = play(ys, 'sync')
    floor = distortion(a, ms)
    check('steady, sync: the noise floor at 40 dB C/N', floor < -22, f"{floor:.1f} dB")
    y, m = station()
    scores = {}
    for det in ('envelope', 'sync'):
        a, ks, rate = play(y, det)
        scores[det] = distortion(a, m)
        check(f'fading, {det}: audio flows', abs(rate / CH - 1) < 0.05, f"{rate / 1e3:.1f}k a second")
    check('fading, envelope: 8 dB or more over that floor', scores['envelope'] > floor + 8,
          f"{scores['envelope']:.1f} dB")
    check('fading, sync: within 3 dB of it', scores['sync'] < floor + 3, f"{scores['sync']:.1f} dB")

    print('\nAUTO')
    a, ks, _ = play(y, 'auto')
    on = [k for t, k, _ in ks if t > 4.0]
    check('on the fading station: synchronous', np.mean(np.array(on) >= 0.99) > 0.8,
          f"synchronous {100 * np.mean(np.array(on) >= 0.99):.0f}% of the time after 4 s")
    a, ks, _ = play(ys, 'auto', secs=8.0)
    check('on a steady station: the envelope throughout', max(k for _, k, _ in ks) == 0.0,
          f"crossfade reached {max(k for _, k, _ in ks):.2f}")

    print('\nAn AM stereo pilot keeps the envelope, even with SYNC chosen')
    yp, _ = station(pilot=True)
    a, ks, _ = play(yp, 'sync', secs=8.0)
    t_end, k_end, pil = ks[-1]
    check('the pilot found, the envelope playing', pil and k_end == 0.0, f"pilot {pil}, crossfade {k_end:.2f}")

    print('\nAll passed.' if not failed else f'\n{failed} failed.')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
